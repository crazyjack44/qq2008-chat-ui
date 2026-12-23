"""DeepSeek Harness host adapter: local ~/.dsh workspace/zstd transcript reader + bundled ACP engine.

Reads only workspace metadata (`storages/workspace.json`), session projection cache
(`storages/session_projcache/sessions/*.json`), desktop default model config
(`profiles/desktop/cordis.patch.yml`), and session transcripts (`session.v4.jsonl.zstd` / `*.jsonl`).
Never reads `.credentials.yaml`, auth tokens, or API secrets.
"""
from __future__ import annotations

from contextlib import ExitStack
from datetime import datetime
import hashlib
import json
import os
from pathlib import Path
import re
import shutil
import subprocess
import sys
import tempfile
import threading
import time
from typing import Any

from . import HostAdapter, path_basename
from .acp_client import acp_session, extract_acp_text

SYS_REMINDER_RE = re.compile(r"<system-reminder\b[^>]*>.*?</system-reminder>", re.S | re.I)
SAFE_SESSION_ID_RE = re.compile(r"^[A-Za-z0-9_-]{8,80}$")
_FLAGS = getattr(subprocess, "CREATE_NO_WINDOW", 0)

# Only the ACP process for this turn sees the override. Leave both user profiles intact.
TEAM_PATCH = "- id: agent-team\n  config:\n    defaultEnabled: true\n    maxTasks: 256\n"
GROUP_REQUEST = (
    "本轮是 QQ 群聊。请用 Harness 的 subagent 工具并行邀请两位子代理，分别提出方案、独立复核。"
    "让每位子代理简短地向你发回自己的结论，不再委派。等待双方回复后，由你汇总。"
    "如果无法调用子代理，请说明原因，不要代替群友发言。"
)
_DSH_BIN_REL = Path("dsh") / "node_modules" / "@deepseek-ai" / "dsh" / "lib" / "bin.js"


def dsh_home() -> Path:
    for env_key in ("QQ2008_DSH_HOME", "DSH_HOME"):
        override = (os.getenv(env_key) or "").strip()
        if override:
            return Path(override).expanduser()
    return Path.home() / ".dsh"


def _read_desktop_default_model(home: Path) -> str:
    """Parse `id: agent-default-model` from `profiles/desktop/cordis.patch.yml` without PyYAML."""
    patch_file = home / "profiles" / "desktop" / "cordis.patch.yml"
    if not patch_file.is_file():
        return ""
    try:
        lines = patch_file.read_text(encoding="utf-8", errors="replace").splitlines()
    except OSError:
        return ""

    in_block = False
    in_config = False
    config_indent = 0
    provider = ""
    model = ""

    for raw in lines:
        stripped = raw.strip()
        if not stripped or stripped.startswith("#"):
            continue
        indent = len(raw) - len(raw.lstrip(" "))
        if re.match(r"^-\s+id\s*:", stripped):
            if in_block and provider and model:
                return f"{provider}/{model}"
            in_block = bool(re.match(r'^-\s+id\s*:\s*["\']?agent-default-model["\']?\s*$', stripped))
            in_config = False
            provider = ""
            model = ""
            continue
        if not in_block:
            continue
        if indent == 0 and not stripped.startswith("-"):
            in_block = False
            in_config = False
            continue
        if re.match(r"^config\s*:\s*$", stripped):
            in_config = True
            config_indent = indent
            continue
        if in_config:
            if indent <= config_indent:
                in_config = False
                continue
            mp = re.match(r'^provider\s*:\s*["\']?([^"\'\s#]+)["\']?\s*$', stripped)
            if mp:
                provider = mp.group(1).strip()
                continue
            mm = re.match(r'^model\s*:\s*["\']?([^"\'\s#]+)["\']?\s*$', stripped)
            if mm:
                model = mm.group(1).strip()
                continue

    if in_block and provider and model:
        return f"{provider}/{model}"
    return ""


def acp_env(base_env: dict[str, str] | None = None, *, electron_as_node: bool = False) -> dict[str, str]:
    """Build a child environment pointing at `dsh_home()` (and enabling Electron Node mode if needed)."""
    src = os.environ if base_env is None else base_env
    env = dict(src)
    env["DSH_HOME"] = str(dsh_home())
    if electron_as_node:
        env["ELECTRON_RUN_AS_NODE"] = "1"
    return env


def _desktop_launch_from_path(candidate: Path) -> tuple[list[str], bool] | None:
    """Resolve a DeepSeek Harness Desktop executable or install dir to `[exe, bin.js, '--profile', 'acp']`."""
    if candidate.is_dir():
        for exe_name in ("DeepSeek Harness.exe", "DeepSeek Harness"):
            exe = candidate / exe_name
            asar = candidate / "resources" / "app.asar"
            if exe.is_file() and asar.is_file():
                return [str(exe), str(asar / _DSH_BIN_REL), "--profile", "acp"], True
        # macOS .app bundle
        mac_exe = candidate / "Contents" / "MacOS" / "DeepSeek Harness"
        mac_asar = candidate / "Contents" / "Resources" / "app.asar"
        if mac_exe.is_file() and mac_asar.is_file():
            return [str(mac_exe), str(mac_asar / _DSH_BIN_REL), "--profile", "acp"], True
        return None
    if candidate.is_file():
        lower_name = candidate.name.lower()
        if lower_name in ("deepseek harness.exe", "deepseek harness"):
            for asar in (
                candidate.parent / "resources" / "app.asar",
                candidate.parent.parent / "Resources" / "app.asar",
            ):
                if asar.is_file():
                    return [str(candidate), str(asar / _DSH_BIN_REL), "--profile", "acp"], True
        return [str(candidate), "--profile", "acp"], False
    return None


def _discover_desktop_dirs() -> list[Path]:
    """Discover DeepSeek Harness Desktop install locations dynamically without hardcoded drive letters."""
    dirs: list[Path] = []
    seen: set[str] = set()

    def _add(p: Path | None) -> None:
        if p is None:
            return
        try:
            key = os.path.normcase(os.path.normpath(str(p)))
        except Exception:
            return
        if key not in seen:
            seen.add(key)
            dirs.append(p)

    if os.name == "nt":
        # 1. Windows Uninstall Registry (HKCU + HKLM, 64-bit & WOW6432Node)
        try:
            import winreg  # type: ignore[import-not-found]
            reg_roots = (
                (winreg.HKEY_CURRENT_USER, r"Software\Microsoft\Windows\CurrentVersion\Uninstall"),
                (winreg.HKEY_LOCAL_MACHINE, r"Software\Microsoft\Windows\CurrentVersion\Uninstall"),
                (winreg.HKEY_LOCAL_MACHINE, r"Software\WOW6432Node\Microsoft\Windows\CurrentVersion\Uninstall"),
            )
            for root_key, sub_path in reg_roots:
                try:
                    with winreg.OpenKey(root_key, sub_path) as parent:
                        idx = 0
                        while True:
                            try:
                                child_name = winreg.EnumKey(parent, idx)
                                idx += 1
                            except OSError:
                                break
                            try:
                                with winreg.OpenKey(parent, child_name) as child:
                                    disp, _ = winreg.QueryValueEx(child, "DisplayName")
                                    if "deepseek harness" not in str(disp).lower():
                                        continue
                                    for val_name in ("InstallLocation", "DisplayIcon"):
                                        try:
                                            raw_val, _ = winreg.QueryValueEx(child, val_name)
                                        except OSError:
                                            continue
                                        cleaned = str(raw_val or "").strip().strip('"').split(",")[0].strip()
                                        if not cleaned:
                                            continue
                                        p = Path(cleaned)
                                        _add(p if val_name == "InstallLocation" else p.parent)
                            except OSError:
                                continue
                except OSError:
                    continue
        except ImportError:
            pass

        # 2. Standard environment-based install directories
        for env_key, rel in (
            ("LOCALAPPDATA", Path("Programs") / "DeepSeek Harness"),
            ("LOCALAPPDATA", Path("DeepSeek Harness")),
            ("ProgramFiles", Path("DeepSeek Harness")),
            ("ProgramFiles(x86)", Path("DeepSeek Harness")),
        ):
            base = (os.environ.get(env_key) or "").strip()
            if base:
                _add(Path(base) / rel)

        # 3. Dynamic scan across mounted Windows drive letters
        for drive in "CDEFGHIJKLMNOPQRSTUVWXYZ":
            cand = Path(f"{drive}:\\DeepSeek Harness")
            if cand.is_dir():
                _add(cand)
    elif sys.platform == "darwin":
        _add(Path("/Applications/DeepSeek Harness.app"))
        _add(Path.home() / "Applications" / "DeepSeek Harness.app")
    else:
        _add(Path("/opt/DeepSeek Harness"))
        _add(Path.home() / ".local" / "share" / "DeepSeek Harness")

    return dirs


def acp_launch() -> tuple[list[str], dict[str, str]]:
    """Locate standalone `dsh` CLI or bundled DeepSeek Harness Desktop runtime."""
    for env_key in ("QQ2008_DEEPSEEK_BIN", "QQ2008_DSH_BIN"):
        raw = (os.getenv(env_key) or "").strip()
        if not raw:
            continue
        resolved = _desktop_launch_from_path(Path(raw).expanduser())
        if resolved is not None:
            cmd, as_node = resolved
            return cmd, acp_env(electron_as_node=as_node)

    for cli_name in ("dsh.cmd", "dsh.exe", "dsh"):
        found = shutil.which(cli_name)
        if found:
            return [found, "--profile", "acp"], acp_env(electron_as_node=False)

    for d in _discover_desktop_dirs():
        if d.exists():
            resolved = _desktop_launch_from_path(d)
            if resolved is not None:
                cmd, as_node = resolved
                return cmd, acp_env(electron_as_node=as_node)

    raise RuntimeError(
        "未找到 DeepSeek Harness 或 dsh CLI，请安装 DeepSeek Harness Desktop 或设置 QQ2008_DEEPSEEK_BIN。"
    )


def _norm(path: str) -> str:
    return os.path.normcase(os.path.normpath(path))


def _ts_seconds(raw: Any) -> float:
    try:
        val = float(raw or 0)
    except (TypeError, ValueError):
        return 0.0
    if val > 1e11:
        return val / 1000.0
    return val


def _fmt_time(ts_sec: float) -> str:
    if ts_sec <= 0:
        return datetime.now().strftime("%H:%M:%S")
    try:
        return datetime.fromtimestamp(ts_sec).strftime("%H:%M:%S")
    except Exception:
        return datetime.now().strftime("%H:%M:%S")


def _parse_acp_model_value(raw: Any) -> str:
    text = str(raw or "").strip()
    if not text:
        return ""
    if text.startswith("["):
        try:
            parsed = json.loads(text)
            if isinstance(parsed, list) and len(parsed) == 2 and all(isinstance(x, str) and x.strip() for x in parsed):
                return f"{parsed[0].strip()}/{parsed[1].strip()}"
        except json.JSONDecodeError:
            pass
    return text


def _extract_acp_models(created: dict[str, Any], preferred_default: str = "") -> tuple[list[str], str, dict[str, str]]:
    """Parse grouped or flat `configOptions[id=model]` from `dsh-acp` `session/new`."""
    account_models: list[str] = []
    other_models: list[str] = []
    display_to_raw: dict[str, str] = {}
    current_display = ""

    def _add_option(raw_val: Any, group_hint: str = "") -> None:
        if not isinstance(raw_val, str) or not raw_val.strip():
            return
        disp = _parse_acp_model_value(raw_val)
        if not disp:
            return
        if disp not in display_to_raw:
            display_to_raw[disp] = raw_val.strip()
        is_account = disp.startswith("deepseek-account/") or group_hint == "deepseek-account"
        target = account_models if is_account else other_models
        if disp not in target and disp not in (other_models if is_account else account_models):
            target.append(disp)

    opts = created.get("configOptions") if isinstance(created.get("configOptions"), list) else []
    for opt in opts:
        if not isinstance(opt, dict) or opt.get("id") != "model":
            continue
        cur = opt.get("currentValue")
        if isinstance(cur, str) and cur.strip():
            current_display = _parse_acp_model_value(cur)
        for item in (opt.get("options") or []):
            if not isinstance(item, dict):
                continue
            nested = item.get("options")
            if isinstance(nested, list):
                grp = str(item.get("group") or "").strip()
                for child in nested:
                    if isinstance(child, dict):
                        _add_option(child.get("value"), grp)
            else:
                _add_option(item.get("value"))

    models = [*account_models, *other_models]
    if preferred_default and preferred_default in models:
        default_model = preferred_default
    elif account_models:
        default_model = account_models[0]
    elif current_display and current_display in models:
        default_model = current_display
    elif models:
        default_model = models[0]
    else:
        default_model = preferred_default or ""
    return models, default_model, display_to_raw


def _resolve_acp_model_value(wanted: str, display_to_raw: dict[str, str]) -> str:
    """Map a UI model ID (e.g. `deepseek-account/deepseek-flash`) to exact compact ACP JSON value."""
    w = str(wanted or "").strip()
    if not w:
        return ""
    if w in display_to_raw:
        return display_to_raw[w]
    if w in display_to_raw.values():
        return w
    suffix = f"/{w}"
    acct_match = next((raw for disp, raw in display_to_raw.items() if disp.startswith("deepseek-account/") and disp.endswith(suffix)), "")
    if acct_match:
        return acct_match
    any_match = next((raw for disp, raw in display_to_raw.items() if disp.endswith(suffix)), "")
    if any_match:
        return any_match
    if "/" in w:
        prov, mod = w.split("/", 1)
        if prov.strip() and mod.strip():
            return json.dumps([prov.strip(), mod.strip()], separators=(",", ":"))
    return w


def _workspace_session_ids(home: Path) -> set[str]:
    ws_file = home / "storages" / "workspace.json"
    if not ws_file.is_file():
        return set()
    try:
        data = json.loads(ws_file.read_text(encoding="utf-8", errors="replace"))
    except Exception:
        return set()
    tables = (data.get("tables") or {}) if isinstance(data, dict) else {}
    workspaces = tables.get("workspaces") if isinstance(tables, dict) else {}
    out: set[str] = set()
    if isinstance(workspaces, dict):
        for ws in workspaces.values():
            if isinstance(ws, dict):
                for sid in (ws.get("sessionIds") or []):
                    if isinstance(sid, str) and sid.strip():
                        out.add(sid.strip())
    return out


def _close_session(rpc: Any, init_res: dict[str, Any] | None, session_id: str) -> None:
    if not session_id:
        return
    caps = (init_res or {}).get("agentCapabilities") if isinstance(init_res, dict) else None
    sess_caps = caps.get("sessionCapabilities") if isinstance(caps, dict) else None
    if isinstance(sess_caps, dict) and "close" not in sess_caps:
        return
    try:
        rpc.call("session/close", {"sessionId": session_id}, timeout=5.0)
    except Exception:
        pass


def _cleanup_ephemeral_session(home: Path, session_id: str) -> None:
    """Remove temporary ACP probe/chat session files that are not tracked in workspace.json."""
    sid = str(session_id or "").strip()
    if not sid or not SAFE_SESSION_ID_RE.match(sid):
        return
    if sid in _workspace_session_ids(home):
        return
    projcache_file = home / "storages" / "session_projcache" / "sessions" / f"{sid}.json"
    if projcache_file.is_file():
        try:
            projcache_file.unlink()
        except OSError:
            pass
    sessions_root = home / "sessions"
    if sessions_root.is_dir():
        for ws_dir in sessions_root.iterdir():
            if not ws_dir.is_dir():
                continue
            target = ws_dir / sid
            if target.is_dir():
                shutil.rmtree(target, ignore_errors=True)


def _read_session_lines(path: Path) -> list[str]:
    if not path.is_file():
        return []
    suffix = path.suffix.lower()
    if suffix in (".zstd", ".zst"):
        raw_bytes: bytes | None = None
        try:
            from compression import zstd as stdlib_zstd  # type: ignore[import-not-found]
            raw_bytes = stdlib_zstd.decompress(path.read_bytes())
        except Exception:
            pass
        if raw_bytes is None:
            try:
                import zstandard  # type: ignore[import-not-found]
                dctx = zstandard.ZstdDecompressor()
                with path.open("rb") as fh:
                    with dctx.stream_reader(fh) as reader:
                        raw_bytes = reader.read()
            except Exception:
                pass
        if raw_bytes is None:
            node_exe = shutil.which("node")
            if node_exe:
                res = subprocess.run(
                    [
                        node_exe,
                        "-e",
                        "const z=require('zlib'),f=require('fs');process.stdout.write(z.zstdDecompressSync(f.readFileSync(process.argv[1])))",
                        str(path),
                    ],
                    capture_output=True,
                    timeout=15,
                    creationflags=_FLAGS,
                )
                if res.returncode == 0:
                    raw_bytes = res.stdout
        if raw_bytes is None:
            raise RuntimeError("缺少 zstd 解压能力（请安装 Python zstandard 包或 Node.js 22+）。")
        return raw_bytes.decode("utf-8", errors="replace").splitlines()

    try:
        return path.read_text(encoding="utf-8", errors="replace").splitlines()
    except OSError:
        return []


def _extract_text_blocks(parts: Any, wanted_type: str) -> list[str]:
    if isinstance(parts, str):
        return [parts] if wanted_type == "text" and parts.strip() else []
    if not isinstance(parts, list):
        return []
    out: list[str] = []
    for item in parts:
        if isinstance(item, str):
            if wanted_type == "text" and item.strip():
                out.append(item)
        elif isinstance(item, dict) and item.get("type") == wanted_type:
            txt = item.get("text")
            if isinstance(txt, str) and txt.strip():
                out.append(txt)
    return out


def parse_session_transcript(path: Path) -> dict[str, Any]:
    session_id = path.parent.name if path.name.startswith("session") else path.stem
    cwd = ""
    title = ""
    first_user = ""
    max_ms = 0.0
    try:
        max_ms = path.stat().st_mtime * 1000.0
    except OSError:
        pass

    messages: list[dict[str, Any]] = []
    agent_names: dict[str, str] = {}
    turn_reasoning: list[str] = []
    turn_assistant: dict[str, Any] | None = None

    def _flush_turn() -> None:
        nonlocal turn_reasoning, turn_assistant
        if turn_assistant is not None:
            if turn_reasoning:
                turn_assistant["reasoning"] = "\n\n".join(turn_reasoning)
            messages.append(turn_assistant)
        turn_reasoning = []
        turn_assistant = None

    for raw_line in _read_session_lines(path):
        line = raw_line.strip()
        if not line:
            continue
        try:
            obj = json.loads(line)
        except json.JSONDecodeError:
            continue
        if not isinstance(obj, dict):
            continue

        etype = obj.get("type")
        data = obj.get("data") if isinstance(obj.get("data"), dict) else {}
        ts_raw = obj.get("time") or obj.get("createdAt") or obj.get("timestamp")
        if isinstance(ts_raw, (int, float)):
            max_ms = max(max_ms, float(ts_raw))

        if etype == "session":
            if isinstance(obj.get("id"), str) and obj["id"].strip():
                session_id = obj["id"].strip()
            if isinstance(obj.get("cwd"), str) and obj["cwd"].strip():
                cwd = obj["cwd"].strip()
            continue

        if etype == "session/title":
            t_val = data.get("title")
            if isinstance(t_val, str) and t_val.strip():
                title = t_val.strip()
            continue

        if etype == "subagent/catalog":
            child, name = data.get("childId"), data.get("name")
            if isinstance(child, str) and isinstance(name, str) and name.strip():
                agent_names[child] = name.strip()
            continue

        if etype == "user/message":
            src = data.get("source")
            if isinstance(src, dict) and src.get("kind") in (
                "agent-message", "subagent-report", "subagent-settled"
            ):
                agent = src.get("senderSessionId")
                if not isinstance(agent, str) or not agent.strip() or agent == session_id:
                    continue
                settled = src["kind"] == "subagent-settled"
                blocks = _extract_text_blocks(data.get("content"), "text")
                if settled:
                    # Harness embeds the child's final answer in the runtime notice.
                    # Do not expose diagnostic/structured blocks as authored replies.
                    if len(blocks) >= 3 and blocks[1].strip() == "Its closing message:":
                        closing = blocks[2:] if src.get("stopReason") == "completed" else blocks[2:3]
                        body = "\n".join(b for b in closing if not b.startswith("Structured result: "))
                        settled = False
                    else:
                        body = str(src.get("summary") or "本次任务已结束")
                else:
                    if blocks and re.fullmatch(r"Agent .+ sent a message:\s*", blocks[0]):
                        blocks = blocks[1:]
                    body = "\n".join(blocks)
                body = SYS_REMINDER_RE.sub("", body).strip()
                if not body:
                    continue
                _flush_turn()
                stamp = _ts_seconds(ts_raw)
                nickname = agent_names.get(agent) or "代理 " + hashlib.sha256(agent.encode()).hexdigest()[:6].upper()
                status = {"error":"失败", "aborted":"已取消", "refusal":"未接受", "max-tokens":"中断"}.get(
                    src.get("stopReason"), "已结束" if settled else "已回复")
                messages.append({
                    "agentStatus": status,
                    "id": str(data.get("id") or f"dsh_member_{len(messages)}"),
                    "role": "assistant", "sender": nickname, "agentId": agent,
                    "content": body, "model": "任务通知" if settled else "群友",
                    "time": _fmt_time(stamp), "timestamp": stamp, "origin": "deepseek",
                })
                continue
            if not (isinstance(src, dict) and src.get("kind") == "user"):
                continue
            raw_text = "\n".join(_extract_text_blocks(data.get("content"), "text"))
            cleaned = SYS_REMINDER_RE.sub("", raw_text).strip()
            if not cleaned:
                continue
            _flush_turn()
            if not first_user:
                first_user = cleaned.replace("\n", " ").strip()[:40]
            stamp = _ts_seconds(ts_raw)
            messages.append({
                "id": str(data.get("id") or f"dsh_u_{len(messages)}"),
                "role": "user",
                "sender": "我",
                "content": cleaned,
                "time": _fmt_time(stamp),
                "timestamp": stamp,
                "origin": "deepseek",
            })
            continue

        if etype == "assistant/message":
            msg = data.get("message") if isinstance(data.get("message"), dict) else data
            content = msg.get("content")
            if turn_assistant is not None:
                _flush_turn()
            for r_txt in _extract_text_blocks(content, "reasoning"):
                r_clean = r_txt.strip()
                if r_clean:
                    turn_reasoning.append(r_clean)
            a_texts = [t.strip() for t in _extract_text_blocks(content, "text") if t.strip()]
            if a_texts:
                stamp = _ts_seconds(ts_raw)
                src = msg.get("source") if isinstance(msg.get("source"), dict) else {}
                model_name = str(src.get("model") or "DeepSeek").strip() or "DeepSeek"
                turn_assistant = {
                    "id": str(msg.get("id") or f"dsh_a_{len(messages)}"),
                    "role": "assistant",
                    "sender": "DeepSeek Harness",
                    "content": "\n".join(a_texts),
                    "time": _fmt_time(stamp),
                    "timestamp": stamp,
                    "model": model_name,
                    "origin": "deepseek",
                }
            continue

        if etype == "turn/end":
            _flush_turn()

    _flush_turn()
    final_title = title or first_user or session_id
    return {
        "sessionId": session_id,
        "agentNames": agent_names,
        "cwd": cwd,
        "title": final_title,
        "updatedMs": max_ms,
        "messages": messages,
    }


def _load_projcache_meta(home: Path, session_id: str) -> dict[str, Any] | None:
    fp = home / "storages" / "session_projcache" / "sessions" / f"{session_id}.json"
    if not fp.is_file():
        return None
    try:
        data = json.loads(fp.read_text(encoding="utf-8", errors="replace"))
    except Exception:
        return None
    record = data.get("record") if isinstance(data, dict) else None
    if not isinstance(record, dict):
        return None
    identity = record.get("identity") if isinstance(record.get("identity"), dict) else {}
    rows = record.get("rows") if isinstance(record.get("rows"), dict) else {}

    def _row_val(key: str) -> Any:
        row = rows.get(key)
        return row.get("val") if isinstance(row, dict) else None

    meta_row = _row_val("sessionListMetadata")
    blank = bool(meta_row.get("blank")) if isinstance(meta_row, dict) else False
    last_prompt_at = float(meta_row.get("lastPromptAt") or 0) if isinstance(meta_row, dict) else 0.0
    created_at = float(identity.get("createdAt") or 0)
    cwd = str(_row_val("workingDirectory") or identity.get("cwd") or "").strip()

    title = ""
    raw_title = _row_val("title")
    if isinstance(raw_title, str) and raw_title.strip():
        title = raw_title.strip()
    if not title:
        tsnap = _row_val("titleSnapshot")
        if isinstance(tsnap, dict) and isinstance(tsnap.get("title"), str) and tsnap["title"].strip():
            title = tsnap["title"].strip()
    if not title:
        outline = _row_val("turnOutline")
        turns = outline.get("turns") if isinstance(outline, dict) and isinstance(outline.get("turns"), list) else []
        if turns and isinstance(turns[0], dict) and isinstance(turns[0].get("prompt"), str):
            title = turns[0]["prompt"].replace("\n", " ").strip()[:40]

    return {
        "cwd": cwd,
        "title": title,
        "blank": blank,
        "updatedMs": max(last_prompt_at, created_at),
    }


def _find_transcript_file(session_dir: Path) -> Path | None:
    zstd_path = session_dir / "session.v4.jsonl.zstd"
    if zstd_path.is_file():
        return zstd_path
    for pattern in ("*.jsonl.zstd", "*.jsonl.zst", "*.jsonl"):
        matches = sorted(session_dir.glob(pattern))
        if matches:
            return matches[0]
    return None


def _build_catalog_internal(home: Path | None = None) -> tuple[dict[str, Any], dict[str, Path]]:
    base = home or dsh_home()
    ws_file = base / "storages" / "workspace.json"
    archived_ids: set[str] = set()
    default_ws_id = ""
    ws_by_id: dict[str, dict[str, Any]] = {}
    session_to_ws: dict[str, str] = {}

    if ws_file.is_file():
        try:
            ws_data = json.loads(ws_file.read_text(encoding="utf-8", errors="replace"))
        except Exception:
            ws_data = {}
        if isinstance(ws_data, dict):
            g = ws_data.get("global") if isinstance(ws_data.get("global"), dict) else {}
            default_ws_id = str(g.get("defaultWorkspaceId") or "").strip()
            for aid in (g.get("archivedSessionIds") or []):
                if isinstance(aid, str) and aid.strip():
                    archived_ids.add(aid.strip())
            tables = ws_data.get("tables") if isinstance(ws_data.get("tables"), dict) else {}
            workspaces = tables.get("workspaces") if isinstance(tables.get("workspaces"), dict) else {}
            for wid, entry in workspaces.items():
                if not isinstance(entry, dict):
                    continue
                wpath = str(entry.get("path") or "").strip()
                wtitle = str(entry.get("title") or "").strip()
                if not wpath:
                    continue
                ws_by_id[str(wid)] = {
                    "id": str(wid),
                    "name": wtitle or path_basename(wpath) or wpath,
                    "paths": [wpath],
                    "threads": [],
                    "_latest": 0.0,
                }
                for sid in (entry.get("sessionIds") or []):
                    if isinstance(sid, str) and sid.strip():
                        session_to_ws[sid.strip()] = str(wid)

    projects: list[dict[str, Any]] = []
    by_norm_path: dict[str, dict[str, Any]] = {}
    by_ws_id: dict[str, dict[str, Any]] = {}
    thread_paths: dict[str, Path] = {}

    def _ensure_project(proj_paths: list[str], preferred_id: str = "", label: str = "", activity: float = 0.0) -> dict[str, Any]:
        primary = proj_paths[0]
        norm_key = _norm(primary)
        existing = by_norm_path.get(norm_key)
        if existing is not None:
            existing["_latest"] = max(existing["_latest"], activity)
            if preferred_id and preferred_id not in by_ws_id:
                by_ws_id[preferred_id] = existing
            return existing
        pid = preferred_id or ("dsh_" + hashlib.sha1(norm_key.encode("utf-8")).hexdigest()[:12])
        name = label or path_basename(primary) or primary
        entry: dict[str, Any] = {
            "id": pid,
            "name": name,
            "paths": list(proj_paths),
            "threads": [],
            "_latest": activity,
        }
        projects.append(entry)
        by_norm_path[norm_key] = entry
        if preferred_id:
            by_ws_id[preferred_id] = entry
        return entry

    for wid, ws_entry in ws_by_id.items():
        _ensure_project(ws_entry["paths"], preferred_id=wid, label=ws_entry["name"])

    sessions_root = base / "sessions"
    if sessions_root.is_dir():
        for slug_dir in sorted(sessions_root.iterdir()):
            if not slug_dir.is_dir():
                continue
            for sess_dir in sorted(slug_dir.iterdir()):
                if not sess_dir.is_dir():
                    continue
                sid = sess_dir.name
                if sid in archived_ids:
                    continue
                fp = _find_transcript_file(sess_dir)
                if fp is None:
                    continue
                cached = _load_projcache_meta(base, sid)
                if cached is not None:
                    if cached["blank"]:
                        continue
                    cwd = cached["cwd"]
                    title = cached["title"] or sid
                    updated_ms = cached["updatedMs"]
                    if updated_ms <= 0:
                        try:
                            updated_ms = fp.stat().st_mtime * 1000.0
                        except OSError:
                            updated_ms = 0.0
                else:
                    try:
                        parsed = parse_session_transcript(fp)
                    except Exception:
                        continue
                    if not parsed["messages"]:
                        continue
                    cwd = parsed["cwd"]
                    title = parsed["title"] or sid
                    updated_ms = parsed["updatedMs"]

                thread_paths[sid] = fp
                wid = session_to_ws.get(sid, "")
                if wid and wid in by_ws_id:
                    proj = by_ws_id[wid]
                    proj["_latest"] = max(proj["_latest"], updated_ms)
                elif cwd:
                    proj = _ensure_project([cwd], preferred_id=wid, activity=updated_ms)
                else:
                    proj = _ensure_project([str(slug_dir)], label=slug_dir.name, activity=updated_ms)
                proj["threads"].append({
                    "id": sid,
                    "name": title,
                    "_updated": updated_ms,
                })

    for p in projects:
        p["threads"].sort(key=lambda t: t["_updated"], reverse=True)
        for t in p["threads"]:
            t.pop("_updated", None)

    active = by_ws_id.get(default_ws_id) if default_ws_id else None
    if active is None:
        active = by_norm_path.get(_norm(os.getcwd()))
    if active is None and projects:
        active = max(projects, key=lambda p: (len(p["threads"]) > 0, p["_latest"]))
    active_id = active["id"] if active else None
    for p in projects:
        p.pop("_latest", None)
    projects.sort(key=lambda p: (p["id"] != active_id, len(p["threads"]) == 0))
    return {"projects": projects, "activeId": active_id}, thread_paths


def build_catalog(home: Path | None = None) -> dict[str, Any]:
    catalog, _ = _build_catalog_internal(home)
    return catalog


def _probe_acp_models(cmd: list[str], env: dict[str, str], preferred_default: str = "") -> tuple[list[str], str, str]:
    home = dsh_home()
    session_id = ""
    try:
        with acp_session(cmd, cwd=home, env=env, init_timeout=20.0) as (rpc, init_res):
            created = rpc.call("session/new", {"cwd": str(home), "mcpServers": []}, timeout=20.0)
            session_id = str(created.get("sessionId") or "").strip()
            try:
                models, default_model, _ = _extract_acp_models(created, preferred_default=preferred_default)
                return models, default_model, ""
            finally:
                _close_session(rpc, init_res, session_id)
    except Exception as exc:
        return [], "", str(exc)[:180]
    finally:
        if session_id:
            _cleanup_ephemeral_session(home, session_id)


class DeepSeekAdapter(HostAdapter):
    host_id = "deepseek"
    display_name = "DeepSeek Harness"
    badge_label = "DeepSeek"
    supports_workspaces = True
    supports_antigravity_sync = False
    supports_temperature = False
    login_hint = "打开 DeepSeek Harness Desktop 登录账号，或设置 QQ2008_DEEPSEEK_BIN"
    native_banner_hint = (
        "已接入 DeepSeek Harness 工作区与历史会话（含 zstd 记录），复用 Desktop 登录态进行免 Key 原生 ACP 对话，"
        "也可随时切换 Gemini / OpenAI 兼容 API。"
    )
    provider_kind = "deepseek"
    data_dir_marker = ".dsh"
    welcome_text = (
        "嘿，上线啦！👋 欢迎回到 **QQ 2008**。\n\n"
        "已连接 DeepSeek Harness。在左侧「QQ 好友」展开工作区，选择历史对话继续聊天。"
    )

    def capabilities(self) -> dict[str, Any]:
        return {**super().capabilities(), "supportsGroupChat": True}

    def provider(self) -> dict[str, Any]:
        preferred = _read_desktop_default_model(dsh_home())
        try:
            cmd, env = acp_launch()
        except RuntimeError:
            return {
                "id": "deepseek",
                "kind": "deepseek",
                "name": "DeepSeek Harness",
                "baseUrl": "",
                "defaultModel": preferred or "deepseek-account/deepseek-flash",
                "models": [preferred or "deepseek-account/deepseek-flash"],
                "hasKey": False,
                "keySource": "none",
                "keyHint": "未检测到 DeepSeek Harness Desktop 或 dsh CLI（请安装 Desktop 或设置 QQ2008_DEEPSEEK_BIN，也可切换 Gemini / DeepSeek API）",
            }
        models, default_model, probe_err = _probe_acp_models(cmd, env, preferred_default=preferred)
        if models:
            if not default_model:
                default_model = models[0]
            hint = f"复用本机 DeepSeek Harness（ACP 模式，{len(models)} 个模型）"
        else:
            fallback_model = preferred or "deepseek-account/deepseek-flash"
            models = [fallback_model]
            default_model = fallback_model
            detail = probe_err or "未返回模型列表"
            hint = f"已检测到 DeepSeek Harness，但自动拉取模型失败（{detail}），可在设置点击「检测登录并刷新模型」重试"
        return {
            "id": "deepseek",
            "kind": "deepseek",
            "name": "DeepSeek Harness",
            "baseUrl": "",
            "defaultModel": default_model,
            "models": models,
            "hasKey": True,
            "keySource": "deepseek",
            "keyHint": hint,
        }

    def list_workspaces(self) -> dict[str, Any]:
        return build_catalog(dsh_home())

    def read_workspace(self, project_id: str, thread_id: str | None):
        catalog, thread_paths = _build_catalog_internal(dsh_home())
        project = next((p for p in catalog["projects"] if p["id"] == project_id), None)
        if not project:
            raise ValueError("DeepSeek Harness 工作区不可用，请刷新")
        if not thread_id:
            return project, None, []
        thread = next((t for t in project["threads"] if t["id"] == thread_id), None)
        fp = thread_paths.get(thread_id)
        if not thread or fp is None or not fp.is_file():
            raise ValueError("此 DeepSeek Harness 会话不属于当前工作区或文件已移除")
        parsed = parse_session_transcript(fp)
        return project, thread, parsed["messages"]

    def stream(self, job: Any, conv: dict[str, Any], history: list[dict[str, Any]]) -> None:
        if not history:
            raise ValueError("缺少消息内容")
        home = dsh_home()
        cwd = Path.home()
        saved_path = str(conv.get("hostProjectPath") or "").strip()
        if saved_path and not Path(saved_path).is_dir():
            raise ValueError("绑定的项目目录已失效，请重新选择项目。")
        if saved_path and Path(saved_path).is_dir():
            cwd = Path(saved_path)
        elif conv.get("hostProjectId"):
            try:
                ws = self.list_workspaces()
                proj = next((p for p in ws["projects"] if p["id"] == conv["hostProjectId"]), None)
            except Exception as exc:
                raise ValueError("无法读取绑定的项目，请重新选择项目。") from exc
            if not proj or not proj.get("paths") or not Path(proj["paths"][0]).is_dir():
                raise ValueError("绑定的项目目录已失效，请重新选择项目。")
            cwd = Path(proj["paths"][0])

        sys_prompt = str(conv.get("systemPrompt") or "").strip()
        user_text = str(history[-1].get("content") or "")
        sections: list[str] = []
        if sys_prompt:
            sections.append(f"角色设定（请遵循）：\n{sys_prompt}")
        use_team = job.group_chat and getattr(job, "target", "") != "__leader__"
        if use_team:
            delegates = conv.get("delegates")
            if delegates:
                sections.append(
                    "QQ 群聊。使用 subagent 为每位受邀好友分别委派一次。工具的 name 参数必须逐字采用 agentName，"
                    "中文 name 仅用于显示。按职责分工，"
                    "不要额外邀请其他人。要求他们以自己的身份向你发回结论。等待后汇总；"
                    "无法委派时说明原因，不得代替群友发言。成员资料："
                    + json.dumps([{k:v for k,v in d.items() if k != "friendId"} for d in delegates], ensure_ascii=False)
                )
            else:
                sections.append(GROUP_REQUEST)
        if len(history) > 1:
            sections.append("以下是对话历史，仅作上下文参考：\n" + json.dumps(history[:-1], ensure_ascii=False))
        sections.append("当前用户消息：\n" + user_text if sections else user_text)
        prompt_text = "\n\n".join(sections)

        cmd, env = acp_launch()
        preferred = _read_desktop_default_model(home)
        session_id = ""
        try:
            with ExitStack() as stack:
                if use_team:
                    folder = stack.enter_context(tempfile.TemporaryDirectory(prefix="qq2008-team-"))
                    patch = Path(folder) / "team.yml"
                    patch.write_text(TEAM_PATCH, encoding="utf-8")
                    cmd = [*cmd, "--patch", str(patch)]
                rpc, init_res = stack.enter_context(acp_session(cmd, cwd=cwd, env=env, job=job, init_timeout=20.0))
                created = rpc.call("session/new", {"cwd": str(cwd), "mcpServers": []}, timeout=30.0)
                session_id = str(created.get("sessionId") or "").strip()
                if not session_id:
                    raise RuntimeError("DeepSeek Harness ACP 未返回 sessionId")
                _, _, display_to_raw = _extract_acp_models(created, preferred_default=preferred)
                names = {d["agentName"]: d for d in conv.get("delegates", [])}
                seen = set()
                last_scan = 0.0
                last_version = None

                def collect_members(final: bool = False) -> None:
                    nonlocal last_scan, last_version
                    if not SAFE_SESSION_ID_RE.fullmatch(session_id):
                        return
                    now = time.monotonic()
                    if not final and now - last_scan < 1:
                        return
                    last_scan = now
                    try:
                        for folder in (home / "sessions").glob(f"*/{session_id}"):
                            path = _find_transcript_file(folder)
                            if not path:
                                continue
                            stat = path.stat()
                            version = (stat.st_mtime_ns, stat.st_size)
                            if version == last_version and not final:
                                return
                            parsed = parse_session_transcript(path)
                            if parsed["sessionId"] != session_id:
                                continue
                            members = [m for m in parsed["messages"] if m.get("agentId")]
                            with job.lock:
                                for alias in parsed["agentNames"].values():
                                    if alias in names:
                                        job.participants.setdefault(names[alias]["friendId"], "工作中")
                                fresh = []
                                for member in members:
                                    if member["id"] not in seen:
                                        person = names.get(member["sender"])
                                        if person:
                                            member.update(friendId=person["friendId"], sender=person["name"])
                                            job.participants[person["friendId"]] = member.get("agentStatus", "已回复")
                                        seen.add(member["id"])
                                        fresh.append(member)
                                if fresh and not final and len(job.content) > job.split_at:
                                    fresh[0]["leadText"] = job.content[job.split_at:]
                                    fresh[0]["leadName"] = job.friend_name
                                    job.split_at = len(job.content)
                                job.members.extend(fresh)
                            if job.on_member:
                                for member in fresh:
                                    job.on_member(member)
                            last_version = version
                            return
                    except (OSError, ValueError, OverflowError, RuntimeError, subprocess.TimeoutExpired):
                        # A live transcript may still have an incomplete frame.
                        return

                stop_watch = threading.Event()

                def watch():
                    # Coalesce frequent ACP chunks. Reading a compressed frame must
                    # not block the ACP notification loop or depend on a new chunk.
                    while not stop_watch.wait(1.1):
                        collect_members()

                watcher = threading.Thread(target=watch, daemon=True)
                watcher.start()
                try:
                    raw_model = _resolve_acp_model_value(job.model, display_to_raw)
                    if raw_model:
                        try:
                            rpc.call(
                                "session/set_config_option",
                                {"sessionId": session_id, "configId": "model", "value": raw_model},
                                timeout=10.0,
                            )
                        except RuntimeError:
                            pass

                    if job.cancel_event.is_set():
                        return

                    def _on_notify(packet: dict[str, Any]) -> None:
                        if packet.get("method") != "session/update":
                            return
                        params = packet.get("params") or {}
                        if params.get("sessionId") and params.get("sessionId") != session_id:
                            return
                        update = params.get("update") if isinstance(params.get("update"), dict) else {}
                        kind = update.get("sessionUpdate")
                        text = extract_acp_text(update)
                        if not text:
                            return
                        if kind == "agent_thought_chunk":
                            with job.lock:
                                job.reasoning += text
                        elif kind == "agent_message_chunk":
                            with job.lock:
                                job.content += text

                    def _on_cancel() -> None:
                        rpc.send({"method": "session/cancel", "params": {"sessionId": session_id}})

                    res = rpc.call(
                        "session/prompt",
                        {"sessionId": session_id, "prompt": [{"type": "text", "text": prompt_text}]},
                        timeout=900.0 if job.group_chat else 300.0,
                        on_notification=_on_notify,
                        cancel_event=job.cancel_event,
                        on_cancel=_on_cancel,
                    )
                    stop_reason = str(res.get("stopReason") or "")
                finally:
                    stop_watch.set()
                    watcher.join()
                    _close_session(rpc, init_res, session_id)
                    collect_members(final=True)
                if not job.cancel_event.is_set() and stop_reason != "cancelled" and not (job.content or job.members):
                    raise RuntimeError("DeepSeek Harness 未返回回复内容")
        finally:
            if session_id:
                _cleanup_ephemeral_session(home, session_id)
