"""Generic API-only host adapter (WorkBuddy, unknown MCP clients, standalone Web)."""
from __future__ import annotations

from . import HostAdapter


class GenericAdapter(HostAdapter):
    host_id = "generic"
    display_name = "QQ 2008"
    badge_label = ""
    supports_workspaces = False
    supports_antigravity_sync = False
    supports_temperature = True
    login_hint = ""
    native_banner_hint = ""
    provider_kind = None
    data_dir_marker = None
    welcome_text = (
        "嘿，上线啦！👋 欢迎回到 **QQ 2008**。\n\n"
        "左侧每个分组就是一个 **Project**，每个好友就是一次独立对话。"
        "打开「系统设置」填入 Gemini / OpenAI 兼容 API Key（或开启演示模式），即可开始聊天。"
    )
