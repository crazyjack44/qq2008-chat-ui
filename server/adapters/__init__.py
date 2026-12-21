"""HostAdapter protocol, registry, and host detection for QQ 2008."""
from __future__ import annotations

import os
from pathlib import Path
from typing import Any

VALID_HOST_IDS = ("antigravity", "codex", "opencode", "workbuddy", "deepseek", "generic")
NATIVE_PROVIDER_KINDS = ("antigravity", "codex", "opencode", "workbuddy", "deepseek")
NATIVE_BRIDGE_KINDS = ("codex", "opencode", "workbuddy", "deepseek")


def path_basename(raw: str) -> str:
    """Return the last path segment across both POSIX (`/`) and Windows (`\\`) paths."""
    cleaned = str(raw or "").strip().replace("\\", "/").rstrip("/")
    if not cleaned:
        return ""
    part = cleaned.rsplit("/", 1)[-1]
    return part or cleaned


class HostAdapter:
    """Base contract implemented by every host platform adapter."""

    host_id: str = "generic"
    display_name: str = "QQ 2008"
    badge_label: str = ""
    supports_workspaces: bool = False
    supports_antigravity_sync: bool = False
    supports_temperature: bool = True
    login_hint: str = ""
    native_banner_hint: str = ""
    provider_kind: str | None = None
    data_dir_marker: str | None = None
    welcome_text: str = (
        "嘿，上线啦！👋 欢迎回到 **QQ 2008**。\n\n"
        "左侧每个分组就是一个 **Project**，每个好友就是一次独立对话。"
        "点击左侧「系统设置」配置 Gemini / OpenAI 兼容 API Key 即可开始聊天。"
    )

    def capabilities(self) -> dict[str, Any]:
        return {
            "id": self.host_id,
            "name": self.display_name,
            "badge": self.badge_label,
            "supportsWorkspaces": self.supports_workspaces,
            "supportsAntigravitySync": self.supports_antigravity_sync,
            "supportsTemperature": self.supports_temperature,
            "loginHint": self.login_hint,
            "bannerHint": self.native_banner_hint,
            "providerKind": self.provider_kind,
            "welcomeText": self.welcome_text,
        }

    def provider(self) -> dict[str, Any] | None:
        return None

    def list_workspaces(self) -> dict[str, Any]:
        raise NotImplementedError(f"{self.host_id} does not support workspace listing.")

    def read_workspace(self, project_id: str, thread_id: str | None) -> tuple[dict[str, Any], dict[str, Any] | None, list[dict[str, Any]]]:
        raise NotImplementedError(f"{self.host_id} does not support workspace reading.")

    def stream(self, job: Any, conv: dict[str, Any], history: list[dict[str, Any]]) -> None:
        raise NotImplementedError(f"{self.host_id} does not support native streaming.")


def detect_host(client: dict[str, Any] | None, data_dir: Path, forced_host: str | None = None) -> str:
    """Detect the active host platform safely; unknown hosts fall back to `generic`."""
    explicit = (forced_host or os.environ.get("QQ2008_HOST") or "").strip().lower()
    if explicit and explicit != "auto" and explicit in VALID_HOST_IDS:
        return explicit

    name = str((client or {}).get("name", "")).lower()
    if "workbuddy" in name or "codebuddy" in name:
        return "workbuddy"
    if "opencode" in name:
        return "opencode"
    if "codex" in name or "chatgpt" in name:
        return "codex"
    if "antigravity" in name or "gemini" in name:
        return "antigravity"
    if any(tok in name for tok in ("deepseek", "dsh")):
        return "deepseek"

    parts = {p.lower() for p in data_dir.parts}
    if ".workbuddy" in parts:
        return "workbuddy"
    if ".opencode" in parts:
        return "opencode"
    if ".codex" in parts:
        return "codex"
    if ".gemini" in parts:
        return "antigravity"
    if ".dsh" in parts:
        return "deepseek"

    if os.environ.get("WORKBUDDY_SESSION_ID"):
        return "workbuddy"
    if os.environ.get("DSH_HOME") or os.environ.get("DEEPSEEK_HARNESS_SESSION_ID"):
        return "deepseek"
    if os.environ.get("OPENCODE_SERVER_URL") or os.environ.get("OPENCODE"):
        return "opencode"
    if os.environ.get("CODEX_THREAD_ID"):
        return "codex"
    if os.environ.get("ANTIGRAVITY_LS_ADDRESS"):
        return "antigravity"
    return "generic"


def get_adapter(host_id: str) -> HostAdapter:
    from .antigravity_adapter import AntigravityAdapter
    from .codex_adapter import CodexAdapter
    from .deepseek_adapter import DeepSeekAdapter
    from .generic_adapter import GenericAdapter
    from .opencode_adapter import OpenCodeAdapter
    from .workbuddy_adapter import WorkBuddyAdapter

    mapping: dict[str, type[HostAdapter]] = {
        "antigravity": AntigravityAdapter,
        "codex": CodexAdapter,
        "opencode": OpenCodeAdapter,
        "workbuddy": WorkBuddyAdapter,
        "deepseek": DeepSeekAdapter,
        "generic": GenericAdapter,
    }
    cls = mapping.get(host_id, GenericAdapter)
    return cls()
