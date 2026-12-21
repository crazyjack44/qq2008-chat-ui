import test from 'node:test';
import assert from 'node:assert/strict';
import { runInNewContext } from 'node:vm';
import { build } from 'esbuild';
import { launch, flush } from './harness.mjs';

test('流式 Markdown 的每个前缀都能完成解析，包括只有标题符号和空格的行', async () => {
  const code = await build({
    entryPoints: ['src/utils/markdown.ts'], bundle: true, format: 'iife', write: false, globalName: 'md'
  });
  const text = '正文\r\n# 标题\n## \n### \n#### \n- 列表\n1. 列表\n> 引用\n```ts\nconst x = 1;\n```';
  const result = runInNewContext(code.outputFiles[0].text + ';for (let n=1;n<=text.length;n++) md.renderMarkdown(text.slice(0,n));md.renderMarkdown(text)', { text }, {timeout: 500});
  assert.match(result, /<h1>标题<\/h1>/);
  assert.match(result, /<pre><code>const x/);
});

test('搜索保持焦点，清除搜索恢复列表，移动视图选择好友进入聊天', async t => {
  const { w, $, click, input } = await launch(t);
  click('.qq-mobile-tab[data-mobile-view=list]');
  const search = $('#qq-search-input');
  search.focus();
  search.click();
  assert.equal(w.document.activeElement, search);
  input('#qq-search-input', 'userA');
  click('#qq-search-clear');
  assert.equal(w.document.activeElement, search);
  click('[data-select-conv=B]');
  await flush();
  assert.equal($('.qq-workspace').dataset.mobileView, 'chat');
  assert.ok($('[data-select-conv=B].active'));
});

test('不同好友的草稿和选区独立，失败不丢草稿，等待时阻止重复发送', async t => {
  const pending = Promise.withResolvers();
  const { w, $, input, click, calls } = await launch(t, { qq_send_message: () => pending.promise });
  input('#qq-composer', '  草稿 A  ');
  $('#qq-composer').setSelectionRange(2, 4);
  click('#btn-send-msg');
  $('#qq-composer').dispatchEvent(new w.KeyboardEvent('keydown', {key:'Enter'}));
  assert.equal(calls.filter(c => c.name === 'qq_send_message').length, 1);
  click('[data-select-conv=B]');
  await flush();
  assert.equal($('#qq-composer').value, '');
  assert.ok($('[data-select-conv=A] .qq-draft'));
  input('#qq-composer', '草稿 B');
  pending.reject(new Error('offline'));
  await flush();
  assert.equal($('#qq-composer').value, '草稿 B');
  assert.match($('#qq-toast-el').textContent, /发送失败/);
  click('[data-select-conv=A]');
  await flush();
  assert.equal($('#qq-composer').value, '  草稿 A  ');
  assert.equal($('#qq-composer').selectionStart, 2);
  assert.equal($('#qq-composer').selectionEnd, 4);
  assert.equal($('#qq-composer').readOnly, false);
});

test('连接测试使用新配置，切换服务商后保留输入，保存后释放密钥', async t => {
  const { $, input, click, calls } = await launch(t, {qq_test_provider: () => ({ok:true})});
  click('[data-action=open-settings]');
  input('#set-base-url', 'https://new.invalid');
  input('#set-api-key', 'fake-key');
  input('#set-default-model', 'new-model');
  input('#set-models', 'm1\nm2');
  click('#set-demo-mode');
  const url = $('#set-base-url');
  click('#btn-test-provider');
  await flush();
  assert.equal(calls.at(-1).args.apiKey, 'fake-key');
  assert.equal($('#set-base-url'), url);
  assert.match($('.qq-test-result').textContent, /连接成功/);
  click('[data-set-tab=openai]');
  assert.equal($('#set-api-key').value, '');
  click('[data-set-tab=gemini]');
  assert.equal($('#set-api-key').value, 'fake-key');
  assert.doesNotMatch($('#app').innerHTML, /fake-key/);
  click('#btn-save-settings');
  await flush();
  const { provider, demoMode } = calls.at(-1).args;
  assert.equal(provider.baseUrl, 'https://new.invalid');
  assert.equal(provider.apiKey, 'fake-key');
  assert.equal(provider.defaultModel, 'new-model');
  assert.equal(provider.models, 'm1\nm2');
  assert.equal(demoMode, true);
  click('[data-action=open-settings]');
  assert.equal($('#set-api-key').value, '');
});

test('菜单、表情和 QQ 秀切换不重建输入框，表情插入选区', async t => {
  const { $, click, input } = await launch(t);
  const composer = $('#qq-composer');
  input('#qq-composer', '左右');
  composer.setSelectionRange(1, 1);
  click('[data-tb-menu=av]');
  assert.equal($('[data-popup=av]').hidden, false);
  click('#btn-toggle-emoji');
  assert.equal($('[data-popup=av]').hidden, true);
  assert.equal($('#qq-emoji-popover').hidden, false);
  const emoji = $('[data-emoji]').dataset.emoji;
  click('[data-emoji]');
  assert.equal(composer.value, '左' + emoji + '右');
  assert.equal(composer.selectionStart, 1 + emoji.length);
  click('[data-action=toggle-show]');
  assert.equal($('.qq-show-col').hidden, true);
  click('#btn-send-menu');
  assert.equal($('.qq-send-menu').hidden, false);
  click('#qq-composer');
  assert.equal($('.qq-send-menu').hidden, true);
  assert.equal($('#qq-composer'), composer);
});

test('发送确认前收到主机取消，不丢草稿，不启动迟到任务', async t => {
  const pending = Promise.withResolvers();
  const { host, input, click, calls, $, conversation } = await launch(t, {
    qq_send_message: () => pending.promise
  });
  input('#qq-composer', '取消的消息');
  click('#btn-send-msg');
  host.ontoolcancelled();
  pending.resolve({ jobId:'late', conversation: conversation('A') });
  await flush();
  assert.equal(calls.at(-1).name, 'qq_send_message');
  assert.ok(calls.at(-1).options.signal.aborted);
  assert.equal($('#qq-composer').value, '取消的消息');
  assert.equal($('#btn-send-msg').disabled, false);
});

test('关闭系统设置后迟到的测试结果不会覆盖新弹窗', async t => {
  const pending = Promise.withResolvers();
  const { $, input, click } = await launch(t, { qq_test_provider: () => pending.promise });
  click('[data-action=open-settings]');
  input('#set-api-key', 'do-not-retain');
  click('#btn-test-provider');
  click('[data-action=close-modal]');
  click('[data-action=open-settings]');
  pending.resolve({ok:true});
  await flush();
  assert.equal($('#set-api-key').value, '');
  assert.equal($('#provider-test-result').hidden, true);
  assert.equal($('#btn-test-provider').disabled, false);
});
