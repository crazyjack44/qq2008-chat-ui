import { renderTreeContent } from '../components/friends';
import { recipient } from './discussion';
import { bindTreeEvents } from '../events/friends';
import { patchStream } from '../components/messages';
import {
  state,
  ui,
  groupChatUnavailable,
  saveDraft,
  getSelectedConv,
  getMessages,
  updateConvSummary,
} from '../store';
import { playChime, showToast } from '../utils/feedback';
import { callTool } from './mcp';
import type { ActiveStream, Conversation } from '../types';

interface Snapshot {
  members?: ActiveStream['members'];
  delta?: boolean;
  participants?: ActiveStream['participants'];
  cursor?: ActiveStream['cursor'];
  progress?: string;
  jobId: string;
  conversationId: string;
  status: 'streaming' | 'done' | 'error' | 'cancelled';
  content?: string;
  reasoning?: string;
  error?: string | null;
  conversation?: Conversation;
}

const POLL_MS = 220;
const RETRY_MS = [500, 1000, 2000];
const polls = new Map<string, AbortController>();

export function stopPolling(jobId?: string) {
  for (const [id, controller] of polls) {
    if (!jobId || id === jobId) {
      controller.abort();
      polls.delete(id);
    }
  }
}

export function resumeJobs(render: () => void, jobs: ActiveStream[]) {
  for (const job of jobs) {
    if (ui.streams.has(job.conversationId)) continue;
    const stream = { ...job, content: '', reasoning: '', error: null };
    ui.streams.set(job.conversationId, stream);
    startPolling(render, stream);
  }
}

function redraw(render: () => void, id: string) {
  if (id === ui.selectedConvId && !ui.activeModal) return render();
  const tree = document.getElementById('qq-tree-list');
  if (tree) {
    tree.innerHTML = renderTreeContent();
    bindTreeEvents(render);
  }
}

// Use the server's transcript when available. Some hosts return only a final snapshot.
function finish(stream: ActiveStream, result: Pick<Snapshot, 'conversation' | 'status' | 'error'>) {
  stopPolling(stream.jobId);
  ui.streams.delete(stream.conversationId);
  if (ui.selectedConvId !== stream.conversationId || ui.mobileView === 'list') {
    ui.unread.set(stream.conversationId, (ui.unread.get(stream.conversationId) || 0) + 1);
  }
  const conv = state?.conversations.find((c) => c.id === stream.conversationId);
  if (conv && result.conversation?.messages) {
    updateConvSummary(result.conversation);
  } else if (conv && (stream.content || stream.reasoning || result.error)) {
    const now = new Date();
    const messages = [
      ...getMessages(conv),
      {
        id: 'local-' + stream.jobId,
        role: 'assistant' as const,
        sender: conv.name,
        time: now.toLocaleTimeString(),
        timestamp: now.getTime(),
        model: stream.model,
        content: stream.content || result.error || '',
        reasoning: stream.reasoning,
        error: !stream.content && result.status === 'error',
      },
    ];
    updateConvSummary({ ...conv, ...result.conversation, messages, messageCount: messages.length });
  }
  if (result.status === 'done') {
    playChime();
    if (stream.groupChat && stream.target !== '__leader__' && !stream.members?.length) {
      showToast('本轮未收到子代理消息。');
    }
  }
  if (result.status === 'error') showToast(result.error || '生成失败');
}

async function* webEvents(stream: ActiveStream, signal: AbortSignal) {
  const response = await fetch('/api/tool/qq_poll_job', {
    method: 'POST',
    signal,
    headers: {
      'X-QQ-Token': window.__QQ_HTTP_BRIDGE__!.token,
      'Content-Type': 'application/json',
      Accept: 'text/event-stream',
    },
    body: JSON.stringify({ jobId: stream.jobId, cursor: stream.cursor ?? {} }),
  });
  if (!response.ok || !response.body) throw Error('无法打开消息流');
  const reader = response.body.pipeThrough(new TextDecoderStream()).getReader();
  let buffer = '';
  try {
    while (!signal.aborted) {
      let timeout: number | undefined;
      const packet = await Promise.race([
        reader.read(),
        new Promise<never>((_, reject) => {
          timeout = window.setTimeout(() => reject(Error('消息流超时')), 18000);
        }),
      ]).finally(() => window.clearTimeout(timeout));
      if (packet.done) return;
      buffer += packet.value;
      let end;
      while ((end = buffer.indexOf('\n\n')) >= 0) {
        const line = buffer.slice(0, end);
        buffer = buffer.slice(end + 2);
        if (line.startsWith('data: ')) yield JSON.parse(line.slice(6)) as Snapshot;
      }
    }
  } finally {
    await reader.cancel().catch(() => {});
  }
}

function startPolling(render: () => void, stream: ActiveStream) {
  stopPolling(stream.jobId);
  let timer: number | undefined;
  const controller = new AbortController();
  polls.set(stream.jobId, controller);
  controller.signal.addEventListener('abort', () => window.clearTimeout(timer));
  const current = () => ui.streams.get(stream.conversationId) === stream && !controller.signal.aborted;
  let failures = 0;
  // Leave HTTP connections available for sends, history and cancellation.
  let events =
    state?.hostMeta?.chatV2 && window.__QQ_HTTP_BRIDGE__ && polls.size <= 3
      ? webEvents(stream, controller.signal)
      : undefined;

  const tick = async () => {
    if (!current()) return;
    let data: Snapshot;
    try {
      if (events) {
        const packet = await events.next();
        if (packet.done) throw Error('消息流中断');
        data = packet.value;
      } else
        data = await callTool<Snapshot>(
          'qq_poll_job',
          { jobId: stream.jobId, ...(state?.hostMeta?.chatV2 ? { cursor: stream.cursor ?? {} } : {}) },
          { timeout: 15000, signal: controller.signal },
        );
      if (!current()) return;
      if (
        data.jobId !== stream.jobId ||
        data.conversationId !== stream.conversationId ||
        (data.conversation && data.conversation.id !== stream.conversationId) ||
        !['streaming', 'done', 'error', 'cancelled'].includes(data.status)
      ) {
        throw new Error('任务响应与当前对话不匹配');
      }
    } catch {
      if (!current()) return;
      if (events) {
        void events.return(undefined);
        events = undefined;
      }
      const delay = RETRY_MS[failures++];
      if (delay === undefined) {
        stream.paused = true;
        stream.error = '连接中断，已保留当前回复。请重新连接或停止生成。';
        showToast('连接中断，自动重试已暂停');
      } else {
        stream.error = '连接异常，正在重试（' + failures + '/' + RETRY_MS.length + '）';
        timer = window.setTimeout(tick, delay);
      }
      if (ui.selectedConvId === stream.conversationId) patchStream();
      return;
    }

    failures = 0;
    if (data.delta) {
      data.content = stream.content + (data.content ?? '');
      data.reasoning = stream.reasoning + (data.reasoning ?? '');
      data.members = [...(stream.members ?? []), ...(data.members ?? [])];
      stream.cursor = data.cursor;
    }
    const content = data.content ?? stream.content;
    const reasoning = data.reasoning ?? stream.reasoning;
    const changed =
      JSON.stringify(stream.participants) !== JSON.stringify(data.participants) ||
      stream.progress !== data.progress ||
      stream.members?.length !== data.members?.length ||
      stream.content !== content ||
      stream.reasoning !== reasoning ||
      stream.error !== (data.error ?? null);
    stream.participants = data.participants;
    stream.progress = data.progress;
    stream.members = data.members;
    stream.content = content;
    stream.reasoning = reasoning;
    stream.error = data.error ?? null;
    if (data.status !== 'streaming') {
      finish(stream, data);
      redraw(render, stream.conversationId);
      return;
    }
    if (changed && ui.selectedConvId === stream.conversationId) patchStream();
    // Schedule only after this request has settled. Never overlap two snapshots.
    if (events) {
      void tick();
      return;
    }
    timer = window.setTimeout(tick, data.delta && !changed ? 750 : POLL_MS);
  };
  void tick();
}

export function reconnect(render: () => void) {
  const stream = ui.activeStream;
  if (!stream?.paused || stream.cancelling) return;
  stream.paused = false;
  stream.error = null;
  patchStream();
  startPolling(render, stream);
}

export async function cancelStream(render: () => void) {
  const stream = ui.activeStream;
  if (!stream || stream.cancelling) return;
  stream.cancelling = true;
  try {
    const res = await callTool<{ status?: string; conversation?: Conversation }>(
      'qq_cancel_job',
      { jobId: stream.jobId },
      { timeout: 15000 },
    );
    if (ui.streams.get(stream.conversationId) !== stream) return;
    if (res.conversation && res.conversation.id !== stream.conversationId) throw new Error('取消响应无效');
    if (res.status === 'streaming') {
      stream.cancelling = false;
      stream.paused = false;
      startPolling(render, stream);
      return;
    }
    finish(stream, { status: 'cancelled', conversation: res.conversation });
    redraw(render, stream.conversationId);
  } catch (err) {
    if (ui.streams.get(stream.conversationId) !== stream) return;
    stream.cancelling = false;
    if (stream.paused) {
      finish(stream, { status: 'cancelled' });
      redraw(render, stream.conversationId);
      showToast('已停止本地跟踪，未能确认服务端是否停止');
    } else {
      showToast(err instanceof Error ? err.message : '取消失败');
    }
  }
}

export async function handleSend(render: () => void) {
  if (!state) return;
  const conv = getSelectedConv();
  if (!conv) return;
  if (ui.pendingSend) return;
  if (ui.activeStream) {
    showToast('当前正在生成回复，请先等待或停止');
    return;
  }
  const textarea = document.getElementById('qq-composer') as HTMLTextAreaElement | null;
  const original = textarea?.value ?? ui.drafts.get(conv.id)?.text ?? '';
  const text = original.trim();
  if (!text) return;
  const groupChat = conv.team || ui.groupChats.has(conv.id);
  const reason = groupChat && groupChatUnavailable(conv);
  if (reason) return showToast(reason);
  const { target, error } = recipient(conv, text);
  if (error) return showToast(error);
  const invited = ui.invites.get(conv.id);
  const routing = groupChat ? { groupChat: true, ...(!conv.team ? invited : { target }) } : {};
  const signature = JSON.stringify([text, conv.providerId, conv.model, conv.temperature, conv.multiTurn, routing]);
  const old = ui.requests.get(conv.id);
  const key = old?.signature === signature ? old.key : crypto.randomUUID();
  ui.requests.set(conv.id, { key, signature });

  // Keep the original draft until the server has accepted this send.
  saveDraft(conv.id, original, textarea?.selectionStart, textarea?.selectionEnd);
  const controller = new AbortController();
  ui.pending.set(conv.id, { id: conv.id, controller });
  if (textarea) textarea.readOnly = true;
  const button = document.querySelector<HTMLButtonElement>('#btn-send-msg');
  if (button) {
    button.disabled = true;
    button.textContent = '发送中…';
  }

  try {
    const res = await callTool<{ jobId: string; conversation: Conversation }>(
      'qq_send_message',
      {
        conversationId: conv.id,
        content: text,
        providerId: conv.providerId,
        model: conv.model,
        temperature: conv.temperature,
        multiTurn: conv.multiTurn,
        ...(state.hostMeta?.chatV2 ? { requestId: key } : {}),
        ...routing,
      },
      { signal: controller.signal },
    );
    if (controller.signal.aborted) return;
    if (!res.jobId || res.conversation?.id !== conv.id) throw new Error('发送响应无效');
    ui.pending.delete(conv.id);
    if (!state.conversations.some((c) => c.id === conv.id)) {
      redraw(render, conv.id);
      return;
    }
    ui.drafts.delete(conv.id);
    ui.requests.delete(conv.id);
    ui.invites.delete(conv.id);
    ui.targets.delete(conv.id);
    if (state.hostMeta?.chatV2) ui.groupChats.delete(conv.id);
    if (ui.selectedConvId === conv.id) ui.autoScroll = true;
    updateConvSummary(res.conversation);
    const stream: ActiveStream = {
      groupChat,
      target,
      jobId: res.jobId,
      conversationId: res.conversation.id,
      content: '',
      reasoning: '',
      model: state.settings.demoMode ? 'demo-2008' : res.conversation.model,
      providerId: res.conversation.providerId,
      error: null,
    };
    ui.streams.set(conv.id, stream);
    redraw(render, conv.id);
    startPolling(render, stream);
  } catch (err) {
    if (controller.signal.aborted) return;
    ui.pending.delete(conv.id);
    showToast(`发送失败：${err instanceof Error ? err.message : String(err)}`);
    redraw(render, conv.id);
  }
}
