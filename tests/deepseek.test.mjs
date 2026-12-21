import test from 'node:test';
import assert from 'node:assert/strict';
import { launch, flush, message } from './harness.mjs';

test('DeepSeek Harness 宿主展示工作区、原生状态徽章、隐藏温度与 Antigravity 同步', async t => {
  const { $, w, click, calls } = await launch(t, {
    qq_get_state: (_, { state }) => {
      state.host = 'deepseek';
      state.hostMeta = {
        id: 'deepseek',
        name: 'DeepSeek Harness',
        badge: 'DeepSeek',
        supportsWorkspaces: true,
        supportsAntigravitySync: false,
        supportsTemperature: false,
        loginHint: '打开 DeepSeek Harness Desktop 登录账号，或设置 QQ2008_DEEPSEEK_BIN',
        bannerHint: '已接入 DeepSeek Harness 工作区与历史会话（含 zstd 记录），复用 Desktop 登录态进行免 Key 原生 ACP 对话，也可随时切换 Gemini / OpenAI 兼容 API。',
        providerKind: 'deepseek',
        welcomeText: '已连接 DeepSeek Harness。',
      };
      state.settings.activeProviderId = 'deepseek';
      state.settings.providers.unshift({
        id: 'deepseek',
        name: 'DeepSeek Harness',
        kind: 'deepseek',
        hasKey: true,
        keySource: 'deepseek',
        keyHint: '复用本机 DeepSeek Harness（ACP 模式，3 个模型）',
        models: ['deepseek-account/deepseek-flash', 'deepseek-account/deepseek-v4-pro', 'deepseek-official/deepseek-v4-flash'],
        defaultModel: 'deepseek-account/deepseek-flash',
        baseUrl: '',
      });
      state.conversations[0].providerId = 'deepseek';
      state.conversations[0].model = 'deepseek-account/deepseek-flash';
      state.projects[0].hostProjectId = 'ws_1';
      return { state };
    },
    qq_host_workspaces: () => ({
      activeId: 'ws_1',
      projects: [{
        id: 'ws_1',
        name: 'default-workspace',
        paths: ['C:\\Users\\demo\\Documents\\deepseek-harness\\default-workspace'],
        threads: [{ id: 'session-4d77e48b', name: '启动 qq2008 应用' }],
      }],
    }),
    qq_host_open: ({ projectId, threadId }, { state, conversation }) => {
      const id = 'dsh-copy-' + threadId;
      state.conversations.push({
        ...state.conversations[0],
        id,
        name: '启动 qq2008 应用',
        hostProjectId: projectId,
        hostThreadId: threadId,
        providerId: 'deepseek',
        model: 'deepseek-account/deepseek-flash',
      });
      return { state, conversation: conversation(id, [message('DeepSeek Harness 历史记录')]) };
    },
  });

  assert.equal($('.qq-agy-badge').textContent, 'DeepSeek');
  assert.equal($('[data-imp-open=antigravity]'), null);
  assert.equal($('#split-temp').hidden, true);
  assert.equal(w.document.querySelectorAll('#qq-tree-list .qq-group-row').length, 1);
  assert.ok($('[data-host-thread=session-4d77e48b]'));
  assert.match(w.document.body.textContent, /DeepSeek 原生/);

  click('[data-host-thread=session-4d77e48b]');
  await flush();
  assert.deepEqual({ ...calls.find(c => c.name === 'qq_host_open').args }, { projectId: 'ws_1', threadId: 'session-4d77e48b' });
  assert.equal($('.qq-history .qq-msg-body').textContent, 'DeepSeek Harness 历史记录');

  click('[data-action=open-settings]');
  click('[data-set-tab=deepseek]');
  assert.match($('.qq-modal').textContent, /DeepSeek Harness/);
  assert.equal($('#set-api-key'), null);
  assert.equal(calls.some(c => c.name.includes('antigravity')), false);
});
