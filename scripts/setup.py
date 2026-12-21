#!/usr/bin/env python3
"""Programmatic host configuration injector for QQ 2008 Chat UI.

Dynamically resolves repository paths, user home directory, Python interpreter,
and optional host CLI binaries without any hardcoded personal paths.

Defaults to dry-run preview mode. Pass `--apply` to write files (creating `.bak`
backups for preexisting config files).
"""
from __future__ import annotations

import argparse
import json
import os
from pathlib import Path
import re
import shutil
import subprocess
import sys
from typing import Any

REPO_ROOT = Path(__file__).resolve().parent.parent
SERVER_DIR = REPO_ROOT / "server"
PLUGIN_TEMPLATE_DIR = REPO_ROOT / "plugin"
DIST_APP_HTML = REPO_ROOT / "dist" / "app.html"
TARGETS = ("antigravity", "codex", "opencode", "workbuddy", "deepseek")
_FLAGS = getattr(subprocess, "CREATE_NO_WINDOW", 0)


def _posix_str(path: Path | str) -> str:
    return str(path).replace("\\", "/")


def _has_httpx(py_exe: str) -> bool:
    try:
        res = subprocess.run(
            [py_exe, "-c", "import httpx"],
            capture_output=True,
            timeout=5,
            creationflags=_FLAGS,
        )
        return res.returncode == 0
    except Exception:
        return False


def detect_best_python(explicit: str = "") -> str:
    raw = (explicit or os.getenv("QQ2008_PYTHON_BIN") or "").strip()
    if raw:
        return _posix_str(Path(raw).expanduser())
    if _has_httpx(sys.executable):
        return _posix_str(sys.executable)
    for name in ("python3", "python"):
        found = shutil.which(name)
        if found and _has_httpx(found):
            return _posix_str(found)
    return _posix_str(sys.executable)


def _detect_host_binaries() -> dict[str, str]:
    found: dict[str, str] = {}
    if str(SERVER_DIR) not in sys.path:
        sys.path.insert(0, str(SERVER_DIR))

    try:
        import codex_bridge
        found["codex"] = codex_bridge.executable()
    except Exception:
        pass

    try:
        from adapters import opencode_adapter
        found["opencode"] = opencode_adapter.executable()
    except Exception:
        pass

    try:
        from adapters import workbuddy_adapter
        found["workbuddy"] = workbuddy_adapter.executable()
    except Exception:
        pass

    try:
        from adapters import deepseek_adapter
        cmd, _ = deepseek_adapter.acp_launch()
        if cmd:
            found["deepseek"] = cmd[0]
    except Exception:
        pass

    return found


def _backup_and_write(path: Path, content: str) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    if path.is_file():
        backup = path.with_suffix(path.suffix + ".bak")
        if not backup.exists():
            shutil.copy2(path, backup)
    tmp = path.with_suffix(path.suffix + ".tmp")
    tmp.write_text(content, encoding="utf-8")
    os.replace(tmp, path)


def _toml_str(value: str) -> str:
    return json.dumps(value, ensure_ascii=False)


def _upsert_codex_toml(existing: str, command: str, args: list[str], env: dict[str, str]) -> str:
    block_lines = [
        "[mcp_servers.qq2008_chat]",
        f"command = {_toml_str(command)}",
        "args = [" + ", ".join(_toml_str(a) for a in args) + "]",
        "",
        "[mcp_servers.qq2008_chat.env]",
    ]
    for k, v in env.items():
        block_lines.append(f"{k} = {_toml_str(v)}")
    block = "\n".join(block_lines) + "\n"

    # Strip any prior [mcp_servers.qq2008_chat] or [mcp_servers.qq2008_chat.env] sections.
    lines = existing.replace("\r\n", "\n").splitlines()
    kept: list[str] = []
    skipping = False
    for line in lines:
        m = re.match(r"^\s*\[([^\]]+)\]\s*$", line)
        if m:
            section = m.group(1).strip()
            if section in ("mcp_servers.qq2008_chat", "mcp_servers.qq2008_chat.env"):
                skipping = True
                continue
            skipping = False
        if not skipping:
            kept.append(line)

    prefix = "\n".join(kept).rstrip()
    if prefix:
        return prefix + "\n\n" + block
    return block


def _upsert_json_mcp(existing: str, container_key: str, server_name: str, entry: dict[str, Any]) -> str:
    data: dict[str, Any] = {}
    if existing.strip():
        parsed = json.loads(existing)
        if isinstance(parsed, dict):
            data = parsed
    container = data.get(container_key)
    if not isinstance(container, dict):
        container = {}
    container[server_name] = entry
    data[container_key] = container
    return json.dumps(data, ensure_ascii=False, indent=2) + "\n"


def _upsert_deepseek_patch_yaml(existing: str, command: str, args: list[str], env: dict[str, str]) -> str:
    args_yaml = "\n".join(f"          - {json.dumps(a, ensure_ascii=False)}" for a in args)
    env_yaml = "\n".join(f"          {k}: {json.dumps(v, ensure_ascii=False)}" for k, v in env.items())
    insert_block = (
        "- insert:\n"
        "    - id: mcp-server-qq2008_chat\n"
        '      name: "@deepseek-ai/dsh-mcp-manager/server"\n'
        "      config:\n"
        "        serverName: qq2008_chat\n"
        "        transport: stdio\n"
        f"        command: {json.dumps(command, ensure_ascii=False)}\n"
        "        args:\n"
        f"{args_yaml}\n"
        "        env:\n"
        f"{env_yaml}\n"
    )

    src = existing.replace("\r\n", "\n")
    if not src.strip() or src.strip() == "[]":
        return insert_block

    # Remove any previous top-level `- insert:` item containing `id: mcp-server-qq2008_chat`
    # only if that `- insert:` block contains only our entry; otherwise remove just our nested item.
    lines = src.splitlines()
    out: list[str] = []
    i = 0
    while i < len(lines):
        line = lines[i]
        if re.match(r"^-\s+insert\s*:\s*$", line):
            j = i + 1
            while j < len(lines) and (lines[j].startswith(" ") or lines[j].strip() == ""):
                j += 1
            block_lines = lines[i + 1 : j]
            if any(re.match(r"^\s*-\s+id\s*:\s*[\"']?mcp-server-qq2008_chat[\"']?\s*$", bl) for bl in block_lines):
                # Split nested items inside `- insert:` (lines matching `    - `)
                sub_items: list[list[str]] = []
                cur: list[str] = []
                for bl in block_lines:
                    if re.match(r"^ {2,}-\s+", bl):
                        if cur:
                            sub_items.append(cur)
                        cur = [bl]
                    elif cur:
                        cur.append(bl)
                if cur:
                    sub_items.append(cur)
                kept_items = [
                    it for it in sub_items
                    if not any(re.match(r"^\s*-\s+id\s*:\s*[\"']?mcp-server-qq2008_chat[\"']?\s*$", x) for x in it)
                ]
                if kept_items:
                    out.append(line)
                    for it in kept_items:
                        out.extend(it)
                i = j
                continue
        out.append(line)
        i += 1

    cleaned = "\n".join(out).rstrip()
    if cleaned:
        return cleaned + "\n" + insert_block
    return insert_block


def _copy_antigravity_plugin(plugin_dir: Path, python_bin: str, inject_python: bool) -> list[str]:
    copied: list[str] = []
    dst_server = plugin_dir / "server"
    dst_adapters = dst_server / "adapters"
    dst_assets = plugin_dir / "assets"
    dst_adapters.mkdir(parents=True, exist_ok=True)
    dst_assets.mkdir(parents=True, exist_ok=True)

    for fname in ("mcp_server.py", "codex_bridge.py"):
        src = SERVER_DIR / fname
        if src.is_file():
            shutil.copy2(src, dst_server / fname)
            copied.append(_posix_str(dst_server / fname))

    src_adapters = SERVER_DIR / "adapters"
    if src_adapters.is_dir():
        for py in sorted(src_adapters.glob("*.py")):
            shutil.copy2(py, dst_adapters / py.name)
            copied.append(_posix_str(dst_adapters / py.name))

    manifest_src = PLUGIN_TEMPLATE_DIR / "plugin.json"
    if manifest_src.is_file():
        shutil.copy2(manifest_src, plugin_dir / "plugin.json")
        copied.append(_posix_str(plugin_dir / "plugin.json"))

    logo_src = PLUGIN_TEMPLATE_DIR / "assets" / "logo.svg"
    if logo_src.is_file():
        shutil.copy2(logo_src, dst_assets / "logo.svg")
        copied.append(_posix_str(dst_assets / "logo.svg"))

    if DIST_APP_HTML.is_file():
        shutil.copy2(DIST_APP_HTML, dst_assets / "app.html")
        copied.append(_posix_str(dst_assets / "app.html"))

    mcp_src = PLUGIN_TEMPLATE_DIR / "mcp_config.json"
    if mcp_src.is_file():
        cfg = json.loads(mcp_src.read_text(encoding="utf-8"))
        if inject_python and python_bin and isinstance(cfg.get("mcpServers", {}).get("qq2008_chat"), dict):
            cfg["mcpServers"]["qq2008_chat"]["command"] = python_bin
        _backup_and_write(plugin_dir / "mcp_config.json", json.dumps(cfg, ensure_ascii=False, indent=2) + "\n")
        copied.append(_posix_str(plugin_dir / "mcp_config.json"))
    return copied


def build_plan(
    *,
    targets: list[str],
    home: Path,
    python_bin: str,
    inject_python: bool,
    plugin_dir_override: Path | None,
    data_dir_override: Path | None,
    workbuddy_surface: str,
    detected_bins: dict[str, str],
) -> list[dict[str, Any]]:
    server_script = _posix_str(SERVER_DIR / "mcp_server.py")
    app_html = _posix_str(DIST_APP_HTML)
    results: list[dict[str, Any]] = []

    for target in targets:
        if target == "antigravity":
            pdir = plugin_dir_override or (home / ".gemini" / "config" / "plugins" / "qq2008-chat")
            mcp_preview = json.loads((PLUGIN_TEMPLATE_DIR / "mcp_config.json").read_text(encoding="utf-8"))
            if inject_python and python_bin:
                mcp_preview["mcpServers"]["qq2008_chat"]["command"] = python_bin
            results.append({
                "target": "antigravity",
                "configPath": _posix_str(pdir / "mcp_config.json"),
                "pluginDir": _posix_str(pdir),
                "hasBuiltApp": DIST_APP_HTML.is_file(),
                "preview": mcp_preview,
            })
        elif target == "codex":
            cfg_path = home / ".codex" / "config.toml"
            data_dir = data_dir_override or (home / ".codex" / "qq2008-chat-data")
            args = ["-X", "utf8", server_script, "--host", "codex", "--data-dir", _posix_str(data_dir)]
            env: dict[str, str] = {
                "PYTHONUTF8": "1",
                "PYTHONIOENCODING": "utf-8",
                "QQ2008_APP_HTML": app_html,
            }
            if detected_bins.get("codex"):
                env["QQ2008_CODEX_BIN"] = _posix_str(detected_bins["codex"])
            existing = cfg_path.read_text(encoding="utf-8", errors="replace") if cfg_path.is_file() else ""
            rendered = _upsert_codex_toml(existing, python_bin, args, env)
            results.append({
                "target": "codex",
                "configPath": _posix_str(cfg_path),
                "dataDir": _posix_str(data_dir),
                "command": python_bin,
                "args": args,
                "env": env,
                "rendered": rendered,
            })
        elif target == "opencode":
            cfg_path = home / ".config" / "opencode" / "opencode.json"
            data_dir = data_dir_override or (home / ".opencode" / "qq2008-chat-data")
            args = ["-X", "utf8", server_script, "--host", "opencode", "--data-dir", _posix_str(data_dir)]
            env = {
                "PYTHONUTF8": "1",
                "PYTHONIOENCODING": "utf-8",
                "QQ2008_APP_HTML": app_html,
            }
            if detected_bins.get("opencode"):
                env["QQ2008_OPENCODE_BIN"] = _posix_str(detected_bins["opencode"])
            entry = {
                "type": "local",
                "command": [python_bin, *args],
                "enabled": True,
                "environment": env,
            }
            existing = cfg_path.read_text(encoding="utf-8", errors="replace") if cfg_path.is_file() else ""
            rendered = _upsert_json_mcp(existing, "mcp", "qq2008_chat", entry)
            results.append({
                "target": "opencode",
                "configPath": _posix_str(cfg_path),
                "dataDir": _posix_str(data_dir),
                "command": python_bin,
                "args": args,
                "env": env,
                "cliCommand": f'opencode mcp add --global qq2008_chat -- "{python_bin}" ' + " ".join(f'"{a}"' for a in args),
                "rendered": rendered,
            })
        elif target == "workbuddy":
            cfg_path = home / ".workbuddy" / "mcp.json"
            data_dir = data_dir_override or (home / ".workbuddy" / "qq2008-chat-data")
            args = ["-X", "utf8", server_script, "--host", "workbuddy", "--data-dir", _posix_str(data_dir)]
            env = {
                "PYTHONUTF8": "1",
                "PYTHONIOENCODING": "utf-8",
                "QQ2008_APP_HTML": app_html,
            }
            if detected_bins.get("workbuddy"):
                env["QQ2008_WORKBUDDY_BIN"] = _posix_str(detected_bins["workbuddy"])
            if workbuddy_surface:
                env["QQ2008_WORKBUDDY_SURFACE"] = workbuddy_surface
            entry = {"command": python_bin, "args": args, "env": env}
            existing = cfg_path.read_text(encoding="utf-8", errors="replace") if cfg_path.is_file() else ""
            rendered = _upsert_json_mcp(existing, "mcpServers", "qq2008_chat", entry)
            results.append({
                "target": "workbuddy",
                "configPath": _posix_str(cfg_path),
                "dataDir": _posix_str(data_dir),
                "command": python_bin,
                "args": args,
                "env": env,
                "rendered": rendered,
            })
        elif target == "deepseek":
            cfg_path = home / ".dsh" / "profiles" / "desktop" / "cordis.patch.yml"
            data_dir = data_dir_override or (home / ".dsh" / "qq2008-chat-data")
            args = ["-X", "utf8", server_script, "--host", "deepseek", "--data-dir", _posix_str(data_dir)]
            env = {
                "PYTHONUTF8": "1",
                "PYTHONIOENCODING": "utf-8",
                "QQ2008_APP_HTML": app_html,
            }
            if detected_bins.get("deepseek"):
                env["QQ2008_DEEPSEEK_BIN"] = _posix_str(detected_bins["deepseek"])
            existing = cfg_path.read_text(encoding="utf-8", errors="replace") if cfg_path.is_file() else ""
            rendered = _upsert_deepseek_patch_yaml(existing, python_bin, args, env)
            results.append({
                "target": "deepseek",
                "configPath": _posix_str(cfg_path),
                "dataDir": _posix_str(data_dir),
                "command": python_bin,
                "args": args,
                "env": env,
                "rendered": rendered,
            })
    return results


def parse_args(argv: list[str] | None = None) -> argparse.Namespace:
    parser = argparse.ArgumentParser(
        description="Generate or apply host MCP configurations for QQ 2008 Chat UI (defaults to dry-run)."
    )
    parser.add_argument(
        "--target",
        choices=("all", *TARGETS),
        default="all",
        help="Target host to configure (default: all).",
    )
    parser.add_argument(
        "--apply",
        action="store_true",
        help="Write generated configs (creates .bak backup if file already exists). Omit for dry-run preview.",
    )
    parser.add_argument(
        "--home",
        default=str(Path.home()),
        help="Override user home directory (useful for testing or portable setups).",
    )
    parser.add_argument("--python", default="", help="Explicit Python executable path.")
    parser.add_argument("--plugin-dir", default="", help="Override Antigravity plugin target directory.")
    parser.add_argument("--data-dir", default="", help="Override data dir for single-target setup.")
    parser.add_argument(
        "--workbuddy-surface",
        choices=("", "panel", "inline"),
        default="",
        help="Optional WorkBuddy launch surface override.",
    )
    parser.add_argument("--json", action="store_true", help="Emit structured JSON summary.")
    return parser.parse_args(argv)


def main(argv: list[str] | None = None) -> int:
    args = parse_args(argv)
    home = Path(args.home).expanduser().resolve()
    targets = list(TARGETS) if args.target == "all" else [args.target]
    python_bin = detect_best_python(args.python)
    inject_python = bool((args.python or os.getenv("QQ2008_PYTHON_BIN") or "").strip())
    plugin_dir_override = Path(args.plugin_dir).expanduser().resolve() if args.plugin_dir else None
    data_dir_override = Path(args.data_dir).expanduser().resolve() if args.data_dir else None
    detected_bins = _detect_host_binaries()

    plan = build_plan(
        targets=targets,
        home=home,
        python_bin=python_bin,
        inject_python=inject_python,
        plugin_dir_override=plugin_dir_override,
        data_dir_override=data_dir_override,
        workbuddy_surface=args.workbuddy_surface,
        detected_bins=detected_bins,
    )

    applied: list[dict[str, Any]] = []
    if args.apply:
        for item in plan:
            if item["target"] == "antigravity":
                files = _copy_antigravity_plugin(Path(item["pluginDir"]), python_bin, inject_python)
                applied.append({"target": "antigravity", "files": files})
            else:
                out_path = Path(item["configPath"])
                _backup_and_write(out_path, item["rendered"])
                applied.append({"target": item["target"], "configPath": item["configPath"]})

    summary = {
        "mode": "apply" if args.apply else "dry-run",
        "repoRoot": _posix_str(REPO_ROOT),
        "python": python_bin,
        "detectedHostBinaries": detected_bins,
        "targets": [
            {k: v for k, v in item.items() if k != "rendered"}
            for item in plan
        ],
        "applied": applied,
    }

    if args.json:
        print(json.dumps(summary, ensure_ascii=False, indent=2))
        return 0

    print(f"QQ 2008 Host Setup ({summary['mode']})")
    print(f"  Repo root : {summary['repoRoot']}")
    print(f"  Python    : {summary['python']}")
    if detected_bins:
        print("  Detected  : " + ", ".join(f"{k}={v}" for k, v in sorted(detected_bins.items())))
    for item in plan:
        print(f"\n[{item['target']}] -> {item['configPath']}")
        if item["target"] == "antigravity":
            status = "ready" if item["hasBuiltApp"] else "missing dist/app.html (run npm run build first)"
            print(f"  pluginDir: {item['pluginDir']} ({status})")
        else:
            print(f"  dataDir  : {item['dataDir']}")
            if item.get("cliCommand"):
                print(f"  CLI alt  : {item['cliCommand']}")
    if not args.apply:
        print("\nDry-run only. Re-run with `--apply` to write configuration files (with `.bak` backups).")
    else:
        print("\nApplied successfully. Restart/reload the target host(s) to pick up QQ 2008.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
