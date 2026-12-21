# Contributing Guide

欢迎提交 Issue 和 Pull Request！

## 本地开发

```bash
npm ci
pip install -r requirements-dev.txt
npm run check
```

`npm run check` 会依次执行：
1. `tsc --noEmit`（TypeScript 严格类型检查）
2. `node --test tests/*.test.mjs`（前端交互与模拟 MCP 测试）
3. `unittest discover -s tests -p "test_*.py"`（后端适配器与配置注入器测试）
4. `node build.mjs`（生成 `dist/app.html`）

## 如何新增一个宿主适配器（HostAdapter）

QQ 2008 通过插件化的 `HostAdapter` 架构支持多平台接入，通常只需 5 步：

1. **新建适配器**：在 `server/adapters/<host>_adapter.py` 中继承 `HostAdapter` 并实现：
   - `provider()`：返回模型列表、默认模型与可用状态（绝不读取任何凭据/Token 文件）。
   - `list_workspaces()`：返回项目分组与历史会话摘要列表。
   - `read_workspace(project_id, thread_id)`：只读解析会话消息（过滤系统提醒与工具内部噪声）。
   - `stream(job, conv, history)`：流式回复（若宿主支持 ACP，可直接复用 `server/adapters/acp_client.py`）。
2. **注册适配器**：在 `server/adapters/__init__.py` 中加入 `VALID_HOST_IDS`、`NATIVE_PROVIDER_KINDS`、`NATIVE_BRIDGE_KINDS`、`detect_host()` 和 `get_adapter()`。
3. **同步前端类型与文案**：更新 `src/types.ts`、`src/services/host.ts`、`src/store.ts`、`src/components/workspace.ts`。
4. **添加配置注入模板**：在 `scripts/setup.py` 中补充该宿主的配置生成与幂等更新逻辑（支持 `--home` 隔离测试）。
5. **补充单元测试**：在 `tests/` 中新增对应的 Python 与 Node/jsdom 测试（请使用 `C:\Users\demo\...` 等脱敏路径，不要提交个人真实路径或私钥）。

## 提交前检查清单

- `npm run check` 全部通过；
- 未提交 `.workbuddy/`、`.codex/`、`.dsh/`、`dist/`、`assets-qq2008-raw/` 或任何 API Key / Token；
- 如涉及第三方图片资源，请同步更新 `THIRD_PARTY_NOTICES.md`。
