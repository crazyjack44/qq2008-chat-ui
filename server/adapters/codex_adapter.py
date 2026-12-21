"""Codex host adapter wrapping server/codex_bridge.py without breaking existing tests."""
from __future__ import annotations

from typing import Any

import codex_bridge
from . import HostAdapter


class CodexAdapter(HostAdapter):
    host_id = "codex"
    display_name = "Codex"
    badge_label = "Codex"
    supports_workspaces = True
    supports_antigravity_sync = False
    supports_temperature = False
    login_hint = "codex login"
    native_banner_hint = "使用本机登录和 QQ 会话历史，聊天不会修改工作区文件。"
    provider_kind = "codex"
    data_dir_marker = ".codex"
    welcome_text = (
        "嘿，上线啦！👋 欢迎回到 **QQ 2008**。\n\n"
        "已连接 Codex。在左侧「QQ 好友」展开项目，选择好友继续聊天。"
    )

    def provider(self) -> dict[str, Any]:
        return codex_bridge.provider()

    def list_workspaces(self) -> dict[str, Any]:
        with codex_bridge.session() as rpc:
            return codex_bridge.catalog(rpc)

    def read_workspace(self, project_id: str, thread_id: str | None):
        return codex_bridge.read_workspace(project_id, thread_id)

    def stream(self, job: Any, conv: dict[str, Any], history: list[dict[str, Any]]) -> None:
        codex_bridge.stream(job, conv, history)
