import test from 'node:test';
import assert from 'node:assert/strict';
import { launch, flush, message } from './harness.mjs';

test('启动后加载选中好友，Markdown 保留格式并转义文本', async t => {
  const { $, calls } = await launch(t, {}, [message('**hello** <b>text</b>')]);
  assert.equal(calls[1].args.conversationId, 'A');
  assert.equal($('.qq-msg-body strong').textContent, 'hello');
  assert.equal($('.qq-msg-body b'), null);
  assert.match($('.qq-msg-body').textContent, /<b>text/);
});

test('好友搜索只保留匹配项，好友编辑器显示头像和 QQ 秀', async t => {
  const { w, $, input, click } = await launch(t);
  input('#qq-search-input', 'userB');
  assert.equal($('[data-select-conv=A]'), null);
  click('[data-edit-conv=B]');
  assert.equal($('#conv-name').value, 'userB');
  assert.equal(w.document.querySelectorAll('[data-pick-avatar]').length, 96);
  assert.equal(w.document.querySelectorAll('[data-pick-conv-show]').length, 15);
});

test('导入文本后选择返回的会话，并导出该会话的 Markdown', async t => {
  const md = '## 内容\n你好 <QQ>';
  const { $, input, click, calls } = await launch(t, {
    qq_import_file: (_, { state, conversation }) => ({
      detectedFormat: 'markdown', importedMessages: 1, importedConversations: 1,
      state, activeConversation: conversation('B', [message(md)])
    }),
    qq_export_conversation: () => ({ filename: 'B.md', markdown: md })
  });
  click('[data-tb-menu=file]');
  click('[data-imp-open=file]');
  input('#imp-file-content', md);
  click('#btn-imp-file-submit');
  await flush();
  assert.equal(calls.at(-1).args.content, md);
  assert.equal($('.qq-msg-body h2').textContent, '内容');
  click('[data-action=export-conv]');
  await flush();
  assert.equal(calls.at(-1).args.conversationId, 'B');
  assert.equal($('#export-md-area').value, md);
});
