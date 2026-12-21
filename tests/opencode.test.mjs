import test from 'node:test';
import assert from 'node:assert/strict';
import { build } from 'esbuild';
import { JSDOM } from 'jsdom';
import { launch, flush, message } from './harness.mjs';

function opencodeFixture(extra = {}) {
  return {
    qq_get_state: (_, { state }) => {
      state.host = 'opencode';
      state.hostMeta = {
        id: 'opencode',
        name: 'OpenCode',
        badge: 'OpenCode',
        supportsWorkspaces: true,
        supportsAntigravitySync: false,
        supportsTemperature: false,
        loginHint: 'opencode auth login',
        bannerHint: '使用本机 OpenCode 模型与历史会话，聊天使用只读 Plan 模式且不修改工作区文件。',
        providerKind: 'opencode',
        welcomeText: '已连接 OpenCode。',
      };
      state.settings.activeProviderId = 'opencode';
      state.settings.providers[0] = {
        id: 'opencode',
        name: 'OpenCode',
        kind: 'opencode',
        hasKey: true,
        keySource: 'opencode',
        keyHint: '使用本机 OpenCode 模型（2 个可用）',
        models: ['opencode/mimo-v2.6-flash-free', 'opencode/deepseek-v4.1-flash-free'],
        defaultModel: 'opencode/mimo-v2.6-flash-free',
        baseUrl: '',
      };
      state.conversations.forEach(c => {
        c.providerId = 'opencode';
        c.model = 'opencode/mimo-v2.6-flash-free';
      });
      state.projects[0].hostProjectId = 'oc_p1';
      return { state };
    },
    qq_host_workspaces: () => ({
      activeId: 'oc_p1',
      projects: [
        {
          id: 'oc_p1',
          name: '默认项目',
          paths: ['C:\\Users\\demo\\project'],
          threads: [{ id: 'ses_1', name: '麻将Roguelike' }],
        },
        {
          id: 'oc_p2',
          name: 'windows',
          paths: ['C:\\Users\\demo\\workspace'],
          threads: [{ id: 'ses_2', name: '重构脚本' }],
        },
      ],
    }),
    qq_host_open: ({ projectId, threadId }, { state, conversation }) => {
      const id = 'oc-copy-' + (threadId || 'new');
      if (!state.conversations.some(c => c.id === id)) {
        state.conversations.push({
          ...state.conversations[0],
          id,
          name: threadId ? '麻将Roguelike' : '新好友',
          hostProjectId: projectId,
          hostThreadId: threadId,
          providerId: 'opencode',
          model: 'opencode/mimo-v2.6-flash-free',
        });
      }
      return { state, conversation: conversation(id, [message('OpenCode 历史回复')]) };
    },
    qq_save_conversation: (args, { state, conversation }) => {
      const c = state.conversations.find(x => x.id === args.conversationId);
      Object.assign(c, { name: args.name, projectId: args.projectId });
      return { state, conversation: conversation(c.id) };
    },
    ...extra,
  };
}

test('OpenCode 宿主通过通用 HostAdapter 接口展示项目、打开会话并隐藏 API Key/Antigravity', async t => {
  const { $, w, click, input, calls } = await launch(t, opencodeFixture());
  assert.equal($('#split-provider').value, 'opencode');
  assert.equal($('.qq-agy-badge').textContent, 'OpenCode');
  assert.equal($('#split-temp').hidden, true);
  assert.equal($('[data-imp-open=antigravity]'), null);
  assert.equal(w.document.querySelectorAll('#qq-tree-list .qq-group-row').length, 2);
  assert.equal($('.qq-group-title').textContent, '默认项目(3/3)');
  assert.ok($('[data-host-thread=ses_1]'));
  assert.equal($('[data-codex-thread]'), null);

  click('[data-host-thread=ses_1]');
  await flush();
  assert.deepEqual({ ...calls.find(c => c.name === 'qq_host_open').args }, { projectId: 'oc_p1', threadId: 'ses_1' });
  assert.equal($('.qq-history .qq-msg-body').textContent, 'OpenCode 历史回复');

  click('.qq-group-row[data-host-project=oc_p1] [data-add-conv-proj]');
  input('#conv-name', 'OpenCode 搭档');
  click('#btn-save-conv');
  await flush();
  assert.equal($('.qq-friend-row.active .qq-friend-name').textContent, 'OpenCode 搭档');
  assert.equal(calls.filter(c => c.name === 'qq_host_open').length, 2);

  click('[data-action=open-settings]');
  assert.match($('.qq-modal').textContent, /OpenCode/);
  assert.match($('.qq-modal').textContent, /只读 Plan 模式/);
  assert.doesNotMatch($('.qq-modal').textContent, /Antigravity/);
  assert.equal($('#set-api-key'), null);
  assert.equal(calls.some(c => c.name.includes('antigravity')), false);
});

test('generic 宿主隐藏 Antigravity 导入与同步入口', async t => {
  const { $, click, calls } = await launch(t, {
    qq_get_state: (_, { state }) => {
      state.host = 'generic';
      state.hostMeta = {
        id: 'generic',
        name: 'QQ 2008',
        badge: '',
        supportsWorkspaces: false,
        supportsAntigravitySync: false,
        supportsTemperature: true,
        loginHint: '',
        bannerHint: '',
        providerKind: null,
        welcomeText: '通用模式',
      };
      return { state };
    },
  });
  assert.equal($('.qq-agy-badge'), null);
  assert.equal($('[data-action=sync-agy]'), null);
  click('[data-action=open-import]');
  await flush();
  assert.equal($('[data-imp-tab=antigravity]'), null);
  assert.ok($('[data-imp-tab=file].active'));
  assert.equal(calls.some(c => c.name.includes('antigravity')), false);
});

test('HTTP Bridge 双通道传输通过 fetch 和 X-QQ-Token 调用工具', async t => {
  const bundle = await build({
    entryPoints: ['src/app.ts'],
    bundle: true,
    write: false,
    format: 'iife',
    plugins: [{
      name: 'mock-mcp',
      setup(builder) {
        builder.onResolve({ filter: /^@modelcontextprotocol\/ext-apps$/ }, () => ({ path: 'app', namespace: 'mock' }));
        builder.onLoad({ filter: /.*/, namespace: 'mock' }, () => ({
          contents: 'export class App { async connect() { throw new Error("should not call MCP connect"); } }',
        }));
      },
    }],
  });
  const dom = new JSDOM('<div id="app"></div>', {
    url: 'http://127.0.0.1:12345/?token=secret-tok',
    runScripts: 'outside-only',
    pretendToBeVisual: true,
  });
  const w = dom.window;
  t.after(() => w.close());
  w.__QQ_HTTP_BRIDGE__ = { token: 'secret-tok' };
  const fetched = [];
  const state = {
    host: 'generic',
    profile: { nickname: 'me', status: 'online', signature: '', avatar: '', myPortrait: '', peerPortrait: '' },
    settings: {
      activeProviderId: 'gemini', sendKey: 'enter', fontSize: 'normal', soundEnabled: false, demoMode: true,
      providers: [{
        id: 'gemini', name: 'Gemini', kind: 'gemini', baseUrl: 'https://example.invalid',
        models: ['Gem'], defaultModel: 'Gem', hasKey: false, keyHint: '', keySource: 'none',
      }],
    },
    projects: [{ id: 'p', name: 'test', expanded: true }],
    conversations: [{
      id: 'A', name: 'userA', projectId: 'p', signature: '', avatar: '', peerPortrait: '',
      vip: false, pinned: false, systemPrompt: '', providerId: 'gemini', model: 'Gem',
      temperature: 0.7, multiTurn: true, updatedAt: '', messageCount: 0,
    }],
    stats: { projectCount: 1, conversationCount: 1, totalMessages: 0, totalTokens: 0 },
  };
  w.fetch = async (url, init) => {
    fetched.push({ url, headers: init?.headers, method: init?.method, body: JSON.parse(init?.body || '{}') });
    if (String(url).endsWith('/qq_get_state')) return { ok: true, json: async () => ({ state }) };
    return { ok: true, json: async () => ({ conversation: { ...state.conversations[0], messages: [] } }) };
  };
  w.eval(bundle.outputFiles[0].text);
  await flush();
  await flush();
  assert.ok(w.document.querySelector('#qq-composer'));
  assert.equal(fetched[0].url, '/api/tool/qq_get_state');
  assert.equal(fetched[0].method, 'POST');
  assert.equal(fetched[0].headers['X-QQ-Token'], 'secret-tok');
});
