import { callTool } from '../services/mcp';
import { state, historyCursors, loadedMessages, loadingConvIds, ui, getSelectedConv, getMessages } from '../store';
import { escapeHtml } from '../utils/html';
import { renderMarkdown } from '../utils/markdown';
import type { ChatMessage, Conversation } from '../types';

const PAGE_SIZE = 100;
const rows = new WeakMap<HTMLElement, ChatMessage>();

function memberColor(id: string) {
  let hash = 0;
  for (const c of id) hash = (hash * 31 + c.charCodeAt(0)) >>> 0;
  return 'hsl(' + hash % 360 + ', 65%, 32%)';
}

function messageHtml(m: ChatMessage): string {
  const isUser = m.role === 'user';
  const senderCls = m.error ? 'error' : isUser ? 'user' : 'assistant';
  const modelTag = m.model ? `<span class="qq-msg-model-tag">${escapeHtml(m.model)}</span>` : '';
  const usageTag = m.usage ? `<span class="qq-msg-usage">${m.usage.totalTokens} tok</span>` : '';
  const reasoningHtml = m.reasoning
    ? `<details class="qq-reasoning"><summary>思考过程</summary><div class="qq-reasoning-content">${escapeHtml(m.reasoning)}</div></details>`
    : '';
  let bodyHtml = '';
  if (m.error) {
    const cleanMsg = m.content.replace(/^(MISSING_API_KEY|ANTIGRAVITY_AUTH_REQUIRED|MISSING_AGY_CLI):/, '');
    const needsAction =
      /^(MISSING_API_KEY|ANTIGRAVITY_AUTH_REQUIRED|MISSING_AGY_CLI):/.test(m.content) ||
      /API Key|agy login|Antigravity CLI/i.test(m.content);
    bodyHtml = `<div class="qq-error-box">
      <div>${escapeHtml(cleanMsg)}</div>
      ${
        needsAction
          ? `<div class="qq-error-actions">
              <button type="button" class="qq-xp-btn primary" data-action="open-settings">打开系统设置</button>
              <button type="button" class="qq-xp-btn" data-action="enable-demo">开启离线演示模式</button>
            </div>`
          : ''
      }
    </div>`;
  } else {
    bodyHtml = `<div class="qq-msg-body">${renderMarkdown(m.content)}</div>`;
  }

  return `<div class="qq-msg-item" data-mid="${escapeHtml(m.id)}" data-turn="${escapeHtml(m.turnId||'')}">
    <div class="qq-msg-header">
      <span class="qq-msg-sender ${senderCls}" ${m.agentId ? `style="color:${memberColor(m.friendId || m.agentId)}"` : ''}>${escapeHtml(m.sender)}</span>
      <span class="qq-msg-time">${escapeHtml(m.time)}</span>
      ${modelTag}${usageTag}
      ${state?.hostMeta?.chatV2 && m.model!=='历史裁剪提示'?`<button type="button" class="qq-msg-more" data-message="${escapeHtml(m.id)}" aria-label="消息操作">${m.starred?'★ ':''}•••</button>`:''}
      <button type="button" class="qq-msg-copy" data-copy-text="${escapeHtml(m.content)}">复制</button>
    </div>
    ${reasoningHtml}
    ${bodyHtml}
  </div>`;
}

function sameMessage(a: ChatMessage | undefined, b: ChatMessage) {
  return a === b || !!a && a.agentId === b.agentId && a.id === b.id && a.content === b.content && a.sender === b.sender &&
    a.role === b.role && a.time === b.time && a.reasoning === b.reasoning && a.model === b.model &&
    a.starred === b.starred && a.error === b.error && a.usage?.totalTokens === b.usage?.totalTokens;
}

// Preserve expanded details and selections in unchanged rows, including after a server refresh.
function syncHistory(box: HTMLElement, messages: ChatMessage[]) {
  const history = box.querySelector<HTMLElement>('.qq-history')!;
  const older = box.querySelector<HTMLButtonElement>('[data-older]')!;
  const first = Math.max(0, messages.length - Number(box.dataset.limit));
  const cursor = historyCursors.get(messages);
  older.hidden = first === 0 && !cursor;
  older.textContent = cursor ? '加载更早的消息' : '加载更早的消息（剩余 ' + first + ' 条）';
  const old = new Map<string, HTMLElement>();
  for (const row of history.querySelectorAll<HTMLElement>('.qq-msg-item')) {
    const msg = rows.get(row);
    if (msg) old.set(msg.id, row);
  }
  const boundary = getSelectedConv()?.localStartId;
  let next = history.firstElementChild;
  for (let i = first; i < messages.length; i++) {
    const msg = messages[i];
    let row = old.get(msg.id);
    old.delete(msg.id);
    if (!row || !sameMessage(rows.get(row), msg)) {
      const wrapper = document.createElement('div');
      wrapper.innerHTML = messageHtml(msg);
      row = wrapper.firstElementChild as HTMLElement;
      rows.set(row, msg);
    }
    row.classList.toggle('qq-local-start', boundary === msg.id);
    if (row !== next) history.insertBefore(row, next);
    next = row.nextElementSibling;
  }
  while (next) {
    const following = next.nextElementSibling;
    next.remove();
    next = following;
  }
}

export async function showOlder(box: HTMLElement) {
  const conv = getSelectedConv();
  if (!conv || conv.id !== box.dataset.convId) return;
  const messages = getMessages(conv);
  const cursor = historyCursors.get(messages);
  if (cursor && messages.length <= Number(box.dataset.limit)) {
    const page = await callTool<{ items: { message: ChatMessage }[]; before: number }>('qq_workspace', {
      action: 'find', conversationId: conv.id, before: cursor,
    });
    if (getMessages(conv) !== messages || historyCursors.get(messages) !== cursor || !box.isConnected) return;
    messages.unshift(...page.items.reverse().map(row => row.message));
    historyCursors.set(messages, page.before);
  }
  const oldHeight = box.scrollHeight;
  const oldTop = box.scrollTop;
  box.dataset.limit = String(Number(box.dataset.limit) + PAGE_SIZE);
  syncHistory(box, getMessages(conv));
  box.scrollTop = oldTop + box.scrollHeight - oldHeight;
}

export function mountMessages(conv: Conversation, previous: HTMLElement | null) {
  const placeholder = document.getElementById('qq-messages');
  if (!placeholder) return;
  if (previous?.dataset.convId === conv.id) {
    previous.className = placeholder.className;
    placeholder.replaceWith(previous);
  } else {
    placeholder.dataset.convId = conv.id;
    placeholder.dataset.limit = String(PAGE_SIZE);
    placeholder.innerHTML = `
      <div class="qq-roster" hidden></div>
      <button type="button" data-older class="qq-xp-btn" hidden></button>
      <div class="qq-history"></div>
      <div class="qq-notices"></div>
      <div class="qq-relays"></div>
      <div class="qq-live"></div>`;
    ui.autoScroll = true;
  }
  patchMessagesOnly();
}

export function patchMessagesOnly() {
  const conv = getSelectedConv();
  const box = document.getElementById('qq-messages');
  if (!conv || !box || box.dataset.convId !== conv.id) return;
  const notices = ui.localNotices.filter(n => n.convId === conv.id);
  const messages = getMessages(conv);
  syncHistory(box, messages);
  const info = box.querySelector<HTMLElement>('.qq-notices')!;
  if (!messages.length && loadingConvIds.has(conv.id) && !loadedMessages.has(conv.id)) {
    info.innerHTML = `<div class="qq-loading-inline">正在读取「${escapeHtml(conv.name)}」的历史聊天记录...</div>`;
  } else if (!messages.length && ui.activeStream?.conversationId !== conv.id && !notices.length) {
    info.innerHTML = `<div class="qq-welcome-empty">
      <div style="font-size:26px">💬</div>
      <div><strong>${escapeHtml(conv.name)}</strong> 正在等待你的消息</div>
      <div style="font-size:11.5px;max-width:300px">在下方输入内容后点击「发送(S)」。还可以在中间分割栏随时切换模型、温度和多轮记忆。</div>
    </div>`;
  } else {
    info.innerHTML = notices.map(n => `<div class="qq-nudge-notice">⚡ ${escapeHtml(n.text)}</div>`).join('');
  }
  patchStream();
}

// Poll snapshots only touch this region. Preserve the user's expanded/collapsed choice.
const snapshots = new WeakMap<HTMLElement, { content: string; reasoning: string }>();
export function patchStream() {
  const box = document.getElementById('qq-messages');
  const live = box?.querySelector<HTMLElement>('.qq-live');
  if (!box || !live) return;
  const stream = ui.activeStream;
  const conv = getSelectedConv();
  const members = stream && stream.conversationId === box.dataset.convId ? stream.members ?? [] : [];
  const relays = box.querySelector<HTMLElement>('.qq-relays');
  const roster = box.querySelector<HTMLElement>('.qq-roster');
  document.querySelectorAll<HTMLElement>('[data-agent-status]').forEach(el=>{
    const id=el.dataset.agentStatus!;
    const reply=members.find(m=>m.friendId===id);
    el.textContent=stream?.participants?.[id] || (reply ? '已回复' : stream && (!stream.target || stream.target===id) ? '等待回报' : '待命');
  });
  if (conv && relays && roster) {
    const key = JSON.stringify(members);
    if (relays.dataset.key !== key || !stream) {
      relays.dataset.key = key;
      const stored = new Set(getMessages(conv).map(m=>m.id));
      relays.innerHTML = members.filter(m=>!stored.has(stream?.jobId+':'+m.id)).map(m=>{
        const lead = m.leadText ? messageHtml({...m, agentId:undefined, sender:m.leadName || '群主', model:stream?.model, content:m.leadText}) : '';
        return lead + messageHtml(m);
      }).join('');
      const names = new Map<string, string>();
      for (const m of [...getMessages(conv), ...members]) {
        if (m.agentId) names.set(m.friendId || m.agentId, m.sender);
      }
      roster.hidden = !names.size;
      roster.innerHTML = names.size ? '参与过的群友 · ' + Array.from(names, ([id, name]) =>
        `<span style="color:${memberColor(id)}">${escapeHtml(name)}</span>`).join(' ') : '';
    }
  }
  if (!stream || box.dataset.convId !== stream.conversationId) {
    live.replaceChildren();
    delete live.dataset.job;
    snapshots.delete(live);
  } else {
    if (live.dataset.job !== stream.jobId) {
      live.dataset.job = stream.jobId;
      snapshots.delete(live);
      live.innerHTML = `<div class="qq-msg-item">
        <div class="qq-msg-header">
          <span class="qq-msg-sender assistant">${escapeHtml(conv?.team?'群主':conv?.name ?? '')}</span>
          <span class="qq-msg-time">正在输入...</span>
          <span class="qq-msg-model-tag">${escapeHtml(stream.model)}</span>
          <button type="button" class="qq-msg-copy" style="opacity:1" data-action="cancel-stream">停止生成</button>
        </div>
        <details class="qq-reasoning" open hidden><summary>正在思考...</summary><div class="qq-reasoning-content"></div></details>
        <div class="qq-msg-body"></div>
        <div class="qq-stream-status" role="status" hidden></div>
        <button type="button" class="qq-xp-btn" data-retry-stream hidden>重新连接</button>
      </div>`;
    }
    const last = snapshots.get(live);
    if (last?.reasoning !== stream.reasoning) {
      live.querySelector('details')!.hidden = !stream.reasoning;
      live.querySelector('.qq-reasoning-content')!.textContent = stream.reasoning;
    }
    const tail = stream.content.slice(members.reduce((n,m)=>n+(m.leadText?.length||0),0));
    if (last?.content !== tail) {
      const content = tail ? renderMarkdown(tail) : '正在连接大模型...';
      live.querySelector('.qq-msg-body')!.innerHTML = content + '<span class="qq-cursor"></span>';
    }
    snapshots.set(live, {content: tail, reasoning: stream.reasoning});
    const status = live.querySelector<HTMLElement>('.qq-stream-status')!;
    status.hidden = !stream.error;
    status.textContent = stream.error || '';
    live.querySelector<HTMLButtonElement>('[data-retry-stream]')!.hidden = !stream.paused;
    live.querySelector('.qq-msg-time')!.textContent = stream.paused ? '连接中断' : (stream.progress || '正在输入')+'...';
    live.querySelector<HTMLElement>('.qq-cursor')!.hidden = !!stream.paused;
  }
  if (ui.autoScroll) box.scrollTop = box.scrollHeight;
}
