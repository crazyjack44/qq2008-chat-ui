import test from 'node:test';
import assert from 'node:assert/strict';
import { launch, flush, message } from './harness.mjs';

function snapshot(content, extra = {}) {
  return { jobId: 'job', conversationId: 'A', content, status: 'streaming', ...extra };
}

async function chat(t, poll, history = [], cancel = () => ({})) {
  const app = await launch(t, {
    qq_send_message: ({content}, {conversation}) => ({
      jobId: 'job',
      conversation: conversation('A', [...history, {...message(content, 'sent'), role:'user'}])
    }),
    qq_poll_job: poll, qq_cancel_job: cancel
  }, history);
  // Control the application's timers, while the simulated server resolves independently.
  const timers = new Map();
  let seq = 0;
  app.w.setTimeout = (fn, ms) => { timers.set(++seq, {fn, ms}); return seq; };
  app.w.clearTimeout = id => timers.delete(id);
  const due = () => [...timers.values()].filter(x => x.ms !== 2600);
  const step = async (delay = 220) => {
    assert.equal(due().length, 1);
    const [id, task] = [...timers.entries()].find(([, x]) => x.ms === delay);
    timers.delete(id);
    task.fn();
    await flush();
  };
  const send = async () => {
    app.input('#qq-composer', 'question');
    app.click('#btn-send-msg');
    await flush();
  };
  return { ...app, due, step, send };
}

test('500 条历史分批显示；发送、流式更新和完成都复用历史节点', async t => {
  const history = Array.from({length:500}, (_,i) => ({...message('line ' + i, String(i)), reasoning:'r'}));
  const replies = [
    snapshot('## ', {reasoning:'thinking'}),
    snapshot('## 回答', {reasoning:'thinking more'}),
    snapshot('## 回答', {reasoning:'thinking more'}),
    snapshot('## 回答', {status:'done'})
  ];
  const { w, $, click, send, step, due } = await chat(t, () => replies.shift(), history);
  const count = () => w.document.querySelectorAll('.qq-history .qq-msg-item').length;
  assert.equal(count(), 100);
  assert.equal($('.qq-history .qq-msg-body').textContent, 'line 400');
  click('[data-older]');
  assert.equal(count(), 200);
  const row = $('.qq-history .qq-msg-item:last-child');
  row.querySelector('details').open = true;
  await send();
  assert.equal($('#qq-composer').value, '');
  const live = $('.qq-live .qq-msg-item');
  live.querySelector('details').open = false;
  await step();
  assert.equal(live.querySelector('h2').textContent, '回答');
  assert.equal(live.querySelector('details').open, false);
  assert.ok(row.isConnected);
  assert.equal(row.querySelector('details').open, true);
  const mutations = [];
  const observer = new w.MutationObserver(records => mutations.push(...records));
  observer.observe($('#qq-messages'), {subtree:true, childList:true, attributes:true, characterData:true});
  await step();
  assert.equal(mutations.length, 0);
  observer.disconnect();
  await step();
  assert.equal(due().length, 0);
  assert.ok(row.isConnected);
  assert.equal($('.qq-history h2').textContent, '回答');
  assert.ok($('#btn-send-msg'));
});

test('慢请求完成前无下一次轮询，取消后迟到的响应不会重启任务', async t => {
  const pending = Promise.withResolvers();
  const { $, send, calls, click, due } = await chat(t, () => pending.promise);
  await send();
  assert.equal(due().length, 0);
  assert.equal(calls.at(-1).name, 'qq_poll_job');
  assert.equal(calls.at(-1).options.timeout, 15000);
  const signal = calls.at(-1).options.signal;
  click('.qq-live [data-action=cancel-stream]');
  await flush();
  assert.equal(signal.aborted, true);
  pending.resolve(snapshot('late'));
  await flush();
  assert.equal(due().length, 0);
  assert.ok($('#btn-send-msg'));
  assert.doesNotMatch($('#qq-messages').textContent, /late/);
});

test('断线退避三次后保留回复，手动重连查询同一任务，不再次发消息', async t => {
  let number = 0;
  const { $, send, step, due, click, calls } = await chat(t, () => {
    number++;
    if (number === 1) return snapshot('partial');
    if (number <= 5) throw new Error('offline');
    return snapshot('complete', {status:'done'});
  });
  await send();
  await step();
  assert.match($('.qq-stream-status').textContent, /重试/);
  for (const ms of [500, 1000, 2000]) await step(ms);
  assert.equal(due().length, 0);
  assert.equal($('.qq-live .qq-msg-body').textContent, 'partial');
  assert.equal($('[data-retry-stream]').hidden, false);
  click('[data-retry-stream]');
  await flush();
  assert.equal(calls.filter(c => c.name === 'qq_send_message').length, 1);
  assert.equal(calls.at(-1).args.jobId, 'job');
  assert.match($('.qq-history').textContent, /complete/);
  assert.ok($('#btn-send-msg'));
});

test('错误任务响应不能覆盖当前回复，切换会话后完成的回复只写回原会话', async t => {
  const replies = [snapshot('partial'), snapshot('wrong', {jobId:'other'}), snapshot('answer', {status:'done'})];
  const { $, send, step, click, host, state } = await chat(t, () => replies.shift());
  await send();
  await step();
  assert.equal($('.qq-live .qq-msg-body').textContent, 'partial');
  click('[data-select-conv=B]');
  await flush();
  await step(500);
  assert.doesNotMatch($('#qq-messages').textContent, /answer|wrong|partial/);
  host.ontoolresult({structuredContent:{state, selectedConversationId:'A'}});
  assert.match($('#qq-messages').textContent, /answer/);
});

test('主机取消时清除计时器，恢复输入和发送按钮', async t => {
  const { $, send, host, due } = await chat(t, () => snapshot('partial'));
  await send();
  assert.equal(due().length, 1);
  host.ontoolcancelled();
  assert.equal(due().length, 0);
  assert.ok($('#btn-send-msg'));
});

test('服务端正常完成时以最终会话为准，渲染复制和外链按钮', async t => {
  const { $, w, send, host, due } = await chat(t, (_, {conversation}) => snapshot('preview', {
    status: 'done', conversation: conversation('A', [message('**最终回复** [文档](https://example.org)')])
  }));
  let opened;
  let copied;
  host.openLink = async ({url}) => { opened = url; };
  Object.defineProperty(w.navigator, 'clipboard', { value: { writeText: async text => { copied = text; } } });
  await send();
  assert.equal(due().length, 0);
  assert.equal($('.qq-history strong').textContent, '最终回复');
  $('[data-copy-text]').click();
  $('[data-ext-link]').click();
  await flush();
  assert.match(copied, /最终回复/);
  assert.equal(opened, 'https://example.org');
});
