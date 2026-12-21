"""WorkBuddy host adapter: local space/JSONL history reader + optional CodeBuddy ACP engine.

Reads only workspace metadata (`space-history/`) and conversation JSONL transcripts
(`projects/*/*.jsonl`). Never reads auth/, keyblob, credentials, or session tokens.
"""
from __future__ import annotations

from datetime import datetime
import hashlib
import json
import os
from pathlib import Path
import re
import shutil
from typing import Any

from . import HostAdapter, path_basename
from .acp_client import acp_session, extract_acp_text, supports_session_delete

USER_QUERY_RE = re.compile(r"<user_query>(.*?)</user_query>", re.S | re.I)
SYS_REMINDER_RE = re.compile(r"<system-reminder\b[^>]*>.*?</system-reminder>", re.S | re.I)

_STRIP_CHILD_ENV_VARS = (
    "CODEBUDDY_FORCE_LITE_WB_BUNDLE",
    "CODEBUDDY_FORCE_HEADLESS_BUNDLE",
    "CODEBUDDY_SESSION_KIND",
    "CODEBUDDY_GATEWAY_AUTH",
    "CODEBUDDY_JOB_RECLAIM_TOKEN",
    "CODEBUDDY_ATTACH_ORIGIN",
    "CODEBUDDY_CRON_TASK_RUNNER",
    "SERVER__PORT",
    "SERVER__HOST",
)


def workbuddy_home() -> Path:
    override = (os.getenv("QQ2008_WORKBUDDY_HOME") or "").strip()
    return Path(override).expanduser() if override else (Path.home() / ".workbuddy")


def executable() -> str:
    appdata = os.environ.get("APPDATA") or ""
    local_app = os.environ.get("LOCALAPPDATA") or ""
    nvm_symlink = os.environ.get("NVM_SYMLINK") or ""
    volta_home = os.environ.get("VOLTA_HOME") or ""
    candidates: list[str | None] = [
        os.getenv("QQ2008_WORKBUDDY_BIN"),
        os.getenv("QQ2008_CODEBUDDY_BIN"),
        shutil.which("codebuddy.cmd"),
        shutil.which("codebuddy.exe"),
        shutil.which("codebuddy"),
        shutil.which("cbc.cmd"),
        shutil.which("cbc.exe"),
        shutil.which("cbc"),
        str(Path(nvm_symlink) / "codebuddy.cmd") if nvm_symlink else None,
        str(Path(nvm_symlink) / "cbc.cmd") if nvm_symlink else None,
        str(Path(volta_home) / "bin" / "codebuddy.cmd") if volta_home else None,
        str(Path(volta_home) / "bin" / "codebuddy") if volta_home else None,
        str(Path(volta_home) / "bin" / "cbc.cmd") if volta_home else None,
        str(Path(volta_home) / "bin" / "cbc") if volta_home else None,
        str(Path(appdata) / "npm" / "codebuddy.cmd") if appdata else None,
        str(Path(appdata) / "npm" / "cbc.cmd") if appdata else None,
        str(Path.home() / "AppData" / "Roaming" / "npm" / "codebuddy.cmd"),
        str(Path.home() / "AppData" / "Roaming" / "npm" / "cbc.cmd"),
        str(Path.home() / ".npm-global" / "bin" / "codebuddy"),
        str(Path.home() / ".npm-global" / "bin" / "cbc"),
        "/opt/homebrew/bin/codebuddy",
        "/usr/local/bin/codebuddy",
    ]
    for tools_root in (
        Path(local_app) / "hermes" / "tools" if local_app else None,
        Path.home() / "AppData" / "Local" / "hermes" / "tools",
    ):
        if tools_root and tools_root.is_dir():
            for node_dir in sorted(tools_root.glob("node-*"), reverse=True):
                candidates.append(str(node_dir / "codebuddy.cmd"))
                candidates.append(str(node_dir / "cbc.cmd"))
    for path in candidates:
        if path and Path(path).is_file():
            return str(Path(path))
    raise RuntimeError(
        "未找到 CodeBuddy CLI，请运行 npm i -g @tencent-ai/codebuddy-code 或设置 QQ2008_WORKBUDDY_BIN。"
    )


def acp_command() -> list[str]:
    """Build the direct ACP argv, unwrapping Windows npm `.cmd` shims to `[node, entry, '--acp']`."""
    exe = executable()
    exe_path = Path(exe)
    if exe.lower().endswith((".cmd", ".bat")):
        shim_dir = exe_path.parent
        node_cand = shim_dir / "node.exe"
        node_exe = str(node_cand) if node_cand.is_file() else (shutil.which("node") or "")
        js_target: Path | None = None
        default_entry = shim_dir / "node_modules" / "@tencent-ai" / "codebuddy-code" / "bin" / "codebuddy"
        if default_entry.is_file():
            js_target = default_entry
        else:
            try:
                cmd_text = exe_path.read_text(encoding="utf-8", errors="replace")
                m = re.search(r'"%dp0%\\([^"]+?)"\s+%\*', cmd_text, re.I)
                if m:
                    parsed = shim_dir / m.group(1).replace("\\", os.sep)
                    if parsed.is_file():
                        js_target = parsed
            except OSError:
                pass
        if node_exe and js_target is not None:
            return [node_exe, str(js_target), "--acp"]
    return [exe, "--acp"]


def acp_env(base_env: dict[str, str] | None = None) -> dict[str, str]:
    """Return a clean child environment for standalone `codebuddy --acp`.

    WorkBuddy Desktop injects host-sidecar env vars (notably
    `CODEBUDDY_FORCE_LITE_WB_BUNDLE=1`) that cause nested `codebuddy --acp`
    to load `codebuddy-lite-wb.mjs`, skip stdio ACP, and exit with code 0.
    """
    src = os.environ if base_env is None else base_env
    strip_upper = {k.upper() for k in _STRIP_CHILD_ENV_VARS}
    return {k: v for k, v in src.items() if k.upper() not in strip_upper}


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


def _extract_part_texts(parts: Any, allowed_types: tuple[str | None, ...]) -> list[str]:
    if isinstance(parts, str):
        return [parts] if parts.strip() else []
    if not isinstance(parts, list):
        return []
    out: list[str] = []
    for item in parts:
        if isinstance(item, str):
            if item.strip():
                out.append(item)
        elif isinstance(item, dict) and item.get("type") in allowed_types:
            text = item.get("text")
            if isinstance(text, str) and text.strip():
                out.append(text)
    return out


def extract_user_text(parts: Any) -> str:
    raw_texts = _extract_part_texts(parts, ("input_text", "text", None))
    joined = "\n".join(raw_texts)
    queries = [m.strip() for m in USER_QUERY_RE.findall(joined) if m.strip()]
    if queries:
        return "\n".join(queries)
    cleaned = SYS_REMINDER_RE.sub("", joined).strip()
    return cleaned


def extract_reasoning_text(obj: dict[str, Any]) -> str:
    chunks: list[str] = []
    for field in ("rawContent", "content"):
        chunks.extend(_extract_part_texts(obj.get(field), ("reasoning_text", "text", None)))
    return "\n".join(c.strip() for c in chunks if c.strip())


def extract_assistant_text(parts: Any) -> str:
    chunks = _extract_part_texts(parts, ("output_text", "text", None))
    return "\n".join(c.strip() for c in chunks if c.strip())


def parse_session_jsonl(path: Path, include_messages: bool = True) -> dict[str, Any]:
    session_id = path.stem
    cwd = ""
    ai_title = ""
    first_user = ""
    max_ms = 0.0
    try:
        max_ms = path.stat().st_mtime * 1000.0
    except OSError:
        pass

    messages: list[dict[str, Any]] = []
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

    try:
        raw_lines = path.read_text(encoding="utf-8", errors="replace").splitlines()
    except OSError:
        raw_lines = []

    for line in raw_lines:
        stripped = line.strip()
        if not stripped:
            continue
        try:
            obj = json.loads(stripped)
        except json.JSONDecodeError:
            continue
        if not isinstance(obj, dict):
            continue
        if not cwd and isinstance(obj.get("cwd"), str) and obj["cwd"].strip():
            cwd = obj["cwd"].strip()
        ts_raw = obj.get("timestamp")
        if isinstance(ts_raw, (int, float)):
            max_ms = max(max_ms, float(ts_raw))

        etype = obj.get("type")
        if etype == "ai-title" and isinstance(obj.get("aiTitle"), str) and obj["aiTitle"].strip():
            ai_title = obj["aiTitle"].strip()
            continue

        if etype == "message" and obj.get("role") == "user":
            text = extract_user_text(obj.get("content"))
            if not text:
                continue
            if not first_user:
                first_user = text.replace("\n", " ").strip()[:40]
            if include_messages:
                _flush_turn()
                stamp = _ts_seconds(ts_raw)
                messages.append({
                    "id": str(obj.get("id") or f"wb_u_{len(messages)}"),
                    "role": "user",
                    "sender": "我",
                    "content": text,
                    "time": _fmt_time(stamp),
                    "timestamp": stamp,
                    "origin": "workbuddy",
                })
        elif include_messages and etype == "reasoning":
            r_text = extract_reasoning_text(obj)
            if r_text:
                turn_reasoning.append(r_text)
        elif include_messages and etype == "message" and obj.get("role") == "assistant":
            a_text = extract_assistant_text(obj.get("content"))
            if a_text:
                stamp = _ts_seconds(ts_raw)
                turn_assistant = {
                    "id": str(obj.get("id") or f"wb_a_{len(messages)}"),
                    "role": "assistant",
                    "sender": "WorkBuddy",
                    "content": a_text,
                    "time": _fmt_time(stamp),
                    "timestamp": stamp,
                    "model": "WorkBuddy",
                    "origin": "workbuddy",
                }
        elif include_messages and etype == "acp-terminal-state":
            _flush_turn()

    if include_messages:
        _flush_turn()

    title = ai_title or first_user or session_id
    return {
        "sessionId": session_id,
        "cwd": cwd,
        "title": title,
        "updatedMs": max_ms,
        "messages": messages,
    }


def _load_space_maps(home: Path) -> tuple[dict[str, dict[str, Any]], dict[str, str]]:
    spaces_by_id: dict[str, dict[str, Any]] = {}
    spaces_dir = home / "space-history" / "spaces"
    if spaces_dir.is_dir():
        for fp in sorted(spaces_dir.glob("*.json")):
            try:
                data = json.loads(fp.read_text(encoding="utf-8", errors="replace"))
            except Exception:
                continue
            sid = str(data.get("spaceId") or fp.stem).strip()
            snaps = data.get("snapshots") if isinstance(data.get("snapshots"), list) else []
            if not snaps:
                continue
            latest = max(snaps, key=lambda s: float(s.get("at") or 0) if isinstance(s, dict) else 0)
            if not isinstance(latest, dict):
                continue
            primary = str(latest.get("primaryFolderPath") or "").strip()
            folders = [str(f).strip() for f in (latest.get("folders") or []) if isinstance(f, str) and f.strip()]
            paths = list(dict.fromkeys([p for p in [primary, *folders] if p]))
            if paths:
                spaces_by_id[sid] = {"id": sid, "paths": paths, "at": float(latest.get("at") or 0)}

    session_to_space: dict[str, str] = {}
    convs_dir = home / "space-history" / "conversations"
    if convs_dir.is_dir():
        for fp in sorted(convs_dir.glob("*.json")):
            try:
                data = json.loads(fp.read_text(encoding="utf-8", errors="replace"))
            except Exception:
                continue
            sess_id = str(data.get("sessionId") or fp.stem).strip()
            hist = data.get("spaceIdHistory") if isinstance(data.get("spaceIdHistory"), list) else []
            if not hist:
                continue
            latest = max(hist, key=lambda h: float(h.get("at") or 0) if isinstance(h, dict) else 0)
            if isinstance(latest, dict) and latest.get("spaceId"):
                session_to_space[sess_id] = str(latest["spaceId"])
    return spaces_by_id, session_to_space


def _build_catalog_internal(home: Path | None = None) -> tuple[dict[str, Any], dict[str, Path]]:
    base = home or workbuddy_home()
    spaces_by_id, session_to_space = _load_space_maps(base)

    projects: list[dict[str, Any]] = []
    by_norm_path: dict[str, dict[str, Any]] = {}
    by_space_id: dict[str, dict[str, Any]] = {}
    thread_paths: dict[str, Path] = {}

    def _ensure_project(proj_paths: list[str], preferred_id: str = "", label: str = "", activity: float = 0.0) -> dict[str, Any]:
        primary = proj_paths[0]
        norm_key = _norm(primary)
        existing = by_norm_path.get(norm_key)
        if existing is not None:
            for p in proj_paths:
                if _norm(p) not in {_norm(x) for x in existing["paths"]}:
                    existing["paths"].append(p)
            existing["_latest"] = max(existing["_latest"], activity)
            if preferred_id and preferred_id not in by_space_id:
                by_space_id[preferred_id] = existing
            return existing
        pid = preferred_id or ("wb_" + hashlib.sha1(norm_key.encode("utf-8")).hexdigest()[:12])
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
            by_space_id[preferred_id] = entry
        return entry

    for sid, sp in spaces_by_id.items():
        _ensure_project(sp["paths"], preferred_id=sid, activity=sp["at"])

    projects_dir = base / "projects"
    if projects_dir.is_dir():
        for slug_dir in sorted(projects_dir.iterdir()):
            if not slug_dir.is_dir():
                continue
            for fp in sorted(slug_dir.glob("*.jsonl")):
                if ".file-rollback." in fp.name:
                    continue
                meta = parse_session_jsonl(fp, include_messages=False)
                sess_id = meta["sessionId"]
                thread_paths[sess_id] = fp
                cwd = meta["cwd"]
                space_id = session_to_space.get(sess_id, "")
                proj: dict[str, Any] | None = None
                if cwd:
                    proj = _ensure_project([cwd], preferred_id=space_id, activity=meta["updatedMs"])
                elif space_id and space_id in by_space_id:
                    proj = by_space_id[space_id]
                    proj["_latest"] = max(proj["_latest"], meta["updatedMs"])
                else:
                    proj = _ensure_project([str(slug_dir)], label=slug_dir.name, activity=meta["updatedMs"])
                proj["threads"].append({
                    "id": sess_id,
                    "name": meta["title"],
                    "_updated": meta["updatedMs"],
                })

    for p in projects:
        p["threads"].sort(key=lambda t: t["_updated"], reverse=True)
        for t in p["threads"]:
            t.pop("_updated", None)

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


def _select_config_value(config_options: list[dict[str, Any]], config_id: str, wanted: str) -> bool:
    for opt in config_options:
        if not isinstance(opt, dict) or opt.get("id") != config_id:
            continue
        choices = opt.get("options") if isinstance(opt.get("options"), list) else []
        if not choices or any(isinstance(c, dict) and c.get("value") == wanted for c in choices):
            return True
    return False


def _extract_acp_models(created: dict[str, Any]) -> tuple[list[str], str]:
    models: list[str] = []
    default_model = ""
    raw_models = created.get("models") if isinstance(created.get("models"), dict) else {}
    cur = raw_models.get("currentModelId")
    if isinstance(cur, str) and cur.strip():
        default_model = cur.strip()
    for item in (raw_models.get("availableModels") or []):
        if isinstance(item, dict):
            mid = item.get("modelId") or item.get("id")
            if isinstance(mid, str) and mid.strip() and mid.strip() not in models:
                models.append(mid.strip())
    opts = created.get("configOptions") if isinstance(created.get("configOptions"), list) else []
    for opt in opts:
        if isinstance(opt, dict) and opt.get("id") == "model":
            if not default_model and isinstance(opt.get("currentValue"), str) and opt["currentValue"].strip():
                default_model = opt["currentValue"].strip()
            for ch in (opt.get("options") or []):
                val = ch.get("value") if isinstance(ch, dict) else None
                if isinstance(val, str) and val.strip() and val.strip() not in models:
                    models.append(val.strip())
    if default_model and default_model not in models:
        models.insert(0, default_model)
    elif not default_model and models:
        default_model = models[0]
    return models, default_model


def _supports_plan_mode(created: dict[str, Any]) -> bool:
    opts = created.get("configOptions") if isinstance(created.get("configOptions"), list) else []
    if _select_config_value(opts, "mode", "plan"):
        return True
    modes = created.get("modes") if isinstance(created.get("modes"), dict) else {}
    for m in (modes.get("availableModes") or []):
        if isinstance(m, dict) and m.get("id") == "plan":
            return True
    return False


def _probe_acp_models(cmd: list[str]) -> tuple[list[str], str, str]:
    try:
        with acp_session(cmd, cwd=Path.home(), env=acp_env(), init_timeout=10.0) as (rpc, init_res):
            created = rpc.call("session/new", {"cwd": str(Path.home()), "mcpServers": []}, timeout=10.0)
            session_id = str(created.get("sessionId") or "")
            try:
                models, default_model = _extract_acp_models(created)
                return models, default_model, ""
            finally:
                if session_id and supports_session_delete(init_res):
                    try:
                        rpc.call("session/delete", {"sessionId": session_id}, timeout=5.0)
                    except Exception:
                        pass
    except Exception as exc:
        return [], "", str(exc)[:180]


class WorkBuddyAdapter(HostAdapter):
    host_id = "workbuddy"
    display_name = "WorkBuddy"
    badge_label = "WorkBuddy"
    supports_workspaces = True
    supports_antigravity_sync = False
    supports_temperature = False
    login_hint = "npm i -g @tencent-ai/codebuddy-code && codebuddy"
    native_banner_hint = (
        "已接入 WorkBuddy 工作区与历史会话；安装 codebuddy CLI 后支持免 Key 原生 ACP 续聊，"
        "也可随时切换 Gemini / OpenAI 兼容 API。"
    )
    provider_kind = "workbuddy"
    data_dir_marker = ".workbuddy"
    welcome_text = (
        "嘿，上线啦！👋 欢迎回到 **QQ 2008**。\n\n"
        "已连接 WorkBuddy。在左侧「QQ 好友」展开项目，选择历史对话继续聊天。"
    )

    def provider(self) -> dict[str, Any]:
        try:
            cmd = acp_command()
        except RuntimeError:
            return {
                "id": "workbuddy",
                "kind": "workbuddy",
                "name": "WorkBuddy",
                "baseUrl": "",
                "defaultModel": "auto",
                "models": ["auto"],
                "hasKey": False,
                "keySource": "none",
                "keyHint": "未检测到 codebuddy CLI（运行 npm i -g @tencent-ai/codebuddy-code 启用免 Key 原生对话，或切换 Gemini / DeepSeek API）",
            }
        models, default_model, probe_err = _probe_acp_models(cmd)
        if models:
            if not default_model:
                default_model = models[0]
            hint = f"使用本机 CodeBuddy CLI（ACP 模式，{len(models)} 个模型）"
        else:
            models = ["auto"]
            default_model = "auto"
            detail = probe_err or "未返回模型列表"
            if "authentication required" in detail.lower():
                hint = (
                    f"已检测到 CodeBuddy CLI，但登录态读取失败（{detail}；"
                    "请先在系统终端运行 codebuddy 登录；若当前是在 WorkBuddy 沙盒终端内启动的 --web，"
                    "请改在系统 PowerShell/终端中启动）"
                )
            else:
                hint = f"已检测到 CodeBuddy CLI，但自动拉取模型失败（{detail}），可在设置点击「检测登录并刷新模型」重试"
        return {
            "id": "workbuddy",
            "kind": "workbuddy",
            "name": "WorkBuddy",
            "baseUrl": "",
            "defaultModel": default_model,
            "models": models,
            "hasKey": True,
            "keySource": "workbuddy",
            "keyHint": hint,
        }

    def list_workspaces(self) -> dict[str, Any]:
        return build_catalog(workbuddy_home())

    def read_workspace(self, project_id: str, thread_id: str | None):
        catalog, thread_paths = _build_catalog_internal(workbuddy_home())
        project = next((p for p in catalog["projects"] if p["id"] == project_id), None)
        if not project:
            raise ValueError("WorkBuddy 工作区不可用，请刷新")
        if not thread_id:
            return project, None, []
        thread = next((t for t in project["threads"] if t["id"] == thread_id), None)
        fp = thread_paths.get(thread_id)
        if not thread or fp is None or not fp.is_file():
            raise ValueError("此 WorkBuddy 会话不属于当前工作区或文件已移除")
        parsed = parse_session_jsonl(fp, include_messages=True)
        return project, thread, parsed["messages"]

    def stream(self, job: Any, conv: dict[str, Any], history: list[dict[str, Any]]) -> None:
        if not history:
            raise ValueError("缺少消息内容")
        cwd = Path.home()
        saved_path = str(conv.get("hostProjectPath") or "").strip()
        if saved_path and Path(saved_path).is_dir():
            cwd = Path(saved_path)
        elif conv.get("hostProjectId"):
            try:
                ws = self.list_workspaces()
                proj = next((p for p in ws["projects"] if p["id"] == conv["hostProjectId"]), None)
                if proj and proj.get("paths") and Path(proj["paths"][0]).is_dir():
                    cwd = Path(proj["paths"][0])
            except Exception:
                pass

        sys_prompt = str(conv.get("systemPrompt") or "").strip()
        user_text = str(history[-1].get("content") or "")
        sections: list[str] = []
        if sys_prompt:
            sections.append(f"角色设定（请遵循）：\n{sys_prompt}")
        if len(history) > 1:
            sections.append("以下是对话历史，仅作上下文参考：\n" + json.dumps(history[:-1], ensure_ascii=False))
        sections.append("当前用户消息：\n" + user_text if sections else user_text)
        prompt_text = "\n\n".join(sections)

        with acp_session(acp_command(), cwd=cwd, env=acp_env(), job=job) as (rpc, init_res):
            created = rpc.call("session/new", {"cwd": str(cwd), "mcpServers": []}, timeout=30)
            session_id = str(created.get("sessionId") or "").strip()
            if not session_id:
                raise RuntimeError("CodeBuddy ACP 未返回 sessionId")
            models_avail, _ = _extract_acp_models(created)
            try:
                if _supports_plan_mode(created):
                    try:
                        rpc.call(
                            "session/set_config_option",
                            {"sessionId": session_id, "configId": "mode", "value": "plan"},
                            timeout=10,
                        )
                    except RuntimeError:
                        pass
                if job.model and job.model != "auto" and (not models_avail or job.model in models_avail):
                    try:
                        rpc.call(
                            "session/set_config_option",
                            {"sessionId": session_id, "configId": "model", "value": job.model},
                            timeout=10,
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
                    timeout=300,
                    on_notification=_on_notify,
                    cancel_event=job.cancel_event,
                    on_cancel=_on_cancel,
                )
                stop_reason = str(res.get("stopReason") or "")
                if not job.cancel_event.is_set() and stop_reason != "cancelled" and not job.content:
                    raise RuntimeError("WorkBuddy 未返回回复内容")
            finally:
                if supports_session_delete(init_res):
                    try:
                        rpc.call("session/delete", {"sessionId": session_id}, timeout=8)
                    except Exception:
                        pass
