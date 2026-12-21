"""Antigravity host metadata adapter."""
from __future__ import annotations

from . import HostAdapter


class AntigravityAdapter(HostAdapter):
    host_id = "antigravity"
    display_name = "Antigravity"
    badge_label = "AGY"
    supports_workspaces = False
    supports_antigravity_sync = True
    supports_temperature = True
    login_hint = "agy login"
    native_banner_hint = "直接复用桌面端登录态与原生多轮对话能力。"
    provider_kind = "antigravity"
    data_dir_marker = ".gemini"
    welcome_text = (
        "嘿，上线啦！👋 欢迎回到 **QQ 2008**。\n\n"
        "左侧每个分组就是一个 **Project**，每个好友就是一次独立对话。"
        "点击左侧竖排栏里的「同步 Antigravity」即可导入你现有的 Antigravity 项目和历史对话；"
        "也可以在「系统设置」填入 API Key 直接聊天。"
    )
