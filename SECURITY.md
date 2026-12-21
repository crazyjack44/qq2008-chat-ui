# Security & Privacy Policy

## 设计原则

1. **零凭据窃取**
   - 所有宿主适配器（Antigravity、Codex、OpenCode、WorkBuddy、DeepSeek Harness）**绝不读取**任何宿主的 `auth/`、`secrets.json`、`.credentials.yaml`、`keyblob` 或 Token 文件。
   - 原生免 Key 模式全部通过宿主官方提供的本地协议（如 `codex app-server`、`opencode acp`、`codebuddy --acp`、`dsh --profile acp`）由宿主自身管理鉴权。

2. **仅监听本机回环 + 随机 Token 鉴权**
   - `--web` 模式与无 UI 宿主的回环 HTTP Bridge 仅绑定 `127.0.0.1`（不对外网或局域网暴露）。
   - 每次启动生成高强度随机访问 Token，所有 API 调用校验 `X-QQ-Token` 请求头。

3. **只读同步宿主历史**
   - 导入或打开其他宿主的历史对话时，仅做只读解析与本地副本复制，绝不修改、覆盖或删除宿主原始会话文件。
   - 临时创建的 ACP 探测或对话会话在结束后会主动关闭，并在确认未登记于工作区元数据后清理临时缓存。

4. **本地隔离的 API Key 存储**
   - 用户填写的 Gemini / OpenAI 兼容 API Key 仅保存在本机 `--data-dir` 下的 `secrets.json` 中，不会写入 `state.json` 或导出备份。

## 报告安全漏洞

如发现安全隐患（如越权访问、Token 泄露、命令注入等），请勿在公开 Issue 中粘贴敏感凭据或利用细节；请优先通过 [GitHub Security Advisories](https://github.com/crazyjack44/qq2008-chat-ui/security/advisories/new) 私密报告，或在充分脱敏后附上复现环境与最小复现步骤。
