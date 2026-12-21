import argparse
import base64
import io
import json
import os
from collections import deque
from pathlib import Path
import numpy as np
from PIL import Image, ImageDraw, ImageFilter, ImageOps

UI_DIR = Path(__file__).resolve().parent.parent
DEFAULT_RAW_DIR = UI_DIR / "assets-qq2008-raw"
DEFAULT_OUT_DIR = UI_DIR / "assets-processed"

LEGACY_PORTRAIT_ALIASES = {
    "portrait_me": "qqshow_12",
    "portrait_peer": "qqshow_11",
}

LEGACY_ALIASES = {
    "avatar_me": "qq_classic_01",
    "avatar_friend_1": "qq_boy_03",
    "avatar_friend_2": "qq_girl_04",
    "avatar_friend_3": "qq_animal_09",
    "avatar_friend_4": "qq_animal_03",
    "avatar_friend_5": "qq_animal_10",
    "avatar_friend_6": "qq_animal_02",
}

FORMAT_BAR_ICONS = (
    "ui_fmt_font",
    "ui_fmt_emoji",
    "ui_fmt_magic",
    "ui_fmt_nudge",
    "ui_fmt_image",
    "ui_fmt_capture",
    "ui_fmt_music",
    "ui_fmt_bell",
    "ui_fmt_gift",
    "ui_fmt_history",
)


def resize_premultiplied_rgba(im: Image.Image, target_size: tuple[int, int]) -> Image.Image:
    """Resize RGBA using premultiplied alpha to avoid dark/colored fringes."""
    arr = np.asarray(im.convert("RGBA"), dtype=np.float32)
    alpha = arr[:, :, 3:4] / 255.0
    rgb_pre = arr[:, :, :3] * alpha
    pre = np.concatenate([rgb_pre, arr[:, :, 3:4]], axis=2)
    pre_img = Image.fromarray(np.clip(pre, 0, 255).astype(np.uint8), mode="RGBA")
    resized = pre_img.resize(target_size, Image.Resampling.LANCZOS)
    rarr = np.asarray(resized, dtype=np.float32)
    ra = rarr[:, :, 3:4] / 255.0
    safe_a = np.where(ra > 1e-4, ra, 1.0)
    rgb = np.where(ra > 1e-4, rarr[:, :, :3] / safe_a, 0.0)
    out = np.concatenate([np.clip(rgb, 0, 255), np.clip(rarr[:, :, 3:4], 0, 255)], axis=2).astype(np.uint8)
    return Image.fromarray(out, mode="RGBA")


def crop_pad_and_resize(im_rgba: Image.Image, target: int = 64, pad_frac: float = 0.04) -> Image.Image:
    arr = np.asarray(im_rgba)
    ys, xs = np.where(arr[:, :, 3] > 12)
    if len(xs) == 0:
        return im_rgba.resize((target, target), Image.Resampling.LANCZOS)
    x0, x1 = int(xs.min()), int(xs.max()) + 1
    y0, y1 = int(ys.min()), int(ys.max()) + 1
    cropped = im_rgba.crop((x0, y0, x1, y1))
    cw, ch = cropped.size
    side = max(cw, ch)
    pad = max(2, int(round(side * pad_frac)))
    canvas_side = side + pad * 2
    canvas = Image.new("RGBA", (canvas_side, canvas_side), (0, 0, 0, 0))
    canvas.paste(cropped, ((canvas_side - cw) // 2, (canvas_side - ch) // 2))
    return resize_premultiplied_rgba(canvas, (target, target))


def remove_solid_backdrop_rgba(im: Image.Image, low_dist: float = 38.0, high_dist: float = 105.0, despill_magenta: bool = True) -> Image.Image:
    """Border-seeded 8-connected flood-fill alpha extraction with spill decontamination."""
    rgb = np.asarray(im.convert("RGB"), dtype=np.float32)
    h, w, _ = rgb.shape
    c = min(8, h // 4, w // 4)
    samples = np.concatenate([
        rgb[:c, :c].reshape(-1, 3),
        rgb[:c, -c:].reshape(-1, 3),
        rgb[-c:, :c].reshape(-1, 3),
        rgb[-c:, -c:].reshape(-1, 3),
    ], axis=0)
    bg = np.median(samples, axis=0)

    dist = np.linalg.norm(rgb - bg[None, None, :], axis=2)
    visited = np.zeros((h, w), dtype=bool)
    q = deque()
    for x in range(w):
        if dist[0, x] < high_dist:
            visited[0, x] = True
            q.append((0, x))
        if dist[h - 1, x] < high_dist:
            visited[h - 1, x] = True
            q.append((h - 1, x))
    for y in range(1, h - 1):
        if dist[y, 0] < high_dist:
            visited[y, 0] = True
            q.append((y, 0))
        if dist[y, w - 1] < high_dist:
            visited[y, w - 1] = True
            q.append((y, w - 1))

    dirs = [(-1, -1), (-1, 0), (-1, 1), (0, -1), (0, 1), (1, -1), (1, 0), (1, 1)]
    while q:
        cy, cx = q.popleft()
        for dy, dx in dirs:
            ny, nx = cy + dy, cx + dx
            if 0 <= ny < h and 0 <= nx < w and not visited[ny, nx] and dist[ny, nx] < high_dist:
                visited[ny, nx] = True
                q.append((ny, nx))

    alpha = np.full((h, w), 255.0, dtype=np.float32)
    alpha[visited & (dist <= low_dist)] = 0.0
    ramp_mask = visited & (dist > low_dist) & (dist < high_dist)
    alpha[ramp_mask] = 255.0 * (dist[ramp_mask] - low_dist) / (high_dist - low_dist)

    out_rgb = rgb.copy()
    if despill_magenta:
        # Un-premultiply partial-alpha border pixels from bg color
        edge = (alpha > 10.0) & (alpha < 252.0)
        af = alpha[edge] / 255.0
        unpre = (out_rgb[edge] - (1.0 - af[:, None]) * bg[None, :]) / np.maximum(af[:, None], 0.18)
        out_rgb[edge] = np.clip(unpre, 0.0, 255.0)
        # Soft magenta spill clamp on near-edge translucent pixels and 1-px neighbor ring
        near_bg = np.zeros((h, w), dtype=bool)
        near_bg[1:, :] |= visited[:-1, :]
        near_bg[:-1, :] |= visited[1:, :]
        near_bg[:, 1:] |= visited[:, :-1]
        near_bg[:, :-1] |= visited[:, 1:]
        spill_zone = (~visited & near_bg) | edge
        r = out_rgb[:, :, 0]
        g = out_rgb[:, :, 1]
        b = out_rgb[:, :, 2]
        min_rb = np.minimum(r, b)
        spill = spill_zone & (min_rb > g + 22.0)
        excess = np.where(spill, min_rb - (g + 12.0), 0.0)
        out_rgb[:, :, 0] = np.clip(r - excess * 0.85, 0.0, 255.0)
        out_rgb[:, :, 2] = np.clip(b - excess * 0.85, 0.0, 255.0)

    rgba = np.concatenate([out_rgb, alpha[:, :, None]], axis=2).astype(np.uint8)
    return crop_pad_and_resize(Image.fromarray(rgba, mode="RGBA"), target=64, pad_frac=0.04)


def extract_gradient_bg_crop(src_img: Image.Image, box: tuple[int, int, int, int], row_ref_x: list[int], low_dist: float, high_dist: float, max_y_shadow: int | None = None, suppress_blue_tint: bool = False) -> Image.Image:
    """Extract a crisp icon from a small screenshot strip with vertical gradient background."""
    crop = src_img.crop(box).convert("RGB")
    arr = np.asarray(crop, dtype=np.float32)
    h, w, _ = arr.shape

    # Estimate per-row background color from clean outer vertical edge columns
    bg_per_row = np.median(arr[:, row_ref_x, :], axis=1)  # (h, 3)
    dist = np.linalg.norm(arr - bg_per_row[:, None, :], axis=2)

    # Also detect horizontal faint drop shadow at bottom of strip icons so it gets removed
    visited = np.zeros((h, w), dtype=bool)
    q = deque()
    for x in range(w):
        for y in (0, h - 1):
            if dist[y, x] < high_dist:
                visited[y, x] = True
                q.append((y, x))
    for y in range(1, h - 1):
        for x in (0, w - 1):
            if dist[y, x] < high_dist:
                visited[y, x] = True
                q.append((y, x))

    dirs = [(-1, 0), (1, 0), (0, -1), (0, 1), (-1, -1), (-1, 1), (1, -1), (1, 1)]
    while q:
        cy, cx = q.popleft()
        for dy, dx in dirs:
            ny, nx = cy + dy, cx + dx
            if 0 <= ny < h and 0 <= nx < w and not visited[ny, nx]:
                thresh = high_dist
                if max_y_shadow is not None and ny >= max_y_shadow:
                    # Cast shadow sits on rows below the icon bottom edge
                    thresh = max(high_dist, 68.0)
                if dist[ny, nx] < thresh:
                    visited[ny, nx] = True
                    q.append((ny, nx))

    alpha = np.full((h, w), 255.0, dtype=np.float32)
    alpha[visited & (dist <= low_dist)] = 0.0
    ramp = visited & (dist > low_dist) & (dist < high_dist)
    alpha[ramp] = 255.0 * (dist[ramp] - low_dist) / (high_dist - low_dist)
    if max_y_shadow is not None:
        alpha[max_y_shadow:, :] = 0.0

    # Gentle edge color decontamination against per-row bg
    out_rgb = arr.copy()
    edge = (alpha > 8.0) & (alpha < 245.0)
    if np.any(edge):
        ys, xs = np.where(edge)
        af = alpha[ys, xs] / 255.0
        bg_px = bg_per_row[ys]
        unpre = (out_rgb[ys, xs] - (1.0 - af[:, None]) * bg_px) / np.maximum(af[:, None], 0.25)
        out_rgb[ys, xs] = np.clip(unpre, 0.0, 255.0)
    if suppress_blue_tint:
        # Remove subtle blue spill on pale grey/white border pixels
        pass

    rgba = Image.fromarray(np.concatenate([out_rgb, alpha[:, :, None]], axis=2).astype(np.uint8), mode="RGBA")
    # Crop tight & upscale cleanly with premultiplied LANCZOS then gentle unsharp on RGB only
    resized = crop_pad_and_resize(rgba, target=64, pad_frac=0.05)
    rarr = np.asarray(resized)
    rgb_sharp = Image.fromarray(rarr[:, :, :3], mode="RGB").filter(ImageFilter.UnsharpMask(radius=0.8, percent=95, threshold=4))
    out = np.concatenate([np.asarray(rgb_sharp), rarr[:, :, 3:4]], axis=2)
    return Image.fromarray(out, mode="RGBA")


def encode_webp_data_url(im: Image.Image, quality: int = 82) -> tuple[str, int]:
    buf = io.BytesIO()
    im.save(buf, format="WEBP", quality=quality, method=4)
    raw = buf.getvalue()
    return f"data:image/webp;base64,{base64.b64encode(raw).decode('ascii')}", len(raw)


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(description="Process raw QQ 2008 images into assets-processed/assets.json.")
    parser.add_argument(
        "--raw-dir",
        default=os.getenv("QQ2008_RAW_ASSETS_DIR") or str(DEFAULT_RAW_DIR),
        help="Directory containing avatars/, qqshow-hd/, and ui-icons/ subfolders.",
    )
    parser.add_argument(
        "--out-dir",
        default=str(DEFAULT_OUT_DIR),
        help="Output directory for processed assets and assets.json.",
    )
    parser.add_argument(
        "--strip-ref",
        default=os.getenv("QQ2008_STRIP_REF") or "",
        help="Optional path to left icon strip reference PNG (only needed if ui-icons/ui_strip_tools.png is missing).",
    )
    parser.add_argument(
        "--toolbar-ref",
        default=os.getenv("QQ2008_TOOLBAR_REF") or "",
        help="Optional path to compact toolbar reference PNG (only needed if ui_tb_av/sms/control.png are missing).",
    )
    parser.add_argument(
        "--toolbar-labeled-ref",
        default=os.getenv("QQ2008_TOOLBAR_LABELED_REF") or "",
        help="Optional labeled toolbar reference PNG used in --preview-out comparison sheet.",
    )
    parser.add_argument(
        "--preview-out",
        default="",
        help="Optional output PNG path for visual icon comparison sheet.",
    )
    return parser.parse_args()


def main():
    args = parse_args()
    raw_dir = Path(args.raw_dir).expanduser()
    raw_avatars_dir = raw_dir / "avatars"
    raw_qqshow_dir = raw_dir / "qqshow-hd"
    raw_ui_dir = raw_dir / "ui-icons"
    out_dir = Path(args.out_dir).expanduser()
    out_dir.mkdir(parents=True, exist_ok=True)
    strip_ref = Path(args.strip_ref).expanduser() if args.strip_ref else None
    toolbar_ref = Path(args.toolbar_ref).expanduser() if args.toolbar_ref else None
    toolbar_labeled_ref = Path(args.toolbar_labeled_ref).expanduser() if args.toolbar_labeled_ref else None
    preview_out = Path(args.preview_out).expanduser() if args.preview_out else None

    assets: dict[str, str] = {}
    portrait_bytes = 0
    avatar_bytes = 0
    icon_bytes = 0

    # 1. Crisp HD 2008 pixel QQ Shows (exact 2:3 288x432 Retina RGB WebP q84)
    qqshow_files = sorted(
        list(raw_qqshow_dir.glob("qqshow_*.jpg")) + list(raw_qqshow_dir.glob("qqshow_*.png")),
        key=lambda p: p.stem,
    )
    if len(qqshow_files) != 15:
        raise RuntimeError(f"Expected 15 qqshow_* files in {raw_qqshow_dir}, found {len(qqshow_files)}")
    for p in qqshow_files:
        key = p.stem
        with Image.open(p) as im:
            im = ImageOps.exif_transpose(im).convert("RGB")
            fitted = ImageOps.fit(im, (288, 432), method=Image.Resampling.LANCZOS, centering=(0.5, 0.5))
            fitted.save(out_dir / f"{key}.webp", format="WEBP", quality=84, method=4)
            data_url, nbytes = encode_webp_data_url(fitted, quality=84)
            assets[key] = data_url
            portrait_bytes += nbytes
            print(f"QQSHOW {key}: 288x432 -> {nbytes / 1024:.1f} KiB")
    for alias, target in LEGACY_PORTRAIT_ALIASES.items():
        assets[alias] = assets[target]

    # 2. All 96 classic QQ 2008 avatars (64x64 RGB WebP q82)
    avatar_files = sorted(raw_avatars_dir.glob("qq_*.jpg"))
    if len(avatar_files) != 96:
        raise RuntimeError(f"Expected 96 avatars in {raw_avatars_dir}, found {len(avatar_files)}")
    for p in avatar_files:
        key = p.stem
        with Image.open(p) as im:
            im = ImageOps.exif_transpose(im).convert("RGB")
            fitted = im.resize((64, 64), Image.Resampling.LANCZOS)
            data_url, nbytes = encode_webp_data_url(fitted, quality=82)
            assets[key] = data_url
            avatar_bytes += nbytes
    print(f"AVATARS (96 classic): total raw WebP = {avatar_bytes / 1024:.1f} KiB")

    # 3. Legacy backward-compatible avatar aliases (reuse encoded data URLs!)
    for alias, target in LEGACY_ALIASES.items():
        assets[alias] = assets[target]

    # 4. 10 UI icons (64x64 RGBA WebP q94)
    im_strip = Image.open(strip_ref).convert("RGB") if strip_ref and strip_ref.is_file() else None
    im_tb = Image.open(toolbar_ref).convert("RGB") if toolbar_ref and toolbar_ref.is_file() else None

    def _load_prebuilt_icon(icon_key: str) -> Image.Image | None:
        cand = raw_ui_dir / f"{icon_key}.png"
        if cand.is_file():
            with Image.open(cand) as pre_im:
                return crop_pad_and_resize(pre_im.convert("RGBA"), target=64, pad_frac=0.05)
        return None

    # 5 HD magenta-backdrop icons
    magenta_icons = [
        ("ui_strip_penguin", raw_ui_dir / "ui_strip_penguin.jpg", 38.0, 105.0),
        ("ui_strip_cart", raw_ui_dir / "ui_strip_cart.jpg", 38.0, 105.0),
        ("ui_strip_globe_folder", raw_ui_dir / "ui_strip_globe_folder.png", 38.0, 105.0),
        ("ui_strip_notepad", raw_ui_dir / "ui_strip_notepad.jpg", 38.0, 105.0),
        ("ui_tb_file", raw_ui_dir / "ui_tb_file.jpg", 38.0, 105.0),
    ]
    extracted_icons: dict[str, Image.Image] = {}
    for key, path, ld, hd in magenta_icons:
        prebuilt = _load_prebuilt_icon(key) if not path.is_file() else None
        if prebuilt is not None:
            extracted_icons[key] = prebuilt
            continue
        with Image.open(path) as im:
            rgba = remove_solid_backdrop_rgba(im, low_dist=ld, high_dist=hd, despill_magenta=True)
            extracted_icons[key] = rgba

    # 1 HD surfing penguin on pure white background
    game_prebuilt = _load_prebuilt_icon("ui_tb_game") if not (raw_ui_dir / "ui_tb_game_whitebg.jpg").is_file() else None
    if game_prebuilt is not None:
        extracted_icons["ui_tb_game"] = game_prebuilt
    else:
        with Image.open(raw_ui_dir / "ui_tb_game_whitebg.jpg") as im:
            extracted_icons["ui_tb_game"] = remove_solid_backdrop_rgba(im, low_dist=22.0, high_dist=56.0, despill_magenta=False)

    # 4 icons: prefer pre-extracted transparent PNGs in ui-icons/, fall back to --strip-ref / --toolbar-ref
    strip_tools_prebuilt = _load_prebuilt_icon("ui_strip_tools")
    if strip_tools_prebuilt is not None:
        extracted_icons["ui_strip_tools"] = strip_tools_prebuilt
    elif im_strip is not None:
        extracted_icons["ui_strip_tools"] = extract_gradient_bg_crop(
            im_strip, (0, 192, 36, 232), row_ref_x=[0, 1, 2, 33, 34, 35],
            low_dist=24.0, high_dist=52.0, max_y_shadow=26
        )
        st_arr = np.asarray(extracted_icons["ui_strip_tools"]).copy()
        row_nz = (st_arr[:, :, 3] > 20).sum(axis=1)
        non_empty = np.where(row_nz > 0)[0]
        if len(non_empty) > 0:
            for y in range(len(st_arr) - 2, 10, -1):
                if row_nz[y] == 0 and row_nz[y + 1:].sum() > 0:
                    st_arr[y + 1:, :, 3] = 0
                    break
        extracted_icons["ui_strip_tools"] = crop_pad_and_resize(Image.fromarray(st_arr, mode="RGBA"), target=64, pad_frac=0.05)
    else:
        raise RuntimeError(f"Missing {raw_ui_dir / 'ui_strip_tools.png'} and no --strip-ref / QQ2008_STRIP_REF provided.")

    def extract_tb_icon(box: tuple[int, int, int, int], low_d: float, high_d: float, ref_bg_xs: list[int]) -> Image.Image:
        assert im_tb is not None
        crop = im_tb.crop(box).convert("RGB")
        arr = np.asarray(crop, dtype=np.float32)
        full = np.asarray(im_tb, dtype=np.float32)
        bg_row = np.median(full[box[1]:box[3], ref_bg_xs, :], axis=1)  # (h, 3)
        h, w, _ = arr.shape
        dist = np.linalg.norm(arr - bg_row[:, None, :], axis=2)
        visited = np.zeros((h, w), dtype=bool)
        q = deque()
        for x in range(w):
            for y in (0, h - 1):
                if dist[y, x] < high_d:
                    visited[y, x] = True
                    q.append((y, x))
        for y in range(1, h - 1):
            for x in (0, w - 1):
                if dist[y, x] < high_d:
                    visited[y, x] = True
                    q.append((y, x))
        dirs = [(-1, 0), (1, 0), (0, -1), (0, 1), (-1, -1), (-1, 1), (1, -1), (1, 1)]
        while q:
            cy, cx = q.popleft()
            for dy, dx in dirs:
                ny, nx = cy + dy, cx + dx
                if 0 <= ny < h and 0 <= nx < w and not visited[ny, nx] and dist[ny, nx] < high_d:
                    visited[ny, nx] = True
                    q.append((ny, nx))
        alpha = np.full((h, w), 255.0, dtype=np.float32)
        alpha[visited & (dist <= low_d)] = 0.0
        ramp = visited & (dist > low_d) & (dist < high_d)
        alpha[ramp] = 255.0 * (dist[ramp] - low_d) / (high_d - low_d)
        out_rgb = arr.copy()
        edge = (alpha > 8.0) & (alpha < 245.0)
        if np.any(edge):
            ys, xs = np.where(edge)
            af = alpha[ys, xs] / 255.0
            unpre = (out_rgb[ys, xs] - (1.0 - af[:, None]) * bg_row[ys]) / np.maximum(af[:, None], 0.30)
            out_rgb[ys, xs] = np.clip(unpre, 0.0, 255.0)
        rgba = Image.fromarray(np.concatenate([out_rgb, alpha[:, :, None]], axis=2).astype(np.uint8), mode="RGBA")
        resized = crop_pad_and_resize(rgba, target=64, pad_frac=0.05)
        rarr = np.asarray(resized)
        rgb_sharp = Image.fromarray(rarr[:, :, :3], mode="RGB").filter(ImageFilter.UnsharpMask(radius=0.8, percent=95, threshold=4))
        return Image.fromarray(np.concatenate([np.asarray(rgb_sharp), rarr[:, :, 3:4]], axis=2), mode="RGBA")

    for tb_key, box, ld, hd, ref_xs in (
        ("ui_tb_av", (9, 2, 42, 33), 26.0, 56.0, [44, 45, 51, 52, 205, 206]),
        ("ui_tb_sms", (102, 2, 128, 33), 28.0, 58.0, [96, 97, 130, 131, 205, 206]),
        ("ui_tb_control", (170, 2, 202, 33), 24.0, 52.0, [166, 167, 205, 206]),
    ):
        tb_prebuilt = _load_prebuilt_icon(tb_key)
        if tb_prebuilt is not None:
            extracted_icons[tb_key] = tb_prebuilt
        elif im_tb is not None:
            extracted_icons[tb_key] = extract_tb_icon(box, ld, hd, ref_xs)
        else:
            raise RuntimeError(f"Missing {raw_ui_dir / (tb_key + '.png')} and no --toolbar-ref / QQ2008_TOOLBAR_REF provided.")

    for fmt_key in FORMAT_BAR_ICONS:
        fmt_prebuilt = _load_prebuilt_icon(fmt_key)
        if fmt_prebuilt is None:
            raise RuntimeError(f"Missing format bar icon: {raw_ui_dir / (fmt_key + '.png')}")
        extracted_icons[fmt_key] = fmt_prebuilt

    for key, rgba in extracted_icons.items():
        rgba.save(out_dir / f"{key}.png", format="PNG")
        data_url, nbytes = encode_webp_data_url(rgba, quality=94)
        assets[key] = data_url
        icon_bytes += nbytes
        print(f"ICON {key}: 64x64 RGBA -> {nbytes / 1024:.1f} KiB")

    json_path = out_dir / "assets.json"
    raw = json.dumps(assets, ensure_ascii=False)
    json_path.write_text(raw, encoding="utf-8")
    print(f"SUMMARY: {len(qqshow_files)} qqshows={portrait_bytes/1024:.1f} KiB, 96 avatars={avatar_bytes/1024:.1f} KiB, {len(extracted_icons)} icons={icon_bytes/1024:.1f} KiB")
    print(f"TOTAL keys={len(assets)}, assets.json={len(raw.encode('utf-8')) / 1024:.1f} KiB")

    if preview_out is not None and im_strip is not None and im_tb is not None:
        comp = Image.new("RGB", (900, 560), (242, 248, 255))
        draw = ImageDraw.Draw(comp)
        orig_strip_2x = im_strip.resize((im_strip.width * 2, im_strip.height * 2), Image.Resampling.NEAREST)
        comp.paste(orig_strip_2x, (24, 34))
        draw.text((24, 14), "ORIG STRIP (2x)", fill=(20, 50, 90))

        recon_strip = Image.new("RGBA", (76, 482), (112, 204, 254, 255))
        rdraw = ImageDraw.Draw(recon_strip)
        rdraw.rounded_rectangle([4, 14, 92, 102], radius=18, fill=(228, 244, 254, 255), outline=(73, 158, 216, 255), width=2)
        strip_keys = ["ui_strip_penguin", "ui_strip_cart", "ui_strip_globe_folder", "ui_strip_notepad", "ui_strip_tools"]
        ys = [28, 120, 210, 300, 392]
        for i, (k, y) in enumerate(zip(strip_keys, ys)):
            ic = extracted_icons[k].resize((56, 56), Image.Resampling.LANCZOS)
            if i > 0:
                rdraw.ellipse([16, y + 54, 60, y + 63], fill=(14, 72, 120, 68))
            recon_strip.alpha_composite(ic, (10, y))
        comp.paste(recon_strip.convert("RGB"), (126, 34))
        draw.text((120, 14), "NEW STRIP (2x)", fill=(20, 50, 90))

        orig_tb2_2x = im_tb.resize((im_tb.width * 2, im_tb.height * 2), Image.Resampling.LANCZOS)
        comp.paste(orig_tb2_2x, (250, 44))
        draw.text((250, 22), "ORIG COMPACT TOOLBAR (2x)", fill=(20, 50, 90))

        if toolbar_labeled_ref and toolbar_labeled_ref.is_file():
            im_tb3 = Image.open(toolbar_labeled_ref).convert("RGB")
            orig_tb3_2x = im_tb3.resize((int(im_tb3.width * 1.75), int(im_tb3.height * 1.75)), Image.Resampling.LANCZOS)
            comp.paste(orig_tb3_2x, (250, 148))
            draw.text((250, 126), "ORIG LABELED TOOLBAR (1.75x)", fill=(20, 50, 90))

        bar_w, bar_h = 560, 80
        bpx = np.zeros((bar_h, bar_w, 4), dtype=np.uint8)
        for y in range(bar_h):
            t = y / (bar_h - 1)
            if t < 0.25:
                u = t / 0.25
                r, g, b = 194 + (142 - 194) * u, 231 + (208 - 231) * u, 255 + (252 - 255) * u
            else:
                u = (t - 0.25) / 0.75
                r, g, b = 142 + (86 - 142) * u, 208 + (168 - 208) * u, 252 + (235 - 252) * u
            bpx[y, :, :] = [int(r), int(g), int(b), 255]
        bar = Image.fromarray(bpx, mode="RGBA")
        tb_keys = ["ui_tb_av", "ui_tb_file", "ui_tb_sms", "ui_tb_game", "ui_tb_control"]
        for i, k in enumerate(tb_keys):
            ic = extracted_icons[k].resize((56, 56), Image.Resampling.LANCZOS)
            bar.alpha_composite(ic, (24 + i * 106, 12))
        comp.paste(bar.convert("RGB"), (250, 260))
        draw.text((250, 238), "NEW TOOLBAR ICONS ON SKY-BLUE (56px)", fill=(20, 50, 90))

        dark = Image.new("RGBA", (600, 140), (36, 41, 51, 255))
        all_keys = strip_keys + tb_keys
        for i, k in enumerate(all_keys):
            r, c = divmod(i, 5)
            ic = extracted_icons[k].resize((56, 56), Image.Resampling.LANCZOS)
            dark.alpha_composite(ic, (20 + c * 116, 10 + r * 64))
        comp.paste(dark.convert("RGB"), (250, 385))
        draw.text((250, 363), "ALPHA HALO CHECK ON DARK BG (all 10 icons)", fill=(20, 50, 90))

        preview_out.parent.mkdir(parents=True, exist_ok=True)
        comp.save(preview_out)
        print("Saved comparison sheet:", preview_out)


if __name__ == "__main__":
    main()
