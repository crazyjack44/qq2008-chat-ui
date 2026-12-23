# QQ 2008 Chat UI

[![CI](https://github.com/crazyjack44/qq2008-chat-ui/actions/workflows/ci.yml/badge.svg)](https://github.com/crazyjack44/qq2008-chat-ui/actions/workflows/ci.yml)
[![License: MIT](https://img.shields.io/badge/License-MIT-blue.svg)](LICENSE)
![Node >= 20](https://img.shields.io/badge/Node-%3E%3D20-339933)
![Python >= 3.11](https://img.shields.io/badge/Python-%3E%3D3.11-3776AB)

> **非官方怀旧开源项目声明**：本项目为独立的怀旧桌面 UI 复刻与多宿主 MCP AI 聊天工作台研究项目，**与腾讯公司及官方 QQ 无任何关联**。源代码采用 [MIT License](LICENSE)，相关经典头像等视觉素材说明见 [THIRD_PARTY_NOTICES.md](THIRD_PARTY_NOTICES.md)。

1:1 复刻 **QQ 2008** 经典双窗口桌面体验的 MCP App 工作台：左侧「QQ 好友」按 **Project** 分组管理历史对话，右侧提供完整的消息流、Markdown 渲染、思考过程折叠、头像与经典像素 QQ 秀、表情面板与多模型切换。

通过插件化 **`HostAdapter`** 架构，一套代码同时支持 **Antigravity / Codex / OpenCode / WorkBuddy / DeepSeek Harness** 以及独立的 **本地 Web 浏览器模式**。

---

## 界面预览

![QQ 2008 双窗口主界面](docs/screenshots/workspace.png)

| 经典头像与像素 QQ 秀定制 | 系统设置与多模型接口配置 |
| :---: | :---: |
| ![经典头像与像素 QQ 秀定制](docs/screenshots/avatar-qqshow-editor.png) | ![系统设置与多模型接口配置](docs/screenshots/system-settings.png) |

---

## 特性亮点

- **经典双窗口还原**：Windows XP 宋体（`SimSun` / `Songti SC` / `Noto Serif CJK SC`）、经典 96 款怀旧头像、10 枚光泽工具栏图标与 15 款像素风 QQ 秀。
- **统一 `HostAdapter` 架构**：自动识别宿主平台，支持将各宿主的工作区映射为 QQ 好友分组、只读复制历史会话、并优先走宿主原生免 API Key 对话通道。
- **内置回环 Web Bridge**：对于不支持 `io.modelcontextprotocol/ui` 内嵌 iframe 的宿主（如 OpenCode TUI、DeepSeek Harness Desktop 或纯 CLI），调用 `open_qq2008` 自动拉起仅监听 `127.0.0.1` 的随机 Token 鉴权网页。
- **好友与话题**。同一好友可开多个独立话题。支持按正文搜索、收藏消息、引用、转发到草稿及按范围保存记忆。
- **DeepSeek Harness 群聊**。支持临时邀请和固定群。可以点名一位群友、邀请全员讨论，或仅让群主回答。
- **通用 API 兼容模式**：随时可切换 Gemini 或任意 OpenAI 兼容接口（DeepSeek、Ollama、vLLM 等），也内置免 Key 的演示模式。
- **一键程序化配置注入**：提供跨平台 [scripts/setup.py](scripts/setup.py)，自动探测本机仓库路径、Python（优先含 `httpx`）、各宿主 CLI 与 Desktop 运行时，幂等写入各宿主配置文件并自动生成 `.bak` 备份。

---

## 宿主能力矩阵

| 宿主 | `--host` | 工作区与历史同步 | 原生免 API Key 对话 | 界面打开形态 |
| --- | --- | --- | --- | --- |
| **Antigravity** | `antigravity` | Antigravity 项目/对话同步与按需导入 | 走 `agy` 原生登录态 | MCP Apps 内嵌 / 全局 / 侧边栏 |
| **Codex** | `codex` | `codex app-server` 项目与未归档对话 | 复用本机 Codex 登录态 | MCP Apps / 独立 Web |
| **OpenCode (v2)** | `opencode` | `opencode serve` REST API | `opencode acp`（只读 `plan` 模式） | 自动回环 Web Bridge / 独立 Web |
| **WorkBuddy** | `workbuddy` | `~/.workbuddy/space-history` 与 JSONL | `codebuddy --acp`（自动清理宿主精简包 env） | MCP Apps 右侧面板（默认）或内嵌 |
| **DeepSeek Harness** | `deepseek` | `~/.dsh` `workspace.json` + `session.v4.jsonl.zstd` | 复用 Desktop 内置 `dsh --profile acp` | 自动回环 Web Bridge / 独立 Web |
| **Standalone / Generic** | `generic` | 本地分组与 Markdown/JSON 导入导出 | Gemini / OpenAI 兼容 API / 演示模式 | 独立本地浏览器 `--web` |

---

## 快速开始（10 秒体验）

环境要求：**Node.js >= 20**、**Python >= 3.11**（可选 `zstandard` 用于 Python < 3.14 下读取 DeepSeek Harness zstd 会话，也可自动回退至 Node.js 22+ `zlib.zstdDecompressSync`）。

```bash
git clone https://github.com/crazyjack44/qq2008-chat-ui.git
cd qq2008-chat-ui

npm ci
pip install -r requirements.txt
npm run build
npm run web
```

浏览器打开终端输出的地址（`http://127.0.0.1:<端口>/?token=...`），即可直接体验演示模式，或在左侧「系统设置」填入 Gemini / OpenAI 兼容 API Key。

---

## 一键程序化接入各宿主（推荐）

仓库内置跨平台配置注入器 [scripts/setup.py](scripts/setup.py)，**绝不包含任何硬编码个人路径**，会动态计算当前仓库位置、用户主目录、Python 解释器及已安装的宿主 CLI。

默认以 **dry-run 预览模式**运行，确认输出无误后追加 `--apply` 才会写入（自动保留原配置其他条目并生成 `.bak` 备份）：

```bash
# 预览所有宿主的自动探测结果与待写入路径
npm run setup -- --target all

# 按需应用到指定宿主（antigravity / codex / opencode / workbuddy / deepseek / all）
npm run setup -- --target antigravity --apply
npm run setup -- --target codex --apply
npm run setup -- --target opencode --apply
npm run setup -- --target workbuddy --apply
npm run setup -- --target deepseek --apply
```

常用参数：`--home <dir>`（自定义主目录）、`--python <path>`（指定 Python）、`--plugin-dir <dir>`、`--data-dir <dir>`、`--workbuddy-surface panel|inline`、`--json`。

---

## 手动配置参考（脱敏模板）

### Antigravity 插件

仓库已内置完整插件模板 [plugin/](plugin/)，也可直接执行部署命令：

```bash
npm run deploy
# 或自定义目标目录与 Python：
node build.mjs --deploy --with-server --plugin-dir "<插件目录>" --python "<python路径>"
```

### Codex（`~/.codex/config.toml`）

```toml
[mcp_servers.qq2008_chat]
command = "python"
args = ["-X", "utf8", "<仓库路径>/server/mcp_server.py", "--host", "codex", "--data-dir", "<用户目录>/.codex/qq2008-chat-data"]

[mcp_servers.qq2008_chat.env]
PYTHONUTF8 = "1"
PYTHONIOENCODING = "utf-8"
QQ2008_APP_HTML = "<仓库路径>/dist/app.html"
```

### OpenCode (v2)

```bash
opencode mcp add --global qq2008_chat -- python -X utf8 "<仓库路径>/server/mcp_server.py" --host opencode --data-dir "<用户目录>/.opencode/qq2008-chat-data"
```

### WorkBuddy（`~/.workbuddy/mcp.json`）

```json
{
  "mcpServers": {
    "qq2008_chat": {
      "command": "python",
      "args": [
        "-X", "utf8",
        "<仓库路径>/server/mcp_server.py",
        "--host", "workbuddy",
        "--data-dir", "<用户目录>/.workbuddy/qq2008-chat-data"
      ],
      "env": {
        "PYTHONUTF8": "1",
        "PYTHONIOENCODING": "utf-8",
        "QQ2008_APP_HTML": "<仓库路径>/dist/app.html"
      }
    }
  }
}
```

### DeepSeek Harness Desktop（`~/.dsh/profiles/desktop/cordis.patch.yml`）

更新源码后执行 `npm run build`，重载 `qq2008_chat` MCP 服务或重启 Desktop，再调用 `open_qq2008`。选择 DeepSeek Harness 原生服务并关闭演示模式。只刷新旧页面无法更新后台服务。

- **临时协作**。从单聊点「发起群聊」，下一条问题会请求两位子代理参与。要自己选人，点「邀请好友」→「临时请教一次」。默认只传本次问题和受邀角色设定，可另选近期消息。回复保存在原话题，下一轮恢复单聊。
- **固定群**。点左下「+ 群」或私聊顶部「邀请好友」，选 1 至 6 位好友，填写群名、项目和公告，按需勾选引用，再点「新建固定群」。从左侧「群聊」重新进入，点「群设置」管理成员。群有独立记录，项目记忆会共享给同项目的群。点消息旁「•••」可把结论转发到私聊草稿，发送前可以修改。
- **回复范围**。固定群默认全员讨论。可以点右侧成员，或在开头输入 `@昵称` 和空格，同名时请点选。选择「仅群主回复」不会为本轮开启 Team。每次发送后恢复默认范围。
- **实际执行**。QQ 按轮建立 ACP 会话，使用临时配置开启 Team，请求群主按成员身份和人设委派。点名由群主转交。实际参与者及发回的消息取决于 Harness，可能产生额外用量。固定群保存逻辑成员，子代理进程不会常驻。停止会取消整轮。已识别群友的消息可以选「仅请这位好友重试」，核对草稿后重新委派。

也可以直接在 Desktop 的 **Plugins → Connectors → Custom MCP servers** 中以 `stdio` 方式添加，或在 `cordis.patch.yml` 追加：

```yaml
- insert:
    - id: mcp-server-qq2008_chat
      name: "@deepseek-ai/dsh-mcp-manager/server"
      config:
        serverName: qq2008_chat
        transport: stdio
        command: "python"
        args:
          - "-X"
          - "utf8"
          - "<仓库路径>/server/mcp_server.py"
          - "--host"
          - "deepseek"
          - "--data-dir"
          - "<用户目录>/.dsh/qq2008-chat-data"
        env:
          PYTHONUTF8: "1"
          PYTHONIOENCODING: "utf-8"
          QQ2008_APP_HTML: "<仓库路径>/dist/app.html"
```

---

## 话题、任务与本地数据

- 在单聊选择「新话题」沿用好友设定并独立保存聊天记录。「记忆」可编辑和预览已保存的好友、项目、话题或群记忆。关闭多轮后仍会附加适用的角色和记忆。常规多轮最多使用最近 40 条有效消息。
- 宿主历史副本在开始 QQ 本地续聊时固定，重开时保留原始上下文。需要更新时先备份续聊，再选「仅清除 QQ 本地续聊」并从项目列表重新打开。
- 「聊天记录」可按正文或收藏查找，支持跨会话搜索、查看上下文和导出当前话题。长会话可在聊天区顶部继续向前翻页。关闭聊天会保留本页的草稿，刷新页面会清除内存中的草稿。
- 不同话题最多并发执行 3 轮，同一服务内绑定同一工作目录的原生任务排队。Web 使用增量推送，连接中断后回退到轮询。刷新可以重新跟踪仍在运行的任务。服务退出后未完成任务在「任务」中标记中断，需手动重试。已经落盘的群友回复仍可查看。
- DeepSeek 安装脚本默认使用 `~/.dsh/qq2008-chat-data`。直接运行服务时默认使用 `~/.gemini/qq2008-chat-data`，可通过 `--data-dir` 更改。升级前关闭使用同一目录的旧服务并备份整个目录。首次启动自动将原消息导入 `chat.sqlite3`，元数据继续使用 `state.json`。SQLite 支持 FTS5 trigram 时启用索引，短词或缺少索引时使用子串匹配。
- 原有 `messages/*.json` 和迁移前的 `state.pre-sqlite.json` 仅用于恢复迁移前数据。清空或删除会话不会抹去旧快照和已导出的备份。回退前请导出新增记录，停止服务，使用原始备份在单独目录启动旧版本。请妥善保管含对话、记忆和设置的本地文件。

## 环境变量说明

| 变量名 | 说明 |
| --- | --- |
| `QQ2008_HOST` | 强制指定宿主（`antigravity` / `codex` / `opencode` / `workbuddy` / `deepseek` / `generic`） |
| `QQ2008_APP_HTML` | 指定打包后的前端 `dist/app.html` 路径 |
| `QQ2008_PLUGIN_DIR` | `npm run deploy` 的目标插件目录 |
| `QQ2008_PYTHON_BIN` | `scripts/run_python.mjs` / `setup.py` / `build.mjs` 使用的 Python 路径 |
| `QQ2008_WEB_FALLBACK` | 设为 `0` 时禁用无 UI 宿主的自动回环 Web Bridge |
| `QQ2008_WORKBUDDY_SURFACE` | `panel`（默认，右侧面板）或 `inline`（聊天气泡内嵌） |
| `QQ2008_CODEX_BIN` | 显式指定 `codex` 可执行文件 |
| `QQ2008_OPENCODE_BIN` | 显式指定 `opencode` / `opencode-cli` 可执行文件 |
| `QQ2008_WORKBUDDY_BIN` / `QQ2008_CODEBUDDY_BIN` | 显式指定 `codebuddy` / `cbc` 可执行文件 |
| `QQ2008_WORKBUDDY_HOME` | 覆盖 WorkBuddy 数据目录（默认 `~/.workbuddy`） |
| `QQ2008_DEEPSEEK_BIN` / `QQ2008_DSH_BIN` | 显式指定 DeepSeek Harness Desktop 目录/可执行文件或 `dsh` CLI |
| `QQ2008_DSH_HOME` / `DSH_HOME` | 覆盖 DeepSeek Harness 数据目录（默认 `~/.dsh`） |

---

## 常见问题排查

- **提示缺少 `httpx`**：请确保 MCP 配置里的 `command` 指向已安装 `pip install -r requirements.txt` 的 Python 解释器（可运行 `npm run setup -- --target <host>` 检查自动探测结果）。
- **WorkBuddy 内报 `Authentication required`**：
  - 若是从 WorkBuddy 的 `BashTool` 沙盒终端启动的 `--web`，沙盒会拦截后台进程读取本机登录凭据（`EPERM`）。请在 WorkBuddy MCP 设置中启用原生 `qq2008_chat` 服务，或在系统普通终端启动 `--web`。
  - 若本机单独运行 `codebuddy -p "hi"` 也报 `401`，请在系统终端运行 `codebuddy` 执行 `/logout` 后重新 `/login`。
- **DeepSeek Harness 读取 `.zstd` 会话报错**：执行 `pip install zstandard`，或确保系统 `PATH` 中有 Node.js 22+。
- **配置变更后宿主未生效**：在对应宿主中重载 MCP 服务或重启 Desktop 客户端。

---

## 安全与开发

- **安全与隐私**：详见 [SECURITY.md](SECURITY.md)（仅监听 `127.0.0.1`、随机 Token 校验、不读取任何宿主凭据文件、只读复制历史会话）。
- **贡献与新增宿主**：详见 [CONTRIBUTING.md](CONTRIBUTING.md)。
- **常用命令**：

| 命令 | 用途 |
| --- | --- |
| `npm run check` | 类型检查 + 前端测试 + Python 测试 + 本地构建 |
| `npm run typecheck` | TypeScript 严格检查 |
| `npm test` | Node/jsdom 前端交互测试 |
| `npm run test:server` | Python 服务端与适配器单元测试 |
| `npm run build` | 本地构建 `dist/app.html` |
| `npm run deploy` | 构建并部署 Antigravity 插件（含 `server/` 与 `plugin/` 清单） |
| `npm run web` | 启动独立本地 Web 体验服务 |
| `npm run setup` | 运行跨平台多宿主配置注入器（默认 dry-run） |

- **重新处理原始素材**（仅开发维护者需要；普通构建直接使用仓库内的 `assets-processed/assets.json`）：

```bash
pip install -r requirements-dev.txt
python scripts/prepare_assets.py --raw-dir ./assets-qq2008-raw --out-dir ./assets-processed
```

---

## 目录结构

```text
qq2008-chat-ui/
├── assets-processed/assets.json   # 构建所需内联 WebP/PNG 资源包
├── docs/screenshots/              # README 界面预览截图
├── plugin/                        # Antigravity 插件模板（plugin.json / mcp_config.json / logo.svg）
├── scripts/
│   ├── run_python.mjs             # 跨平台 Python 启动包装器
│   ├── setup.py                   # 多宿主一键配置注入器（支持 dry-run 与 .bak 备份）
│   └── prepare_assets.py          # 原始素材批处理脚本（无硬编码个人路径）
├── server/
│   ├── mcp_server.py              # stdio MCP 服务器、状态存储、流式任务与回环 Web Bridge
│   ├── codex_bridge.py            # Codex App Server 桥接
│   └── adapters/                  # HostAdapter 实现（antigravity/codex/opencode/workbuddy/deepseek/generic）
├── src/                           # TypeScript 前端源码（组件、事件、服务、样式）
├── tests/                         # Node/jsdom 前端测试与 Python 单元测试
├── build.mjs                      # esbuild 单文件打包与可选插件部署脚本
└── .github/                       # CI 工作流与 Issue 模板
```

---

## 致谢与许可

- 源代码遵循 [MIT License](LICENSE)。
- 经典怀旧头像引用自 [edifierdrew/qqimage2008](https://github.com/edifierdrew/qqimage2008)，版权声明及免责声明见 [THIRD_PARTY_NOTICES.md](THIRD_PARTY_NOTICES.md)。
- Codex App Server 协议参考：[OpenAI Codex App Server](https://developers.openai.com/codex/app-server/)。
