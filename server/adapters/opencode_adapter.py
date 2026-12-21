"""OpenCode v2 host adapter (`opencode serve` REST API + `opencode acp` streaming).

Never reads auth tokens, credential tables, or internal SQLite databases directly.
"""
from __future__ import annotations

import base64
from contextlib import contextmanager
from datetime import datetime
import json
import os
from pathlib import Path
from queue import Empty, Queue
import re
import shutil
import subprocess
import threading
import time
from typing import Any
from urllib.parse import quote
import urllib.error
import urllib.request

from . import HostAdapter, path_basename
from .acp_client import acp_session, extract_acp_text

FLAGS = getattr(subprocess, "CREATE_NO_WINDOW", 0)
MODEL_RE = re.compile(r"^[A-Za-z0-9._-]+/[A-Za-z0-9._:@/#-]+$")


def executable() -> str:
    local_app = os.environ.get("LOCALAPPDATA") or ""
    candidates: list[str | None] = [
        os.getenv("QQ2008_OPENCODE_BIN"),
        shutil.which("opencode.exe"),
        shutil.which("opencode"),
        shutil.which("opencode.cmd"),
        str(Path(local_app) / "Programs" / "@opencodedesktop" / "resources" / "opencode-cli.exe") if local_app else None,
        str(Path.home() / "AppData" / "Local" / "Programs" / "@opencodedesktop" / "resources" / "opencode-cli.exe"),
        "/Applications/OpenCode.app/Contents/Resources/opencode-cli",
        str(Path.home() / ".local" / "bin" / "opencode"),
        str(Path.home() / ".opencode" / "bin" / "opencode.exe"),
        str(Path.home() / ".opencode" / "bin" / "opencode"),
    ]
    for path in candidates:
        if path and Path(path).is_file():
            return str(Path(path))
    raise RuntimeError("未找到 OpenCode CLI，请安装 OpenCode 或设置环境变量 QQ2008_OPENCODE_BIN。")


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


class OpenCodeApiClient:
    """Pure-stdlib HTTP client for OpenCode v2 server API."""

    def __init__(self, base_url: str, password: str = "") -> None:
        self.base_url = base_url.rstrip("/")
        self.headers: dict[str, str] = {"Accept": "application/json"}
        if password:
            tok = base64.b64encode(f"opencode:{password}".encode("utf-8")).decode("ascii")
            self.headers["Authorization"] = f"Basic {tok}"

    def get_json(self, path: str, timeout: float = 15.0) -> Any:
        url = f"{self.base_url}{path}"
        req = urllib.request.Request(url, headers=self.headers, method="GET")
        try:
            with urllib.request.urlopen(req, timeout=timeout) as resp:
                return json.loads(resp.read().decode("utf-8"))
        except urllib.error.HTTPError as exc:
            raise RuntimeError(f"OpenCode API HTTP {exc.code}: {path}") from None


def _read_server_startup(proc: subprocess.Popen[str], timeout: float = 15.0) -> tuple[str, str, threading.Thread]:
    q: Queue[str | None] = Queue()

    def _pump() -> None:
        try:
            assert proc.stdout is not None
            for line in proc.stdout:
                q.put(line)
        except Exception:
            pass
        finally:
            q.put(None)

    pump = threading.Thread(target=_pump, daemon=True)
    pump.start()
    url = ""
    password = ""
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        try:
            line = q.get(timeout=max(0.05, deadline - time.monotonic()))
        except Empty:
            break
        if line is None:
            break
        stripped = line.strip()
        if "listening on " in stripped:
            cand = stripped.split("listening on ", 1)[1].strip()
            if cand.startswith(("http://", "https://")):
                url = cand
        elif "server password " in stripped:
            password = stripped.split("server password ", 1)[1].strip()
        if url and password:
            return url, password, pump
    if url:
        return url, password, pump
    raise RuntimeError("启动 OpenCode 本地 API 服务超时。")


@contextmanager
def api_session():
    ext_url = (os.getenv("OPENCODE_SERVER_URL") or "").strip()
    if ext_url:
        ext_pwd = (os.getenv("OPENCODE_SERVER_PASSWORD") or "").strip()
        yield OpenCodeApiClient(ext_url, ext_pwd)
        return

    proc = subprocess.Popen(
        [executable(), "serve", "--hostname", "127.0.0.1", "--port", "0"],
        stdin=subprocess.DEVNULL,
        stdout=subprocess.PIPE,
        stderr=subprocess.DEVNULL,
        encoding="utf-8",
        errors="replace",
        creationflags=FLAGS,
        cwd=str(Path.home()),
    )
    pump: threading.Thread | None = None
    try:
        url, password, pump = _read_server_startup(proc, timeout=15.0)
        yield OpenCodeApiClient(url, password)
    finally:
        if proc.poll() is None:
            proc.terminate()
        try:
            proc.wait(timeout=5)
        except subprocess.TimeoutExpired:
            proc.kill()
            proc.wait(timeout=5)
        if pump is not None:
            pump.join(timeout=2.0)
        if proc.stdout is not None and (pump is None or not pump.is_alive()):
            try:
                proc.stdout.close()
            except Exception:
                pass


def parse_models_output(text: str) -> list[str]:
    models: list[str] = []
    seen: set[str] = set()
    for raw_line in text.splitlines():
        token = raw_line.strip().split()[0] if raw_line.strip() else ""
        if token and MODEL_RE.match(token) and token not in seen:
            seen.add(token)
            models.append(token)
    return models


def _paginate_data(client: OpenCodeApiClient, path: str, max_pages: int = 20) -> list[dict[str, Any]]:
    """Safely paginate OpenCode v2 endpoints (handles repeating non-null cursor.next)."""
    items: list[dict[str, Any]] = []
    seen_ids: set[str] = set()
    seen_cursors: set[str] = set()
    cursor: str | None = None
    sep = "&" if "?" in path else "?"
    for _ in range(max_pages):
        req_path = f"{path}{sep}cursor={quote(cursor, safe='')}" if cursor else path
        resp = client.get_json(req_path)
        if isinstance(resp, list):
            return [x for x in resp if isinstance(x, dict)]
        if not isinstance(resp, dict):
            break
        page_data = resp.get("data")
        if not isinstance(page_data, list) or not page_data:
            break
        added = 0
        for row in page_data:
            if not isinstance(row, dict):
                continue
            rid = str(row.get("id") or "")
            if rid:
                if rid in seen_ids:
                    continue
                seen_ids.add(rid)
            items.append(row)
            added += 1
        if added == 0:
            break
        next_cursor = ((resp.get("cursor") or {}) if isinstance(resp.get("cursor"), dict) else {}).get("next")
        if not next_cursor or not isinstance(next_cursor, str) or next_cursor in seen_cursors:
            break
        seen_cursors.add(next_cursor)
        cursor = next_cursor
    return items


def build_catalog(client: OpenCodeApiClient) -> dict[str, Any]:
    raw_projects = client.get_json("/api/project")
    if isinstance(raw_projects, dict):
        raw_projects = raw_projects.get("data") or []
    projects: list[dict[str, Any]] = []
    by_id: dict[str, dict[str, Any]] = {}
    by_dir: dict[str, dict[str, Any]] = {}

    for p in (raw_projects if isinstance(raw_projects, list) else []):
        if not isinstance(p, dict):
            continue
        pid = str(p.get("id") or "").strip()
        if not pid or (p.get("time") or {}).get("archived"):
            continue
        canonical = str(p.get("canonical") or p.get("worktree") or "").strip()
        sandboxes = [str(s) for s in (p.get("sandboxes") or []) if s]
        paths = [x for x in [canonical, *sandboxes] if x]
        if not paths:
            continue
        name = str(p.get("name") or "").strip() or path_basename(paths[0]) or paths[0]
        entry = {
            "id": pid,
            "name": name,
            "paths": paths,
            "threads": [],
            "_latest": float(((p.get("time") or {}).get("active") or (p.get("time") or {}).get("updated") or 0)),
        }
        projects.append(entry)
        by_id[pid] = entry
        for path in paths:
            by_dir[_norm(path)] = entry

    sessions = _paginate_data(client, "/api/session")
    for s in sessions:
        sid = str(s.get("id") or "").strip()
        if not sid or s.get("parentID") or (s.get("time") or {}).get("archived"):
            continue
        proj = by_id.get(str(s.get("projectID") or ""))
        if proj is None:
            loc_dir = str(((s.get("location") or {}) if isinstance(s.get("location"), dict) else {}).get("directory") or "")
            if loc_dir:
                proj = by_dir.get(_norm(loc_dir))
        if proj is None:
            continue
        updated = float(((s.get("time") or {}).get("updated") or (s.get("time") or {}).get("created") or 0))
        proj["_latest"] = max(proj["_latest"], updated)
        title = str(s.get("title") or "").strip() or "未命名会话"
        proj["threads"].append({"id": sid, "name": title, "_updated": updated})

    for p in projects:
        p["threads"].sort(key=lambda t: t["_updated"], reverse=True)
        for t in p["threads"]:
            t.pop("_updated", None)

    active = by_dir.get(_norm(os.getcwd()))
    if active is None and projects:
        active = max(projects, key=lambda p: (len(p["threads"]) > 0, p["_latest"]))
    for p in projects:
        p.pop("_latest", None)
    projects.sort(key=lambda p: (p["id"] != (active["id"] if active else ""), len(p["threads"]) == 0))
    return {"projects": projects, "activeId": active["id"] if active else None}


def convert_messages(raw_messages: list[dict[str, Any]]) -> list[dict[str, Any]]:
    ordered = sorted(
        raw_messages,
        key=lambda m: float(((m.get("time") or {}) if isinstance(m.get("time"), dict) else {}).get("created") or 0),
    )
    out: list[dict[str, Any]] = []
    for m in ordered:
        mtype = str(m.get("type") or "")
        mid = str(m.get("id") or "")
        stamp = _ts_seconds(((m.get("time") or {}) if isinstance(m.get("time"), dict) else {}).get("created"))
        if mtype == "user":
            meta = m.get("metadata") if isinstance(m.get("metadata"), dict) else {}
            text = str(m.get("text") or meta.get("displayText") or "").strip()
            if not text:
                continue
            out.append({
                "id": mid or f"oc_u_{len(out)}",
                "role": "user",
                "sender": "我",
                "content": text,
                "time": _fmt_time(stamp),
                "timestamp": stamp,
                "origin": "opencode",
            })
        elif mtype == "assistant":
            parts = m.get("content") if isinstance(m.get("content"), list) else []
            text_parts: list[str] = []
            reasoning_parts: list[str] = []
            for part in parts:
                if not isinstance(part, dict):
                    continue
                ptype = str(part.get("type") or "")
                ptext = str(part.get("text") or "")
                if ptype == "text" and ptext.strip():
                    text_parts.append(ptext)
                elif ptype == "reasoning" and ptext.strip():
                    reasoning_parts.append(ptext)
            text = "\n".join(text_parts).strip()
            if not text:
                continue
            model_info = m.get("model") if isinstance(m.get("model"), dict) else {}
            model_id = str(model_info.get("id") or "")
            prov_id = str(model_info.get("providerID") or "")
            full_model = f"{prov_id}/{model_id}" if prov_id and model_id else (model_id or "OpenCode")
            entry: dict[str, Any] = {
                "id": mid or f"oc_a_{len(out)}",
                "role": "assistant",
                "sender": "OpenCode",
                "content": text,
                "time": _fmt_time(stamp),
                "timestamp": stamp,
                "model": full_model,
                "origin": "opencode",
            }
            if reasoning_parts:
                entry["reasoning"] = "\n".join(reasoning_parts).strip()
            out.append(entry)
    return out


def _select_config_value(config_options: list[dict[str, Any]], config_id: str, wanted: str) -> bool:
    for opt in config_options:
        if not isinstance(opt, dict) or opt.get("id") != config_id:
            continue
        choices = opt.get("options") if isinstance(opt.get("options"), list) else []
        if not choices or any(isinstance(c, dict) and c.get("value") == wanted for c in choices):
            return True
    return False


class OpenCodeAdapter(HostAdapter):
    host_id = "opencode"
    display_name = "OpenCode"
    badge_label = "OpenCode"
    supports_workspaces = True
    supports_antigravity_sync = False
    supports_temperature = False
    login_hint = "opencode auth login"
    native_banner_hint = "使用本机 OpenCode 模型与历史会话，聊天使用只读 Plan 模式且不修改工作区文件。"
    provider_kind = "opencode"
    data_dir_marker = ".opencode"
    welcome_text = (
        "嘿，上线啦！👋 欢迎回到 **QQ 2008**。\n\n"
        "已连接 OpenCode。在左侧「QQ 好友」展开项目，选择会话继续聊天。"
    )

    def provider(self) -> dict[str, Any]:
        models: list[str] = []
        ready = False
        try:
            proc = subprocess.run(
                [executable(), "models"],
                capture_output=True,
                text=True,
                timeout=20,
                encoding="utf-8",
                errors="replace",
                creationflags=FLAGS,
            )
            if proc.returncode == 0:
                models = parse_models_output(proc.stdout or "")
                ready = bool(models)
                hint = f"使用本机 OpenCode 模型（{len(models)} 个可用）" if ready else "未找到 OpenCode 可用模型，请运行 opencode auth login"
            else:
                hint = (proc.stderr or proc.stdout or "OpenCode models 调用失败").strip()[:200]
        except (OSError, RuntimeError, subprocess.TimeoutExpired) as exc:
            hint = str(exc)
            ready = False

        default = models[0] if models else "auto"
        if default not in models:
            models.insert(0, default)
        return {
            "id": "opencode",
            "kind": "opencode",
            "name": "OpenCode",
            "baseUrl": "",
            "defaultModel": default,
            "models": models,
            "hasKey": ready,
            "keySource": "opencode" if ready else "none",
            "keyHint": hint,
        }

    def list_workspaces(self) -> dict[str, Any]:
        with api_session() as client:
            return build_catalog(client)

    def read_workspace(self, project_id: str, thread_id: str | None):
        with api_session() as client:
            workspace = build_catalog(client)
            project = next((p for p in workspace["projects"] if p["id"] == project_id), None)
            if not project:
                raise ValueError("OpenCode 工作区不可用，请刷新")
            if not thread_id:
                return project, None, []
            thread = next((t for t in project["threads"] if t["id"] == thread_id), None)
            if not thread:
                raise ValueError("此 OpenCode 会话不属于当前工作区或已归档")
            raw_msgs = _paginate_data(client, f"/api/session/{quote(thread_id, safe='')}/message")
            return project, thread, convert_messages(raw_msgs)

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

        with acp_session([executable(), "acp"], cwd=cwd, job=job) as (rpc, _init):
            created = rpc.call("session/new", {"cwd": str(cwd), "mcpServers": []}, timeout=30)
            session_id = str(created.get("sessionId") or "").strip()
            if not session_id:
                raise RuntimeError("OpenCode ACP 未返回 sessionId")
            config_options = created.get("configOptions") if isinstance(created.get("configOptions"), list) else []
            try:
                # Prefer read-only `plan` mode so QQ chat never mutates workspace files.
                if _select_config_value(config_options, "mode", "plan"):
                    try:
                        rpc.call(
                            "session/set_config_option",
                            {"sessionId": session_id, "configId": "mode", "value": "plan"},
                            timeout=10,
                        )
                    except RuntimeError:
                        pass
                if job.model and job.model != "auto" and _select_config_value(config_options, "model", job.model):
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
                    raise RuntimeError("OpenCode 未返回回复内容")
            finally:
                # Best-effort cleanup so temporary QQ chats do not clutter OpenCode Desktop.
                try:
                    rpc.call("session/delete", {"sessionId": session_id}, timeout=8)
                except Exception:
                    pass
