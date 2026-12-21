import test from 'node:test';
import assert from 'node:assert/strict';
import { launch, flush, message } from './harness.mjs';

test('WorkBuddy 宿主展示项目分组、同步历史并在未装 CLI 时显示引导提示', async t => {
  const { $, w, click, calls } = await launch(t, {
    qq_get_state: (_, { state }) => {
      state.host = 'workbuddy';
      state.hostMeta = {
        id: 'workbuddy',
        name: 'WorkBuddy',
        badge: 'WorkBuddy',
        supportsWorkspaces: true,
        supportsAntigravitySync: false,
        supportsTemperature: false,
        loginHint: 'npm i -g @tencent-ai/codebuddy-code && codebuddy',
        bannerHint: '已接入 WorkBuddy 工作区与历史会话；安装 codebuddy CLI 后支持免 Key 原生 ACP 续聊，也可随时切换 Gemini / OpenAI 兼容 API。',
        providerKind: 'workbuddy',
        welcomeText: '已连接 WorkBuddy。',
      };
      state.settings.activeProviderId = 'gemini';
      state.settings.providers.unshift({
        id: 'workbuddy',
        name: 'WorkBuddy',
        kind: 'workbuddy',
        hasKey: false,
        keySource: 'none',
        keyHint: '未检测到 codebuddy CLI',
        models: ['auto'],
        defaultModel: 'auto',
        baseUrl: '',
      });
      state.projects[0].hostProjectId = 'sp_1';
      return { state };
    },
    qq_host_workspaces: () => ({
      activeId: 'sp_1',
      projects: [{
        id: 'sp_1',
        name: 'qq2008-chat-ui',
        paths: ['C:\\Users\\demo\\projects\\qq2008-chat-ui'],
        threads: [{ id: 'sess_1', name: '安装该 MCP' }],
      }],
    }),
    qq_host_open: ({ projectId, threadId }, { state, conversation }) => {
      const id = 'wb-copy-' + threadId;
      state.conversations.push({
        ...state.conversations[0],
        id,
        name: '安装该 MCP',
        hostProjectId: projectId,
        hostThreadId: threadId,
        providerId: 'gemini',
        model: 'Gem',
      });
      return { state, conversation: conversation(id, [message('WorkBuddy 历史记录')]) };
    },
  });

  assert.equal($('.qq-agy-badge').textContent, 'WorkBuddy');
  assert.equal($('[data-imp-open=antigravity]'), null);
  assert.equal(w.document.querySelectorAll('#qq-tree-list .qq-group-row').length, 1);
  assert.ok($('[data-host-thread=sess_1]'));

  click('[data-host-thread=sess_1]');
  await flush();
  assert.deepEqual({ ...calls.find(c => c.name === 'qq_host_open').args }, { projectId: 'sp_1', threadId: 'sess_1' });
  assert.equal($('.qq-history .qq-msg-body').textContent, 'WorkBuddy 历史记录');

  click('[data-action=open-settings]');
  click('[data-set-tab=workbuddy]');
  assert.match($('.qq-modal').textContent, /WorkBuddy 暂未就绪/);
  assert.match($('.qq-modal').textContent, /@tencent-ai\/codebuddy-code/);
  assert.equal($('#set-api-key'), null);
  assert.equal(calls.some(c => c.name.includes('antigravity')), false);
});
