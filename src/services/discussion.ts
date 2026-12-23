import { loadConversation } from './conversations';
import {
  applyNewState,
  getMessages,
  groupChatUnavailable,
  saveDraft,
  state,
  ui,
  updateConvSummary,
} from '../store';
import type { Conversation, ChatMessage, QQState } from '../types';
import { escapeHtml as esc } from '../utils/html';
import { showToast } from '../utils/feedback';
import { callTool } from './mcp';

type Redraw = () => void;
type Result = { state: QQState; conversation: Conversation };
type Entry = { conversationId: string; message: ChatMessage; seq: number };

export function contacts() {
  const people = new Map<string, Conversation>();
  for (const c of state?.conversations ?? []) {
    if (!c.team && !c.hidden && !c.hostThreadId && !c.antigravityId) people.set(c.friendId || c.id, c);
  }
  return people;
}

// Resolve a leading mention without losing a deliberate selection between same-name friends.
export function recipient(c: Conversation, text: string) {
  const selected = ui.targets.get(c.id);
  if (!c.team || !text.trimStart().startsWith('@')) return { target: selected };
  const prefix = text.trimStart().slice(1);
  const people = contacts();
  const matches = ['__leader__', ...(c.members ?? [])].filter((id) => {
    const name = id === '__leader__' ? '群主' : people.get(id)?.name;
    return name && prefix.startsWith(name) && (!prefix[name.length] || /[\s，,：:]/.test(prefix[name.length]));
  });
  if (selected && matches.includes(selected)) return { target: selected };
  if (matches.length !== 1 || selected) {
    return { error: '请核对开头的 @昵称 和接收人。同名好友请从群成员中点选。' };
  }
  return { target: matches[0] };
}

export function heading(c: Conversation) {
  return c.topic ? c.name + ' · ' + c.topic : c.name;
}

function dialog(title: string, html: string) {
  document.getElementById('qq-discussion')?.remove();
  const panel = document.createElement('dialog');
  panel.id = 'qq-discussion';
  panel.className = 'qq-window qq-modal';
  panel.innerHTML = `<div class="qq-titlebar"><strong>${esc(title)}</strong><button type="button" class="qq-win-btn close" aria-label="关闭">×</button></div>
    <div class="qq-modal-body">${html}</div>`;
  document.body.append(panel);
  panel.querySelector('button')!.onclick = () => panel.remove();
  panel.onclose = () => panel.remove();
  if (panel.showModal) panel.showModal();
  else panel.setAttribute('open', '');
  return panel;
}

function act(panel: HTMLElement, selector: string, fn: () => Promise<void> | void) {
  const button = panel.querySelector<HTMLButtonElement>(selector);
  if (!button) return;
  button.onclick = async () => {
    button.disabled = true;
    try {
      await fn();
    } catch (err) {
      let notice = panel.querySelector('.qq-failure');
      if (!notice) {
        notice = document.createElement('p');
        notice.className = 'qq-failure';
        panel.querySelector('.qq-modal-body')!.prepend(notice);
      }
      notice.textContent = String(err);
      notice.scrollIntoView?.({ block: 'nearest' });
    } finally {
      button.disabled = false;
    }
  };
}

function activate(c: Conversation, render: Redraw) {
  ++ui.selection;
  ui.selectedConvId = c.id;
  ui.mobileView = 'chat';
  ui.autoScroll = true;
  ui.unread.delete(c.id);
  render();
  document.getElementById('qq-composer')?.focus();
  if (!c.messages && !getMessages(c).length && c.messageCount) void loadConversation(render, c.id, false);
}

async function save(panel: HTMLElement, render: Redraw, args: Record<string, unknown>) {
  const res = await callTool<Result>('qq_workspace', args);
  applyNewState(res.state);
  updateConvSummary(res.conversation);
  panel.remove();
  ui.searchQuery = '';
  if (args.action === 'editTeam') ui.targets.delete(res.conversation.id);
  if (args.action === 'team') ui.listMode = 'teams';
  if (args.action === 'topic') ui.listMode = 'contacts';
  activate(res.conversation, render);
}

function draft(c: Conversation, value: string, render: Redraw, replace = false) {
  const original = ui.drafts.get(c.id)?.text;
  if (replace && original && !confirm('替换未发送的草稿？')) return;
  saveDraft(c.id, !replace && original ? original + '\n' + value : value);
  activate(c, render);
}

export function teamDialog(c: Conversation, render: Redraw, edit = false) {
  const people = contacts();
  const selected = edit ? (c.members ?? []) : (ui.invites.get(c.id)?.members ?? [c.friendId || c.id]);
  const rows = Array.from(
    people,
    ([id, p]) => `<label class="qq-person">
    <input type="checkbox" name="guest" value="${esc(id)}" ${selected.includes(id) ? 'checked' : ''}>
    <b>${esc(p.name)}</b><small>${esc(p.signature)}</small></label>`,
  ).join('');
  const log = getMessages(c)
    .filter((m) => !m.error && m.model !== '系统欢迎' && m.model !== '任务通知')
    .slice(-30);
  const panel = dialog(
    edit ? '群设置' : '邀请好友',
    `
    <label>群名称<input id="team-name" maxlength="40" value="${esc(edit ? c.name : '项目讨论组')}"></label>
    ${edit ? '' : `<label>绑定项目<select id="team-project">${state?.projects.map((p) => `<option value="${esc(p.id)}" ${p.id === c.projectId ? 'selected' : ''}>${esc(p.name)}　${esc(p.hostProjectPath || '')}</option>`).join('')}</select></label>`}
    <label>群公告与分工<textarea id="team-notice" maxlength="4000" placeholder="仅固定群使用，随每轮任务发送">${esc(edit ? c.announcement || '' : '')}</textarea></label>
    <b>选择好友（1–6 位）</b>
    <div class="qq-choices">${rows || '请先在好友列表添加 AI 好友。'}</div>
    <p>由 DeepSeek Harness 群主按好友名称和人设委派。不会自动分享私聊记忆。实际调用人数由 Harness 决定。</p>
    ${
      edit
        ? ''
        : `<details><summary>分享聊天记录 · 默认不选，最多显示最近 30 条</summary>
    <div class="qq-choices">${log
      .map(
        (m) => `<label class="qq-person"><input type="checkbox" name="quote" value="${esc(m.id)}">
    <span>${esc(m.sender)}　${esc(m.content)}</span></label>`,
      )
      .join('')}</div></details>`
    }
    <div class="qq-command">${edit || c.team ? '' : '<button id="once">临时请教一次</button>'}
    <button class="primary" id="create-team">${edit ? '保存设置' : '新建固定群'}</button></div>`,
  );
  const chosen = (name: string) =>
    Array.from(panel.querySelectorAll<HTMLInputElement>(`input[name="${name}"]:checked`), (b) => b.value);
  const selection = () => {
    const members = chosen('guest');
    if (!members.length || members.length > 6) throw Error('请选择 1 至 6 位好友');
    return { members, messageIds: chosen('quote') };
  };
  act(panel, '#once', () => {
    const reason = groupChatUnavailable(c);
    if (reason) throw Error(reason);
    ui.invites.set(c.id, selection());
    ui.groupChats.add(c.id);
    panel.remove();
    activate(c, render);
  });
  act(panel, '#create-team', () =>
    save(panel, render, {
      action: edit ? 'editTeam' : 'team',
      conversationId: c.id,
      ...selection(),
      projectId: panel.querySelector<HTMLSelectElement>('#team-project')?.value,
      name: panel.querySelector<HTMLInputElement>('#team-name')!.value,
      announcement: panel.querySelector<HTMLTextAreaElement>('#team-notice')!.value,
    }),
  );
}

export function topicDialog(c: Conversation, render: Redraw, message?: ChatMessage) {
  const panel = dialog(
    '另开话题',
    `<label>${esc(c.name)} · 话题名称<input id="topic-name" maxlength="40" placeholder="例如：搜索结果定位"></label>
    <p>沿用好友设定和项目，新话题有独立的聊天记录。${message ? '仅引用选中的一条消息。' : ''}</p>
    <div class="qq-command"><button class="primary">创建话题</button></div>`,
  );
  act(panel, '.primary', () =>
    save(panel, render, {
      action: 'topic',
      conversationId: c.id,
      name: panel.querySelector<HTMLInputElement>('input')!.value,
      messageIds: message ? [message.id] : [],
    }),
  );
}

export function memoryDialog(c: Conversation, render: Redraw, add = '') {
  const project = state?.projects.find((p) => p.id === c.projectId);
  const field = (key: string, name: string, val = '') =>
    `<label>${esc(name)}<textarea id="${key}" maxlength="4000">${esc(val)}</textarea></label>`;
  const panel = dialog(
    '上下文与记忆',
    `<b>${esc(heading(c))}</b><p>${esc(c.hostProjectPath || project?.name || '本地对话')} · ${esc(c.model)}</p>
    <p>${c.multiTurn ? '带入本话题最近 40 条有效消息以内的对话。' : '仅带入当前问题。'} 以下记忆随常规请求发送。临时请教只发送问题、所选引用和受邀角色设定。</p>
    ${c.team ? '' : field('friendMemory', '好友记忆 · 此好友的所有话题', c.friendMemory)}
    ${field('projectMemory', '项目记忆 · 同项目所有话题和群', project?.memory)}
    ${field('memory', c.team ? '本群记忆' : '当前话题记忆', [c.memory, add].filter(Boolean).join('\n'))}
    <details id="preview-context"><summary>预览下次请求将带入的记录与已保存设定</summary><div class="qq-fragment"></div></details>
    <div class="qq-command"><button class="primary">保存记忆</button></div>`,
  );
  const details = panel.querySelector<HTMLDetailsElement>('#preview-context')!;
  details.ontoggle = async () => {
    if (!details.open) return;
    const box = details.querySelector('div')!;
    box.textContent = '正在读取…';
    try {
      const data = await callTool<{
        notes: string;
        history: { role: string; content: string }[];
        delegates: { name: string; role: string }[];
      }>('qq_workspace', {
        action: 'context',
        conversationId: c.id,
        groupChat: c.team || ui.groupChats.has(c.id),
        target: recipient(c, ui.drafts.get(c.id)?.text ?? '').target,
        ...(!c.team ? ui.invites.get(c.id) : {}),
      });
      const parts = [
        data.notes,
        ...data.delegates.map((d) => d.name + ' · ' + d.role),
        ...data.history.map((m) => (m.role === 'user' ? '我' : '回复') + ' · ' + m.content),
      ];
      box.textContent = parts.filter(Boolean).join('\n\n') || '无额外历史或设定';
    } catch (err) {
      box.textContent = String(err);
    }
  };
  const val = (key: string) => panel.querySelector<HTMLTextAreaElement>('#' + key)?.value ?? '';
  act(panel, '.primary', () =>
    save(panel, render, {
      action: 'memory',
      conversationId: c.id,
      memory: val('memory'),
      friendMemory: val('friendMemory'),
      projectMemory: val('projectMemory'),
    }),
  );
}

export function historyDialog(c: Conversation, render: Redraw, global = false) {
  const panel = dialog(
    '聊天记录',
    `<div class="qq-command"><input id="log-query" placeholder="搜索消息正文" value="${esc(global ? ui.searchQuery : '')}">
    <label><input type="checkbox" id="log-global" ${global ? 'checked' : ''}>全部会话</label>
    <label><input type="checkbox" id="log-star">仅收藏</label><button id="log-search">查找</button></div>
    <div id="log-items"></div><div class="qq-command"><button id="log-more" hidden>加载更早的消息</button>
    <button id="log-export">导出本话题</button></div>`,
  );
  const field = (id: string) => panel.querySelector<HTMLInputElement>('#log-' + id)!;
  let cursor = 0,
    revision = 0;
  const list = panel.querySelector<HTMLElement>('#log-items')!;
  const load = async (more = false) => {
    const version = ++revision;
    const res = await callTool<{ items: Entry[]; before: number }>('qq_workspace', {
      action: 'find',
      query: field('query').value,
      conversationId: field('global').checked ? '' : c.id,
      favorites: field('star').checked,
      before: more ? cursor : 0,
    });
    if (!panel.isConnected || version !== revision) return;
    cursor = res.before;
    field('more').hidden = !cursor;
    if (!more) list.replaceChildren();
    for (const { conversationId, message: m, seq } of res.items) {
      const owner = state?.conversations.find((x) => x.id === conversationId);
      if (!owner) continue;
      const b = document.createElement('button');
      b.className = 'qq-hit';
      b.innerHTML = `<b>${m.starred ? '★ ' : ''}${esc(heading(owner))} · ${esc(m.sender)}　${esc(m.time)}</b><span>${esc(m.content)}</span>`;
      b.onclick = async () => {
        try {
          const around = await callTool<{ items: Entry[] }>('qq_workspace', {
            action: 'find',
            conversationId,
            before: seq + 1,
          });
          if (!panel.isConnected || version !== revision) return;
          const context = dialog(
            '消息上下文',
            `<div class="qq-fragment">${around.items
              .slice(0, 6)
              .reverse()
              .map(
                (x) =>
                  `<p><b>${esc(x.message.sender)}　${esc(x.message.time)}</b><br>${esc(x.message.content)}</p>`,
              )
              .join('')}</div>
            <div class="qq-command"><button id="return">返回搜索</button><button id="cite">引用到原会话</button><button id="favorite">${m.starred ? '取消收藏' : '收藏'}</button></div>`,
          );
          context.querySelector('.qq-fragment p:last-child')?.scrollIntoView?.({ block: 'nearest' });
          act(context, '#return', () => {
            context.remove();
            document.body.append(panel);
            if (panel.showModal) {
              panel.removeAttribute('open');
              panel.showModal();
            }
          });
          act(context, '#cite', () => {
            context.remove();
            draft(owner, quote(m), render);
          });
          act(context, '#favorite', async () => {
            await star(owner, m);
            context.remove();
            render();
          });
        } catch (e) {
          showToast(String(e));
        }
      };
      list.append(b);
    }
    if (!list.childElementCount) list.textContent = '没有匹配的记录';
  };
  act(panel, '#log-search', () => load());
  act(panel, '#log-more', () => load(true));
  for (const id of ['global', 'star']) field(id).onchange = () => field('search').click();
  field('query').onkeydown = (e) => {
    if (e.key === 'Enter' && !e.isComposing) field('search').click();
  };
  act(panel, '#log-export', () => {
    panel.remove();
    document.querySelector<HTMLButtonElement>('[data-action="export-conv"]')?.click();
  });
  field('search').click();
}

async function star(c: Conversation, m: ChatMessage) {
  await callTool('qq_workspace', { action: 'star', conversationId: c.id, messageId: m.id, value: !m.starred });
  const value = !m.starred;
  const messages = getMessages(c);
  const index = messages.findIndex((x) => x.id === m.id);
  if (index >= 0) messages[index] = { ...messages[index], starred: value };
  showToast(value ? '已收藏' : '已取消收藏');
}

function quote(m: ChatMessage) {
  return '> ' + m.sender + '：' + m.content.split('\n').join('\n> ') + '\n';
}

export function messageActions(c: Conversation, m: ChatMessage, render: Redraw) {
  const prev = getMessages(c);
  const question = prev
    .slice(0, prev.indexOf(m) + 1)
    .reverse()
    .find((x) => x.role === 'user');
  const receiver = c.team && m.friendId && c.members?.includes(m.friendId) && m.friendId;
  const panel = dialog(
    '消息操作',
    `<p class="qq-sample">${esc(m.content.slice(0, 220))}</p>
    <div class="qq-command"><button id="cite">引用回复</button>
    ${receiver && question ? '<button id="ask-again">仅请这位好友重试</button>' : ''}<button id="edit">编辑后发送</button>
    ${question ? '<button id="retry">重新生成</button>' : ''}<button id="favorite">${m.starred ? '取消收藏' : '收藏'}</button>
    <button id="remember">保存到记忆</button>${c.team ? '' : '<button id="fork">另开话题</button>'}</div>
    <div class="qq-command"><select id="forward-to">${(state?.conversations || [])
      .filter((t) => t.id !== c.id && !t.hidden)
      .map((t) => `<option value="${esc(t.id)}">${esc(heading(t))}</option>`)
      .join('')}</select>
    <button id="forward">转发到草稿</button></div>`,
  );
  act(panel, '#ask-again', () => {
    if (!receiver || !question) return;
    ui.targets.set(c.id, receiver);
    panel.remove();
    draft(c, question.content, render, true);
  });
  act(panel, '#cite', () => {
    panel.remove();
    draft(c, quote(m), render);
  });
  act(panel, '#edit', () => {
    panel.remove();
    draft(c, m.content, render, true);
  });
  act(panel, '#retry', () => {
    if (!question || ui.streams.has(c.id) || ui.pending.has(c.id)) throw Error('请等待任务结束');
    if (!confirm('将按当前模型和回复范围重新发送问题，可能产生额外用量。')) return;
    panel.remove();
    if (ui.drafts.get(c.id)?.text) return draft(c, question.content, render, true);
    draft(c, question.content, render);
    document.getElementById('btn-send-msg')?.click();
  });
  act(panel, '#favorite', async () => {
    await star(c, m);
    panel.remove();
    render();
  });
  act(panel, '#remember', () => memoryDialog(c, render, m.content));
  act(panel, '#fork', () => topicDialog(c, render, m));
  act(panel, '#forward', () => {
    const dest = state?.conversations.find((t) => t.id === panel.querySelector('select')!.value);
    if (!dest) throw Error('请选择目标会话');
    panel.remove();
    draft(dest, quote(m), render);
  });
}

export async function jobsDialog(render: Redraw) {
  const panel = dialog('任务与隐藏记录', '<div id="qq-jobs">读取中…</div>');
  const box = panel.querySelector<HTMLElement>('#qq-jobs')!;
  try {
    const res = await callTool<{
      items: { conversationId: string; jobId: string; stamp: number; status: string }[];
    }>('qq_workspace', { action: 'jobs' });
    const labels: Record<string, string> = {
      streaming: '进行中',
      done: '完成',
      cancelled: '已取消',
      error: '失败',
      interrupted: '服务中断 · 未重发',
    };
    box.replaceChildren();
    for (const c of state?.conversations.filter((v) => v.hidden) || []) {
      const b = document.createElement('button');
      b.className = 'qq-hit';
      b.textContent = '恢复显示 · ' + heading(c);
      b.onclick = () =>
        void save(panel, render, { action: 'hide', conversationId: c.id, value: false }).catch((e) => {
          box.textContent = String(e);
        });
      box.append(b);
    }
    for (const job of res.items) {
      const conv = state?.conversations.find((c) => c.id === job.conversationId);
      if (!conv) continue;
      const b = document.createElement('button');
      b.className = 'qq-hit';
      b.textContent = `${labels[job.status] || job.status}　${heading(conv)}　${new Date(job.stamp * 1000).toLocaleString()}`;
      b.onclick = async () => {
        panel.remove();
        activate(conv, render);
        await loadConversation(render, conv.id, false);
        if (ui.selectedConvId !== conv.id) return;
        const row = Array.from(document.querySelectorAll<HTMLElement>('[data-turn]')).find(
          (x) => x.dataset.turn === job.jobId,
        );
        row?.scrollIntoView?.({ block: 'center' });
      };
      box.append(b);
    }
    if (!box.childElementCount) box.textContent = '还没有后台任务或隐藏的记录。';
  } catch (err) {
    box.textContent = String(err);
  }
}
