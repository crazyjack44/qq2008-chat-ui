import test from 'node:test';
import assert from 'node:assert/strict';
import { launch, flush, message } from './harness.mjs';

function fixture(extra = {}) {
  return {
    qq_get_state: (_, {state}) => {
      state.host = 'codex';
      state.settings.activeProviderId = 'codex';
      state.settings.providers[0] = {id:'codex', name:'Codex', kind:'codex', hasKey:true,
        keyHint:'本机登录', models:['native'], defaultModel:'native', baseUrl:''};
      state.conversations.forEach(c => {c.providerId = 'codex'; c.model = 'native'});
      state.projects[0].codexProjectId = 'win';
      Object.assign(state.conversations[0], {codexProjectId:'win', codexThreadId:'t'});
      state.projects.push({id:'proj_dev', name:'开发项目', expanded:true});
      state.conversations.push({...state.conversations[1], id:'conv_arch', projectId:'proj_dev', lastMessagePreview:''});
      return { state };
    },
    qq_codex_workspaces: () => ({activeId:'other', projects:[
      {id:'win',name:'windows',paths:['/tmp/windows'],threads:[{id:'t',name:'userA'}, {id:'u',name:'<新对话>'}]},
      {id:'other',name:'游戏',paths:['/tmp/game'],threads:[{id:'v',name:'像素角色'}]}
    ]}),
    qq_codex_open: ({projectId,threadId}, {state,conversation}) => {
      const id = 'copy-' + (threadId || 'new');
      if (!state.conversations.some(c => c.id === id)) state.conversations.push({
        ...state.conversations[1], id, name:threadId || '新好友', codexProjectId:projectId, codexThreadId:threadId
      });
      return {state, conversation:conversation(id,[message('local copy')])};
    },
    qq_save_conversation: (args, {state,conversation}) => {
      const c = state.conversations.find(c => c.id === args.conversationId);
      Object.assign(c, {name:args.name, projectId:args.projectId});
      return {state, conversation:conversation(c.id)};
    },
    ...extra
  };
}

test('Codex 项目复用 QQ 好友分组，合并本地副本并保留 QQ 秀', async t => {
  const { $, w, click, calls } = await launch(t, fixture());
  assert.equal($('#split-provider').value,'codex');
  assert.equal($('#qq-codex-pane, [data-side], [data-imp-open=antigravity]'),null);
  assert.equal($('.qq-show-col').hidden,false);
  assert.equal(w.document.querySelectorAll('#qq-tree-list .qq-group-row').length,2);
  assert.equal($('.qq-group-title').textContent,'windows(3/3)');
  assert.equal($('.qq-friend-row.active').dataset.selectConv,'A');
  assert.ok($('[data-select-conv=B]'));
  assert.equal($('[data-codex-thread=u] .qq-friend-name').textContent, '<新对话>');
  assert.equal($('[data-codex-thread=u] button, [data-codex-thread=v], [data-rename-proj]'),null);
  assert.equal(calls.some(c => c.name === 'qq_codex_open'),false);
  click('[data-codex-thread=u]');
  await flush();
  assert.deepEqual({...calls.find(c => c.name === 'qq_codex_open').args},{projectId:'win',threadId:'u'});
  assert.equal($('.qq-history .qq-msg-body').textContent,'local copy');
  assert.equal($('.qq-friend-row.active').dataset.selectConv,'copy-u');
  assert.equal(w.document.querySelectorAll('[data-codex-thread=u]').length,1);
  assert.equal($('.qq-show-col').hidden,false);
  click('[data-action=open-settings]');
  assert.match($('.qq-modal').textContent,/Codex/);
  assert.doesNotMatch($('.qq-modal').textContent,/Antigravity/);
  assert.equal($('#set-api-key'),null);
  assert.equal(calls.some(c => c.name.includes('antigravity')),false);
});

test('折叠、搜索与刷新沿用左侧好友列表，项目加号创建组内对话', async t => {
  const { $, click, input, calls } = await launch(t, fixture());
  click('.qq-group-row[data-codex-project=win]');
  assert.equal($('.qq-friend-row'),null);
  input('#qq-search-input','像素');
  assert.equal($('.qq-group-title').textContent,'游戏(1/1)');
  assert.ok($('[data-codex-thread=v]'));
  click('#qq-search-clear');
  assert.equal($('.qq-friend-row'),null);
  click('.qq-group-row[data-codex-project=other]');
  click('[data-action=sync-agy]');
  await flush();
  assert.ok($('[data-codex-thread=v]'));
  assert.equal(calls.filter(c => c.name === 'qq_codex_workspaces').length,2);
  assert.equal(calls.some(c => c.name === 'qq_save_project'),false);
  click('.qq-group-row[data-codex-project=win] [data-add-conv-proj]');
  assert.equal($('#conv-project').options.length,2);
  assert.equal($('#conv-project').value,'p');
  assert.equal(calls.some(c => c.name === 'qq_codex_open'),false);
  input('#conv-name','测试好友');
  click('#btn-save-conv');
  await flush();
  assert.equal($('.qq-friend-row.active .qq-friend-name').textContent,'测试好友');
  assert.deepEqual({...calls.find(c => c.name === 'qq_codex_open').args},{projectId:'win'});
  assert.ok($('[data-select-conv=copy-new].active'));
  assert.equal($('.qq-group-title').textContent,'windows(4/4)');
});

test('读取失败仍可用本地好友，重试后保留有记录的默认好友', async t => {
  let fail = true;
  const { $, click, state } = await launch(t, fixture({
    qq_codex_workspaces: () => {
      if (fail) throw new Error('未连接');
      return {activeId:'win',projects:[{id:'win',name:'windows',paths:[],threads:[]}]};
    }
  }));
  assert.ok($('[data-select-conv=B]'));
  assert.match($('#qq-tree-list').textContent,/未连接/);
  state.conversations.at(-1).messageCount = 3;
  fail = false;
  click('[data-action=sync-agy]');
  await flush();
  assert.equal($('#qq-tree-list .qq-error-box'),null);
  assert.ok($('[data-select-conv=conv_arch]'));
});
