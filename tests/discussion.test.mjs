import test from 'node:test';
import assert from 'node:assert/strict';
import { launch, flush, message } from './harness.mjs';

function native(_, { state }) {
  state.host = 'deepseek';
  state.hostMeta = { id: 'deepseek', chatV2: true, supportsGroupChat: true };
  state.settings.providers.unshift({ ...state.settings.providers[0], kind: 'deepseek', id: 'deepseek' });
  for (const c of state.conversations) c.providerId = 'deepseek';
  return { state };
}
const send = ({ conversationId: id }, { conversation }) => ({ jobId: id, conversation: conversation(id) });

test('并发会话互不覆盖，后台回复不重置表单，未读可清除', async (t) => {
  const a = Promise.withResolvers(),
    b = Promise.withResolvers();
  const { click, input, $, calls } = await launch(t, {
    qq_get_state: native,
    qq_send_message: send,
    qq_poll_job: ({ jobId }) => (jobId === 'A' ? a.promise : b.promise),
  });
  input('#qq-composer', 'first');
  click('#btn-send-msg');
  await flush();
  click('[data-select-conv=B]');
  await flush();
  input('#qq-composer', 'second');
  click('#btn-send-msg');
  await flush();
  assert.equal(calls.filter((c) => c.name === 'qq_send_message').length, 2);
  click('.qq-chat-tab[data-action=edit-current-conv]');
  input('#conv-system', '不要重置');
  a.resolve({ jobId: 'A', conversationId: 'A', status: 'done', content: 'answer A' });
  await flush();
  assert.equal($('#conv-system').value, '不要重置');
  assert.equal($('[data-select-conv=A] .qq-unread').textContent, '1');
  b.resolve({ jobId: 'B', conversationId: 'B', status: 'done', content: 'answer B' });
  await flush();
  assert.equal($('#conv-system').value, '不要重置');
  click('[data-action=close-modal]');
  assert.match($('.qq-history').textContent, /answer B/);
  click('[data-select-conv=A]');
  assert.ok(!$('[data-select-conv=A] .qq-unread'));
});

test('临时邀请只共享勾选的记录，下一轮恢复单聊', async (t) => {
  const { click, input, $, calls } = await launch(
    t,
    {
      qq_get_state: native,
      qq_send_message: send,
      qq_poll_job: () => ({ jobId: 'A', conversationId: 'A', status: 'done', content: 'ok' }),
    },
    [message('private', 'priv'), message('shared', 'ok')],
  );
  input('#qq-composer', '讨论');
  click('.qq-chat-tab[data-action=invite]');
  click('[name=guest][value=A]');
  click('[name=guest][value=B]');
  click('[name=quote][value=ok]');
  click('#once');
  assert.equal($('#qq-composer').value, '讨论');
  click('#btn-send-msg');
  await flush();
  const args = calls.find((c) => c.name === 'qq_send_message').args;
  assert.deepEqual([...args.members], ['B']);
  assert.deepEqual([...args.messageIds], ['ok']);
  assert.equal($('.qq-group-bar'), null);
});

test('固定群创建、成员点名和消息引用', async (t) => {
  const { click, input, $, calls } = await launch(t, {
    qq_get_state: native,
    qq_send_message: send,
    qq_workspace: ({ name, members }, { state, conversation }) => {
      state.conversations.push({ ...state.conversations[0], id: 'G', team: true, name, members });
      return { state, conversation: conversation('G', [message('成员发言')]) };
    },
    qq_poll_job: () => ({ jobId: 'G', conversationId: 'G', status: 'done', content: 'ok' }),
  });
  click('.qq-chat-tab[data-action=invite]');
  click('[name=guest][value=B]');
  input('#team-name', '评审群');
  click('#create-team');
  await flush();
  assert.equal($('#qq-composer').dataset.convId, 'G');
  click('.qq-msg-more');
  click('#cite');
  assert.match($('#qq-composer').value, /成员发言/);
  click('[data-mention=B]');
  click('#btn-send-msg');
  await flush();
  const args = calls.find((c) => c.name === 'qq_send_message').args;
  assert.equal(args.target, 'B');
  assert.equal(args.groupChat, true);
  assert.ok($('#qq-route'));
});

test('固定群手输点名不会因找不到人或同名而调用全员', async (t) => {
  const { click, input, $, calls } = await launch(t, {
    qq_get_state: (a, b) => {
      const res = native(a, b);
      const [first, second] = b.state.conversations;
      second.name = '小林';
      b.state.conversations.push({ ...second, id: 'C' });
      b.state.conversations.push({ ...second, id: 'D', name: '小宁' });
      Object.assign(first, { team: true, members: ['B', 'C', 'D'] });
      return res;
    },
    qq_send_message: send,
    qq_poll_job: () => ({ jobId: 'A', conversationId: 'A', status: 'done', content: 'ok' }),
  });
  input('#qq-composer', '@未知 好');
  click('#btn-send-msg');
  await flush();
  input('#qq-composer', '@小林 好');
  click('#btn-send-msg');
  await flush();
  assert.equal(calls.filter((c) => c.name === 'qq_send_message').length, 0);
  input('#qq-composer', '@小宁 好');
  assert.equal($('#qq-route').value, 'D');
  click('#btn-send-msg');
  await flush();
  input('#qq-composer', '@小林 好');
  click('[data-mention=C]');
  click('#btn-send-msg');
  await flush();
  input('#qq-composer', '@群主 请总结');
  click('#btn-send-msg');
  await flush();
  assert.deepEqual(
    calls.filter((c) => c.name === 'qq_send_message').map((c) => c.args.target),
    ['D', 'C', '__leader__'],
  );
});

test('宿主会话的慢响应不抢走后来打开的本地会话', async (t) => {
  const pending = Promise.withResolvers();
  const { state, conversation, $, click } = await launch(t, {
    qq_get_state: (a, b) => {
      const res = native(a, b);
      res.state.hostMeta.supportsWorkspaces = true;
      return res;
    },
    qq_host_workspaces: () => ({
      activeId: 'ws',
      projects: [{ id: 'ws', name: 'work', threads: [{ id: 'x', name: 'remote' }] }],
    }),
    qq_host_open: () => pending.promise,
  });
  click('[data-host-thread=x]');
  click('[data-select-conv=B]');
  await flush();
  pending.resolve({ state, conversation: conversation('A') });
  await flush();
  assert.equal($('#qq-composer').dataset.convId, 'B');
  inputDraft();
  function inputDraft() {
    const ta = $('#qq-composer');
    ta.value = 'keep';
    ta.dispatchEvent(new ta.ownerDocument.defaultView.Event('input'));
    click('#btn-close-clear');
    assert.equal($('#qq-composer').value, 'keep');
  }
});

test('长历史向前翻页后保持原消息节点和阅读位置', async (t) => {
  const { $, click } = await launch(t, {
    qq_get_state: native,
    qq_get_conversation: (_, { conversation }) => ({
      conversation: { ...conversation('A', [message('末条', 'end')]), before: 100 },
    }),
    qq_workspace: ({ before }) => {
      assert.equal(before, 100);
      return { items: [{ message: message('首条', 'start') }], before: 0 };
    },
  });
  const last = $('[data-mid=end]');
  const box = $('#qq-messages');
  Object.defineProperty(box, 'scrollHeight', { get: () => ($('[data-mid=start]') ? 600 : 450) });
  box.scrollTop = 18;
  click('[data-older]');
  await flush();
  assert.equal(box.scrollTop, 168);
  assert.equal($('[data-mid=end]'), last);
  assert.equal($('[data-older]').hidden, true);
  assert.match($('.qq-history').textContent, /首条[\s\S]*末条/);
});
