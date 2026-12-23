#!/usr/bin/env python3
"""Stdio MCP server & MCP App host for QQ 2008 Chat.

Exposes:
- Model + UI tool: `open_qq2008` (global full-page + aux_pane entrypoints)
- App-only tools: `qq_get_state`, `qq_get_conversation`, `qq_sync_antigravity`,
  `qq_scan_antigravity`, `qq_import_antigravity`, `qq_import_file`, `qq_export_backup`,
  `qq_save_project`, `qq_save_conversation`, `qq_save_profile`,
  `qq_save_settings`, `qq_test_provider`, `qq_send_message`,
  `qq_poll_job`, `qq_cancel_job`, `qq_export_conversation`
- UI resource: `ui://qq2008-chat/app.html` (MIME `text/html;profile=mcp-app`)
"""

from __future__ import annotations

import argparse
import codex_bridge
from adapters.chat_db import ChatDB
import concurrent.futures
import copy
import hashlib
import hmac
import http.server
import json
import os
import re
import secrets
import shutil
import subprocess
import sys
import threading
import time
import urllib.error
import urllib.request
import uuid
import webbrowser
from collections import Counter
from dataclasses import dataclass, field
from datetime import datetime, timezone
from pathlib import Path
from typing import Any
from urllib.parse import parse_qs, quote, urlparse

from adapters import NATIVE_BRIDGE_KINDS, NATIVE_PROVIDER_KINDS, VALID_HOST_IDS, detect_host, get_adapter

try:
    import httpx
except ImportError:  # pragma: no cover - surfaced clearly at call time
    httpx = None  # type: ignore[assignment]

SERVER_DIR = Path(__file__).resolve().parent
PLUGIN_ROOT = SERVER_DIR.parent
APP_URI = "ui://qq2008-chat/app.html"
MAX_DATA_IMAGE_LEN = 360_000
MAX_HISTORY_MESSAGES = 40
MAX_RETURNED_MESSAGES_BYTES = 550_000
MAX_IMPORT_CONTENT_BYTES = 4 * 1024 * 1024
MAX_IMPORT_FILE_BYTES = 50 * 1024 * 1024
MAX_BACKUP_INLINE_BYTES = 700_000
UUID_DIR_RE = re.compile(r"^[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}$", re.I)

MOCK_PROJECT_IDS = {"proj_friends", "proj_dev", "proj_ideas"}
MOCK_CONV_IDS = {
    "conv_nere",
    "conv_assistant",
    "conv_arch",
    "conv_python",
    "conv_frontend",
    "conv_writer",
}

QQ_CLASSIC_AVATARS = [f"qq_classic_{i:02d}" for i in range(1, 4)]
QQ_ANIMAL_AVATARS = [f"qq_animal_{i:02d}" for i in range(1, 39)]
QQ_GIRL_AVATARS = [f"qq_girl_{i:02d}" for i in range(1, 27)]
QQ_BOY_AVATARS = [f"qq_boy_{i:02d}" for i in range(1, 30)]
FRIEND_AVATAR_POOL = QQ_CLASSIC_AVATARS + QQ_ANIMAL_AVATARS + QQ_GIRL_AVATARS + QQ_BOY_AVATARS
LEGACY_AVATAR_KEYS = {
    "avatar_me",
    "avatar_friend_1",
    "avatar_friend_2",
    "avatar_friend_3",
    "avatar_friend_4",
    "avatar_friend_5",
    "avatar_friend_6",
}
PRESET_AVATARS = set(FRIEND_AVATAR_POOL) | LEGACY_AVATAR_KEYS
QQ_SHOW_PORTRAITS = [f"qqshow_{i:02d}" for i in range(1, 16)]
LEGACY_PORTRAIT_KEYS = {"portrait_peer", "portrait_me"}
PRESET_PORTRAITS = set(QQ_SHOW_PORTRAITS) | LEGACY_PORTRAIT_KEYS
ALLOWED_STATUSES = {"online", "away", "busy", "invisible"}
ALLOWED_SEND_KEYS = {"ctrl+enter", "enter"}
ALLOWED_FONT_SIZES = {"small", "normal", "large"}

CONTAINER_FOLDERS = {
    "pythoncode",
    "python_work",
    "documents",
    "desktop",
    "projects",
    "code",
    "workspace",
    "workspaces",
    "repos",
    "github",
    "work",
    "dev",
    "wxdocument",
}
SKIP_PATH_FRAGMENTS = (
    ".gemini",
    "appdata",
    "program files",
    "windows/system32",
    "anaconda",
    "scoop",
    "programdata",
    "/temp/",
    "/tmp/",
    "site-packages",
    "node_modules",
    "__pycache__",
)
GENERIC_FOLDER_NAMES = {"users", "windows", "src", "dist", "build", "docs", "tests", "out", "bin", "lib"}


def _now_iso() -> str:
    return datetime.now().strftime("%Y-%m-%d %H:%M:%S")


def _now_hhmmss() -> str:
    return datetime.now().strftime("%H:%M:%S")


def _uid(prefix: str) -> str:
    return f"{prefix}_{uuid.uuid4().hex[:10]}"


def _parse_iso_to_local(iso_str: str) -> tuple[str, str, float]:
    """Convert RFC 3339 / UTC ISO string to (YYYY-MM-DD HH:MM:SS, HH:MM:SS, epoch)."""
    if not iso_str:
        return _now_iso(), _now_hhmmss(), time.time()
    try:
        s = iso_str.strip()
        if s.endswith("Z"):
            s = s[:-1] + "+00:00"
        # Trim nanoseconds > 6 digits for Python datetime.fromisoformat compatibility
        s = re.sub(r"(\.\d{6})\d+", r"\1", s)
        dt = datetime.fromisoformat(s)
        if dt.tzinfo is None:
            dt = dt.replace(tzinfo=timezone.utc)
        local_dt = dt.astimezone()
        return local_dt.strftime("%Y-%m-%d %H:%M:%S"), local_dt.strftime("%H:%M:%S"), dt.timestamp()
    except Exception:
        return _now_iso(), _now_hhmmss(), time.time()


def _deterministic_avatar(seed: str) -> str:
    digest = hashlib.sha256(seed.encode("utf-8")).digest()
    return FRIEND_AVATAR_POOL[int.from_bytes(digest[:4], "big") % len(FRIEND_AVATAR_POOL)]


def _deterministic_portrait(seed: str) -> str:
    digest = hashlib.sha256(f"show:{seed}".encode("utf-8")).digest()
    return QQ_SHOW_PORTRAITS[int.from_bytes(digest[:4], "big") % len(QQ_SHOW_PORTRAITS)]


def _mask_key(api_key: str) -> str:
    k = api_key.strip()
    if not k:
        return ""
    if len(k) <= 8:
        return "*" * len(k)
    return f"{k[:4]}...{k[-4:]}"


def _scrub_secret(text: str, secret: str) -> str:
    if not text:
        return text
    out = text
    if secret and len(secret) >= 6:
        out = out.replace(secret, "***")
    out = re.sub(r"(key=)[^&\s\"']+", r"\1***", out)
    out = re.sub(r"(Bearer\s+)[A-Za-z0-9._\-]+", r"\1***", out)
    return out


def _normalize_gemini_model(model: str) -> str:
    m = model.strip()
    if m.startswith("models/"):
        m = m[len("models/") :]
    return m or "gemini-2.5-flash"


def _is_localhost_url(url: str) -> bool:
    try:
        host = (urlparse(url).hostname or "").lower()
        return host in ("localhost", "127.0.0.1", "::1")
    except Exception:
        return False


def _sanitize_image_ref(value: Any, allowed_presets: set[str], fallback: str) -> str:
    if not isinstance(value, str):
        return fallback
    s = value.strip()
    if s in allowed_presets:
        return s
    if s.startswith(("data:image/webp;base64,", "data:image/png;base64,", "data:image/jpeg;base64,")):
        if len(s) <= MAX_DATA_IMAGE_LEN:
            return s
    return fallback


def _normalize_models_list(raw: Any, fallback: list[str]) -> list[str]:
    if isinstance(raw, list):
        items = [str(x).strip() for x in raw if str(x).strip()]
    elif isinstance(raw, str):
        items = [part.strip() for part in re.split(r"[\r\n,]+", raw) if part.strip()]
    else:
        return list(fallback)
    deduped: list[str] = []
    seen: set[str] = set()
    for item in items:
        if item not in seen:
            seen.add(item)
            deduped.append(item)
    return deduped or list(fallback)


def _clean_preview(text: str, limit: int = 80) -> str:
    s = re.sub(r"\s+", " ", str(text or "")).strip()
    return s[:limit]


def _default_agy_models() -> list[str]:
    return [
        "gemini-helium-high",
        "gemini-helium-xhigh",
        "gemini-helium-medium",
        "gemini-helium-low",
        "gemini-4-hydrogen-high",
        "gemini-4-hydrogen-xhigh",
        "gemini-4-hydrogen-medium",
        "gemini-4-hydrogen-low",
        "gemini-4-neon-high",
        "gemini-4-neon-xhigh",
        "gemini-4-neon-medium",
        "gemini-4-neon-low",
        "gemini-4-carbon-high",
        "gemini-4-carbon-medium",
        "gemini-4-carbon-low",
        "gemini-pro-orchestrator-neon",
        "gemini-pro-orchestrator",
        "claude-sonnet-5-5-high",
        "claude-sonnet-5-5-medium",
        "claude-sonnet-5-5-low",
        "claude-opus-5-5-high",
        "claude-opus-5-5-medium",
        "claude-opus-5-5-low",
    ]


def _default_antigravity_provider(models: list[str] | None = None) -> dict[str, Any]:
    ms = list(models) if models else _default_agy_models()
    default_m = "gemini-helium-high" if "gemini-helium-high" in ms else ms[0]
    return {
        "id": "antigravity",
        "name": "Antigravity 原生模型",
        "kind": "antigravity",
        "baseUrl": "antigravity://local",
        "models": ms,
        "defaultModel": default_m,
    }


def _find_agy_exe() -> str | None:
    candidates: list[str | None] = [
        os.environ.get("QQ2008_AGY_BIN"),
        shutil.which("agy"),
    ]
    local_app = os.environ.get("LOCALAPPDATA") or ""
    if local_app:
        candidates.append(str(Path(local_app) / "agy" / "bin" / "agy.exe"))
    candidates.extend([
        str(Path.home() / "AppData" / "Local" / "agy" / "bin" / "agy.exe"),
        str(Path.home() / ".local" / "bin" / "agy"),
    ])
    for c in candidates:
        if c and Path(c).is_file():
            return str(Path(c))
    return None


def _clean_agy_env() -> dict[str, str]:
    env = dict(os.environ)
    env["PYTHONUTF8"] = "1"
    env["NO_COLOR"] = "1"
    for k in ("ANTIGRAVITY_CONVERSATION_ID", "ANTIGRAVITY_ROOT_CONVERSATION_ID", "ANTIGRAVITY_TRAJECTORY_ID"):
        env.pop(k, None)
    return env


def _parse_agy_models_output(text: str) -> list[str]:
    slugs: list[str] = []
    seen: set[str] = set()
    for raw_line in text.splitlines():
        line = raw_line.strip()
        if not line or line.lower().startswith(("fetching ", "available ", "error", "warning")):
            continue
        token = re.split(r"\s+", line, maxsplit=1)[0].strip()
        if re.match(r"^[A-Za-z0-9][A-Za-z0-9._\-]{2,}$", token) and token not in seen:
            seen.add(token)
            slugs.append(token)
    return slugs


_AGY_PROBE_LOCK = threading.Lock()
_AGY_PROBE_CACHE: dict[str, Any] = {"ts": 0.0, "data": None}


def _probe_agy_status(force_refresh: bool = False) -> dict[str, Any]:
    now = time.time()
    with _AGY_PROBE_LOCK:
        cached = _AGY_PROBE_CACHE["data"]
        if not force_refresh and cached is not None and (now - float(_AGY_PROBE_CACHE["ts"])) < 60.0:
            return copy.deepcopy(cached)

    exe = _find_agy_exe()
    if not exe:
        data: dict[str, Any] = {
            "installed": False,
            "exe": "",
            "loggedIn": False,
            "accountHint": "",
            "models": [],
            "error": "未检测到官方 Antigravity CLI (agy)。",
        }
        with _AGY_PROBE_LOCK:
            _AGY_PROBE_CACHE["ts"] = now
            _AGY_PROBE_CACHE["data"] = copy.deepcopy(data)
        return data

    env = _clean_agy_env()
    create_flags = getattr(subprocess, "CREATE_NO_WINDOW", 0)
    logged_in = False
    account_hint = ""
    err_msg = ""
    try:
        r_login = subprocess.run(
            [exe, "login", "--status"],
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="replace",
            env=env,
            timeout=8,
            creationflags=create_flags,
        )
        logged_in = r_login.returncode == 0
        out_txt = (r_login.stdout or "").strip()
        err_txt = (r_login.stderr or "").strip()
        if logged_in:
            account_hint = out_txt or "已复用 Antigravity 原生账号"
        else:
            err_msg = err_txt or out_txt or "尚未登录 agy，请运行 agy login 完成一次浏览器授权。"
    except Exception as exc:
        err_msg = f"检测 agy 登录态失败: {exc}"

    models: list[str] = []
    if logged_in:
        try:
            r_models = subprocess.run(
                [exe, "models"],
                capture_output=True,
                text=True,
                encoding="utf-8",
                errors="replace",
                env=env,
                timeout=12,
                creationflags=create_flags,
            )
            if r_models.returncode == 0:
                models = _parse_agy_models_output(r_models.stdout or "")
        except Exception:
            models = []

    data = {
        "installed": True,
        "exe": exe,
        "loggedIn": logged_in,
        "accountHint": account_hint,
        "models": models,
        "error": err_msg,
    }
    with _AGY_PROBE_LOCK:
        _AGY_PROBE_CACHE["ts"] = now
        _AGY_PROBE_CACHE["data"] = copy.deepcopy(data)
    return data


def _default_providers() -> list[dict[str, Any]]:
    return [
        _default_antigravity_provider(),
        {
            "id": "gemini",
            "name": "Google Gemini",
            "kind": "gemini",
            "baseUrl": "https://generativelanguage.googleapis.com/v1beta",
            "models": [
                "gemini-2.5-flash",
                "gemini-2.5-pro",
                "gemini-2.0-flash",
                "gemini-3-flash-preview",
                "gemini-3.1-pro-preview",
            ],
            "defaultModel": "gemini-2.5-flash",
        },
        {
            "id": "openai",
            "name": "OpenAI",
            "kind": "openai",
            "baseUrl": "https://api.openai.com/v1",
            "models": [
                "gpt-4.1",
                "gpt-4.1-mini",
                "gpt-4o",
                "o4-mini",
            ],
            "defaultModel": "gpt-4.1-mini",
        },
        {
            "id": "deepseek",
            "name": "DeepSeek",
            "kind": "openai",
            "baseUrl": "https://api.deepseek.com/v1",
            "models": [
                "deepseek-chat",
                "deepseek-reasoner",
            ],
            "defaultModel": "deepseek-chat",
        },
        {
            "id": "custom",
            "name": "自定义兼容接口",
            "kind": "openai",
            "baseUrl": "http://127.0.0.1:11434/v1",
            "models": [
                "qwen2.5:7b",
                "llama3.1",
            ],
            "defaultModel": "qwen2.5:7b",
        },
    ]


def _default_state() -> dict[str, Any]:
    now_iso = _now_iso()
    return {
        "version": 2,
        "lastAntigravitySync": None,
        "profile": {
            "nickname": "飞翔",
            "status": "online",
            "signature": "2008 的夏天，一切都刚刚好",
            "avatar": "qq_classic_01",
            "myPortrait": "qqshow_12",
            "peerPortrait": "qqshow_11",
            "qqNumber": "20080808",
        },
        "settings": {
            "activeProviderId": "antigravity",
            "antigravityDefaultMigrated": True,
            "qqShowMigrated": True,
            "qqShowUser15Migrated": True,
            "sendKey": "ctrl+enter",
            "fontSize": "normal",
            "soundEnabled": False,
            "demoMode": False,
            "providers": _default_providers(),
        },
        "projects": [
            {"id": "proj_friends", "name": "我的好友", "expanded": True, "source": "local", "customName": False},
            {"id": "proj_dev", "name": "开发项目", "expanded": True, "source": "local", "customName": False},
            {"id": "proj_ideas", "name": "日常与灵感", "expanded": True, "source": "local", "customName": False},
        ],
        "conversations": [
            {
                "id": "conv_nere",
                "projectId": "proj_friends",
                "name": "nere",
                "signature": "恶魔乃人生至高准则",
                "avatar": "qq_boy_03",
                "peerPortrait": "qqshow_11",
                "vip": True,
                "pinned": True,
                "systemPrompt": "你是一个聪明、幽默又靠谱的 AI 好友，名字叫 nere。回复清晰简洁，偶尔带一点 2008 年 QQ 聊天的亲切氛围，但绝不影响技术准确性。",
                "providerId": "antigravity",
                "model": "gemini-helium-high",
                "temperature": 0.7,
                "multiTurn": True,
                "updatedAt": now_iso,
                "source": "local",
                "messageCount": 1,
                "lastMessagePreview": "嘿，上线啦！欢迎回到 QQ 2008。",
                "totalTokens": 0,
                "customAvatar": False,
                "customName": False,
            },
            {
                "id": "conv_assistant",
                "projectId": "proj_friends",
                "name": "全能小助手",
                "signature": "随时在线，有问题直接敲我",
                "avatar": "qq_girl_04",
                "peerPortrait": "qqshow_02",
                "vip": False,
                "pinned": False,
                "systemPrompt": "你是全能 AI 小助手，回答条理清晰、友善实用，擅长总结、规划、翻译与答疑。",
                "providerId": "antigravity",
                "model": "gemini-helium-high",
                "temperature": 0.7,
                "multiTurn": True,
                "updatedAt": now_iso,
                "source": "local",
                "messageCount": 1,
                "lastMessagePreview": "嗨！有什么我可以帮你的吗？",
                "totalTokens": 0,
                "customAvatar": False,
                "customName": False,
            },
            {
                "id": "conv_arch",
                "projectId": "proj_friends",
                "name": "代码架构师",
                "signature": "专注全栈重构与性能调优",
                "avatar": "qq_animal_03",
                "peerPortrait": "qqshow_04",
                "vip": False,
                "pinned": True,
                "systemPrompt": "你是一位经验丰富的系统架构师，擅长分析复杂代码结构、给出可落地的重构方案与性能瓶颈定位，回答注重工程权衡和代码示例。",
                "providerId": "antigravity",
                "model": "gemini-4-neon-high",
                "temperature": 0.2,
                "multiTurn": True,
                "updatedAt": now_iso,
                "source": "local",
                "messageCount": 0,
                "lastMessagePreview": "",
                "totalTokens": 0,
                "customAvatar": False,
                "customName": False,
            },
            {
                "id": "conv_python",
                "projectId": "proj_dev",
                "name": "Python 调优",
                "signature": "Async / API / 脚本自动化",
                "avatar": "qq_animal_09",
                "peerPortrait": "qqshow_14",
                "vip": False,
                "pinned": False,
                "systemPrompt": "你是 Python 工程与性能优化专家，精通 asyncio、httpx、类型注解、Windows 环境脚本与调试技巧。回答直接给出高质量可运行代码。",
                "providerId": "antigravity",
                "model": "gemini-helium-high",
                "temperature": 0.2,
                "multiTurn": True,
                "updatedAt": now_iso,
                "source": "local",
                "messageCount": 0,
                "lastMessagePreview": "",
                "totalTokens": 0,
                "customAvatar": False,
                "customName": False,
            },
            {
                "id": "conv_frontend",
                "projectId": "proj_dev",
                "name": "前端像素眼",
                "signature": "1:1 复刻每一个像素细节",
                "avatar": "qq_animal_10",
                "peerPortrait": "qqshow_01",
                "vip": False,
                "pinned": False,
                "systemPrompt": "你是资深前端与 UI 还原专家，擅长 CSS 细节、交互动效、TypeScript 工程化与跨分辨率适配。",
                "providerId": "antigravity",
                "model": "gemini-helium-high",
                "temperature": 0.4,
                "multiTurn": True,
                "updatedAt": now_iso,
                "source": "local",
                "messageCount": 0,
                "lastMessagePreview": "",
                "totalTokens": 0,
                "customAvatar": False,
                "customName": False,
            },
            {
                "id": "conv_writer",
                "projectId": "proj_ideas",
                "name": "写作搭子",
                "signature": "润色文案与创意头脑风暴",
                "avatar": "qq_animal_02",
                "peerPortrait": "qqshow_06",
                "vip": False,
                "pinned": False,
                "systemPrompt": "你是富有创造力的中文写作与头脑风暴搭档，擅长润色表达、拓展灵感和起草各类文案。",
                "providerId": "antigravity",
                "model": "gemini-helium-high",
                "temperature": 1.0,
                "multiTurn": True,
                "updatedAt": now_iso,
                "source": "local",
                "messageCount": 0,
                "lastMessagePreview": "",
                "totalTokens": 0,
                "customAvatar": False,
                "customName": False,
            },
        ],
    }


def _default_seed_messages() -> dict[str, list[dict[str, Any]]]:
    now_hms = _now_hhmmss()
    now_ts = time.time()
    return {
        "conv_nere": [
            {
                "id": _uid("msg"),
                "role": "assistant",
                "sender": "nere",
                "content": "嘿，上线啦！👋 欢迎回到 **QQ 2008**。\n\n左侧每个分组就是一个 **Project**，每个好友就是一次独立对话。\n点击左侧竖排栏里的「同步 Antigravity」即可导入你现有的 Antigravity 项目和历史对话；也可以在「系统设置」填入 API Key 直接聊天。",
                "time": now_hms,
                "timestamp": now_ts,
                "model": "系统欢迎",
                "providerId": "",
                "origin": "qq_local",
            }
        ],
        "conv_assistant": [
            {
                "id": _uid("msg"),
                "role": "assistant",
                "sender": "全能小助手",
                "content": "嗨！有什么我可以帮你的吗？直接敲字发送，或者用中间分割栏切换模型与温度吧~",
                "time": now_hms,
                "timestamp": now_ts,
                "model": "系统欢迎",
                "providerId": "",
                "origin": "qq_local",
            }
        ],
    }


def _env_fallback_key(provider_id: str) -> str:
    if provider_id == "gemini":
        return (os.environ.get("GEMINI_API_KEY") or os.environ.get("GOOGLE_API_KEY") or "").strip()
    if provider_id == "openai":
        return (os.environ.get("OPENAI_API_KEY") or "").strip()
    if provider_id == "deepseek":
        return (os.environ.get("DEEPSEEK_API_KEY") or "").strip()
    return ""


def _antigravity_brain_dir() -> Path:
    return Path.home() / ".gemini" / "antigravity" / "brain"


def _ls_env() -> tuple[str, str]:
    return (
        (os.environ.get("ANTIGRAVITY_LS_ADDRESS") or "").strip(),
        (os.environ.get("ANTIGRAVITY_CSRF_TOKEN") or "").strip(),
    )


def _antigravity_rpc(method: str, body: dict[str, Any], timeout: float = 12.0) -> dict[str, Any]:
    addr, csrf = _ls_env()
    if not addr or not csrf:
        raise RuntimeError("未检测到 ANTIGRAVITY_LS_ADDRESS 或 ANTIGRAVITY_CSRF_TOKEN。")
    url = f"http://{addr}/product.v1.ConversationService/{method}"
    req = urllib.request.Request(
        url,
        data=json.dumps(body, ensure_ascii=False).encode("utf-8"),
        headers={
            "Content-Type": "application/json",
            "Connect-Protocol-Version": "1",
            "x-antigravity-csrf-token": csrf,
        },
        method="POST",
    )
    with urllib.request.urlopen(req, timeout=timeout) as resp:
        return json.loads(resp.read().decode("utf-8"))


def fetch_antigravity_conversations(include_archived: bool = False) -> list[dict[str, Any]]:
    all_convs: list[dict[str, Any]] = []
    token = ""
    for _ in range(20):
        body: dict[str, Any] = {"pageSize": 100, "includeArchived": bool(include_archived)}
        if token:
            body["pageToken"] = token
        data = _antigravity_rpc("ListConversations", body)
        batch = data.get("conversations") or []
        if isinstance(batch, list):
            all_convs.extend([c for c in batch if isinstance(c, dict) and c.get("id")])
        token = str(data.get("nextPageToken") or "").strip()
        if not token:
            break
    return all_convs


def _peek_unindexed_brain_dir(conv_dir: Path) -> tuple[bool, dict[str, Any] | None, list[str]]:
    """Fast check on a brain/<uuid> dir: reads only first ~20 lines of transcript.jsonl.

    Returns (is_top_level_user_chat, synthesized_raw_conv_or_none, path_hints).
    """
    tx = conv_dir / ".system_generated" / "logs" / "transcript.jsonl"
    if not tx.is_file():
        return False, None, []
    try:
        st = tx.stat()
        mtime_iso = datetime.fromtimestamp(st.st_mtime, tz=timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
        lines: list[str] = []
        with tx.open("r", encoding="utf-8", errors="replace") as fh:
            for _ in range(20):
                line = fh.readline()
                if not line:
                    break
                lines.append(line)
    except Exception:
        return False, None, []

    first_user_obj: dict[str, Any] | None = None
    paths: list[str] = []
    for line in lines:
        if not line.strip():
            continue
        try:
            obj = json.loads(line)
        except Exception:
            continue
        for tc in (obj.get("tool_calls") or []):
            args = tc.get("args")
            if isinstance(args, dict):
                for v in args.values():
                    if isinstance(v, str):
                        sv = v
                        if sv.startswith('"') and sv.endswith('"'):
                            try:
                                dec = json.loads(sv)
                                if isinstance(dec, str):
                                    sv = dec
                            except Exception:
                                pass
                        _extract_paths_from_text(sv, paths)
        if first_user_obj is None and obj.get("type") == "USER_INPUT":
            first_user_obj = obj

    if not first_user_obj:
        return False, None, []
    raw_content = str(first_user_obj.get("content") or "")
    if first_user_obj.get("source") != "USER_EXPLICIT" or "<USER_REQUEST>" not in raw_content:
        return False, None, []

    cleaned = _extract_user_text(raw_content)
    _extract_paths_from_text(cleaned, paths)
    first_line = next((ln.strip() for ln in cleaned.splitlines() if ln.strip()), "")
    title = (first_line[:36] if first_line else conv_dir.name[:8])
    summary = _clean_preview(cleaned, 100)
    created_at = str(first_user_obj.get("created_at") or mtime_iso)
    raw = {
        "id": conv_dir.name,
        "metadata": {
            "createTime": created_at,
            "projectId": "outside-of-project",
            "rootConversationId": conv_dir.name,
        },
        "annotations": {"title": title},
        "state": {
            "summary": summary,
            "runState": "RUN_STATE_IDLE",
            "updateTime": mtime_iso,
        },
    }
    return True, raw, paths


def _parse_chatgpt_export(data: Any, user_nick: str) -> list[dict[str, Any]]:
    if not isinstance(data, list):
        return []
    imported: list[dict[str, Any]] = []
    for item in data:
        if not isinstance(item, dict) or not isinstance(item.get("mapping"), dict):
            continue
        mapping = item["mapping"]
        title = str(item.get("title") or "").strip()[:40] or "ChatGPT 对话"
        nodes_ordered: list[dict[str, Any]] = []
        cur_id = item.get("current_node")
        if cur_id and cur_id in mapping:
            seen: set[str] = set()
            chain: list[dict[str, Any]] = []
            while cur_id and cur_id in mapping and cur_id not in seen:
                seen.add(cur_id)
                node = mapping[cur_id]
                if isinstance(node, dict):
                    chain.append(node)
                    cur_id = node.get("parent")
                else:
                    break
            nodes_ordered = list(reversed(chain))
        else:
            nodes_ordered = [
                n for n in mapping.values() if isinstance(n, dict) and isinstance(n.get("message"), dict)
            ]
            nodes_ordered.sort(key=lambda n: float((n.get("message") or {}).get("create_time") or 0.0))

        msgs: list[dict[str, Any]] = []
        for n in nodes_ordered:
            msg = n.get("message")
            if not isinstance(msg, dict):
                continue
            author = msg.get("author") or {}
            role = str(author.get("role") or "")
            if role not in ("user", "assistant"):
                continue
            content_obj = msg.get("content") or {}
            parts = content_obj.get("parts") if isinstance(content_obj, dict) else None
            text_chunks: list[str] = []
            if isinstance(parts, list):
                for part in parts:
                    if isinstance(part, str) and part.strip():
                        text_chunks.append(part)
                    elif isinstance(part, dict) and isinstance(part.get("text"), str):
                        text_chunks.append(part["text"])
            elif isinstance(content_obj, dict) and isinstance(content_obj.get("text"), str):
                text_chunks.append(content_obj["text"])
            full_text = "\n".join(text_chunks).strip()
            if not full_text:
                continue
            ct = msg.get("create_time")
            if isinstance(ct, (int, float)) and ct > 0:
                dt = datetime.fromtimestamp(float(ct), tz=timezone.utc).astimezone()
                hms = dt.strftime("%H:%M:%S")
                ts = float(ct)
            else:
                hms = _now_hhmmss()
                ts = time.time()
            meta = msg.get("metadata") if isinstance(msg.get("metadata"), dict) else {}
            model_slug = str(meta.get("model_slug") or "") if role == "assistant" else ""
            msgs.append(
                {
                    "id": _uid("imp"),
                    "role": role,
                    "sender": user_nick if role == "user" else title,
                    "content": full_text,
                    "time": hms,
                    "timestamp": ts,
                    "model": model_slug,
                    "providerId": "openai" if role == "assistant" else "",
                    "origin": "qq_local",
                }
            )
        if not msgs:
            continue
        upd_raw = item.get("update_time") or item.get("create_time")
        if isinstance(upd_raw, (int, float)) and upd_raw > 0:
            upd_iso = datetime.fromtimestamp(float(upd_raw), tz=timezone.utc).astimezone().strftime("%Y-%m-%d %H:%M:%S")
        else:
            upd_iso = _now_iso()
        imported.append(
            {
                "name": title,
                "signature": _clean_preview(msgs[0]["content"], 80) or "ChatGPT 导入对话",
                "updatedAt": upd_iso,
                "messages": msgs,
            }
        )
    return imported


def _parse_generic_json_chats(data: Any, fallback_name: str, user_nick: str) -> list[dict[str, Any]]:
    def _coerce_msgs(raw_list: list[Any], friend_name: str) -> list[dict[str, Any]]:
        out: list[dict[str, Any]] = []
        for m in raw_list:
            if not isinstance(m, dict):
                continue
            role = str(m.get("role") or "assistant").strip().lower()
            if role == "model":
                role = "assistant"
            if role not in ("user", "assistant", "system"):
                role = "assistant"
            content = m.get("content")
            if isinstance(content, list):
                content = "\n".join(str(x.get("text") if isinstance(x, dict) else x) for x in content)
            text = str(content or m.get("text") or "").strip()
            if not text:
                continue
            sender = str(m.get("sender") or (user_nick if role == "user" else friend_name)).strip()
            msg_obj: dict[str, Any] = {
                "id": _uid("imp"),
                "role": "assistant" if role == "system" else role,
                "sender": sender,
                "content": text,
                "time": str(m.get("time") or _now_hhmmss()),
                "timestamp": float(m.get("timestamp") or time.time()),
                "model": str(m.get("model") or ""),
                "providerId": str(m.get("providerId") or ""),
                "origin": "qq_local",
            }
            if m.get("reasoning"):
                msg_obj["reasoning"] = str(m["reasoning"])
            if isinstance(m.get("usage"), dict):
                msg_obj["usage"] = m["usage"]
            out.append(msg_obj)
        return out

    if isinstance(data, dict) and isinstance(data.get("messages"), list):
        name = str(data.get("name") or data.get("title") or fallback_name).strip()[:40] or "导入对话"
        msgs = _coerce_msgs(data["messages"], name)
        if not msgs:
            return []
        return [{
            "name": name,
            "signature": str(data.get("signature") or _clean_preview(msgs[0]["content"], 80)).strip()[:120],
            "updatedAt": str(data.get("updatedAt") or _now_iso()),
            "messages": msgs,
        }]

    if isinstance(data, list) and data:
        if all(isinstance(x, dict) and "messages" in x for x in data):
            out_convs: list[dict[str, Any]] = []
            for idx, item in enumerate(data):
                name = str(item.get("name") or item.get("title") or f"{fallback_name} {idx + 1}").strip()[:40]
                msgs = _coerce_msgs(list(item.get("messages") or []), name)
                if msgs:
                    out_convs.append({
                        "name": name,
                        "signature": str(item.get("signature") or _clean_preview(msgs[0]["content"], 80)).strip()[:120],
                        "updatedAt": str(item.get("updatedAt") or _now_iso()),
                        "messages": msgs,
                    })
            return out_convs
        if any(isinstance(x, dict) and ("role" in x or "content" in x or "text" in x) for x in data):
            msgs = _coerce_msgs(data, fallback_name)
            if msgs:
                return [{
                    "name": fallback_name[:40] or "导入对话",
                    "signature": _clean_preview(msgs[0]["content"], 80) or "JSON 导入对话",
                    "updatedAt": _now_iso(),
                    "messages": msgs,
                }]
    return []


def _parse_markdown_chat(text: str, fallback_name: str, user_nick: str) -> dict[str, Any]:
    src = text.replace("\r\n", "\n").strip()
    if not src:
        raise ValueError("文件内容为空。")

    # Format A: QQ 2008 exported Markdown (`# 与 <name> 的聊天记录` + `### <sender>  HH:MM:SS \`model\``)
    title_match = re.search(r"^#\s+与\s+(.+?)\s+的聊天记录\s*$", src, re.M)
    if title_match:
        friend_name = title_match.group(1).strip()[:40] or fallback_name
        sig_match = re.search(r"^-\s*\*\*签名\*\*:\s*(.*)$", src, re.M)
        signature = sig_match.group(1).strip()[:120] if sig_match else "Markdown 导入对话"
        body = src.split("\n---\n", 1)[1] if "\n---\n" in src else src
        sections = re.split(r"(?m)^###\s+", body)
        msgs: list[dict[str, Any]] = []
        for sec in sections[1:]:
            lines = sec.split("\n", 1)
            header = lines[0].strip()
            rest = lines[1].strip() if len(lines) > 1 else ""
            hm = re.match(r"^(.+?)\s+(\d{2}:\d{2}:\d{2})(?:\s+`([^`]+)`)?\s*$", header)
            if hm:
                sender = hm.group(1).strip()
                hms = hm.group(2)
                model = (hm.group(3) or "").strip()
            else:
                sender = header or friend_name
                hms = _now_hhmmss()
                model = ""
            reasoning = ""
            rm = re.match(r"^>\s*思考过程：([^\n]*)\n*", rest)
            if rm:
                reasoning = rm.group(1).strip()
                rest = rest[rm.end() :].strip()
            if not rest:
                continue
            is_user = (sender == user_nick) or (not model and sender != friend_name and sender != "系统提示")
            m_obj: dict[str, Any] = {
                "id": _uid("imp"),
                "role": "user" if is_user else "assistant",
                "sender": sender,
                "content": rest,
                "time": hms,
                "timestamp": time.time(),
                "model": model,
                "providerId": "",
                "origin": "qq_local",
            }
            if reasoning:
                m_obj["reasoning"] = reasoning
            msgs.append(m_obj)
        if msgs:
            return {"name": friend_name, "signature": signature, "updatedAt": _now_iso(), "messages": msgs}

    # Format B: Generic role-delimited Markdown (`### User` / `### Assistant` / `User:` / `我:` / `AI:`)
    role_re = re.compile(
        r"(?im)^(?:###?\s*)?(user|assistant|human|ai|我|用户|助手)\s*[:：]?\s*$"
    )
    matches = list(role_re.finditer(src))
    if len(matches) >= 2:
        msgs = []
        for idx, m in enumerate(matches):
            lbl = m.group(1).strip().lower()
            start = m.end()
            end = matches[idx + 1].start() if idx + 1 < len(matches) else len(src)
            content = src[start:end].strip()
            if not content:
                continue
            is_user = lbl in ("user", "human", "我", "用户")
            msgs.append({
                "id": _uid("imp"),
                "role": "user" if is_user else "assistant",
                "sender": user_nick if is_user else fallback_name,
                "content": content,
                "time": _now_hhmmss(),
                "timestamp": time.time(),
                "model": "",
                "providerId": "",
                "origin": "qq_local",
            })
        if msgs:
            return {
                "name": fallback_name[:40] or "导入对话",
                "signature": _clean_preview(msgs[0]["content"], 80) or "Markdown 导入对话",
                "updatedAt": _now_iso(),
                "messages": msgs,
            }

    # Format C: Plain Markdown / note fallback
    return {
        "name": fallback_name[:40] or "导入文本",
        "signature": _clean_preview(src, 80) or "文本导入记录",
        "updatedAt": _now_iso(),
        "messages": [
            {
                "id": _uid("imp"),
                "role": "assistant",
                "sender": fallback_name[:40] or "导入文本",
                "content": src,
                "time": _now_hhmmss(),
                "timestamp": time.time(),
                "model": "文本导入",
                "providerId": "",
                "origin": "qq_local",
            }
        ],
    }


def _extract_user_text(raw: str) -> str:
    m = re.search(r"<USER_REQUEST>\s*([\s\S]*?)\s*</USER_REQUEST>", raw)
    text = m.group(1).strip() if m else raw.strip()
    text = re.sub(r"<ADDITIONAL_METADATA>[\s\S]*$", "", text).strip()
    text = re.sub(r"<USER_SETTINGS_CHANGE>[\s\S]*$", "", text).strip()
    return text


def _extract_paths_from_text(text: str, out: list[str]) -> None:
    if not text:
        return
    cleaned = text.replace("file:///", "")
    for pm in re.finditer(r"(?<![A-Za-z0-9_])([C-Zc-z]:[/\\][^\r\n\"'`<>|*?\[\]{}]+)", cleaned):
        out.append(pm.group(1))


def _infer_folder_name_from_paths(paths: list[str]) -> list[tuple[str, int]]:
    cnt: Counter[str] = Counter()
    for p in paths:
        norm = p.replace("\\", "/")
        low = norm.lower()
        if any(frag in low for frag in SKIP_PATH_FRAGMENTS):
            continue
        segs = [s for s in norm.split("/") if s]
        if len(segs) < 2:
            continue

        def _valid_folder(name: str) -> bool:
            if not name or len(name) > 36:
                return False
            if name.startswith(".") or name != name.strip():
                return False
            if re.search(r"[\r\n\t\"'<>|*?\[\]{}();:,]", name):
                return False
            if "  " in name:
                return False
            # Reject likely filenames with extensions
            if re.search(r"\.[A-Za-z0-9]{1,8}$", name):
                return False
            return True

        s1 = re.sub(r"[),;:\]]+$", "", segs[1]).strip()
        s2 = re.sub(r"[),;:\]]+$", "", segs[2]).strip() if len(segs) >= 3 else ""

        if s1.lower() == "users" and len(segs) >= 4:
            su = re.sub(r"[),;:\]]+$", "", segs[3]).strip()
            if su.lower() in CONTAINER_FOLDERS and len(segs) >= 5:
                cand = re.sub(r"[),;:\]]+$", "", segs[4]).strip()
                if _valid_folder(cand):
                    cnt[cand] += 2
            elif _valid_folder(su) and su.lower() not in GENERIC_FOLDER_NAMES:
                cnt[su] += 1
        elif s1.lower() in CONTAINER_FOLDERS and s2:
            if _valid_folder(s2):
                cnt[s2] += 3
        elif _valid_folder(s1) and s1.lower() not in GENERIC_FOLDER_NAMES:
            cnt[s1] += 1
    return cnt.most_common(5)


def parse_antigravity_transcript(
    antigravity_id: str,
    user_nickname: str,
    friend_name: str,
) -> tuple[list[dict[str, Any]], list[str], float]:
    """Parse transcript.jsonl (+ transcript_full.jsonl for truncated fields).

    Returns (messages, extracted_paths, mtime).
    """
    logs_dir = _antigravity_brain_dir() / antigravity_id / ".system_generated" / "logs"
    tx = logs_dir / "transcript.jsonl"
    tx_full = logs_dir / "transcript_full.jsonl"
    if not tx.is_file():
        return [], [], 0.0

    mtime = tx.stat().st_mtime
    lines = tx.read_text(encoding="utf-8", errors="replace").splitlines()
    full_lines: list[str] | None = None

    def _get_full_field(idx: int, field_name: str, fallback: str) -> str:
        nonlocal full_lines
        if not tx_full.is_file():
            return fallback
        if full_lines is None:
            try:
                full_lines = tx_full.read_text(encoding="utf-8", errors="replace").splitlines()
            except Exception:
                full_lines = []
        if idx < len(full_lines):
            try:
                full_obj = json.loads(full_lines[idx])
                val = full_obj.get(field_name)
                if isinstance(val, str):
                    return val
            except Exception:
                pass
        return fallback

    msgs: list[dict[str, Any]] = []
    paths_found: list[str] = []

    for idx, line in enumerate(lines):
        if not line.strip():
            continue
        try:
            obj = json.loads(line)
        except Exception:
            continue

        # Collect workspace path hints from tool call args
        for tc in (obj.get("tool_calls") or []):
            args = tc.get("args")
            if not isinstance(args, dict):
                continue
            for v in args.values():
                if not isinstance(v, str):
                    continue
                sv = v
                if sv.startswith('"') and sv.endswith('"'):
                    try:
                        decoded = json.loads(sv)
                        if isinstance(decoded, str):
                            sv = decoded
                    except Exception:
                        pass
                _extract_paths_from_text(sv, paths_found)

        src = obj.get("source")
        typ = obj.get("type")
        trunc = obj.get("truncated_fields") or []
        created_at = str(obj.get("created_at") or "")
        _, hms, epoch = _parse_iso_to_local(created_at)

        if src == "USER_EXPLICIT" and typ == "USER_INPUT":
            raw_content = str(obj.get("content") or "")
            if "content" in trunc:
                raw_content = _get_full_field(idx, "content", raw_content)
            cleaned = _extract_user_text(raw_content)
            if cleaned:
                _extract_paths_from_text(cleaned, paths_found)
                step_idx = obj.get("step_index", idx)
                msgs.append(
                    {
                        "id": f"agy_{antigravity_id[:8]}_{step_idx}",
                        "role": "user",
                        "sender": user_nickname,
                        "content": cleaned,
                        "time": hms,
                        "timestamp": epoch,
                        "model": "",
                        "providerId": "",
                        "origin": "antigravity",
                    }
                )
        elif src == "MODEL" and typ == "PLANNER_RESPONSE" and obj.get("content"):
            raw_content = str(obj.get("content") or "")
            if "content" in trunc:
                raw_content = _get_full_field(idx, "content", raw_content)
            cleaned = raw_content.strip()
            if not cleaned:
                continue
            thinking = str(obj.get("thinking") or "")
            if "thinking" in trunc:
                thinking = _get_full_field(idx, "thinking", thinking)
            thinking = thinking.strip()

            inp = int(obj.get("input_tokens") or 0)
            out = int(obj.get("output_tokens") or 0)
            usage = (
                {"inputTokens": inp, "outputTokens": out, "totalTokens": inp + out}
                if (inp or out)
                else None
            )
            step_idx = obj.get("step_index", idx)
            m_obj: dict[str, Any] = {
                "id": f"agy_{antigravity_id[:8]}_{step_idx}",
                "role": "assistant",
                "sender": friend_name,
                "content": cleaned,
                "time": hms,
                "timestamp": epoch,
                "model": str(obj.get("model") or ""),
                "providerId": "antigravity",
                "origin": "antigravity",
            }
            if thinking:
                m_obj["reasoning"] = thinking
            if usage:
                m_obj["usage"] = usage
            msgs.append(m_obj)

    return msgs, paths_found, mtime


def _cap_messages_for_transport(messages: list[dict[str, Any]], max_bytes: int = MAX_RETURNED_MESSAGES_BYTES) -> list[dict[str, Any]]:
    raw_len = len(json.dumps(messages, ensure_ascii=False).encode("utf-8"))
    if raw_len <= max_bytes:
        return messages

    kept_rev: list[dict[str, Any]] = []
    budget = max_bytes - 1024
    used = 0
    for msg in reversed(messages):
        sz = len(json.dumps(msg, ensure_ascii=False).encode("utf-8")) + 4
        if kept_rev and used + sz > budget:
            break
        kept_rev.append(msg)
        used += sz
    kept = list(reversed(kept_rev))
    trimmed_count = len(messages) - len(kept)
    notice = {
        "id": _uid("msg_notice"),
        "role": "assistant",
        "sender": "系统提示",
        "content": f"该历史对话较长，为保证界面流畅渲染，已隐藏更早的 {trimmed_count} 条消息，仅显示最近 {len(kept)} 条。完整记录仍保留在本地文件中。",
        "time": _now_hhmmss(),
        "timestamp": time.time(),
        "model": "历史裁剪提示",
        "providerId": "",
        "origin": "antigravity",
    }
    return [notice] + kept


def parse_gemini_sse_line(line: str) -> tuple[str, str, dict[str, int] | None, bool]:
    """Parse one SSE line from Gemini streamGenerateContent?alt=sse.

    Returns (text_delta, reasoning_delta, usage_dict_or_none, done_flag).
    """
    raw = line.strip()
    if not raw or not raw.startswith("data:"):
        return "", "", None, False
    payload_str = raw[5:].strip()
    if not payload_str or payload_str == "[DONE]":
        return "", "", None, payload_str == "[DONE]"
    try:
        payload = json.loads(payload_str)
    except json.JSONDecodeError:
        return "", "", None, False

    if isinstance(payload, dict) and payload.get("error"):
        err_obj = payload["error"]
        msg = err_obj.get("message") if isinstance(err_obj, dict) else str(err_obj)
        raise RuntimeError(f"Gemini API 错误: {msg}")

    text_parts: list[str] = []
    reasoning_parts: list[str] = []
    candidates = payload.get("candidates") if isinstance(payload, dict) else None
    if isinstance(candidates, list) and candidates:
        content = candidates[0].get("content") if isinstance(candidates[0], dict) else None
        parts = content.get("parts") if isinstance(content, dict) else None
        if isinstance(parts, list):
            for part in parts:
                if not isinstance(part, dict):
                    continue
                t = part.get("text")
                if not isinstance(t, str) or not t:
                    continue
                if part.get("thought"):
                    reasoning_parts.append(t)
                else:
                    text_parts.append(t)

    usage: dict[str, int] | None = None
    meta = payload.get("usageMetadata") if isinstance(payload, dict) else None
    if isinstance(meta, dict):
        inp = int(meta.get("promptTokenCount") or 0)
        out = int(meta.get("candidatesTokenCount") or 0)
        tot = int(meta.get("totalTokenCount") or (inp + out))
        usage = {"inputTokens": inp, "outputTokens": out, "totalTokens": tot}

    return "".join(text_parts), "".join(reasoning_parts), usage, False


def parse_openai_sse_line(line: str) -> tuple[str, str, dict[str, int] | None, bool]:
    """Parse one SSE line from OpenAI-compatible /chat/completions stream.

    Returns (text_delta, reasoning_delta, usage_dict_or_none, done_flag).
    """
    raw = line.strip()
    if not raw or not raw.startswith("data:"):
        return "", "", None, False
    payload_str = raw[5:].strip()
    if payload_str == "[DONE]":
        return "", "", None, True
    if not payload_str:
        return "", "", None, False
    try:
        payload = json.loads(payload_str)
    except json.JSONDecodeError:
        return "", "", None, False

    if isinstance(payload, dict) and payload.get("error"):
        err_obj = payload["error"]
        msg = err_obj.get("message") if isinstance(err_obj, dict) else str(err_obj)
        raise RuntimeError(f"API 错误: {msg}")

    text_delta = ""
    reasoning_delta = ""
    choices = payload.get("choices") if isinstance(payload, dict) else None
    if isinstance(choices, list) and choices and isinstance(choices[0], dict):
        delta = choices[0].get("delta")
        if isinstance(delta, dict):
            c = delta.get("content")
            if isinstance(c, str):
                text_delta = c
            r = delta.get("reasoning_content")
            if isinstance(r, str):
                reasoning_delta = r
        elif isinstance(choices[0].get("message"), dict):
            c = choices[0]["message"].get("content")
            if isinstance(c, str):
                text_delta = c

    usage: dict[str, int] | None = None
    u = payload.get("usage") if isinstance(payload, dict) else None
    if isinstance(u, dict):
        inp = int(u.get("prompt_tokens") or 0)
        out = int(u.get("completion_tokens") or 0)
        tot = int(u.get("total_tokens") or (inp + out))
        usage = {"inputTokens": inp, "outputTokens": out, "totalTokens": tot}

    return text_delta, reasoning_delta, usage, False


def _atomic_write_json(path: Path, data: Any) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_suffix(path.suffix + ".tmp")
    tmp.write_text(json.dumps(data, ensure_ascii=False, indent=2), encoding="utf-8")
    os.replace(tmp, path)


def _compute_message_stats(messages: list[dict[str, Any]]) -> tuple[int, str, int]:
    count = len(messages)
    total_tokens = 0
    preview = ""
    for m in messages:
        u = m.get("usage")
        if isinstance(u, dict):
            total_tokens += int(u.get("totalTokens") or 0)
    for m in reversed(messages):
        if not m.get("error") and str(m.get("content") or "").strip():
            preview = _clean_preview(str(m["content"]), 72)
            break
    return count, preview, total_tokens


class QQStore:
    """JSON settings and workspace metadata with a local SQLite message log."""

    def __init__(self, data_dir: Path, forced_host: str | None = None) -> None:
        self.forced_host = forced_host
        self.host = "antigravity"
        self.adapter = get_adapter("antigravity")
        self._native_provider: dict[str, Any] | None = None
        self.data_dir = data_dir
        self.data_dir.mkdir(parents=True, exist_ok=True)
        self.state_path = self.data_dir / "state.json"
        self.secrets_path = self.data_dir / "secrets.json"
        self.index_path = self.data_dir / "antigravity_index.json"
        self.messages_dir = self.data_dir / "messages"
        self.backups_dir = self.data_dir / "backups"
        self.messages_dir.mkdir(parents=True, exist_ok=True)
        self._lock = threading.RLock()
        self._prepare_lock = threading.Lock()
        legacy = self.data_dir / "state.pre-sqlite.json"
        if self.state_path.is_file() and not (self.data_dir / "chat.sqlite3").exists() and not legacy.exists():
            shutil.copy2(self.state_path, legacy)
        self.db = ChatDB(self.data_dir)
        self.busy: set[str] = set()
        self._state = self._load_state()
        migrated = self.db.migrated_ids()
        for c in self._state["conversations"]:
            if c["id"] not in migrated:
                self.db.migrate(c["id"], self._msg_path(c["id"]))
        self._secrets = self._load_secrets()

    @property
    def codex(self) -> dict[str, Any] | None:
        return self._native_provider if self.host == "codex" else None

    @codex.setter
    def codex(self, value: dict[str, Any] | None) -> None:
        self._native_provider = value

    def configure_host(self, client: dict[str, Any] | None = None) -> None:
        self.host = detect_host(client, self.data_dir, self.forced_host)
        self.adapter = get_adapter(self.host)
        self._native_provider = None

    def prepare_host(self, refresh: bool = False) -> None:
        if self.host == "generic":
            with self._lock:
                settings = self._state["settings"]
                providers = settings.get("providers") or []
                active = str(settings.get("activeProviderId") or "")
                active_obj = next((p for p in providers if p.get("id") == active), None)
                if active_obj is None or active_obj.get("kind") in NATIVE_PROVIDER_KINDS:
                    fallback = next((p for p in providers if p.get("kind") not in NATIVE_PROVIDER_KINDS), None)
                    if fallback:
                        settings["activeProviderId"] = fallback["id"]
                        for c in self._state["conversations"]:
                            if c.get("providerId") in NATIVE_PROVIDER_KINDS:
                                c.update(providerId=fallback["id"], model=fallback["defaultModel"])
            return
        if not self.adapter.supports_workspaces:
            return
        if not refresh:
            with self._lock:
                if self._native_provider:
                    return
        with self._prepare_lock:
            if not refresh:
                with self._lock:
                    if self._native_provider:
                        return
            # Probe external CLI/server outside self._lock so concurrent UI reads never stall.
            live = self.adapter.provider()
            if not live:
                return
            with self._lock:
                hid = self.host
                settings = self._state["settings"]
                providers = settings["providers"]
                saved = next((p for p in providers if p["id"] == hid), {})
                state_dirty = (
                    saved.get("models") != live.get("models")
                    or saved.get("defaultModel") != live.get("defaultModel")
                )
                if saved.get("customModel") and saved.get("defaultModel"):
                    live.update(defaultModel=saved["defaultModel"], customModel=True)
                    live["models"] = list(dict.fromkeys([live["defaultModel"], *live["models"], *saved.get("models", [])]))
                settings["providers"] = [live] + [p for p in providers if p["id"] != hid]
                switch_defaults = settings["activeProviderId"] == "antigravity"
                promote_keyless = bool(
                    live.get("hasKey")
                    and settings["activeProviderId"] == "gemini"
                    and not self._effective_key_locked("gemini")[0]
                    and not settings.get(f"{hid}NativePromoted")
                )
                if switch_defaults or promote_keyless:
                    if live.get("hasKey"):
                        target_pid = hid
                        target_model = live["defaultModel"]
                    else:
                        non_native = [p for p in settings["providers"] if p.get("kind") not in NATIVE_PROVIDER_KINDS]
                        fallback = next((p for p in non_native if self._effective_key_locked(p["id"])[0]), None) or (non_native[0] if non_native else live)
                        target_pid = fallback["id"]
                        target_model = fallback["defaultModel"]
                    settings["activeProviderId"] = target_pid
                    if promote_keyless:
                        settings[f"{hid}NativePromoted"] = True
                    state_dirty = True
                else:
                    target_pid = hid
                    target_model = live["defaultModel"]
                for c in self._state["conversations"]:
                    seed = (switch_defaults or promote_keyless) and self._is_untouched_mock_conv_locked(c)
                    if seed or c["providerId"] == "antigravity":
                        if c.get("providerId") != target_pid or c.get("model") != target_model:
                            c.update(providerId=target_pid, model=target_model)
                            state_dirty = True
                    elif c["providerId"] == hid and c.get("model") not in live["models"]:
                        c.update(providerId=hid, model=live["defaultModel"])
                        state_dirty = True
                self._native_provider = live
                # Persist the migration only in this host's own store. Explicit later choices win.
                marker = self.adapter.data_dir_marker
                if state_dirty and marker and any(p.lower() == marker.lower() for p in self.data_dir.parts):
                    self._save_state_locked()

    prepare_codex = prepare_host

    def open_host_copy(self, project_id: str, thread_id: str | None = None) -> dict[str, Any]:
        project, thread, messages = self.adapter.read_workspace(project_id, thread_id)
        hid = self.host
        hname = self.adapter.display_name
        proj_path = (project.get("paths") or [""])[0]
        with self._lock:
            groups = self._state["projects"]
            group = next(
                (g for g in groups if (g.get("hostProjectId") or g.get("codexProjectId")) == project_id),
                None,
            )
            if not group:
                group = dict(
                    id=_uid("proj"),
                    name=project["name"],
                    source="local",
                    hostProjectId=project_id,
                    hostProjectPath=proj_path,
                    expanded=True,
                    customName=False,
                )
                if hid == "codex":
                    group["codexProjectId"] = project_id
                groups.insert(0, group)
            else:
                group.setdefault("hostProjectId", project_id)
                if proj_path:
                    group["hostProjectPath"] = proj_path
                if hid == "codex":
                    group.setdefault("codexProjectId", project_id)
            group["expanded"] = True
            convs = self._state["conversations"]
            conv = next(
                (c for c in convs if thread_id and (c.get("hostThreadId") or c.get("codexThreadId")) == thread_id),
                None,
            )
            if not conv:
                providers = self._state["settings"]["providers"]
                if (self._native_provider or {}).get("hasKey"):
                    conv_prov_id = hid
                    conv_model = (self._native_provider or {}).get("defaultModel") or "auto"
                else:
                    active_id = str(self._state["settings"].get("activeProviderId") or "")
                    chosen = next((p for p in providers if p.get("id") == active_id), None)
                    if chosen is None or chosen.get("kind") in NATIVE_PROVIDER_KINDS:
                        chosen = next((p for p in providers if p.get("kind") not in NATIVE_PROVIDER_KINDS), providers[0])
                    conv_prov_id = chosen["id"]
                    conv_model = chosen.get("defaultModel") or "auto"
                self.save_conversation({
                    "action": "create",
                    "projectId": group["id"],
                    "name": thread["name"] if thread else f"{hname} · {project['name']}",
                    "providerId": conv_prov_id,
                    "model": conv_model,
                    "signature": f"{hname} · {project['name']} · QQ 本地对话",
                })
                conv = convs[0]
                conv["hostProjectId"] = project_id
                if proj_path:
                    conv["hostProjectPath"] = proj_path
                if thread_id:
                    conv["hostThreadId"] = thread_id
                if hid == "codex":
                    conv["codexProjectId"] = project_id
                    if thread_id:
                        conv["codexThreadId"] = thread_id
            elif thread_id:
                conv.setdefault("hostProjectId", project_id)
                if proj_path:
                    conv["hostProjectPath"] = proj_path
                conv.setdefault("hostThreadId", thread_id)
                old = self._load_messages_locked(conv["id"])
                # Once QQ has continued a thread, keep the imported prefix fixed.
                # A later host edit must not change the context of the local reply.
                if any(m.get("origin") != hid for m in old) or conv["id"] in self.busy:
                    self._save_state_locked()
                    return {"state": self.get_public_state(),
                            "conversation": self.get_conversation_with_messages(conv["id"], False)}
                starred = {m["id"] for m in old if m.get("starred")}
                for m in messages:
                    if m.get("id") in starred:
                        m["starred"] = True
            if thread_id:
                conv["hostSyncedAt"] = _now_iso()
                conv["localStartId"] = ""
                self._save_messages_locked(conv["id"], messages)
                count, preview, total = _compute_message_stats(messages)
                conv.update(messageCount=count, lastMessagePreview=preview, totalTokens=total)
            self._save_state_locked()
            return {
                "state": self.get_public_state(),
                "conversation": self.get_conversation_with_messages(conv["id"], False),
            }

    open_codex_copy = open_host_copy

    def _msg_path(self, conv_id: str) -> Path:
        safe = re.sub(r"[^A-Za-z0-9._\-]", "_", conv_id)
        return self.messages_dir / f"{safe}.json"

    def _load_messages_locked(self, conv_id: str) -> list[dict[str, Any]]:
        if not hasattr(self, "_state"):
            self.db.migrate(conv_id, self._msg_path(conv_id))
        return self.db.load(conv_id)

    def _save_messages_locked(self, conv_id: str, messages: list[dict[str, Any]]) -> None:
        self.db.replace(conv_id, messages)

    def _delete_messages_locked(self, conv_id: str) -> None:
        self.db.replace(conv_id, [])

    def _load_state(self) -> dict[str, Any]:
        if self.state_path.is_file():
            try:
                data = json.loads(self.state_path.read_text(encoding="utf-8"))
                if isinstance(data, dict) and isinstance(data.get("projects"), list):
                    migrated = self._ensure_defaults_and_migrate(data)
                    if migrated:
                        _atomic_write_json(self.state_path, data)
                    return data
            except Exception as exc:
                raise RuntimeError("无法读取原有数据，已停止初始化以保护记录") from exc
            raise ValueError("原有 state.json 格式不正确")
        seeded = _default_state()
        for cid, msgs in _default_seed_messages().items():
            self._save_messages_locked(cid, msgs)
        _atomic_write_json(self.state_path, seeded)
        return seeded

    def _load_secrets(self) -> dict[str, str]:
        if self.secrets_path.is_file():
            try:
                data = json.loads(self.secrets_path.read_text(encoding="utf-8"))
                if isinstance(data, dict):
                    return {str(k): str(v) for k, v in data.items() if isinstance(v, str)}
            except Exception:
                pass
        return {}

    def _ensure_defaults_and_migrate(self, data: dict[str, Any]) -> bool:
        dirty = False
        defaults = _default_state()
        if data.get("version") != 2:
            data["version"] = 2
            dirty = True
        if "lastAntigravitySync" not in data:
            data["lastAntigravitySync"] = None
            dirty = True
        if not isinstance(data.get("profile"), dict):
            data["profile"] = defaults["profile"]
            dirty = True
        else:
            for k, v in defaults["profile"].items():
                if k not in data["profile"]:
                    data["profile"][k] = v
                    dirty = True
            if data["profile"].get("avatar") == "avatar_me":
                data["profile"]["avatar"] = "qq_classic_01"
                dirty = True
        if not isinstance(data.get("settings"), dict):
            data["settings"] = defaults["settings"]
            dirty = True
        else:
            for k, v in defaults["settings"].items():
                if k in ("antigravityDefaultMigrated", "qqShowMigrated", "qqShowUser15Migrated"):
                    continue
                if k not in data["settings"]:
                    data["settings"][k] = v
                    dirty = True
            if not isinstance(data["settings"].get("providers"), list) or not data["settings"]["providers"]:
                data["settings"]["providers"] = _default_providers()
                dirty = True
            providers_list = data["settings"]["providers"]
            agy_prov = next((p for p in providers_list if p.get("id") == "antigravity"), None)
            if agy_prov is None:
                agy_prov = _default_antigravity_provider()
                providers_list.insert(0, agy_prov)
                dirty = True
            elif providers_list[0].get("id") != "antigravity":
                providers_list.remove(agy_prov)
                providers_list.insert(0, agy_prov)
                dirty = True

            if not data["settings"].get("antigravityDefaultMigrated"):
                data["settings"]["antigravityDefaultMigrated"] = True
                dirty = True
                cur_active = str(data["settings"].get("activeProviderId") or "gemini")
                secrets_now = self._load_secrets()
                has_cur_key = bool((secrets_now.get(cur_active) or "").strip() or _env_fallback_key(cur_active))
                has_gemini_key = bool((secrets_now.get("gemini") or "").strip() or _env_fallback_key("gemini"))
                agy_def_model = str(agy_prov.get("defaultModel") or "gemini-helium-high")
                if not has_cur_key and cur_active != "antigravity":
                    data["settings"]["activeProviderId"] = "antigravity"
                if not has_gemini_key:
                    for conv_item in (data.get("conversations") if isinstance(data.get("conversations"), list) else []):
                        if isinstance(conv_item, dict) and conv_item.get("providerId") == "gemini":
                            conv_item["providerId"] = "antigravity"
                            conv_item["model"] = agy_def_model
        if not isinstance(data.get("conversations"), list):
            data["conversations"] = []
            dirty = True
        if not data["projects"]:
            data["projects"] = defaults["projects"]
            dirty = True

        for p in data["projects"]:
            if "source" not in p:
                p["source"] = "antigravity" if p.get("antigravityProjectId") else "local"
                dirty = True
            if "customName" not in p:
                p["customName"] = False
                dirty = True

        # Migrate inline messages out of state.json -> messages/<conv_id>.json
        for c in data["conversations"]:
            cid = str(c.get("id") or "")
            if "messages" in c:
                inline = c.pop("messages")
                if isinstance(inline, list) and cid:
                    self._save_messages_locked(cid, inline)
                    cnt, prev, tok = _compute_message_stats(inline)
                    c["messageCount"] = cnt
                    c["lastMessagePreview"] = prev
                    c["totalTokens"] = tok
                dirty = True
            if "source" not in c:
                c["source"] = "antigravity" if c.get("antigravityId") else "local"
                dirty = True
            if "messageCount" not in c or "lastMessagePreview" not in c or "totalTokens" not in c:
                msgs = self._load_messages_locked(cid) if cid else []
                cnt, prev, tok = _compute_message_stats(msgs)
                c.setdefault("messageCount", cnt)
                c.setdefault("lastMessagePreview", prev)
                c.setdefault("totalTokens", tok)
                dirty = True
            c.setdefault("customAvatar", False)
            c.setdefault("customName", False)
            if not c.get("customAvatar") and c.get("avatar") in LEGACY_AVATAR_KEYS:
                seed = str(c.get("antigravityId") or c.get("id") or c.get("name") or "")
                c["avatar"] = _deterministic_avatar(seed)
                dirty = True

        if not data["settings"].get("qqShowMigrated"):
            data["settings"]["qqShowMigrated"] = True
            dirty = True
            if data["profile"].get("myPortrait") in (None, "", "portrait_me"):
                data["profile"]["myPortrait"] = "qqshow_12"
            if data["profile"].get("peerPortrait") in (None, "", "portrait_peer"):
                data["profile"]["peerPortrait"] = "qqshow_11"
            for c in data["conversations"]:
                if c.get("peerPortrait") in (None, "", "portrait_peer"):
                    seed = str(c.get("antigravityId") or c.get("id") or c.get("name") or "")
                    c["peerPortrait"] = _deterministic_portrait(seed)

        if not data["settings"].get("qqShowUser15Migrated"):
            data["settings"]["qqShowUser15Migrated"] = True
            dirty = True
            if not str(data["profile"].get("myPortrait") or "").startswith("data:"):
                data["profile"]["myPortrait"] = "qqshow_12"
            if not str(data["profile"].get("peerPortrait") or "").startswith("data:"):
                data["profile"]["peerPortrait"] = "qqshow_11"
            for c in data["conversations"]:
                if not str(c.get("peerPortrait") or "").startswith("data:"):
                    seed = str(c.get("antigravityId") or c.get("id") or c.get("name") or "")
                    c["peerPortrait"] = _deterministic_portrait(seed)

        return dirty

    def _save_state_locked(self) -> None:
        _atomic_write_json(self.state_path, self._state)

    def _save_secrets_locked(self) -> None:
        _atomic_write_json(self.secrets_path, self._secrets)

    def _effective_key_locked(self, provider_id: str) -> tuple[str, str]:
        saved = (self._secrets.get(provider_id) or "").strip()
        if saved:
            return saved, "saved"
        env_key = _env_fallback_key(provider_id)
        if env_key:
            return env_key, "env"
        return "", "none"

    def get_provider_and_key(
        self,
        provider_id: str,
        override_base_url: str | None = None,
        override_kind: str | None = None,
        override_key: str | None = None,
    ) -> tuple[dict[str, Any], str, str]:
        with self._lock:
            providers = self._state["settings"]["providers"]
            target = next((p for p in providers if p["id"] == provider_id), None)
            if target is None:
                target = providers[0]
            cfg = copy.deepcopy(target)
            if cfg["kind"] in NATIVE_BRIDGE_KINDS:
                return cfg, "", cfg["kind"]
            if override_base_url is not None and override_base_url.strip():
                cfg["baseUrl"] = override_base_url.strip().rstrip("/")
            if override_kind in ("antigravity", "gemini", "openai"):
                cfg["kind"] = override_kind
            if cfg["kind"] == "antigravity":
                return cfg, "", "antigravity"
            if override_key is not None and override_key.strip():
                return cfg, override_key.strip(), "draft"
            key, source = self._effective_key_locked(cfg["id"])
            return cfg, key, source

    def get_public_settings_locked(self) -> dict[str, Any]:
        s = copy.deepcopy(self._state["settings"])
        agy_status = _probe_agy_status(force_refresh=False) if self.host == "antigravity" else {}
        public_providers: list[dict[str, Any]] = []
        for p in s.get("providers", []):
            if p.get("kind") in NATIVE_PROVIDER_KINDS and p.get("kind") != self.host:
                continue
            if p.get("kind") in NATIVE_BRIDGE_KINDS:
                public_providers.append(p)
                continue
            if p.get("kind") == "antigravity":
                ready = bool(agy_status["installed"] and agy_status["loggedIn"])
                p["hasKey"] = ready
                p["keySource"] = "antigravity" if ready else "none"
                if ready:
                    p["keyHint"] = agy_status.get("accountHint") or "已复用 Antigravity 原生账号（免 API Key）"
                elif agy_status["installed"]:
                    p["keyHint"] = "已安装 agy，需运行一次 agy login 授权"
                else:
                    p["keyHint"] = "未检测到 agy CLI"
                live_models = agy_status.get("models") or []
                if live_models:
                    p["models"] = list(live_models)
                    if p.get("defaultModel") not in p["models"]:
                        p["defaultModel"] = "gemini-helium-high" if "gemini-helium-high" in p["models"] else p["models"][0]
            else:
                key, source = self._effective_key_locked(p["id"])
                p["hasKey"] = bool(key)
                p["keyHint"] = _mask_key(key) if key else ""
                p["keySource"] = source
            public_providers.append(p)
        s["providers"] = public_providers
        return s

    def get_public_state(self) -> dict[str, Any]:
        self.prepare_host()
        addr, csrf = _ls_env() if self.host == "antigravity" else ("", "")
        with self._lock:
            convs = self._state["conversations"]
            total_messages = sum(int(c.get("messageCount") or 0) for c in convs)
            total_tokens = sum(int(c.get("totalTokens") or 0) for c in convs)
            # Strip any accidental inline messages
            light_convs = []
            for c in convs:
                item = {k: v for k, v in c.items() if k != "messages"}
                light_convs.append(copy.deepcopy(item))
            return {
                "host": self.host,
                "hostMeta": {**self.adapter.capabilities(), "chatV2": True},
                "profile": copy.deepcopy(self._state["profile"]),
                "settings": self.get_public_settings_locked(),
                "projects": copy.deepcopy(self._state["projects"]),
                "conversations": light_convs,
                "antigravityConnected": bool(addr and csrf),
                "lastAntigravitySync": self._state.get("lastAntigravitySync"),
                "stats": {
                    "projectCount": len(self._state["projects"]),
                    "conversationCount": len(convs),
                    "totalMessages": total_messages,
                    "totalTokens": total_tokens,
                },
            }

    def get_conversation_summary(self, conversation_id: str) -> dict[str, Any] | None:
        with self._lock:
            for c in self._state["conversations"]:
                if c["id"] == conversation_id:
                    return {k: copy.deepcopy(v) for k, v in c.items() if k != "messages"}
            return None

    def get_conversation_with_messages(
        self,
        conversation_id: str,
        refresh_transcript: bool = True,
        force_reparse: bool = False,
        cap_bytes: int = MAX_RETURNED_MESSAGES_BYTES,
    ) -> dict[str, Any] | None:
        with self._lock:
            target = next((c for c in self._state["conversations"] if c["id"] == conversation_id), None)
            if target is None:
                return None

            agy_id = target.get("antigravityId") if self.host == "antigravity" else None
            if not agy_id and cap_bytes > 0:
                out = copy.deepcopy(target)
                out.update(self.db.page(conversation_id, cap_bytes))
                msgs = out["messages"]
            else:
                out = None
                msgs = self._load_messages_locked(conversation_id)
            if self.host != "antigravity" and conversation_id == "conv_nere":
                for m in msgs:
                    if m.get("model") == "系统欢迎" and "同步 Antigravity" in m.get("content", ""):
                        m["content"] = self.adapter.welcome_text
            if out is not None:
                return out
            if agy_id and (refresh_transcript or force_reparse or not msgs):
                tx_path = _antigravity_brain_dir() / str(agy_id) / ".system_generated" / "logs" / "transcript.jsonl"
                if tx_path.is_file():
                    cur_mtime = tx_path.stat().st_mtime
                    prev_mtime = float(target.get("transcriptMtime") or 0.0)
                    if force_reparse or not msgs or cur_mtime > prev_mtime:
                        user_nick = str(self._state["profile"].get("nickname") or "我")
                        parsed, _, new_mtime = parse_antigravity_transcript(
                            str(agy_id), user_nick, str(target.get("name") or "AI")
                        )
                        local_tail = [m for m in msgs if m.get("origin") == "qq_local"]
                        merged = parsed + local_tail
                        self._save_messages_locked(conversation_id, merged)
                        cnt, prev, tok = _compute_message_stats(merged)
                        target["messageCount"] = cnt
                        target["lastMessagePreview"] = prev
                        target["totalTokens"] = tok
                        target["transcriptMtime"] = new_mtime
                        self._save_state_locked()
                        msgs = merged

            out = {k: copy.deepcopy(v) for k, v in target.items() if k != "messages"}
            out["messages"] = _cap_messages_for_transport(msgs, max_bytes=cap_bytes) if cap_bytes > 0 else msgs
            return out

    def _is_untouched_mock_conv_locked(self, c: dict[str, Any]) -> bool:
        if c["id"] not in MOCK_CONV_IDS:
            return False
        if c.get("source") == "antigravity" or c.get("customName") or c.get("customAvatar"):
            return False
        msgs = self._load_messages_locked(c["id"])
        return not any(m.get("role") == "user" for m in msgs)

    def _discover_antigravity_catalog(
        self, include_archived: bool = False
    ) -> tuple[str, list[dict[str, Any]], dict[str, list[str]]]:
        """Discover Antigravity conversations via live RPC or local index + brain/ disk scan."""
        addr, csrf = _ls_env()
        mode = "disk"
        raw_convs: list[dict[str, Any]] = []
        extra_paths: dict[str, list[str]] = {}

        if addr and csrf:
            try:
                raw_convs = fetch_antigravity_conversations(include_archived=include_archived)
                if not include_archived:
                    _atomic_write_json(
                        self.index_path,
                        {"syncedAt": _now_iso(), "conversations": raw_convs},
                    )
                mode = "live"
                return mode, raw_convs, extra_paths
            except Exception:
                mode = "disk"

        if self.index_path.is_file():
            try:
                cached = json.loads(self.index_path.read_text(encoding="utf-8"))
                raw_convs = [
                    c for c in (cached.get("conversations") or [])
                    if isinstance(c, dict) and c.get("id")
                ]
            except Exception:
                raw_convs = []

        # Self-sufficient disk scan for top-level user chats not yet in antigravity_index.json
        known_ids = {str(c["id"]) for c in raw_convs}
        brain_dir = _antigravity_brain_dir()
        if brain_dir.is_dir():
            # Map existing project names -> projectId so disk-discovered chats attach cleanly
            name_to_pid: dict[str, str] = {}
            with self._lock:
                for p in self._state["projects"]:
                    ap = p.get("antigravityProjectId")
                    if ap and ap != "outside-of-project":
                        name_to_pid[str(p.get("name") or "").lower()] = str(ap)
            for child in brain_dir.iterdir():
                if not child.is_dir() or child.name in known_ids or not UUID_DIR_RE.match(child.name):
                    continue
                is_top, synth, pths = _peek_unindexed_brain_dir(child)
                if not is_top or synth is None:
                    continue
                top_folders = _infer_folder_name_from_paths(pths)
                if top_folders:
                    folder = top_folders[0][0]
                    matched_pid = name_to_pid.get(folder.lower())
                    synth["metadata"]["projectId"] = matched_pid or f"diskproj_{folder}"
                    extra_paths[child.name] = pths
                raw_convs.append(synth)
                known_ids.add(child.name)

        return mode, raw_convs, extra_paths

    def scan_antigravity(self, include_archived: bool = False) -> dict[str, Any]:
        mode, raw_convs, extra_paths = self._discover_antigravity_catalog(include_archived=include_archived)
        with self._lock:
            existing_projs_by_agy: dict[str, dict[str, Any]] = {
                str(p["antigravityProjectId"]): p
                for p in self._state["projects"]
                if p.get("antigravityProjectId")
            }
            existing_convs_by_agy: dict[str, dict[str, Any]] = {
                str(c["antigravityId"]): c
                for c in self._state["conversations"]
                if c.get("antigravityId")
            }

            grouped: dict[str, list[dict[str, Any]]] = {}
            for rc in raw_convs:
                meta = rc.get("metadata") or {}
                pid = str(meta.get("projectId") or "outside-of-project").strip() or "outside-of-project"
                grouped.setdefault(pid, []).append(rc)

            # Fast project name resolution (reuse existing state name without re-parsing transcripts)
            raw_proj_names: dict[str, str] = {}
            proj_latest_epoch: dict[str, float] = {}
            for agy_pid, items in grouped.items():
                max_ep = 0.0
                for rc in items:
                    st = rc.get("state") or {}
                    meta = rc.get("metadata") or {}
                    _, _, ep = _parse_iso_to_local(str(st.get("updateTime") or meta.get("createTime") or ""))
                    if ep > max_ep:
                        max_ep = ep
                proj_latest_epoch[agy_pid] = max_ep

                if agy_pid == "outside-of-project":
                    raw_proj_names[agy_pid] = "未归属项目"
                elif agy_pid in existing_projs_by_agy:
                    raw_proj_names[agy_pid] = str(existing_projs_by_agy[agy_pid]["name"])
                elif agy_pid.startswith("diskproj_"):
                    raw_proj_names[agy_pid] = agy_pid[len("diskproj_") :]
                else:
                    hints: list[str] = []
                    for rc in items[:3]:
                        cid = str(rc["id"])
                        if cid in extra_paths:
                            hints.extend(extra_paths[cid])
                        else:
                            tx = _antigravity_brain_dir() / cid / ".system_generated" / "logs" / "transcript.jsonl"
                            if tx.is_file():
                                _, _, pths = _peek_unindexed_brain_dir(tx.parent.parent.parent)
                                hints.extend(pths)
                    top = _infer_folder_name_from_paths(hints)
                    if top:
                        raw_proj_names[agy_pid] = top[0][0]
                    else:
                        first_title = str((items[0].get("annotations") or {}).get("title") or "").strip()
                        raw_proj_names[agy_pid] = first_title[:20] if first_title else f"项目 {agy_pid[:6]}"

            # Disambiguate colliding names
            buckets: dict[str, list[str]] = {}
            for pid, nm in raw_proj_names.items():
                buckets.setdefault(nm, []).append(pid)
            final_names = dict(raw_proj_names)
            for nm, pids in buckets.items():
                if len(pids) <= 1 or nm == "未归属项目":
                    continue
                pids_sorted = sorted(
                    pids, key=lambda p: (len(grouped[p]), proj_latest_epoch.get(p, 0.0)), reverse=True
                )
                for dup in pids_sorted[1:]:
                    if dup in existing_projs_by_agy:
                        continue
                    final_names[dup] = f"{nm} ({dup[:4]})"

            projects_out: list[dict[str, Any]] = []
            new_count = 0
            updated_count = 0
            brain_dir = _antigravity_brain_dir()

            for agy_pid in sorted(grouped.keys(), key=lambda p: proj_latest_epoch.get(p, 0.0), reverse=True):
                items_sorted = sorted(
                    grouped[agy_pid],
                    key=lambda x: str((x.get("state") or {}).get("updateTime") or (x.get("metadata") or {}).get("createTime") or ""),
                    reverse=True,
                )
                convs_out: list[dict[str, Any]] = []
                for rc in items_sorted:
                    agy_id = str(rc["id"])
                    st = rc.get("state") or {}
                    ann = rc.get("annotations") or {}
                    meta = rc.get("metadata") or {}
                    upd_local, _, _ = _parse_iso_to_local(str(st.get("updateTime") or meta.get("createTime") or ""))
                    title = str(ann.get("title") or "").strip() or _clean_preview(str(st.get("summary") or ""), 28) or agy_id[:8]
                    summary = _clean_preview(str(st.get("summary") or ""), 90)
                    pinned = bool(ann.get("pinned") or ann.get("starred"))
                    run_state = str(st.get("runState") or "RUN_STATE_IDLE")

                    existing_c = existing_convs_by_agy.get(agy_id)
                    tx_path = brain_dir / agy_id / ".system_generated" / "logs" / "transcript.jsonl"
                    if existing_c is None:
                        status = "new"
                        new_count += 1
                    else:
                        msg_ok = bool(self.db.find(existing_c["id"])["items"])
                        cur_mtime = tx_path.stat().st_mtime if tx_path.is_file() else 0.0
                        prev_mtime = float(existing_c.get("transcriptMtime") or 0.0)
                        if not msg_ok or cur_mtime > prev_mtime + 0.001:
                            status = "updated"
                            updated_count += 1
                        else:
                            status = "synced"

                    item_out: dict[str, Any] = {
                        "agyId": agy_id,
                        "title": title[:40],
                        "summary": summary,
                        "updatedAt": upd_local,
                        "status": status,
                        "pinned": pinned,
                        "runState": run_state,
                    }
                    if existing_c is not None:
                        item_out["importedConvId"] = existing_c["id"]
                        item_out["messageCount"] = int(existing_c.get("messageCount") or 0)
                    convs_out.append(item_out)

                projects_out.append({
                    "agyProjectId": agy_pid,
                    "name": final_names[agy_pid][:40],
                    "conversations": convs_out,
                })

            return {
                "mode": mode,
                "totalProjects": len(projects_out),
                "totalConversations": len(raw_convs),
                "newCount": new_count,
                "updatedCount": updated_count,
                "projects": projects_out,
            }

    def import_antigravity(
        self,
        conversation_ids: list[str] | None = None,
        import_all: bool = False,
        include_archived: bool = False,
        remove_default_mocks: bool = True,
        force_reparse: bool = False,
    ) -> dict[str, Any]:
        mode, raw_convs, _ = self._discover_antigravity_catalog(include_archived=include_archived)
        selected_set = {str(cid).strip() for cid in (conversation_ids or []) if str(cid).strip()}
        if not import_all and not selected_set:
            raise ValueError("请至少勾选一个要导入的对话。")

        chosen_raw = raw_convs if import_all else [c for c in raw_convs if str(c["id"]) in selected_set]
        if not chosen_raw:
            raise ValueError("未找到匹配的 Antigravity 对话可导入。")

        with self._lock:
            user_nick = str(self._state["profile"].get("nickname") or "我")
            active_pid = str(self._state["settings"]["activeProviderId"])
            providers = self._state["settings"]["providers"]
            default_prov = next((p for p in providers if p["id"] == active_pid), providers[0])
            default_model = str(default_prov["defaultModel"])

            existing_projs_by_agy: dict[str, dict[str, Any]] = {
                str(p["antigravityProjectId"]): p
                for p in self._state["projects"]
                if p.get("antigravityProjectId")
            }
            existing_convs_by_agy: dict[str, dict[str, Any]] = {
                str(c["antigravityId"]): c
                for c in self._state["conversations"]
                if c.get("antigravityId")
            }

            if remove_default_mocks:
                new_convs_kept = []
                for c in self._state["conversations"]:
                    if not c.get("antigravityId") and self._is_untouched_mock_conv_locked(c):
                        self._delete_messages_locked(c["id"])
                    else:
                        new_convs_kept.append(c)
                self._state["conversations"] = new_convs_kept
                used_proj_ids = {c["projectId"] for c in self._state["conversations"]}
                self._state["projects"] = [
                    p for p in self._state["projects"]
                    if p.get("antigravityProjectId")
                    or p["id"] not in MOCK_PROJECT_IDS
                    or p["id"] in used_proj_ids
                    or p.get("customName")
                ]

            # Group chosen conversations by projectId
            grouped: dict[str, list[dict[str, Any]]] = {}
            for rc in chosen_raw:
                meta = rc.get("metadata") or {}
                pid = str(meta.get("projectId") or "outside-of-project").strip() or "outside-of-project"
                grouped.setdefault(pid, []).append(rc)

            proj_paths: dict[str, list[str]] = {}
            proj_latest_epoch: dict[str, float] = {}
            parsed_cache: dict[str, tuple[list[dict[str, Any]], float, bool]] = {}
            updated_transcripts = 0

            for agy_pid, items in grouped.items():
                proj_paths[agy_pid] = []
                max_epoch = 0.0
                for rc in items:
                    agy_id = str(rc["id"])
                    st = rc.get("state") or {}
                    ann = rc.get("annotations") or {}
                    _, _, upd_epoch = _parse_iso_to_local(
                        str(st.get("updateTime") or (rc.get("metadata") or {}).get("createTime") or "")
                    )
                    if upd_epoch > max_epoch:
                        max_epoch = upd_epoch

                    existing = existing_convs_by_agy.get(agy_id)
                    title = str(ann.get("title") or "").strip() or _clean_preview(str(st.get("summary") or ""), 28) or agy_id[:8]
                    friend_name = existing["name"] if (existing and existing.get("customName")) else title[:40]
                    tx_path = _antigravity_brain_dir() / agy_id / ".system_generated" / "logs" / "transcript.jsonl"
                    need_parse = True
                    if existing and not force_reparse and tx_path.is_file():
                        cur_mtime = tx_path.stat().st_mtime
                        prev_mtime = float(existing.get("transcriptMtime") or 0.0)
                        if bool(self.db.find(existing["id"])["items"]) and cur_mtime <= prev_mtime and agy_pid in existing_projs_by_agy:
                            need_parse = False

                    if need_parse and tx_path.is_file():
                        msgs, pths, mtime = parse_antigravity_transcript(agy_id, user_nick, friend_name)
                        proj_paths[agy_pid].extend(pths)
                        parsed_cache[agy_id] = (msgs, mtime, True)
                        updated_transcripts += 1
                    elif tx_path.is_file() and agy_pid not in existing_projs_by_agy:
                        _, pths, mtime = parse_antigravity_transcript(agy_id, user_nick, friend_name)
                        proj_paths[agy_pid].extend(pths)
                        parsed_cache[agy_id] = ([], mtime, False)
                    else:
                        parsed_cache[agy_id] = (
                            [],
                            float(existing.get("transcriptMtime") or 0.0) if existing else 0.0,
                            False,
                        )
                proj_latest_epoch[agy_pid] = max_epoch

            raw_proj_names: dict[str, str] = {}
            for agy_pid, items in grouped.items():
                if agy_pid == "outside-of-project":
                    raw_proj_names[agy_pid] = "未归属项目"
                elif agy_pid in existing_projs_by_agy and (
                    existing_projs_by_agy[agy_pid].get("customName") or existing_projs_by_agy[agy_pid].get("name")
                ):
                    raw_proj_names[agy_pid] = existing_projs_by_agy[agy_pid]["name"]
                elif agy_pid.startswith("diskproj_"):
                    raw_proj_names[agy_pid] = agy_pid[len("diskproj_") :]
                else:
                    top = _infer_folder_name_from_paths(proj_paths.get(agy_pid, []))
                    if top:
                        raw_proj_names[agy_pid] = top[0][0]
                    else:
                        sorted_items = sorted(
                            items,
                            key=lambda x: str((x.get("state") or {}).get("updateTime") or ""),
                            reverse=True,
                        )
                        ftitle = str((sorted_items[0].get("annotations") or {}).get("title") or "").strip()
                        raw_proj_names[agy_pid] = ftitle[:20] if ftitle else f"项目 {agy_pid[:6]}"

            # Disambiguate colliding project names against existing & new projects
            used_names: dict[str, str] = {
                str(p["antigravityProjectId"]): str(p["name"])
                for p in self._state["projects"]
                if p.get("antigravityProjectId")
            }
            name_buckets: dict[str, list[str]] = {}
            for agy_pid, nm in raw_proj_names.items():
                name_buckets.setdefault(nm, []).append(agy_pid)
            final_proj_names = dict(raw_proj_names)
            for nm, pids in name_buckets.items():
                if nm == "未归属项目":
                    continue
                if len(pids) > 1:
                    pids_sorted = sorted(
                        pids, key=lambda p: (len(grouped[p]), proj_latest_epoch.get(p, 0.0)), reverse=True
                    )
                    for dup_pid in pids_sorted[1:]:
                        if dup_pid in existing_projs_by_agy and existing_projs_by_agy[dup_pid].get("customName"):
                            continue
                        final_proj_names[dup_pid] = f"{nm} ({dup_pid[:4]})"
                else:
                    only_pid = pids[0]
                    if only_pid not in existing_projs_by_agy and nm in used_names.values():
                        final_proj_names[only_pid] = f"{nm} ({only_pid[:4]})"

            sorted_agy_pids = sorted(
                grouped.keys(), key=lambda p: proj_latest_epoch.get(p, 0.0), reverse=True
            )

            had_agy_before = bool(existing_projs_by_agy)
            projs_by_id: dict[str, dict[str, Any]] = {p["id"]: p for p in self._state["projects"]}
            convs_by_id: dict[str, dict[str, Any]] = {c["id"]: c for c in self._state["conversations"]}
            imported_proj_ids: list[str] = []
            imported_conv_ids: list[str] = []
            ordered_agy_projs: list[dict[str, Any]] = []
            ordered_agy_convs: list[dict[str, Any]] = []

            for p_idx, agy_pid in enumerate(sorted_agy_pids):
                existing_p = existing_projs_by_agy.get(agy_pid)
                if agy_pid.startswith("diskproj_"):
                    local_proj_id = existing_p["id"] if existing_p else f"agyproj_d_{hashlib.sha1(agy_pid.encode('utf-8')).hexdigest()[:10]}"
                else:
                    local_proj_id = existing_p["id"] if existing_p else f"agyproj_{agy_pid[:12]}"
                expanded = (
                    bool(existing_p.get("expanded", True))
                    if existing_p is not None
                    else (p_idx < 3 if not had_agy_before else True)
                )
                proj_obj = {
                    "id": local_proj_id,
                    "name": final_proj_names[agy_pid][:40],
                    "expanded": expanded,
                    "source": "antigravity",
                    "antigravityProjectId": agy_pid,
                    "customName": bool(existing_p.get("customName", False)) if existing_p else False,
                }
                projs_by_id[local_proj_id] = proj_obj
                existing_projs_by_agy[agy_pid] = proj_obj
                imported_proj_ids.append(local_proj_id)
                ordered_agy_projs.append(proj_obj)

                items_sorted = sorted(
                    grouped[agy_pid],
                    key=lambda x: str((x.get("state") or {}).get("updateTime") or (x.get("metadata") or {}).get("createTime") or ""),
                    reverse=True,
                )
                for rc in items_sorted:
                    agy_id = str(rc["id"])
                    st = rc.get("state") or {}
                    ann = rc.get("annotations") or {}
                    meta = rc.get("metadata") or {}
                    existing_c = existing_convs_by_agy.get(agy_id)
                    local_conv_id = existing_c["id"] if existing_c else f"agyconv_{agy_id[:12]}"

                    upd_iso_local, _, _ = _parse_iso_to_local(str(st.get("updateTime") or meta.get("createTime") or ""))
                    title = str(ann.get("title") or "").strip() or _clean_preview(str(st.get("summary") or ""), 28) or agy_id[:8]
                    summary_sig = _clean_preview(str(st.get("summary") or ""), 120)
                    pinned = bool(ann.get("pinned") or ann.get("starred"))
                    run_state = str(st.get("runState") or "RUN_STATE_IDLE")

                    parsed_msgs, new_mtime, did_parse = parsed_cache[agy_id]
                    if did_parse:
                        old_msgs = self._load_messages_locked(local_conv_id)
                        local_tail = [m for m in old_msgs if m.get("origin") == "qq_local"]
                        merged = parsed_msgs + local_tail
                        self._save_messages_locked(local_conv_id, merged)
                        msg_count, last_prev, total_tok = _compute_message_stats(merged)
                    else:
                        msg_count = int(existing_c.get("messageCount") or 0) if existing_c else 0
                        last_prev = str(existing_c.get("lastMessagePreview") or "") if existing_c else ""
                        total_tok = int(existing_c.get("totalTokens") or 0) if existing_c else 0

                    conv_obj = {
                        "id": local_conv_id,
                        "projectId": local_proj_id,
                        "name": (existing_c["name"] if (existing_c and existing_c.get("customName")) else title)[:40],
                        "signature": (
                            existing_c["signature"]
                            if (existing_c and existing_c.get("customSignature"))
                            else (summary_sig or last_prev or "Antigravity 对话")
                        ),
                        "avatar": (
                            existing_c["avatar"]
                            if (existing_c and existing_c.get("customAvatar"))
                            else _deterministic_avatar(agy_id)
                        ),
                        "peerPortrait": (
                            existing_c.get("peerPortrait") or _deterministic_portrait(agy_id)
                            if existing_c
                            else _deterministic_portrait(agy_id)
                        ),
                        "vip": bool(existing_c.get("vip", False)) or pinned if existing_c else pinned,
                        "pinned": pinned or (bool(existing_c.get("pinned", False)) if existing_c else False),
                        "systemPrompt": str(existing_c.get("systemPrompt") or "") if existing_c else "",
                        "providerId": str(existing_c.get("providerId") or default_prov["id"]) if existing_c else default_prov["id"],
                        "model": str(existing_c.get("model") or default_model) if existing_c else default_model,
                        "temperature": float(existing_c.get("temperature", 0.7)) if existing_c else 0.7,
                        "multiTurn": bool(existing_c.get("multiTurn", True)) if existing_c else True,
                        "updatedAt": upd_iso_local,
                        "source": "antigravity",
                        "antigravityId": agy_id,
                        "antigravityProjectId": agy_pid,
                        "runState": run_state,
                        "messageCount": msg_count,
                        "lastMessagePreview": last_prev,
                        "totalTokens": total_tok,
                        "transcriptMtime": new_mtime,
                        "customAvatar": bool(existing_c.get("customAvatar", False)) if existing_c else False,
                        "customName": bool(existing_c.get("customName", False)) if existing_c else False,
                        "customSignature": bool(existing_c.get("customSignature", False)) if existing_c else False,
                    }
                    convs_by_id[local_conv_id] = conv_obj
                    imported_conv_ids.append(local_conv_id)
                    ordered_agy_convs.append(conv_obj)

            # Update state while preserving unselected existing projects & conversations
            if import_all:
                touched_p = {p["id"] for p in ordered_agy_projs}
                touched_c = {c["id"] for c in ordered_agy_convs}
                rest_p = [p for p in self._state["projects"] if p["id"] not in touched_p]
                rest_c = [c for c in self._state["conversations"] if c["id"] not in touched_c]
                self._state["projects"] = ordered_agy_projs + rest_p
                self._state["conversations"] = ordered_agy_convs + rest_c
            else:
                existing_p_order = [p["id"] for p in self._state["projects"]]
                self._state["projects"] = [projs_by_id[pid] for pid in existing_p_order if pid in projs_by_id]
                for p in ordered_agy_projs:
                    if p["id"] not in existing_p_order:
                        self._state["projects"].append(p)
                existing_c_order = [c["id"] for c in self._state["conversations"]]
                self._state["conversations"] = [convs_by_id[cid] for cid in existing_c_order if cid in convs_by_id]
                for c in ordered_agy_convs:
                    if c["id"] not in existing_c_order:
                        self._state["conversations"].insert(0, c)

            self._state["lastAntigravitySync"] = _now_iso()
            self._save_state_locked()

            return {
                "mode": mode,
                "importedProjects": len(imported_proj_ids),
                "importedConversations": len(imported_conv_ids),
                "updatedTranscripts": updated_transcripts,
                "projectNames": [p["name"] for p in ordered_agy_projs],
                "selectedConversationId": imported_conv_ids[0] if imported_conv_ids else None,
                "state": self.get_public_state(),
            }

    def sync_antigravity(self, force_reparse: bool = False) -> dict[str, Any]:
        res = self.import_antigravity(
            import_all=True,
            include_archived=False,
            remove_default_mocks=True,
            force_reparse=force_reparse,
        )
        return {
            "mode": res["mode"],
            "syncedProjects": res["importedProjects"],
            "syncedConversations": res["importedConversations"],
            "updatedTranscripts": res["updatedTranscripts"],
            "projectNames": res["projectNames"],
            "state": res["state"],
        }

    def import_file(self, args: dict[str, Any]) -> dict[str, Any]:
        fmt = str(args.get("format") or "auto").strip().lower()
        file_path_str = str(args.get("filePath") or "").strip()
        filename = str(args.get("filename") or "").strip()
        raw_text = ""

        if file_path_str:
            fp = Path(file_path_str).expanduser()
            if not fp.is_file():
                raise ValueError(f"未找到本地文件: {fp}")
            sz = fp.stat().st_size
            if sz > MAX_IMPORT_FILE_BYTES:
                raise ValueError(f"文件过大（{sz / (1024 * 1024):.1f} MiB），单次最多支持 50 MiB。")
            raw_text = fp.read_text(encoding="utf-8", errors="replace")
            if not filename:
                filename = fp.name
        else:
            raw_text = str(args.get("content") or "")
            if len(raw_text.encode("utf-8")) > MAX_IMPORT_CONTENT_BYTES:
                raise ValueError("上传内容超过 4 MiB，请改用「本地文件路径」方式导入大文件。")

        if not raw_text.strip():
            raise ValueError("导入内容为空，请选择文件、填写本地路径或粘贴文本。")

        fallback_name = re.sub(r"\.[^.]+$", "", filename).strip() or "导入对话"
        fallback_name = re.sub(r"^QQ2008_", "", fallback_name)

        # Auto-detect format
        detected = fmt
        parsed_json: Any = None
        if fmt in ("auto", "qq_backup", "chatgpt", "json"):
            stripped = raw_text.lstrip()
            if stripped.startswith(("{", "[")):
                try:
                    parsed_json = json.loads(raw_text)
                except json.JSONDecodeError as exc:
                    if fmt != "auto":
                        raise ValueError(f"JSON 解析失败: {exc}") from exc
        if detected == "auto":
            if isinstance(parsed_json, dict) and parsed_json.get("type") == "qq2008_backup":
                detected = "qq_backup"
            elif isinstance(parsed_json, list) and any(isinstance(x, dict) and isinstance(x.get("mapping"), dict) for x in parsed_json):
                detected = "chatgpt"
            elif parsed_json is not None:
                detected = "json"
            else:
                detected = "markdown"

        target_proj_id_arg = str(args.get("targetProjectId") or "").strip()
        new_proj_name = str(args.get("newProjectName") or "").strip()

        with self._lock:
            user_nick = str(self._state["profile"].get("nickname") or "我")
            active_pid = str(self._state["settings"]["activeProviderId"])
            providers = self._state["settings"]["providers"]
            default_prov = next((p for p in providers if p["id"] == active_pid), providers[0])
            default_model = str(default_prov["defaultModel"])

            imported_projects = 0
            imported_convs = 0
            imported_msgs = 0
            last_conv_id: str | None = None

            def _resolve_target_project(default_name: str) -> str:
                nonlocal imported_projects
                if new_proj_name:
                    existing = next((p for p in self._state["projects"] if p["name"] == new_proj_name[:40]), None)
                    if existing:
                        return existing["id"]
                    proj = {
                        "id": _uid("proj"),
                        "name": new_proj_name[:40],
                        "expanded": True,
                        "source": "local",
                        "customName": True,
                    }
                    self._state["projects"].append(proj)
                    imported_projects += 1
                    return proj["id"]
                if target_proj_id_arg and any(p["id"] == target_proj_id_arg for p in self._state["projects"]):
                    return target_proj_id_arg
                existing_def = next((p for p in self._state["projects"] if p["name"] == default_name), None)
                if existing_def:
                    return existing_def["id"]
                proj = {
                    "id": _uid("proj"),
                    "name": default_name[:40],
                    "expanded": True,
                    "source": "local",
                    "customName": True,
                }
                self._state["projects"].append(proj)
                imported_projects += 1
                return proj["id"]

            def _insert_conv(proj_id: str, entry: dict[str, Any], source: str = "local") -> str:
                nonlocal imported_convs, imported_msgs, last_conv_id
                cid = _uid("impconv")
                msgs = list(entry.get("messages") or [])
                if detected == "qq_backup":
                    for m in msgs:
                        if m.get("friendId") in friend_map:
                            m["friendId"] = friend_map[m["friendId"]]
                self._save_messages_locked(cid, msgs)
                cnt, prev, tok = _compute_message_stats(msgs)
                name = str(entry.get("name") or fallback_name).strip()[:40] or "导入对话"
                conv_obj: dict[str, Any] = {
                    "id": cid,
                    "projectId": proj_id,
                    "name": name,
                    "signature": str(entry.get("signature") or prev or "已导入对话")[:120],
                    "avatar": _sanitize_image_ref(entry.get("avatar"), PRESET_AVATARS, _deterministic_avatar(cid)),
                    "peerPortrait": _sanitize_image_ref(entry.get("peerPortrait"), PRESET_PORTRAITS, "portrait_peer"),
                    "vip": bool(entry.get("vip", False)),
                    "pinned": bool(entry.get("pinned", False)),
                    "systemPrompt": str(entry.get("systemPrompt") or "")[:4000],
                    "providerId": str(entry.get("providerId") or default_prov["id"]) if any(p["id"] == entry.get("providerId") for p in providers) else default_prov["id"],
                    "model": str(entry.get("model") or default_model),
                    "temperature": float(entry.get("temperature", 0.7)),
                    "multiTurn": bool(entry.get("multiTurn", True)),
                    "updatedAt": str(entry.get("updatedAt") or _now_iso()),
                    "source": source,
                    "messageCount": cnt,
                    "lastMessagePreview": prev,
                    "totalTokens": tok,
                    "customAvatar": False,
                    "customName": True,
                    "customSignature": True,
                }
                project = next(p for p in self._state["projects"] if p["id"] == proj_id)
                for k in ("hostProjectId", "hostProjectPath", "codexProjectId"):
                    if project.get(k):
                        conv_obj[k] = project[k]
                if detected == "qq_backup":
                    for k in ("topic", "memory", "friendMemory", "announcement"):
                        if entry.get(k):
                            conv_obj[k] = str(entry[k])[:4000]
                    if entry.get("team"):
                        conv_obj["team"] = True
                        conv_obj["members"] = [friend_map[x] for x in entry.get("members", []) if x in friend_map]
                    else:
                        conv_obj["friendId"] = friend_map.get(entry.get("friendId", entry.get("id")), cid)
                self._state["conversations"].insert(0, conv_obj)
                imported_convs += 1
                imported_msgs += cnt
                last_conv_id = cid
                return cid

            if detected == "qq_backup":
                if not isinstance(parsed_json, dict):
                    raise ValueError("QQ 2008 备份文件格式无效。")
                src_projs = parsed_json.get("projects") or []
                src_convs = parsed_json.get("conversations") or []
                friend_map = {sc.get("friendId", sc.get("id")): _uid("friend") for sc in src_convs if isinstance(sc, dict)}
                proj_map: dict[str, str] = {}
                for sp in src_projs:
                    if not isinstance(sp, dict):
                        continue
                    old_pid = str(sp.get("id") or "")
                    pname = str(sp.get("name") or "导入分组").strip()[:40]
                    if new_proj_name:
                        proj_map[old_pid] = _resolve_target_project(new_proj_name)
                        continue
                    existing = next((p for p in self._state["projects"] if p["name"] == pname), None)
                    if existing and existing.get("memory", "") == sp.get("memory", ""):
                        proj_map[old_pid] = existing["id"]
                    else:
                        if existing:
                            pname = pname[:34] + "（备份）"
                        new_pid = _uid("proj")
                        self._state["projects"].append({
                            "id": new_pid,
                            "name": pname,
                            "expanded": bool(sp.get("expanded", True)),
                            "source": "local",
                            "customName": True,
                        })
                        self._state["projects"][-1]["memory"] = str(sp.get("memory", ""))[:4000]
                        proj_map[old_pid] = new_pid
                        imported_projects += 1
                fallback_pid = _resolve_target_project("备份恢复") if not proj_map else next(iter(proj_map.values()))
                for sc in src_convs:
                    if not isinstance(sc, dict):
                        continue
                    pid = proj_map.get(str(sc.get("projectId") or ""), fallback_pid)
                    _insert_conv(pid, sc, source=str(sc.get("source") or "local"))
            elif detected == "chatgpt":
                chats = _parse_chatgpt_export(parsed_json, user_nick)
                if not chats:
                    raise ValueError("未在 ChatGPT 导出文件中解析到有效对话。")
                pid = _resolve_target_project("ChatGPT 导入")
                for ch in chats:
                    _insert_conv(pid, ch)
            elif detected == "json":
                chats = _parse_generic_json_chats(parsed_json, fallback_name, user_nick)
                if not chats:
                    raise ValueError("未能从 JSON 中解析到有效的对话消息（需包含 role/content）。")
                pid = _resolve_target_project("JSON 导入")
                for ch in chats:
                    _insert_conv(pid, ch)
            elif detected == "markdown":
                entry = _parse_markdown_chat(raw_text, fallback_name, user_nick)
                pid = _resolve_target_project("文档导入")
                _insert_conv(pid, entry)
            else:
                raise ValueError(f"不支持的导入格式: {detected}")

            self._save_state_locked()
            active_conv = (
                self.get_conversation_with_messages(last_conv_id, refresh_transcript=False)
                if last_conv_id
                else None
            )
            return {
                "detectedFormat": detected,
                "importedProjects": imported_projects,
                "importedConversations": imported_convs,
                "importedMessages": imported_msgs,
                "selectedConversationId": last_conv_id,
                "state": self.get_public_state(),
                "activeConversation": active_conv,
            }

    def export_backup(self, include_messages: bool = True) -> dict[str, Any]:
        with self._lock:
            self.backups_dir.mkdir(parents=True, exist_ok=True)
            convs_out: list[dict[str, Any]] = []
            msg_total = 0
            for c in self._state["conversations"]:
                item = {k: copy.deepcopy(v) for k, v in c.items() if k != "messages"}
                if include_messages:
                    msgs = self._load_messages_locked(c["id"])
                    item["messages"] = msgs
                    msg_total += len(msgs)
                convs_out.append(item)

            backup = {
                "type": "qq2008_backup",
                "version": 1,
                "exportedAt": _now_iso(),
                "profile": copy.deepcopy(self._state["profile"]),
                "projects": copy.deepcopy(self._state["projects"]),
                "conversations": convs_out,
            }
            ts = datetime.now().strftime("%Y%m%d_%H%M%S")
            filename = f"qq2008_backup_{ts}.json"
            out_path = self.backups_dir / filename
            _atomic_write_json(out_path, backup)
            raw_json = out_path.read_text(encoding="utf-8")
            size_bytes = len(raw_json.encode("utf-8"))

            result: dict[str, Any] = {
                "path": str(out_path),
                "filename": filename,
                "sizeKiB": round(size_bytes / 1024, 1),
                "projectCount": len(backup["projects"]),
                "conversationCount": len(convs_out),
                "messageCount": msg_total,
            }
            if size_bytes < MAX_BACKUP_INLINE_BYTES:
                result["jsonText"] = raw_json
            return result

    def workspace(self, args):
        action = args["action"]
        cid = str(args.get("conversationId", ""))
        with self._lock:
            if action == "find":
                return self.db.find(cid, str(args.get("query", "")).strip(), args.get("before"), args.get("favorites"))
            convs = self._state["conversations"]
            c = next((v for v in convs if v["id"] == cid), None)
            if not c:
                raise ValueError("会话不存在")
            fid = c.get("friendId", cid)
            if action == "star":
                self.db.star(cid, args["messageId"], args["value"])
                return {"ok": True}
            if action == "memory":
                for item in convs:
                    if not c.get("team") and item.get("friendId", item["id"]) == fid:
                        item["friendMemory"] = str(args.get("friendMemory", ""))[:4000]
                c["memory"] = str(args.get("memory", ""))[:4000]
                project = next(p for p in self._state["projects"] if p["id"] == c["projectId"])
                project["memory"] = str(args.get("projectMemory", ""))[:4000]
            elif action == "hide":
                c["hidden"] = bool(args["value"])
            elif action in ("topic", "team", "editTeam"):
                title = str(args.get("name", "")).strip()[:40]
                if not title:
                    raise ValueError("请输入名称")
                if action != "topic":
                    if self.host != "deepseek":
                        raise ValueError("固定群需要 DeepSeek Harness")
                    roster = list(dict.fromkeys(args.get("members", [])))
                    available = {v.get("friendId", v["id"]) for v in convs if not v.get("team")}
                    if not 1 <= len(roster) <= 6 or not set(roster) <= available:
                        raise ValueError("请选择 1 至 6 位好友")
                if action == "editTeam":
                    if not c.get("team") or cid in self.busy:
                        raise ValueError("当前无法修改群设置")
                else:
                    if action == "topic" and c.get("team"):
                        raise ValueError("请选择一位好友")
                    fields = {k: c[k] for k in ("projectId", "name", "providerId", "model", "temperature",
                              "avatar", "peerPortrait", "signature", "vip", "systemPrompt") if k in c}
                    if action == "team":
                        native = next(p for p in self._state["settings"]["providers"] if p["kind"] == "deepseek")
                        if args.get("projectId"):
                            if not any(p["id"] == args["projectId"] for p in self._state["projects"]):
                                raise ValueError("无效的项目")
                            fields["projectId"] = args["projectId"]
                        fields.update(name=title, signature="智能体讨论组", systemPrompt="", vip=False,
                                      providerId=native["id"], model=native["defaultModel"])
                    self.save_conversation(dict(fields, action="create"))
                    old, c = c, convs[0]
                    if action == "topic":
                        c.update(friendId=fid, topic=title, friendMemory=old.get("friendMemory", ""))
                    selected = set(args.get("messageIds", []))
                    if selected:
                        for row in self.db.load(cid):
                            if row.get("id") in selected and not row.get("error"):
                                self.append_message(c["id"], "user", "引用", f'「{row["sender"]}」{row["content"]}',
                                                    origin="quote", snapshot=False)
                if action != "topic":
                    c.update(name=title, team=True, members=roster, announcement=str(args.get("announcement", ""))[:4000])
            else:
                raise ValueError("未知操作")
            self._save_state_locked()
            return {"state": self.get_public_state(), "conversation": self.get_conversation_with_messages(c["id"], False)}

    def prepare_turn(self, conv, args):
        with self._lock:
            project = next((p for p in self._state["projects"] if p["id"] == conv["projectId"]), {})
            temporary = bool(args.get("groupChat") and not conv.get("team"))
            if temporary:
                # Only explicitly selected quotes and the current question go to invited agents.
                selected = set(args.get("messageIds", []))
                conv["messages"] = [dict(m, role="user", content="引用：" + str(m.get("content", "")))
                                    for m in conv["messages"][:-1] if m.get("id") in selected] + conv["messages"][-1:]
                conv["multiTurn"] = True
                conv["systemPrompt"] = ""
            else:
                notes = [conv.get("systemPrompt"), project.get("memory"), conv.get("friendMemory"),
                         conv.get("memory"), conv.get("announcement")]
                conv["systemPrompt"] = "\n".join(str(x) for x in notes if x)
            if not args.get("groupChat"):
                return
            guests = args.get("members", []) if temporary else conv.get("members", [])
            target = args.get("target")
            if target == "__leader__" and conv.get("team"):
                conv["delegates"] = []
                conv["systemPrompt"] += "\n本轮仅由群主回答，请勿调用子代理。"
                return
            if target:
                if target not in guests:
                    raise ValueError("目标好友不在群中")
                guests = [target]
            friends = {}
            for item in self._state["conversations"]:
                if not item.get("team"):
                    friends[item.get("friendId", item["id"])] = item
            if len(guests) > 6 or any(k not in friends for k in guests) or (not temporary and not guests):
                raise ValueError("群成员无效，请修改成员列表")
            conv["delegates"] = [
                {"friendId": k, "agentName": "qq-" + hashlib.sha256(k.encode()).hexdigest()[:12],
                 "name": friends[k]["name"], "role": friends[k].get("systemPrompt", "")}
                for k in guests
            ]

    def save_project(self, args: dict[str, Any]) -> dict[str, Any]:
        action = str(args.get("action") or "create").strip().lower()
        with self._lock:
            projects: list[dict[str, Any]] = self._state["projects"]
            if action == "create":
                name = str(args.get("name") or "").strip()
                if not name:
                    raise ValueError("分组名称不能为空。")
                proj = {
                    "id": _uid("proj"),
                    "name": name[:40],
                    "expanded": True,
                    "source": "local",
                    "customName": True,
                }
                projects.append(proj)
                self._save_state_locked()
                return {"project": copy.deepcopy(proj), "state": self.get_public_state()}

            project_id = str(args.get("projectId") or "").strip()
            target = next((p for p in projects if p["id"] == project_id), None)
            if target is None:
                raise ValueError(f"未找到分组: {project_id}")

            if action == "rename":
                name = str(args.get("name") or "").strip()
                if not name:
                    raise ValueError("分组名称不能为空。")
                target["name"] = name[:40]
                target["customName"] = True
            elif action == "toggle":
                if "expanded" in args:
                    target["expanded"] = bool(args["expanded"])
                else:
                    target["expanded"] = not bool(target.get("expanded", True))
            elif action == "delete":
                if len(projects) <= 1:
                    raise ValueError("至少需要保留一个 Project 分组。")
                remaining = [p for p in projects if p["id"] != project_id]
                delete_convs = bool(args.get("deleteConversations", False))
                affected = [c for c in self._state["conversations"] if c["projectId"] == project_id]
                if any(c["id"] in self.busy for c in affected):
                    raise ValueError("请先停止分组内的任务。")
                if delete_convs:
                    others = [c for c in self._state["conversations"] if c["projectId"] != project_id]
                    available = {c.get("friendId", c["id"]) for c in others if not c.get("team")}
                    if any(set(c.get("members", [])) - available for c in others):
                        raise ValueError("其他固定群仍在使用分组内的好友，请先调整群成员。")
                self._state["projects"] = remaining
                if delete_convs:
                    kept = []
                    for c in self._state["conversations"]:
                        if c["projectId"] == project_id:
                            self._delete_messages_locked(c["id"])
                        else:
                            kept.append(c)
                    self._state["conversations"] = kept
                else:
                    fallback = next((p for p in remaining if not p.get("hostProjectId")), remaining[0])
                    for c in affected:
                        c["projectId"] = fallback["id"]
                        if not c.get("hostThreadId"):
                            for key in ("hostProjectId", "hostProjectPath", "codexProjectId"):
                                if fallback.get(key):
                                    c[key] = fallback[key]
                                else:
                                    c.pop(key, None)
            else:
                raise ValueError(f"未知的分组操作: {action}")

            self._save_state_locked()
            return {"state": self.get_public_state()}

    def save_conversation(self, args: dict[str, Any]) -> dict[str, Any]:
        action = str(args.get("action") or "create").strip().lower()
        with self._lock:
            convs: list[dict[str, Any]] = self._state["conversations"]
            projects: list[dict[str, Any]] = self._state["projects"]
            providers: list[dict[str, Any]] = self._state["settings"]["providers"]

            if action == "create":
                name = str(args.get("name") or "").strip()
                if not name:
                    raise ValueError("好友 / 对话名称不能为空。")
                project_id = str(args.get("projectId") or (projects[0]["id"])).strip()
                target_proj = next((p for p in projects if p["id"] == project_id), projects[0])
                project_id = target_proj["id"]
                active_pid = str(args.get("providerId") or self._state["settings"]["activeProviderId"])
                prov = next((p for p in providers if p["id"] == active_pid), providers[0])
                model = str(args.get("model") or prov["defaultModel"]).strip() or prov["defaultModel"]
                temp = max(0.0, min(2.0, float(args.get("temperature", 0.7))))

                agy_id = None
                agy_proj_id = target_proj.get("antigravityProjectId")
                if bool(args.get("createInAntigravity")) and agy_proj_id:
                    addr, csrf = _ls_env()
                    if addr and csrf:
                        tier = "pro" if "pro" in model.lower() else ("flash_lite" if "lite" in model.lower() else "flash")
                        create_body: dict[str, Any] = {"title": name[:40], "model": tier}
                        if agy_proj_id != "outside-of-project":
                            create_body["projectId"] = agy_proj_id
                        try:
                            resp = _antigravity_rpc("CreateConversation", create_body)
                            created = resp.get("conversation") or {}
                            if created.get("id"):
                                agy_id = str(created["id"])
                        except Exception:
                            agy_id = None

                conv: dict[str, Any] = {
                    "id": _uid("conv"),
                    "projectId": project_id,
                    "name": name[:40],
                    "signature": str(args.get("signature") or "在线中，点击发送开始对话").strip()[:120],
                    "avatar": _sanitize_image_ref(args.get("avatar"), PRESET_AVATARS, _deterministic_avatar(name or _uid("av"))),
                    "peerPortrait": _sanitize_image_ref(args.get("peerPortrait"), PRESET_PORTRAITS, _deterministic_portrait(name or _uid("show"))),
                    "vip": bool(args.get("vip", False)),
                    "pinned": bool(args.get("pinned", False)),
                    "systemPrompt": str(args.get("systemPrompt") or "").strip()[:4000],
                    "providerId": prov["id"],
                    "model": model,
                    "temperature": round(temp, 2),
                    "multiTurn": bool(args.get("multiTurn", True)),
                    "updatedAt": _now_iso(),
                    "source": "antigravity" if agy_id else "local",
                    "messageCount": 0,
                    "lastMessagePreview": "",
                    "totalTokens": 0,
                    "customAvatar": True,
                    "customName": True,
                    "customSignature": True,
                }
                if agy_id:
                    conv["antigravityId"] = agy_id
                    conv["antigravityProjectId"] = agy_proj_id
                    conv["runState"] = "RUN_STATE_IDLE"

                for key in ("hostProjectId", "hostProjectPath", "codexProjectId"):
                    if target_proj.get(key):
                        conv[key] = target_proj[key]
                conv["friendId"] = conv["id"]
                convs.insert(0, conv)
                self._save_messages_locked(conv["id"], [])
                self._save_state_locked()
                full_conv = copy.deepcopy(conv)
                full_conv["messages"] = []
                return {"conversation": full_conv, "state": self.get_public_state()}

            conv_id = str(args.get("conversationId") or "").strip()
            target = next((c for c in convs if c["id"] == conv_id), None)
            if target is None:
                raise ValueError(f"未找到对话: {conv_id}")

            if action == "delete" and not target.get("team"):
                fid = target.get("friendId", conv_id)
                if any(fid in c.get("members", []) for c in convs) and not any(
                    c is not target and c.get("friendId", c["id"]) == fid for c in convs
                ):
                    raise ValueError("这位好友仍在固定群中，请先从群设置移除。")
            if action in ("delete", "clear") and conv_id in self.busy:
                raise ValueError("请先停止当前任务。")
            if action == "update":
                if target.get("team") and args.get("providerId", "deepseek") != "deepseek":
                    raise ValueError("固定群仅支持 DeepSeek Harness。")
                if "projectId" in args and any(p["id"] == str(args["projectId"]) for p in projects):
                    project = next(p for p in projects if p["id"] == str(args["projectId"]))
                    if target.get("hostThreadId") and project["id"] != target["projectId"]:
                        raise ValueError("宿主记录不能更换项目，请另开话题")
                    target["projectId"] = project["id"]
                    if not target.get("hostThreadId"):
                        for key in ("hostProjectId", "hostProjectPath", "codexProjectId"):
                            if project.get(key):
                                target[key] = project[key]
                            else:
                                target.pop(key, None)
                if "name" in args and str(args["name"]).strip():
                    target["name"] = str(args["name"]).strip()[:40]
                    target["customName"] = True
                if "signature" in args:
                    target["signature"] = str(args["signature"]).strip()[:120]
                    target["customSignature"] = True
                if "avatar" in args:
                    target["avatar"] = _sanitize_image_ref(args["avatar"], PRESET_AVATARS, target["avatar"])
                    target["customAvatar"] = True
                if "peerPortrait" in args:
                    target["peerPortrait"] = _sanitize_image_ref(
                        args["peerPortrait"], PRESET_PORTRAITS, target.get("peerPortrait", "portrait_peer")
                    )
                if "vip" in args:
                    target["vip"] = bool(args["vip"])
                if "pinned" in args:
                    target["pinned"] = bool(args["pinned"])
                if "systemPrompt" in args:
                    target["systemPrompt"] = str(args["systemPrompt"]).strip()[:4000]
                if "providerId" in args:
                    pid = str(args["providerId"]).strip()
                    if any(p["id"] == pid for p in providers):
                        target["providerId"] = pid
                if "model" in args and str(args["model"]).strip():
                    target["model"] = str(args["model"]).strip()[:120]
                if "temperature" in args:
                    t = max(0.0, min(2.0, float(args["temperature"])))
                    target["temperature"] = round(t, 2)
                if "multiTurn" in args:
                    target["multiTurn"] = bool(args["multiTurn"])
                target["updatedAt"] = _now_iso()

                if not target.get("team"):
                    fid = target.get("friendId", conv_id)
                    for sibling in convs:
                        if sibling.get("friendId", sibling["id"]) == fid and sibling is not target:
                            for key in ("name", "signature", "avatar", "peerPortrait", "vip", "systemPrompt"):
                                if key in args:
                                    sibling[key] = target[key]

                # Best-effort write-back to Antigravity for linked conversations
                if target.get("antigravityId") and ("name" in args or "pinned" in args):
                    addr, csrf = _ls_env()
                    if addr and csrf:
                        ann_upd: dict[str, Any] = {}
                        if "name" in args and str(args["name"]).strip():
                            ann_upd["title"] = target["name"]
                        if "pinned" in args:
                            ann_upd["pinned"] = bool(target["pinned"])
                        if ann_upd:
                            try:
                                _antigravity_rpc(
                                    "UpdateConversation",
                                    {"conversationId": target["antigravityId"], "annotations": ann_upd},
                                    timeout=5.0,
                                )
                            except Exception:
                                pass
            elif action == "clear":
                keep = [m for m in self._load_messages_locked(conv_id) if m.get("origin") == self.host] if target.get("hostThreadId") else []
                self._save_messages_locked(conv_id, keep)
                target["messageCount"], target["lastMessagePreview"], target["totalTokens"] = _compute_message_stats(keep)
                target["updatedAt"] = _now_iso()
                target["localStartId"] = ""
                agy_id = target.get("antigravityId")
                if agy_id:
                    tx_path = _antigravity_brain_dir() / str(agy_id) / ".system_generated" / "logs" / "transcript.jsonl"
                    if tx_path.is_file():
                        target["transcriptMtime"] = tx_path.stat().st_mtime
            elif action == "delete":
                self._state["conversations"] = [c for c in convs if c["id"] != conv_id]
                self._delete_messages_locked(conv_id)
                self._save_state_locked()
                return {"deletedId": conv_id, "state": self.get_public_state()}
            else:
                raise ValueError(f"未知的对话操作: {action}")

            self._save_state_locked()
            out_conv = {k: copy.deepcopy(v) for k, v in target.items() if k != "messages"}
            return {"conversation": out_conv, "state": self.get_public_state()}

    def save_profile(self, args: dict[str, Any]) -> dict[str, Any]:
        with self._lock:
            prof = self._state["profile"]
            if "nickname" in args and str(args["nickname"]).strip():
                prof["nickname"] = str(args["nickname"]).strip()[:30]
            if "status" in args and str(args["status"]) in ALLOWED_STATUSES:
                prof["status"] = str(args["status"])
            if "signature" in args:
                prof["signature"] = str(args["signature"]).strip()[:120]
            if "avatar" in args:
                prof["avatar"] = _sanitize_image_ref(args["avatar"], PRESET_AVATARS, prof["avatar"])
            if "myPortrait" in args:
                prof["myPortrait"] = _sanitize_image_ref(args["myPortrait"], PRESET_PORTRAITS, prof["myPortrait"])
            if "peerPortrait" in args:
                prof["peerPortrait"] = _sanitize_image_ref(args["peerPortrait"], PRESET_PORTRAITS, prof["peerPortrait"])
            self._save_state_locked()
            return {"state": self.get_public_state()}

    def save_settings(self, args: dict[str, Any]) -> dict[str, Any]:
        with self._lock:
            settings = self._state["settings"]
            providers: list[dict[str, Any]] = settings["providers"]
            secrets_dirty = False

            updates: list[dict[str, Any]] = []
            if isinstance(args.get("providers"), list):
                updates.extend([x for x in args["providers"] if isinstance(x, dict)])
            if isinstance(args.get("provider"), dict):
                updates.append(args["provider"])

            for upd in updates:
                pid = str(upd.get("id") or "").strip()
                if not pid:
                    continue
                target = next((p for p in providers if p["id"] == pid), None)
                if target is None:
                    continue
                if pid in NATIVE_BRIDGE_KINDS:
                    model = str(upd.get("defaultModel") or "").strip()
                    if model:
                        target["customModel"] = target.get("customModel", False) or model != target["defaultModel"]
                        target["defaultModel"] = model
                        target["models"] = list(dict.fromkeys([model, *_normalize_models_list(upd.get("models"), target["models"])]))
                    continue
                if "name" in upd and str(upd["name"]).strip():
                    target["name"] = str(upd["name"]).strip()[:40]
                if "kind" in upd and str(upd["kind"]) in ("antigravity", "gemini", "openai"):
                    if target.get("id") not in NATIVE_PROVIDER_KINDS:
                        target["kind"] = str(upd["kind"])
                if "baseUrl" in upd and str(upd["baseUrl"]).strip():
                    target["baseUrl"] = str(upd["baseUrl"]).strip().rstrip("/")
                if "models" in upd:
                    target["models"] = _normalize_models_list(upd["models"], target["models"])
                if "defaultModel" in upd and str(upd["defaultModel"]).strip():
                    dm = str(upd["defaultModel"]).strip()
                    target["defaultModel"] = dm
                    if dm not in target["models"]:
                        target["models"].insert(0, dm)
                if upd.get("clearKey") is True:
                    if pid in self._secrets:
                        del self._secrets[pid]
                        secrets_dirty = True
                elif "apiKey" in upd and isinstance(upd["apiKey"], str) and upd["apiKey"].strip():
                    self._secrets[pid] = upd["apiKey"].strip()
                    secrets_dirty = True

            if "activeProviderId" in args:
                pid = str(args["activeProviderId"]).strip()
                if any(p["id"] == pid for p in providers):
                    settings["activeProviderId"] = pid
            if "sendKey" in args and str(args["sendKey"]) in ALLOWED_SEND_KEYS:
                settings["sendKey"] = str(args["sendKey"])
            if "fontSize" in args and str(args["fontSize"]) in ALLOWED_FONT_SIZES:
                settings["fontSize"] = str(args["fontSize"])
            if "soundEnabled" in args:
                settings["soundEnabled"] = bool(args["soundEnabled"])
            if "demoMode" in args:
                settings["demoMode"] = bool(args["demoMode"])

            if secrets_dirty:
                self._save_secrets_locked()
            self._save_state_locked()
            return {"state": self.get_public_state()}

    def append_message(
        self,
        conversation_id: str,
        role: str,
        sender: str,
        content: str,
        model: str = "",
        provider_id: str = "",
        reasoning: str = "",
        usage: dict[str, int] | None = None,
        error: bool = False,
        origin: str = "qq_local",
        member: dict[str, Any] | None = None,
        turn_id: str = "",
        transient: bool = False,
        snapshot: bool = True,
    ) -> dict[str, Any]:
        with self._lock:
            target = next((c for c in self._state["conversations"] if c["id"] == conversation_id), None)
            if target is None:
                raise ValueError(f"未找到对话: {conversation_id}")
            msg: dict[str, Any] = {
                "id": _uid("msg"),
                "role": role,
                "sender": sender,
                "content": content,
                "time": _now_hhmmss(),
                "timestamp": time.time(),
                "model": model,
                "providerId": provider_id,
                "origin": origin,
            }
            if turn_id:
                msg["turnId"] = turn_id
            if transient:
                msg["excludeContext"] = True
            if member:
                msg["id"] = turn_id + ":" + member["id"]
                if member.get("friendId"):
                    msg["friendId"] = member["friendId"]
                for key in ("agentId", "time", "timestamp"):
                    msg[key] = member[key]
            if reasoning:
                msg["reasoning"] = reasoning
            if usage:
                msg["usage"] = usage
            if error:
                msg["error"] = True
            if self.db.append(conversation_id, msg):
                if target.get("hostThreadId") and not target.get("localStartId"):
                    target["localStartId"] = msg["id"]
                target["messageCount"] = target.get("messageCount", 0) + 1
                if not error:
                    target["lastMessagePreview"] = _clean_preview(content, 72)
                target["totalTokens"] = target.get("totalTokens", 0) + int((usage or {}).get("totalTokens") or 0)
            target["updatedAt"] = _now_iso()
            if not snapshot:
                self._save_state_locked()
                return msg
            self._save_state_locked()
            out = {k: copy.deepcopy(v) for k, v in target.items() if k != "messages"}
            out.update(self.db.page(conversation_id, MAX_RETURNED_MESSAGES_BYTES))
            return out

    def update_antigravity_models(self, models: list[str]) -> None:
        if not models:
            return
        with self._lock:
            for p in self._state["settings"]["providers"]:
                if p.get("id") == "antigravity" or p.get("kind") == "antigravity":
                    p["models"] = list(models)
                    if p.get("defaultModel") not in p["models"]:
                        p["defaultModel"] = "gemini-helium-high" if "gemini-helium-high" in p["models"] else p["models"][0]
                    self._save_state_locked()
                    return

    def bind_antigravity_after_turn(self, conversation_id: str, agy_id: str, bind_if_missing: bool = True) -> None:
        with self._lock:
            target = next((c for c in self._state["conversations"] if c["id"] == conversation_id), None)
            if target is None:
                return
            changed = False
            if agy_id and UUID_DIR_RE.match(agy_id) and bind_if_missing and not target.get("antigravityId"):
                target["antigravityId"] = agy_id
                target["source"] = "antigravity"
                changed = True
            cur_agy_id = str(target.get("antigravityId") or agy_id or "").strip()
            if cur_agy_id:
                tx_path = _antigravity_brain_dir() / cur_agy_id / ".system_generated" / "logs" / "transcript.jsonl"
                if tx_path.is_file():
                    target["transcriptMtime"] = tx_path.stat().st_mtime
                    changed = True
            if changed:
                self._save_state_locked()

    def get_project_by_id(self, project_id: str) -> dict[str, Any] | None:
        with self._lock:
            p = next((x for x in self._state["projects"] if x["id"] == project_id), None)
            return copy.deepcopy(p) if p else None

    def get_demo_mode(self) -> bool:
        with self._lock:
            return bool(self._state["settings"].get("demoMode", False))

    def get_nickname(self) -> str:
        with self._lock:
            return str(self._state["profile"].get("nickname") or "我")

    def export_conversation(self, conversation_id: str) -> dict[str, str]:
        conv = self.get_conversation_with_messages(conversation_id, refresh_transcript=True, cap_bytes=0)
        if conv is None:
            raise ValueError(f"未找到对话: {conversation_id}")
        with self._lock:
            proj = next((p for p in self._state["projects"] if p["id"] == conv["projectId"]), None)
            proj_name = proj["name"] if proj else "未分组"
        lines = [
            f"# 与 {conv['name']} 的聊天记录",
            "",
            f"- **分组 (Project)**: {proj_name}",
            f"- **来源**: {'Antigravity 导入' if conv.get('source') == 'antigravity' else 'QQ 2008 本地'}",
            f"- **签名**: {conv.get('signature', '')}",
            f"- **当前模型**: {conv.get('providerId', '')} / {conv.get('model', '')}",
            f"- **导出时间**: {_now_iso()}",
            "",
            "---",
            "",
        ]
        for m in conv.get("messages", []):
            sender = m.get("sender") or m.get("role")
            ts = m.get("time") or ""
            model_tag = f" `{m['model']}`" if m.get("model") else ""
            lines.append(f"### {sender}  {ts}{model_tag}")
            lines.append("")
            if m.get("reasoning"):
                lines.append(f"> 思考过程：{m['reasoning']}")
                lines.append("")
            lines.append(str(m.get("content") or ""))
            lines.append("")
        safe_name = re.sub(r'[<>:"/\\|?*]+', "_", conv["name"]).strip() or "chat"
        return {
            "filename": f"QQ2008_{safe_name}_{datetime.now().strftime('%Y%m%d_%H%M%S')}.md",
            "markdown": "\n".join(lines),
        }


@dataclass
class StreamJob:
    job_id: str
    conversation_id: str
    friend_name: str
    provider_id: str
    model: str
    status: str = "streaming"  # streaming | done | error | cancelled
    content: str = ""
    reasoning: str = ""
    error: str | None = None
    usage: dict[str, int] | None = None
    started_at: float = field(default_factory=time.time)
    finished_at: float | None = None
    members: list[dict[str, Any]] = field(default_factory=list)
    group_chat: bool = False
    target: str = ""
    participants: dict = field(default_factory=dict)
    request_id: str = ""
    on_member: Any = None
    split_at: int = 0
    progress: str = ""
    settled: threading.Event = field(default_factory=threading.Event)
    returned_antigravity_id: str = ""
    proc: subprocess.Popen[str] | None = field(default=None, repr=False)
    cancel_event: threading.Event = field(default_factory=threading.Event, repr=False)
    lock: threading.Lock = field(default_factory=threading.Lock, repr=False)


class ChatJobManager:
    """Background streaming LLM jobs backed by httpx."""

    def __init__(self, store: QQStore) -> None:
        self.store = store
        self._jobs: dict[str, StreamJob] = {}
        self._lock = threading.Lock()

        self._admit = threading.RLock()
        self._slots = threading.BoundedSemaphore(3)
        self._directories: dict[str, threading.Lock] = {}

    def running(self):
        with self._lock:
            return [{"jobId": j.job_id, "conversationId": j.conversation_id, "model": j.model,
                     "providerId": j.provider_id, "groupChat": j.group_chat, "target": j.target}
                    for j in self._jobs.values() if j.status == "streaming"]

    def test_provider(self, args: dict[str, Any]) -> dict[str, Any]:
        provider_id = str(args.get("providerId") or "antigravity").strip()
        override_url = str(args.get("baseUrl")).strip() if isinstance(args.get("baseUrl"), str) and args.get("baseUrl").strip() else None
        override_kind = str(args.get("kind")).strip() if isinstance(args.get("kind"), str) and args.get("kind").strip() else None
        override_key = str(args.get("apiKey")).strip() if isinstance(args.get("apiKey"), str) and args.get("apiKey").strip() else None

        cfg, api_key, key_source = self.store.get_provider_and_key(
            provider_id, override_base_url=override_url, override_kind=override_kind, override_key=override_key
        )
        base_url = cfg["baseUrl"].rstrip("/")
        kind = cfg["kind"]

        if kind in NATIVE_BRIDGE_KINDS:
            start = time.monotonic()
            self.store.prepare_host(refresh=True)
            p = self.store._native_provider
            if not p:
                return {"ok": False, "modelCount": 0, "error": f"未检测到 {kind} 原生引擎", "latencyMs": int(1000 * (time.monotonic() - start))}
            return dict(ok=p["hasKey"], modelCount=len(p["models"]), error=p["keyHint"],
                        accountHint=p["keyHint"], latencyMs=int(1000 * (time.monotonic() - start)))
        if kind == "antigravity":
            t0 = time.perf_counter()
            st = _probe_agy_status(force_refresh=True)
            latency_ms = int((time.perf_counter() - t0) * 1000)
            if not st["installed"]:
                return {
                    "ok": False,
                    "latencyMs": latency_ms,
                    "error": "未检测到官方 Antigravity CLI (agy)。请在 PowerShell 运行: irm https://antigravity.google/cli/install.ps1 | iex",
                    "keySource": "none",
                }
            if not st["loggedIn"]:
                return {
                    "ok": False,
                    "latencyMs": latency_ms,
                    "error": f"{st.get('error') or '尚未登录'}（请在 PowerShell 运行 agy login 完成一次浏览器授权）",
                    "keySource": "none",
                }
            models = st.get("models") or []
            if models:
                self.store.update_antigravity_models(models)
            return {
                "ok": True,
                "statusCode": 200,
                "latencyMs": latency_ms,
                "modelCount": len(models),
                "sampleModels": models[:12],
                "keySource": "antigravity",
                "accountHint": st.get("accountHint") or "",
            }

        if httpx is None:
            return {"ok": False, "error": "当前 Python 环境未安装 httpx。"}

        if kind == "gemini" and not api_key:
            return {"ok": False, "error": "未配置 Gemini API Key，请先填入 Key 或启用环境变量 GEMINI_API_KEY。", "keySource": key_source}
        if kind == "openai" and not api_key and not _is_localhost_url(base_url):
            return {"ok": False, "error": f"未配置 {cfg['name']} API Key，请先输入 Key 后再测试。", "keySource": key_source}

        t0 = time.perf_counter()
        try:
            with httpx.Client(timeout=httpx.Timeout(connect=10.0, read=12.0, write=10.0, pool=10.0), trust_env=True) as client:
                if kind == "gemini":
                    url = f"{base_url}/models?key={quote(api_key, safe='')}"
                    resp = client.get(url)
                else:
                    headers = {"Authorization": f"Bearer {api_key}"} if api_key else {}
                    resp = client.get(f"{base_url}/models", headers=headers)

            latency_ms = int((time.perf_counter() - t0) * 1000)
            if resp.status_code != 200:
                snippet = _scrub_secret(resp.text[:260], api_key)
                return {
                    "ok": False,
                    "statusCode": resp.status_code,
                    "latencyMs": latency_ms,
                    "error": f"HTTP {resp.status_code}: {snippet}",
                }

            data = resp.json()
            models: list[str] = []
            if kind == "gemini":
                for item in (data.get("models") or []):
                    name = str(item.get("name") or "")
                    if name.startswith("models/"):
                        name = name[len("models/") :]
                    if name:
                        models.append(name)
            else:
                for item in (data.get("data") or []):
                    mid = str(item.get("id") or "")
                    if mid:
                        models.append(mid)

            return {
                "ok": True,
                "statusCode": 200,
                "latencyMs": latency_ms,
                "modelCount": len(models),
                "sampleModels": models[:12],
                "keySource": key_source,
            }
        except Exception as exc:
            latency_ms = int((time.perf_counter() - t0) * 1000)
            return {
                "ok": False,
                "latencyMs": latency_ms,
                "error": _scrub_secret(f"{type(exc).__name__}: {exc}", api_key),
            }

    def start_send(self, args: dict[str, Any]) -> dict[str, Any]:
        with self._admit:
            cid = str(args.get("conversationId") or "").strip()
            key = str(args.get("requestId") or _uid("req"))
            prior = self.store.db.request(key)
            if prior:
                if prior[0] != cid or prior[1] not in self._jobs:
                    raise ValueError("此请求已受理，请查看历史记录，避免重复发送。")
                return {"jobId": prior[1], "conversation": self.store.get_conversation_with_messages(cid, False)}
            with self.store._lock:
                if cid in self.store.busy:
                    raise ValueError("这条话题正在回复，请稍后发送。")
                self.store.busy.add(cid)
            try:
                return self._start(args, key)
            except Exception:
                with self.store._lock:
                    self.store.busy.discard(cid)
                raise

    def _start(self, args, key):
        conv_id = str(args.get("conversationId") or "").strip()
        content = str(args.get("content") or "").strip()
        if not conv_id:
            raise ValueError("conversationId 不能为空。")
        if not content:
            raise ValueError("消息内容不能为空。")

        conv = self.turn_context(conv_id, args)
        if conv is None:
            raise ValueError(f"未找到对话: {conv_id}")

        group_chat = args.get("groupChat") is True
        if group_chat:
            provider = args.get("providerId") or conv["providerId"]
            if (self.store.host != "deepseek" or self.store.get_demo_mode()
                    or self.store.get_provider_and_key(provider)[0]["kind"] != "deepseek"):
                raise ValueError("群聊需要选择 DeepSeek Harness 原生服务并关闭演示模式。")

        if conv.get("team") and not group_chat:
            raise ValueError("固定群必须使用群聊模式")
        conv["messages"].append({"role": "user", "content": content})
        self.store.prepare_turn(conv, args)
        # Persist inline splitter overrides when provided
        upd: dict[str, Any] = {"action": "update", "conversationId": conv_id}
        changed = False
        for field_name in ("providerId", "model", "temperature", "multiTurn"):
            if field_name in args and args[field_name] is not None:
                upd[field_name] = args[field_name]
                changed = True
        if changed:
            persisted = self.store.save_conversation(upd)["conversation"]
            for k in ("providerId", "model", "temperature", "multiTurn"):
                if k in upd and not (group_chat and not conv.get("team") and k == "multiTurn"):
                    conv[k] = persisted[k]

        demo_mode = self.store.get_demo_mode()
        cfg, _, _ = self.store.get_provider_and_key(conv["providerId"])
        msg_origin = "antigravity" if (not demo_mode and cfg["kind"] == "antigravity") else "qq_local"

        turn_id = _uid("job")
        nickname = self.store.get_nickname()
        conv_after_user = self.store.append_message(
            conversation_id=conv_id,
            role="user",
            sender=nickname,
            content=content,
            model="",
            provider_id=(cfg["id"] if msg_origin == "antigravity" else ""),
            origin=msg_origin, turn_id=turn_id,
        )
        conv_full_snapshot = conv
        provider_id = conv_after_user["providerId"]
        model = conv_after_user["model"]
        demo_mode = self.store.get_demo_mode()

        job = StreamJob(
            job_id=turn_id, request_id=key,
            conversation_id=conv_id,
            friend_name="群主" if conv.get("team") else conv_after_user["name"],
            provider_id=provider_id,
            group_chat=group_chat, target=args.get("target") or "",
            model=("demo-2008" if demo_mode else model),
        )
        with self._lock:
            self._jobs[job.job_id] = job
            if len(self._jobs) > 60:
                oldest = sorted(self._jobs.values(), key=lambda j: j.started_at)[:-40]
                for item in oldest:
                    if item.status != "streaming":
                        self._jobs.pop(item.job_id, None)

        self.store.db.record(key, job)
        directory = conv.get("hostProjectPath")
        guard = self._directories.setdefault(os.path.normcase(os.path.abspath(directory)), threading.Lock()) if directory and not demo_mode and cfg["kind"] in NATIVE_BRIDGE_KINDS else threading.Lock()
        job.progress = "排队中"
        thread = threading.Thread(
            target=self._scheduled,
            args=(job, conv_full_snapshot, demo_mode, guard),
            daemon=True,
        )
        thread.start()

        return {
            "jobId": job.job_id,
            "conversation": conv_after_user,
        }

    def _scheduled(self, job, conv, demo_mode, guard):
        acquired = []
        try:
            for lock in (guard, self._slots):
                while not lock.acquire(timeout=0.15):
                    if job.cancel_event.is_set():
                        return
                acquired.append(lock)
            if not job.cancel_event.is_set():
                job.progress = "等待群友回复" if job.group_chat and job.target != "__leader__" else "正在输入"
                self._run_job(job, conv, demo_mode)
        finally:
            for lock in reversed(acquired):
                lock.release()
            with self.store._lock:
                self.store.busy.discard(job.conversation_id)
            if job.status == "streaming":
                job.status = "cancelled" if job.cancel_event.is_set() else "error"
            self.store.db.record(job.request_id, job)
            job.settled.set()

    def _run_job(self, job: StreamJob, conv_snapshot: dict[str, Any], demo_mode: bool) -> None:
        saved = set()

        def save_member(member):
            if member["id"] in saved:
                return
            if member.get("leadText", "").strip():
                self.store.append_message(job.conversation_id, "assistant", job.friend_name, member["leadText"],
                                          job.model, job.provider_id, turn_id=job.job_id, snapshot=False)
            self.store.append_message(
                job.conversation_id, "assistant", member["sender"], member["content"],
                member["model"], job.provider_id, member=member, turn_id=job.job_id,
                transient=member["model"] == "任务通知", snapshot=False)
            saved.add(member["id"])

        job.on_member = save_member
        try:
            if demo_mode:
                self._stream_demo(job, conv_snapshot)
            else:
                cfg, api_key, _ = self.store.get_provider_and_key(conv_snapshot["providerId"])
                if cfg["kind"] in NATIVE_BRIDGE_KINDS:
                    get_adapter(cfg["kind"]).stream(job, conv_snapshot, self._build_history(conv_snapshot))
                elif cfg["kind"] == "antigravity":
                    self._stream_antigravity(job, conv_snapshot, cfg)
                else:
                    if cfg["kind"] == "gemini" and not api_key:
                        raise RuntimeError(
                            "MISSING_API_KEY:尚未配置 Google Gemini API Key。请打开系统设置，或切换为当前宿主的原生模型。"
                        )
                    if cfg["kind"] == "openai" and not api_key and not _is_localhost_url(cfg["baseUrl"]):
                        raise RuntimeError(
                            f"MISSING_API_KEY:尚未配置 {cfg['name']} API Key。请点击左侧「系统设置」填入 Key，或切换为「Antigravity 原生模型」免 Key 使用。"
                        )
                    if cfg["kind"] == "gemini":
                        self._stream_gemini(job, conv_snapshot, cfg, api_key)
                    else:
                        self._stream_openai(job, conv_snapshot, cfg, api_key)

        except Exception as exc:
            if not job.cancel_event.is_set():
                job.error = _scrub_secret(str(exc), locals().get("api_key", "")) or "生成失败"
        finally:
            cancelled = job.cancel_event.is_set()
            try:
                for member in job.members:
                    save_member(member)
                tail = job.content[job.split_at:]
                if tail.strip():
                    suffix = " (已停止)" if cancelled else " (中断)" if job.error else ""
                    self.store.append_message(
                        job.conversation_id, "assistant", job.friend_name, tail, job.model + suffix,
                        job.provider_id, job.reasoning, job.usage, turn_id=job.job_id, snapshot=False,
                        transient=bool(suffix),
                        origin="antigravity" if not demo_mode and job.provider_id == "antigravity" else "qq_local")
                if job.error:
                    self.store.append_message(job.conversation_id, "assistant", "系统提示", job.error,
                                              "API 错误", job.provider_id, error=True, turn_id=job.job_id, snapshot=False)
                if not demo_mode and job.provider_id == "antigravity" and job.returned_antigravity_id:
                    self.store.bind_antigravity_after_turn(job.conversation_id, job.returned_antigravity_id,
                                                           bind_if_missing=bool(conv_snapshot.get("multiTurn", True)))
            except Exception as exc:
                job.error = f"保存回复失败：{exc}"
            with job.lock:
                job.status = "cancelled" if cancelled else "error" if job.error else "done"
                job.finished_at = time.time()
                job.on_member = None

    @staticmethod
    def _eligible(m):
        return (m.get("role") in ("user", "assistant") and not m.get("error") and not m.get("excludeContext")
                and m.get("model") not in ("任务通知", "系统欢迎") and bool(str(m.get("content") or "").strip()))

    def turn_context(self, cid, args, refresh=True):
        if self.store.host == "antigravity":
            return self.store.get_conversation_with_messages(cid, refresh, cap_bytes=0)
        with self.store._lock:
            conv = self.store.get_conversation_summary(cid)
            if conv:
                temporary = args.get("groupChat") and not conv.get("team")
                selected = args.get("messageIds", []) if temporary else None
                conv["messages"] = self.store.db.context(cid, MAX_HISTORY_MESSAGES, self._eligible, selected)
            return conv

    def _build_history(self, conv_snapshot: dict[str, Any]) -> list[dict[str, str]]:
        valid = [
            {"role": m["role"], "content": (f'[{m["sender"]}] ' if m.get("agentId") else "") + str(m["content"])}
            for m in conv_snapshot.get("messages", [])
            if self._eligible(m)
        ]
        if not conv_snapshot.get("multiTurn", True):
            for item in reversed(valid):
                if item["role"] == "user":
                    return [item]
            return []
        # Do not drop the question at the start of a turn.
        window = valid[-MAX_HISTORY_MESSAGES:]
        first = next((i for i, row in enumerate(window) if row["role"] == "user"), 0)
        return window[first:]

    def _stream_demo(self, job: StreamJob, conv_snapshot: dict[str, Any]) -> None:
        history = self._build_history(conv_snapshot)
        last_user = history[-1]["content"] if history else ""
        turns = len([m for m in history if m["role"] == "user"])
        reply = (
            f"滴答！收到你的消息啦：「{last_user}」\n\n"
            f"- 当前好友：**{conv_snapshot['name']}**（离线演示模式）\n"
            f"- 记忆模式：{'多轮记忆（第 ' + str(turns) + ' 轮）' if conv_snapshot.get('multiTurn', True) else '单轮无记忆'}\n"
            f"- 当前设定模型：`{conv_snapshot['providerId']} / {conv_snapshot['model']}`（温度 {conv_snapshot.get('temperature', 0.7)}）\n\n"
            "等你在左侧竖排栏「系统设置」填入真实的 Gemini / OpenAI / DeepSeek 或本地兼容 API Key，并关闭演示模式，我就能立刻用真实大模型和你畅聊啦！"
        )
        chunks = [reply[i : i + 6] for i in range(0, len(reply), 6)]
        for ch in chunks:
            if job.cancel_event.is_set():
                return
            with job.lock:
                job.content += ch
            time.sleep(0.03)
        with job.lock:
            job.usage = {
                "inputTokens": max(1, len(last_user)),
                "outputTokens": max(1, len(reply)),
                "totalTokens": max(2, len(last_user) + len(reply)),
            }

    def _stream_antigravity(
        self, job: StreamJob, conv_snapshot: dict[str, Any], cfg: dict[str, Any]
    ) -> None:
        exe = _find_agy_exe()
        if not exe:
            raise RuntimeError(
                "MISSING_AGY_CLI:未检测到官方 Antigravity CLI (agy)，请在 PowerShell 运行 irm https://antigravity.google/cli/install.ps1 | iex 安装。"
            )

        agy_id = str(conv_snapshot.get("antigravityId") or "").strip()
        is_valid_uuid = bool(UUID_DIR_RE.match(agy_id))
        multi_turn = bool(conv_snapshot.get("multiTurn", True))
        history = [
            m for m in conv_snapshot.get("messages", [])
            if m.get("role") in ("user", "assistant")
            and not m.get("error")
            and str(m.get("content") or "").strip()
        ]
        latest_user = ""
        latest_idx = -1
        for i in range(len(history) - 1, -1, -1):
            if history[i]["role"] == "user":
                latest_user = str(history[i]["content"]).strip()
                latest_idx = i
                break
        if not latest_user:
            raise RuntimeError("消息内容不能为空。")

        if multi_turn and is_valid_uuid:
            prompt_text = latest_user
        else:
            sections: list[str] = []
            sys_prompt = str(conv_snapshot.get("systemPrompt") or "").strip()
            if sys_prompt:
                sections.append(f"[角色设定]\n{sys_prompt}")
            if multi_turn and latest_idx > 0:
                prior = history[max(0, latest_idx - 12) : latest_idx]
                lines: list[str] = []
                for pm in prior:
                    role_lbl = "用户" if pm["role"] == "user" else "助手"
                    snippet = str(pm["content"]).strip()[:1200]
                    lines.append(f"{role_lbl}: {snippet}")
                if lines:
                    sections.append("[历史对话上下文]\n" + "\n".join(lines))
            if sections:
                prompt_text = "\n\n".join(sections) + f"\n\n[当前消息]\n{latest_user}"
            else:
                prompt_text = latest_user

        cmd = [
            exe,
            "--input-format", "stream-json",
            "--output-format", "stream-json",
            "--print-timeout", "10m",
        ]
        model = str(conv_snapshot.get("model") or cfg.get("defaultModel") or "").strip()
        if model:
            cmd.extend(["--model", model])
        if multi_turn and is_valid_uuid:
            cmd.extend(["--conversation", agy_id])
        else:
            proj = self.store.get_project_by_id(str(conv_snapshot.get("projectId") or ""))
            agy_proj_id = str((proj or {}).get("antigravityProjectId") or "").strip()
            if agy_proj_id and agy_proj_id != "outside-of-project" and not agy_proj_id.startswith("diskproj_"):
                cmd.extend(["--project", agy_proj_id])

        cwd_path = self.store.data_dir / "agy_cwd"
        cwd_path.mkdir(parents=True, exist_ok=True)
        create_flags = getattr(subprocess, "CREATE_NO_WINDOW", 0)

        proc = subprocess.Popen(
            cmd,
            stdin=subprocess.PIPE,
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            text=True,
            encoding="utf-8",
            errors="replace",
            env=_clean_agy_env(),
            cwd=str(cwd_path),
            creationflags=create_flags,
        )
        with job.lock:
            job.proc = proc

        stderr_chunks: list[str] = []

        def _drain_stderr() -> None:
            if proc.stderr is None:
                return
            try:
                for ln in proc.stderr:
                    if len(stderr_chunks) < 80:
                        stderr_chunks.append(ln)
            except Exception:
                pass

        stderr_thread = threading.Thread(target=_drain_stderr, daemon=True)
        stderr_thread.start()

        try:
            assert proc.stdin is not None
            msg_line = json.dumps({"event": "user", "message": {"content": prompt_text}}, ensure_ascii=False) + "\n"
            proc.stdin.write(msg_line)
            proc.stdin.flush()
            proc.stdin.close()

            seen_tools: set[int] = set()
            result_error = ""
            assert proc.stdout is not None
            for raw_line in proc.stdout:
                if job.cancel_event.is_set():
                    try:
                        proc.terminate()
                    except Exception:
                        pass
                    return
                line = raw_line.strip()
                if not line:
                    continue
                try:
                    ev = json.loads(line)
                except json.JSONDecodeError:
                    continue

                ev_type = ev.get("event")
                cid = ev.get("conversation_id")
                if isinstance(cid, str) and cid.strip():
                    with job.lock:
                        job.returned_antigravity_id = cid.strip()

                if ev_type == "step_update":
                    su = ev.get("step_update") or {}
                    scid = su.get("conversation_id")
                    if isinstance(scid, str) and scid.strip():
                        with job.lock:
                            job.returned_antigravity_id = scid.strip()
                    td = su.get("text_delta")
                    thd = su.get("thinking_delta")
                    step_type = su.get("step_type")
                    step_idx = su.get("step_index")
                    tool_name = su.get("tool_name")
                    u = su.get("usage")
                    with job.lock:
                        if isinstance(td, str) and td:
                            job.content += td
                        if isinstance(thd, str) and thd:
                            job.reasoning += thd
                        if step_type == "tool" and tool_name and isinstance(step_idx, int) and step_idx not in seen_tools:
                            seen_tools.add(step_idx)
                            job.reasoning += f"[调用工具] {tool_name}\n"
                        if isinstance(u, dict):
                            inp = int(u.get("input_tokens") or 0)
                            out = int(u.get("output_tokens") or 0)
                            tot = int(u.get("total_tokens") or (inp + out))
                            job.usage = {"inputTokens": inp, "outputTokens": out, "totalTokens": tot}
                elif ev_type == "result":
                    res = ev.get("result") or {}
                    rcid = res.get("conversation_id")
                    if isinstance(rcid, str) and rcid.strip():
                        with job.lock:
                            job.returned_antigravity_id = rcid.strip()
                    u = res.get("usage")
                    if isinstance(u, dict):
                        inp = int(u.get("input_tokens") or 0)
                        out = int(u.get("output_tokens") or 0)
                        tot = int(u.get("total_tokens") or (inp + out))
                        with job.lock:
                            job.usage = {"inputTokens": inp, "outputTokens": out, "totalTokens": tot}
                    status = str(res.get("status") or "").upper()
                    if status == "ERROR" or res.get("error"):
                        result_error = str(res.get("error") or f"Antigravity 返回错误状态: {status}")
                    elif isinstance(res.get("response"), str) and res["response"].strip():
                        with job.lock:
                            if not job.content.strip():
                                job.content = res["response"].strip()

            try:
                proc.wait(timeout=15)
            except subprocess.TimeoutExpired:
                proc.kill()
            stderr_thread.join(timeout=2)
            stderr_text = "".join(stderr_chunks).strip()

            if result_error:
                if re.search(r"auth|login|sign\s*in|credential|unauthorized", result_error, re.I):
                    raise RuntimeError(
                        f"ANTIGRAVITY_AUTH_REQUIRED:{result_error}（请在 PowerShell 运行 agy login 完成一次浏览器授权）"
                    )
                raise RuntimeError(f"Antigravity 错误: {result_error}")

            with job.lock:
                has_text = bool(job.content.strip())
            if proc.returncode not in (0, None) and not has_text:
                err_detail = stderr_text[:400] or f"退出码 {proc.returncode}"
                if re.search(r"auth|login|sign\s*in|credential|unauthorized", err_detail, re.I):
                    raise RuntimeError(
                        f"ANTIGRAVITY_AUTH_REQUIRED:{err_detail}（请在 PowerShell 运行 agy login 完成一次浏览器授权）"
                    )
                raise RuntimeError(f"Antigravity 调用失败: {err_detail}")
            if not has_text:
                raise RuntimeError("Antigravity 返回了空内容，请检查当前模型名称与配额是否可用。")
        finally:
            with job.lock:
                job.proc = None
            if proc.poll() is None:
                try:
                    proc.terminate()
                except Exception:
                    pass

    def _stream_gemini(
        self, job: StreamJob, conv_snapshot: dict[str, Any], cfg: dict[str, Any], api_key: str
    ) -> None:
        if httpx is None:
            raise RuntimeError("当前 Python 环境未安装 httpx，无法发起 API 请求。")
        base_url = cfg["baseUrl"].rstrip("/")
        model = _normalize_gemini_model(conv_snapshot["model"])
        url = f"{base_url}/models/{quote(model, safe='.-_')}:streamGenerateContent?alt=sse&key={quote(api_key, safe='')}"

        history = self._build_history(conv_snapshot)
        contents = [
            {
                "role": "model" if item["role"] == "assistant" else "user",
                "parts": [{"text": item["content"]}],
            }
            for item in history
        ]
        body: dict[str, Any] = {
            "contents": contents,
            "generationConfig": {"temperature": float(conv_snapshot.get("temperature", 0.7))},
        }
        sys_prompt = str(conv_snapshot.get("systemPrompt") or "").strip()
        if sys_prompt:
            body["system_instruction"] = {"parts": [{"text": sys_prompt}]}

        timeout = httpx.Timeout(connect=15.0, read=120.0, write=30.0, pool=15.0)
        with httpx.Client(timeout=timeout, trust_env=True) as client:
            with client.stream("POST", url, json=body, headers={"Content-Type": "application/json"}) as resp:
                if resp.status_code != 200:
                    err_body = _scrub_secret(resp.read().decode("utf-8", errors="replace")[:400], api_key)
                    raise RuntimeError(f"Gemini 请求失败 (HTTP {resp.status_code}): {err_body}")
                for line in resp.iter_lines():
                    if job.cancel_event.is_set():
                        return
                    text_delta, reasoning_delta, usage, done = parse_gemini_sse_line(line)
                    if text_delta or reasoning_delta or usage:
                        with job.lock:
                            if text_delta:
                                job.content += text_delta
                            if reasoning_delta:
                                job.reasoning += reasoning_delta
                            if usage:
                                job.usage = usage
                    if done:
                        break

        with job.lock:
            if not job.content.strip():
                raise RuntimeError("Gemini 返回了空内容，请检查模型名称是否支持或配额是否可用。")

    def _stream_openai(
        self, job: StreamJob, conv_snapshot: dict[str, Any], cfg: dict[str, Any], api_key: str
    ) -> None:
        if httpx is None:
            raise RuntimeError("当前 Python 环境未安装 httpx，无法发起 API 请求。")
        base_url = cfg["baseUrl"].rstrip("/")
        url = f"{base_url}/chat/completions"

        messages: list[dict[str, str]] = []
        sys_prompt = str(conv_snapshot.get("systemPrompt") or "").strip()
        if sys_prompt:
            messages.append({"role": "system", "content": sys_prompt})
        messages.extend(self._build_history(conv_snapshot))

        body: dict[str, Any] = {
            "model": conv_snapshot["model"],
            "messages": messages,
            "temperature": float(conv_snapshot.get("temperature", 0.7)),
            "stream": True,
        }
        headers = {"Content-Type": "application/json"}
        if api_key:
            headers["Authorization"] = f"Bearer {api_key}"

        timeout = httpx.Timeout(connect=15.0, read=120.0, write=30.0, pool=15.0)
        with httpx.Client(timeout=timeout, trust_env=True) as client:
            with client.stream("POST", url, json=body, headers=headers) as resp:
                if resp.status_code != 200:
                    err_body = _scrub_secret(resp.read().decode("utf-8", errors="replace")[:400], api_key)
                    raise RuntimeError(f"{cfg['name']} 请求失败 (HTTP {resp.status_code}): {err_body}")
                for line in resp.iter_lines():
                    if job.cancel_event.is_set():
                        return
                    text_delta, reasoning_delta, usage, done = parse_openai_sse_line(line)
                    if text_delta or reasoning_delta or usage:
                        with job.lock:
                            if text_delta:
                                job.content += text_delta
                            if reasoning_delta:
                                job.reasoning += reasoning_delta
                            if usage:
                                job.usage = usage
                    if done:
                        break

        with job.lock:
            if not job.content.strip():
                raise RuntimeError(f"{cfg['name']} 返回了空内容，请检查模型名与接口地址是否正确。")

    def poll_job(self, job_id: str, cursor=None) -> dict[str, Any]:
        with self._lock:
            job = self._jobs.get(job_id)
        if job is None:
            raise ValueError(f"未找到任务: {job_id}")
        with job.lock:
            data: dict[str, Any] = {
                "jobId": job.job_id,
                "conversationId": job.conversation_id,
                "status": job.status,
                "content": job.content,
                **({"members": list(job.members)} if job.members else {}),
                "reasoning": job.reasoning,
                "error": job.error,
                "usage": job.usage,
                "model": job.model,
            }
            data["progress"] = job.progress
            data["participants"] = dict(job.participants)
            if isinstance(cursor, dict):
                # Python string offsets are opaque to clients (including for emoji).
                data["delta"] = True
                data["cursor"] = {}
                for key in ("content", "reasoning", "members"):
                    full = data.get(key, [] if key == "members" else "")
                    offset = int(cursor.get(key, 0))
                    data["cursor"][key] = len(full)
                    data[key] = full[offset:]
        if data["status"] != "streaming":
            data["conversation"] = self.store.get_conversation_with_messages(
                job.conversation_id, refresh_transcript=False
            )
        return data

    def cancel_job(self, job_id: str) -> dict[str, Any]:
        with self._lock:
            job = self._jobs.get(job_id)
        if job is None:
            raise ValueError(f"未找到任务: {job_id}")
        job.cancel_event.set()
        proc_to_stop = None
        with job.lock:
            job.progress = "正在停止"
            proc_to_stop = job.proc
        if proc_to_stop is not None and proc_to_stop.poll() is None:
            try:
                proc_to_stop.terminate()
            except Exception:
                pass
        job.settled.wait(3)
        return self.poll_job(job_id)


def load_app_html() -> str:
    env_override = os.environ.get("QQ2008_APP_HTML")
    candidates = [
        Path(env_override).expanduser() if env_override else None,
        PLUGIN_ROOT / "assets" / "app.html",
        PLUGIN_ROOT / "dist" / "app.html",
    ]
    for candidate in candidates:
        if candidate and candidate.is_file():
            return candidate.read_text(encoding="utf-8")
    return "<!doctype html><html><body><p>QQ 2008 UI asset missing (expected assets/app.html).</p></body></html>"


APP_ONLY = {"ui": {"visibility": ["app"]}}

TOOLS_DEF: list[dict[str, Any]] = [
    {
        "name": "open_qq2008",
        "title": "QQ 2008",
        "description": "打开 1:1 复刻的 2008 版本 QQ 聊天工作台（可同步并按现有 Antigravity Project 与对话分组显示，支持真实 Gemini / OpenAI 兼容 API 流式聊天）。",
        "inputSchema": {
            "type": "object",
            "additionalProperties": False,
            "properties": {
                "conversation_id": {
                    "type": "string",
                    "description": "可选：初始聚焦的好友对话 ID。",
                }
            },
        },
        "_meta": {
            "ui": {"resourceUri": APP_URI},
            "com.google.antigravity/ui": {
                "entrypoints": [
                    {"type": "global", "title": "QQ 2008"},
                    {"type": "aux_pane", "title": "QQ 2008", "hideFloatingComposer": True},
                ]
            },
            "workbuddy": {
                "ui": {
                    "launchSurface": "panel",
                }
            },
        },
    },
    {
        "name": "qq_workspace", "title": "Manage topics, groups, history and memory",
        "description": "App-only: manage local chat data.",
        "inputSchema": {"type": "object", "required": ["action"], "properties": {
            "action": {"type": "string", "enum": ["jobs", "context", "find", "memory", "topic", "team", "editTeam", "star", "hide"]},
            **{k: {"type": "string"} for k in ("conversationId", "name", "query", "memory", "friendMemory",
                "projectMemory", "projectId", "announcement", "messageId")},
            **{k: {"type": "array", "items": {"type": "string"}} for k in ("members", "messageIds")},
            "target": {"type": "string"}, "groupChat": {"type": "boolean"},
            "before": {"type": "integer"}, "favorites": {"type": "boolean"}, "value": {"type": "boolean"},
        }}, "_meta": APP_ONLY,
    },
    {
        "name": "qq_get_state",
        "title": "Get QQ State",
        "description": "App-only: return lightweight QQ 2008 profile, masked settings, projects, and conversation summaries.",
        "inputSchema": {"type": "object", "additionalProperties": False, "properties": {}},
        "_meta": APP_ONLY,
    },
    {
        "name": "qq_get_conversation",
        "title": "Get QQ Conversation Messages",
        "description": "App-only: load full messages for one conversation (auto-refreshes Antigravity transcript when newer).",
        "inputSchema": {
            "type": "object",
            "additionalProperties": False,
            "required": ["conversationId"],
            "properties": {
                "conversationId": {"type": "string"},
                "refreshTranscript": {"type": "boolean", "default": True},
                "forceReparse": {"type": "boolean", "default": False},
            },
        },
        "_meta": APP_ONLY,
    },
    {
        "name": "qq_sync_antigravity",
        "title": "Sync Antigravity Projects and Chats",
        "description": "App-only: sync Antigravity projects, conversations, and transcripts into QQ 2008.",
        "inputSchema": {
            "type": "object",
            "additionalProperties": False,
            "properties": {
                "forceReparse": {"type": "boolean", "default": False},
                "activeConversationId": {"type": "string"},
            },
        },
        "_meta": APP_ONLY,
    },
    {
        "name": "qq_scan_antigravity",
        "title": "Scan Antigravity Conversations",
        "description": "App-only: preview available Antigravity projects and conversations with import status.",
        "inputSchema": {
            "type": "object",
            "additionalProperties": False,
            "properties": {
                "includeArchived": {"type": "boolean", "default": False},
            },
        },
        "_meta": APP_ONLY,
    },
    {
        "name": "qq_import_antigravity",
        "title": "Selectively Import Antigravity Chats",
        "description": "App-only: selectively import chosen Antigravity conversations and their projects.",
        "inputSchema": {
            "type": "object",
            "additionalProperties": False,
            "properties": {
                "conversationIds": {"type": "array", "items": {"type": "string"}},
                "importAll": {"type": "boolean", "default": False},
                "includeArchived": {"type": "boolean", "default": False},
                "removeDefaultMocks": {"type": "boolean", "default": True},
                "forceReparse": {"type": "boolean", "default": False},
                "activeConversationId": {"type": "string"},
            },
        },
        "_meta": APP_ONLY,
    },
    {
        "name": "qq_import_file",
        "title": "Import External Chat File",
        "description": "App-only: import QQ backup JSON, ChatGPT export JSON, generic JSON, or Markdown chat.",
        "inputSchema": {
            "type": "object",
            "additionalProperties": False,
            "properties": {
                "format": {"type": "string", "enum": ["auto", "qq_backup", "chatgpt", "markdown", "json"], "default": "auto"},
                "content": {"type": "string"},
                "filePath": {"type": "string"},
                "filename": {"type": "string"},
                "targetProjectId": {"type": "string"},
                "newProjectName": {"type": "string"},
            },
        },
        "_meta": APP_ONLY,
    },
    {
        "name": "qq_export_backup",
        "title": "Export QQ 2008 Workspace Backup",
        "description": "App-only: export full workspace backup JSON (excluding API secrets) to plugin backups dir.",
        "inputSchema": {
            "type": "object",
            "additionalProperties": False,
            "properties": {
                "includeMessages": {"type": "boolean", "default": True},
            },
        },
        "_meta": APP_ONLY,
    },
    {
        "name": "qq_save_project",
        "title": "Save QQ Project Group",
        "description": "App-only: create, rename, toggle, or delete a Project friend group.",
        "inputSchema": {
            "type": "object",
            "additionalProperties": False,
            "required": ["action"],
            "properties": {
                "action": {"type": "string", "enum": ["create", "rename", "toggle", "delete"]},
                "projectId": {"type": "string"},
                "name": {"type": "string"},
                "expanded": {"type": "boolean"},
                "deleteConversations": {"type": "boolean"},
            },
        },
        "_meta": APP_ONLY,
    },
    {
        "name": "qq_save_conversation",
        "title": "Save QQ Friend Conversation",
        "description": "App-only: create, update, clear, or delete an AI friend conversation.",
        "inputSchema": {
            "type": "object",
            "additionalProperties": False,
            "required": ["action"],
            "properties": {
                "action": {"type": "string", "enum": ["create", "update", "clear", "delete"]},
                "conversationId": {"type": "string"},
                "projectId": {"type": "string"},
                "name": {"type": "string"},
                "signature": {"type": "string"},
                "avatar": {"type": "string"},
                "peerPortrait": {"type": "string"},
                "vip": {"type": "boolean"},
                "pinned": {"type": "boolean"},
                "systemPrompt": {"type": "string"},
                "providerId": {"type": "string"},
                "model": {"type": "string"},
                "temperature": {"type": "number"},
                "multiTurn": {"type": "boolean"},
                "createInAntigravity": {"type": "boolean"},
            },
        },
        "_meta": APP_ONLY,
    },
    {
        "name": "qq_save_profile",
        "title": "Save QQ Profile",
        "description": "App-only: update current user nickname, status, signature, avatar, or portraits.",
        "inputSchema": {
            "type": "object",
            "additionalProperties": False,
            "properties": {
                "nickname": {"type": "string"},
                "status": {"type": "string", "enum": ["online", "away", "busy", "invisible"]},
                "signature": {"type": "string"},
                "avatar": {"type": "string"},
                "myPortrait": {"type": "string"},
                "peerPortrait": {"type": "string"},
            },
        },
        "_meta": APP_ONLY,
    },
    {
        "name": "qq_save_settings",
        "title": "Save QQ Settings",
        "description": "App-only: update API providers, secrets, default model, send shortcut, font size, or demo mode.",
        "inputSchema": {
            "type": "object",
            "additionalProperties": False,
            "properties": {
                "activeProviderId": {"type": "string"},
                "sendKey": {"type": "string", "enum": ["ctrl+enter", "enter"]},
                "fontSize": {"type": "string", "enum": ["small", "normal", "large"]},
                "soundEnabled": {"type": "boolean"},
                "demoMode": {"type": "boolean"},
                "provider": {"type": "object"},
                "providers": {"type": "array", "items": {"type": "object"}},
            },
        },
        "_meta": APP_ONLY,
    },
    {
        "name": "qq_test_provider",
        "title": "Test LLM Provider",
        "description": "App-only: test connectivity to Gemini or OpenAI-compatible API endpoint.",
        "inputSchema": {
            "type": "object",
            "additionalProperties": False,
            "properties": {
                "providerId": {"type": "string"},
                "kind": {"type": "string", "enum": ["gemini", "openai", "codex", "opencode", "workbuddy", "deepseek", "antigravity"]},
                "baseUrl": {"type": "string"},
                "apiKey": {"type": "string"},
            },
        },
        "_meta": APP_ONLY,
    },
    {
        "name": "qq_send_message",
        "title": "Send QQ Message",
        "description": "App-only: append a user message and start a background streaming LLM reply.",
        "inputSchema": {
            "type": "object",
            "additionalProperties": False,
            "required": ["conversationId", "content"],
            "properties": {
                "conversationId": {"type": "string"},
                "content": {"type": "string"},
                "providerId": {"type": "string"},
                "model": {"type": "string"},
                "temperature": {"type": "number"},
                "multiTurn": {"type": "boolean"},
                "members": {"type": "array", "items": {"type": "string"}},
                "messageIds": {"type": "array", "items": {"type": "string"}},
                "target": {"type": "string"},
                "requestId": {"type": "string"},
                "groupChat": {"type": "boolean", "description": "Use DeepSeek Harness Team mode for this turn."},
            },
        },
        "_meta": APP_ONLY,
    },
    {
        "name": "qq_poll_job",
        "title": "Poll QQ Streaming Job",
        "description": "App-only: poll streaming chunks and status for an active LLM reply job.",
        "inputSchema": {
            "type": "object",
            "additionalProperties": False,
            "required": ["jobId"],
            "properties": {
                "jobId": {"type": "string"},
                "cursor": {"type": "object"},
            },
        },
        "_meta": APP_ONLY,
    },
    {
        "name": "qq_cancel_job",
        "title": "Cancel QQ Streaming Job",
        "description": "App-only: cancel an active streaming LLM reply job.",
        "inputSchema": {
            "type": "object",
            "additionalProperties": False,
            "required": ["jobId"],
            "properties": {
                "jobId": {"type": "string"},
            },
        },
        "_meta": APP_ONLY,
    },
    {
        "name": "qq_export_conversation",
        "title": "Export QQ Conversation",
        "description": "App-only: export a conversation transcript to Markdown.",
        "inputSchema": {
            "type": "object",
            "additionalProperties": False,
            "required": ["conversationId"],
            "properties": {
                "conversationId": {"type": "string"},
            },
        },
        "_meta": APP_ONLY,
    },
]


class LocalWebBridge:
    """Loopback-only token-authenticated HTTP bridge for non-MCP-Apps hosts and --web mode."""

    def __init__(self, server: "McpServer", port: int = 0) -> None:
        self.mcp_server = server
        self.token = secrets.token_urlsafe(24)
        self.httpd: http.server.ThreadingHTTPServer | None = None
        self.thread: threading.Thread | None = None
        self.port = port

    @property
    def url(self) -> str:
        assert self.httpd is not None
        actual_port = self.httpd.server_address[1]
        return f"http://127.0.0.1:{actual_port}/?token={self.token}"

    def start(self, daemon: bool = True) -> str:
        if self.httpd is not None:
            return self.url
        bridge = self

        class Handler(http.server.BaseHTTPRequestHandler):
            def log_message(self, format: str, *args: Any) -> None:  # noqa: A002
                return

            def _send_json(self, code: int, payload: dict[str, Any]) -> None:
                raw = json.dumps(payload, ensure_ascii=False).encode("utf-8")
                self.send_response(code)
                self.send_header("Content-Type", "application/json; charset=utf-8")
                self.send_header("Content-Length", str(len(raw)))
                self.send_header("Cache-Control", "no-store")
                self.end_headers()
                self.wfile.write(raw)

            def do_GET(self) -> None:  # noqa: N802
                parsed = urlparse(self.path)
                if parsed.path != "/":
                    self.send_error(404)
                    return
                q_tok = (parse_qs(parsed.query).get("token") or [""])[0]
                if not hmac.compare_digest(q_tok, bridge.token):
                    self._send_json(403, {"error": "Invalid or missing token"})
                    return
                html = load_app_html()
                inject = f"<script>window.__QQ_HTTP_BRIDGE__={{token:{json.dumps(bridge.token)}}};</script>\n"
                if "</head>" in html:
                    html = html.replace("</head>", inject + "</head>", 1)
                else:
                    html = inject + html
                raw = html.encode("utf-8")
                self.send_response(200)
                self.send_header("Content-Type", "text/html; charset=utf-8")
                self.send_header("Content-Length", str(len(raw)))
                self.send_header("Cache-Control", "no-store")
                self.end_headers()
                self.wfile.write(raw)

            def stream_events(self, args):
                """Token checked by do_POST. Reuse MCP cursors for reconnect and fallback."""
                jobs = bridge.mcp_server.jobs
                job_id = str(args.get("jobId", ""))
                cursor = args.get("cursor") or {}
                self.send_response(200)
                self.send_header("Content-Type", "text/event-stream; charset=utf-8")
                self.send_header("Cache-Control", "no-store")
                self.send_header("Connection", "close")
                self.end_headers()
                last, progress, participants = 0, None, None
                try:
                    while True:
                        packet = jobs.poll_job(job_id, cursor)
                        done = packet["status"] != "streaming"
                        now = time.monotonic()
                        if (done or packet["cursor"] != cursor or packet["progress"] != progress
                                or packet["participants"] != participants or now - last >= 8):
                            participants = packet["participants"]
                            data = json.dumps(packet, ensure_ascii=False)
                            self.wfile.write(f"data: {data}\n\n".encode())
                            self.wfile.flush()
                            last, progress, cursor = now, packet["progress"], packet["cursor"]
                        if done:
                            return
                        time.sleep(0.15)
                except (OSError, ValueError, TypeError):
                    return

            def do_POST(self) -> None:  # noqa: N802
                parsed = urlparse(self.path)
                if not parsed.path.startswith("/api/tool/"):
                    self.send_error(404)
                    return
                hdr_tok = self.headers.get("X-QQ-Token") or ""
                if not hmac.compare_digest(hdr_tok, bridge.token):
                    self._send_json(403, {"error": "Invalid or missing X-QQ-Token"})
                    return
                tool_name = parsed.path[len("/api/tool/"):].strip()
                if not tool_name:
                    self._send_json(400, {"error": "Missing tool name"})
                    return
                try:
                    length = int(self.headers.get("Content-Length") or "0")
                except ValueError:
                    self._send_json(400, {"error": "Invalid Content-Length"})
                    return
                if length > 8 * 1024 * 1024:
                    self._send_json(413, {"error": "Payload too large"})
                    return
                raw_body = self.rfile.read(length) if length > 0 else b"{}"
                try:
                    args = json.loads(raw_body.decode("utf-8")) if raw_body.strip() else {}
                    if not isinstance(args, dict):
                        raise ValueError("Request body must be a JSON object")
                except Exception as exc:
                    self._send_json(400, {"error": str(exc)})
                    return
                if tool_name == "qq_poll_job" and self.headers.get("Accept") == "text/event-stream":
                    self.stream_events(args)
                    return
                try:
                    res = bridge.mcp_server._call_tool(tool_name, args)
                    self._send_json(200, res.get("structuredContent") or {})
                except ValueError as exc:
                    self._send_json(400, {"error": str(exc)})
                except Exception as exc:
                    self._send_json(500, {"error": str(exc)})

        self.httpd = http.server.ThreadingHTTPServer(("127.0.0.1", self.port), Handler)
        self.thread = threading.Thread(target=self.httpd.serve_forever, daemon=daemon)
        self.thread.start()
        return self.url

    def stop(self) -> None:
        if self.httpd is not None:
            self.httpd.shutdown()
            self.httpd.server_close()
            self.httpd = None
        if self.thread is not None:
            self.thread.join(timeout=3)
            self.thread = None


class McpServer:
    """Thread-safe JSON-RPC 2.0 stdio MCP server for QQ 2008."""

    def __init__(self, store: QQStore, jobs: ChatJobManager) -> None:
        self.store = store
        self.jobs = jobs
        self.client_supports_ui = True
        self._web_bridge: LocalWebBridge | None = None
        self._web_lock = threading.Lock()

    def ensure_web_bridge(self) -> str:
        with self._web_lock:
            if self._web_bridge is None:
                self._web_bridge = LocalWebBridge(self, port=0)
            return self._web_bridge.start(daemon=True)

    def handle_request(self, req: dict[str, Any]) -> dict[str, Any] | None:
        method = req.get("method")
        req_id = req.get("id")
        params = req.get("params") or {}

        if req_id is None:
            return None

        try:
            if method == "initialize":
                self.store.configure_host(params.get("clientInfo") or {})
                caps = params.get("capabilities") if isinstance(params.get("capabilities"), dict) else {}
                exts = caps.get("extensions") if isinstance(caps.get("extensions"), dict) else {}
                self.client_supports_ui = "io.modelcontextprotocol/ui" in exts
                proto = str(params.get("protocolVersion") or "2025-03-26")
                result: Any = {
                    "protocolVersion": proto,
                    "capabilities": {
                        "tools": {"listChanged": False},
                        "resources": {"subscribe": False, "listChanged": False},
                    },
                    "serverInfo": {"name": "qq2008-chat", "version": "1.3.0"},
                }
            elif method == "ping":
                result = {}
            elif method == "tools/list":
                tools = [dict(t) for t in TOOLS_DEF]
                wb_surface = (os.getenv("QQ2008_WORKBUDDY_SURFACE") or "").strip().lower()
                if wb_surface in ("inline", "panel"):
                    meta0 = dict(tools[0].get("_meta") or {})
                    meta0["workbuddy"] = {"ui": {"launchSurface": wb_surface}}
                    tools[0]["_meta"] = meta0
                if not self.store.adapter.supports_antigravity_sync:
                    tools = [t for t in tools if not t["name"].endswith("_antigravity")]
                if self.store.adapter.supports_workspaces:
                    hname = self.store.adapter.display_name
                    tools[0]["description"] = f"打开 QQ 2008 聊天工作台，使用 {hname} 原生模型与本地工作区。"
                    tools.extend([
                        {
                            "name": "qq_host_workspaces",
                            "description": f"List {hname} projects and threads for QQ friend groups.",
                            "inputSchema": {"type": "object", "properties": {}},
                            "_meta": APP_ONLY,
                        },
                        {
                            "name": "qq_host_open",
                            "description": f"Start a local QQ chat or continue a copy of the chosen {hname} thread.",
                            "inputSchema": {
                                "type": "object",
                                "required": ["projectId"],
                                "properties": {
                                    "projectId": {"type": "string"},
                                    "threadId": {"type": "string"},
                                },
                            },
                            "_meta": APP_ONLY,
                        },
                    ])
                    if self.store.host == "codex":
                        tools.extend([
                            {
                                "name": "qq_codex_workspaces",
                                "description": "List Codex projects and threads for QQ friend groups.",
                                "inputSchema": {"type": "object", "properties": {}},
                                "_meta": APP_ONLY,
                            },
                            {
                                "name": "qq_codex_open",
                                "description": "Start a local QQ chat or continue a copy of the chosen Codex thread.",
                                "inputSchema": {
                                    "type": "object",
                                    "required": ["projectId"],
                                    "properties": {
                                        "projectId": {"type": "string"},
                                        "threadId": {"type": "string"},
                                    },
                                },
                                "_meta": APP_ONLY,
                            },
                        ])
                result = {"tools": tools}
            elif method == "tools/call":
                name = str(params.get("name") or "")
                arguments = params.get("arguments") or {}
                result = self._call_tool(name, arguments)
            elif method == "resources/list":
                result = {
                    "resources": [
                        {
                            "uri": APP_URI,
                            "name": "QQ 2008 UI",
                            "description": "1:1 retro QQ 2008 full-page AI chat workspace",
                            "mimeType": "text/html;profile=mcp-app",
                        }
                    ]
                }
            elif method == "resources/read":
                uri = str(params.get("uri") or "")
                if uri != APP_URI:
                    return self._error(req_id, -32602, f"Unknown resource URI: {uri}")
                result = {
                    "contents": [
                        {
                            "uri": APP_URI,
                            "mimeType": "text/html;profile=mcp-app",
                            "text": load_app_html(),
                            "_meta": {"ui": {"prefersBorder": False}},
                        }
                    ]
                }
            else:
                return self._error(req_id, -32601, f"Method not found: {method}")

            return {"jsonrpc": "2.0", "id": req_id, "result": result}
        except Exception as exc:
            return self._error(req_id, -32603, str(exc))

    def _call_tool(self, name: str, args: dict[str, Any]) -> dict[str, Any]:
        if name.endswith("_antigravity") and not self.store.adapter.supports_antigravity_sync:
            raise ValueError(f"当前宿主 ({self.store.host}) 不支持 Antigravity 同步工具")
        if self.store.adapter.supports_workspaces:
            self.store.prepare_host()
        if name == "open_qq2008":
            state = self.store.get_public_state()
            req_id = args.get("conversation_id")
            convs = state["conversations"]
            selected_id = (
                str(req_id)
                if isinstance(req_id, str) and any(c["id"] == req_id for c in convs)
                else (convs[0]["id"] if convs else None)
            )
            active_conv = (
                self.store.get_conversation_with_messages(selected_id, refresh_transcript=True)
                if selected_id
                else None
            )
            payload = {
                "view": "qq2008",
                "running": self.jobs.running(),
                "selectedConversationId": selected_id,
                "state": state,
                "activeConversation": active_conv,
            }
            msg = f"QQ 2008 已就绪（{state['stats']['projectCount']} 个 Project 分组，{state['stats']['conversationCount']} 个对话）。"
            if (
                not self.client_supports_ui
                and self.store.host in ("opencode", "workbuddy", "deepseek", "generic")
                and os.getenv("QQ2008_WEB_FALLBACK", "1") != "0"
            ):
                bridge_url = self.ensure_web_bridge()
                msg += f"\n当前宿主未声明 MCP Apps 内嵌 UI，已在本地打开 Web 通道：{bridge_url}"
            return {
                "content": [{"type": "text", "text": msg}],
                "structuredContent": payload,
                "isError": False,
            }

        if name in ("qq_host_workspaces", "qq_codex_workspaces") and self.store.adapter.supports_workspaces:
            payload = self.store.adapter.list_workspaces()
        elif name in ("qq_host_open", "qq_codex_open") and self.store.adapter.supports_workspaces:
            payload = self.store.open_host_copy(args["projectId"], args.get("threadId"))
        elif name == "qq_workspace":
            action = args.get("action")
            if action == "jobs":
                active = {j["jobId"]: j for j in self.jobs.running()}
                items = self.store.db.recent_jobs()
                for item in items:
                    if item["status"] == "streaming" and item["jobId"] not in active:
                        item["status"] = "interrupted"
                payload = {"items": items}
            elif action == "context":
                conv = self.jobs.turn_context(args["conversationId"], args, refresh=False)
                if not conv:
                    raise ValueError("话题不存在")
                conv["messages"].append({"role": "user", "content": "（下一条问题）"})
                self.store.prepare_turn(conv, args)
                payload = {"history": self.jobs._build_history(conv)[:-1], "notes": conv.get("systemPrompt"),
                           "delegates": conv.get("delegates", [])}
            else:
                payload = self.store.workspace(args)
        elif name == "qq_get_state":
            payload = {"state": self.store.get_public_state(), "running": self.jobs.running()}
        elif name == "qq_get_conversation":
            conv_id = str(args.get("conversationId") or "").strip()
            refresh = bool(args.get("refreshTranscript", True))
            force = bool(args.get("forceReparse", False))
            conv = self.store.get_conversation_with_messages(
                conv_id, refresh_transcript=refresh, force_reparse=force
            )
            if conv is None:
                raise ValueError(f"未找到对话: {conv_id}")
            payload = {"conversation": conv}
        elif name == "qq_sync_antigravity":
            force = bool(args.get("forceReparse", False))
            res = self.store.sync_antigravity(force_reparse=force)
            active_cid = str(args.get("activeConversationId") or "").strip()
            if active_cid:
                res["activeConversation"] = self.store.get_conversation_with_messages(
                    active_cid, refresh_transcript=False
                )
            elif res["state"]["conversations"]:
                res["activeConversation"] = self.store.get_conversation_with_messages(
                    res["state"]["conversations"][0]["id"], refresh_transcript=False
                )
            payload = res
        elif name == "qq_scan_antigravity":
            payload = self.store.scan_antigravity(
                include_archived=bool(args.get("includeArchived", False))
            )
        elif name == "qq_import_antigravity":
            res = self.store.import_antigravity(
                conversation_ids=args.get("conversationIds") if isinstance(args.get("conversationIds"), list) else None,
                import_all=bool(args.get("importAll", False)),
                include_archived=bool(args.get("includeArchived", False)),
                remove_default_mocks=bool(args.get("removeDefaultMocks", True)),
                force_reparse=bool(args.get("forceReparse", False)),
            )
            active_cid = str(args.get("activeConversationId") or "").strip() or res.get("selectedConversationId") or ""
            if active_cid:
                res["activeConversation"] = self.store.get_conversation_with_messages(
                    active_cid, refresh_transcript=False
                )
            payload = res
        elif name == "qq_import_file":
            payload = self.store.import_file(args)
        elif name == "qq_export_backup":
            payload = self.store.export_backup(
                include_messages=bool(args.get("includeMessages", True))
            )
        elif name == "qq_save_project":
            payload = self.store.save_project(args)
        elif name == "qq_save_conversation":
            payload = self.store.save_conversation(args)
        elif name == "qq_save_profile":
            payload = self.store.save_profile(args)
        elif name == "qq_save_settings":
            payload = self.store.save_settings(args)
        elif name == "qq_test_provider":
            payload = self.jobs.test_provider(args)
        elif name == "qq_send_message":
            payload = self.jobs.start_send(args)
        elif name == "qq_poll_job":
            payload = self.jobs.poll_job(str(args.get("jobId") or "").strip(), args.get("cursor"))
        elif name == "qq_cancel_job":
            payload = self.jobs.cancel_job(str(args.get("jobId") or "").strip())
        elif name == "qq_export_conversation":
            payload = self.store.export_conversation(str(args.get("conversationId") or "").strip())
        else:
            raise ValueError(f"Unknown tool: {name}")

        return {
            "content": [{"type": "text", "text": json.dumps(payload, ensure_ascii=False)}],
            "structuredContent": payload,
            "isError": False,
        }

    @staticmethod
    def _error(req_id: Any, code: int, message: str) -> dict[str, Any]:
        return {"jsonrpc": "2.0", "id": req_id, "error": {"code": code, "message": message}}


def _configure_utf8_stdio() -> None:
    for stream_name, err_mode in (("stdin", "replace"), ("stdout", "strict"), ("stderr", "replace")):
        stream = getattr(sys, stream_name, None)
        if stream is not None and hasattr(stream, "reconfigure"):
            try:
                stream.reconfigure(encoding="utf-8", errors=err_mode)
            except Exception:
                pass


def main() -> int:
    _configure_utf8_stdio()
    parser = argparse.ArgumentParser(description="QQ 2008 MCP App Server")
    parser.add_argument(
        "--data-dir",
        default=str(Path.home() / ".gemini" / "qq2008-chat-data"),
        help="Persistent directory for QQ 2008 state and API secrets.",
    )
    parser.add_argument(
        "--sync-antigravity",
        action="store_true",
        help="Run a one-shot Antigravity project & conversation sync into --data-dir and exit.",
    )
    parser.add_argument(
        "--force-reparse",
        action="store_true",
        help="When used with --sync-antigravity, re-parse all transcripts even if mtime is unchanged.",
    )
    parser.add_argument(
        "--host",
        choices=("auto", *VALID_HOST_IDS),
        default="auto",
        help="Explicit host adapter mode (default: auto-detect).",
    )
    parser.add_argument(
        "--web",
        action="store_true",
        help="Run standalone local loopback HTTP Web UI instead of stdio MCP.",
    )
    parser.add_argument(
        "--port",
        type=int,
        default=0,
        help="Port for --web mode (default: 0 random free port).",
    )
    parser.add_argument(
        "--no-browser",
        action="store_true",
        help="Do not auto-open the system browser in --web mode.",
    )
    args = parser.parse_args()
    forced_host = None if args.host == "auto" else args.host
    store = QQStore(Path(args.data_dir).expanduser(), forced_host=forced_host)
    if forced_host:
        store.configure_host({})

    if args.sync_antigravity:
        res = store.sync_antigravity(force_reparse=args.force_reparse)
        summary = {
            "mode": res["mode"],
            "syncedProjects": res["syncedProjects"],
            "syncedConversations": res["syncedConversations"],
            "updatedTranscripts": res["updatedTranscripts"],
            "totalMessages": res["state"]["stats"]["totalMessages"],
            "totalTokens": res["state"]["stats"]["totalTokens"],
            "projectNames": res["projectNames"],
        }
        print(json.dumps(summary, ensure_ascii=False, indent=2))
        return 0

    jobs = ChatJobManager(store)
    server = McpServer(store, jobs)

    if args.web:
        if not forced_host:
            store.configure_host({})
        bridge = LocalWebBridge(server, port=args.port)
        url = bridge.start(daemon=True)
        print(f"QQ 2008 Web UI ({store.host}) listening at: {url}", flush=True)
        if not args.no_browser:
            try:
                webbrowser.open(url)
            except Exception:
                pass
        try:
            while True:
                time.sleep(1)
        except KeyboardInterrupt:
            pass
        finally:
            bridge.stop()
        return 0

    write_lock = threading.Lock()

    def _emit(obj: dict[str, Any]) -> None:
        line = json.dumps(obj, ensure_ascii=False) + "\n"
        with write_lock:
            sys.stdout.write(line)
            sys.stdout.flush()

    def _dispatch(req: dict[str, Any]) -> None:
        resp = server.handle_request(req)
        if resp is not None:
            _emit(resp)

    with concurrent.futures.ThreadPoolExecutor(max_workers=8) as pool:
        for raw_line in sys.stdin:
            line = raw_line.strip()
            if not line:
                continue
            try:
                req = json.loads(line)
            except json.JSONDecodeError as exc:
                _emit(McpServer._error(None, -32700, f"Parse error: {exc}"))
                continue
            pool.submit(_dispatch, req)

    return 0


if __name__ == "__main__":
    raise SystemExit(main())
