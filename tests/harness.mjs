import assert from 'node:assert/strict';
import { build } from 'esbuild';
import { JSDOM } from 'jsdom';

const bundle = await build({
  entryPoints: ['src/app.ts'], bundle: true, write: false, format: 'iife',
  plugins: [{
    name: 'mock-mcp',
    setup(builder) {
      builder.onResolve({ filter: /^@modelcontextprotocol\/ext-apps$/ }, () => ({ path: 'app', namespace: 'mock' }));
      builder.onLoad({ filter: /.*/, namespace: 'mock' }, () => ({ contents: 'export const App = window.MockApp' }));
    }
  }]
});

export const flush = () => new Promise(resolve => setImmediate(resolve));

export function message(content, id = 'm') {
  return { id, role: 'assistant', sender: 'QQ', time: '10:00', timestamp: 0, content };
}

export async function launch(t, handlers = {}, history = []) {
  const dom = new JSDOM('<div id="app"></div>', { runScripts: 'outside-only', pretendToBeVisual: true });
  const w = dom.window;
  t.after(() => w.close());
  const calls = [];
  const conversations = ['A','B'].map(id => ({
    id, name: 'user' + id, projectId: 'p', signature: '', avatar: '', peerPortrait: '',
    vip: false, pinned: false, systemPrompt: '', providerId: 'gemini', model: 'Gem',
    temperature: 0.7, multiTurn: true, updatedAt: '', messageCount: id === 'A' ? history.length : 0,
  }));
  const state = {
    profile: { nickname: 'me', status: 'online', signature: '', avatar: '', myPortrait: '', peerPortrait: '' },
    settings: {
      activeProviderId: 'gemini', sendKey: 'enter', fontSize: 'normal', soundEnabled: false, demoMode: false,
      providers: ['gemini', 'openai'].map(id => ({
        id, name: id, kind: id, baseUrl: 'https://old.invalid', models: ['Gem'], defaultModel: 'Gem',
        hasKey: false, keyHint: '', keySource: 'none'
      }))
    },
    projects: [{ id: 'p', name: 'test', expanded: true }], conversations,
    stats: {projectCount: 1, conversationCount: 2, totalMessages: history.length, totalTokens: 0}
  };
  const conversation = (id, messages = id === 'A' ? history : []) => ({
    ...conversations.find(c => c.id === id), messages, messageCount: messages.length,
  });
  const api = {
    qq_get_state: () => ({ state }),
    qq_get_conversation: args => ({ conversation: conversation(args.conversationId) }),
    qq_save_settings: () => ({ state }),
    ...handlers
  };
  let host;
  w.MockApp = class {
    constructor() { host = this; }
    async connect() {}
    async callServerTool({ name, arguments: args }, options) {
      calls.push({ name, args, options });
      assert.ok(api[name], 'unexpected call ' + name);
      return { structuredContent: await api[name](args, { state, conversation }) };
    }
  };
  const $ = selector => w.document.querySelector(selector);
  const click = selector => $(selector).click();
  function input(selector, value) {
    const field = $(selector);
    field.value = value;
    field.dispatchEvent(new w.Event('input', { bubbles: true }));
  }
  w.eval(bundle.outputFiles[0].text);
  await flush();
  assert.ok($('#qq-composer'), w.document.body.textContent.slice(0, 120));
  return { w, $, click, input, calls, state, conversation, host };
}
