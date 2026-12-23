import { patchStream } from '../components/messages';
import { state, ui, saveDraft, getSelectedConv, getMessages, updateConvSummary } from '../store';
import { playChime, showToast } from '../utils/feedback';
import { callTool } from './mcp';
import type { ActiveStream, Conversation } from '../types';

interface Snapshot {
  members?: ActiveStream["members"];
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
let timer: number | undefined;
let polling: AbortController | undefined;

export function stopPolling() {
  window.clearTimeout(timer);
  timer = undefined;
  polling?.abort();
  polling = undefined;
}

// Use the server's transcript when available. Some hosts return only a final snapshot.
function finish(stream: ActiveStream, result: Pick<Snapshot, 'conversation' | 'status' | 'error'>) {
  stopPolling();
  ui.activeStream = null;
  const conv = state?.conversations.find(c => c.id === stream.conversationId);
  if (conv && result.conversation?.messages) {
    updateConvSummary(result.conversation);
  } else if (conv && (stream.content || stream.reasoning || result.error)) {
    const now = new Date();
    const messages = [...getMessages(conv), {
      id: 'local-' + stream.jobId, role: 'assistant' as const, sender: conv.name,
      time: now.toLocaleTimeString(), timestamp: now.getTime(), model: stream.model,
      content: stream.content || result.error || '', reasoning: stream.reasoning,
      error: !stream.content && result.status === 'error',
    }];
    updateConvSummary({ ...conv, ...result.conversation, messages, messageCount: messages.length });
  }
  if (result.status === 'done') {
    playChime();
    if (ui.groupChats.has(stream.conversationId) && !stream.members?.length) {
      showToast('本轮未收到子代理消息。');
    }
  }
  if (result.status === 'error') showToast(result.error || '生成失败');
}

function startPolling(render: () => void, stream: ActiveStream) {
  stopPolling();
  const controller = new AbortController();
  polling = controller;
  const current = () => ui.activeStream === stream && !controller.signal.aborted;
  let failures = 0;

  const tick = async () => {
    if (!current()) return;
    let data: Snapshot;
    try {
      data = await callTool<Snapshot>('qq_poll_job', { jobId: stream.jobId },
        { timeout: 15000, signal: controller.signal });
      if (!current()) return;
      if (data.jobId !== stream.jobId || data.conversationId !== stream.conversationId ||
          (data.conversation && data.conversation.id !== stream.conversationId) ||
          !['streaming', 'done', 'error', 'cancelled'].includes(data.status)) {
        throw new Error('任务响应与当前对话不匹配');
      }
    } catch {
      if (!current()) return;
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
    const content = data.content ?? stream.content;
    const reasoning = data.reasoning ?? stream.reasoning;
    const changed = stream.members?.length !== data.members?.length || stream.content !== content || stream.reasoning !== reasoning || stream.error !== (data.error ?? null);
    stream.members = data.members;
    stream.content = content;
    stream.reasoning = reasoning;
    stream.error = data.error ?? null;
    if (data.status !== 'streaming') {
      finish(stream, data);
      render();
      return;
    }
    if (changed && ui.selectedConvId === stream.conversationId) patchStream();
    // Schedule only after this request has settled. Never overlap two snapshots.
    timer = window.setTimeout(tick, POLL_MS);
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
    const res = await callTool<{ conversation?: Conversation }>('qq_cancel_job', { jobId: stream.jobId }, { timeout: 15000 });
    if (ui.activeStream !== stream) return;
    if (res.conversation && res.conversation.id !== stream.conversationId) throw new Error('取消响应无效');
    finish(stream, { status: 'cancelled', conversation: res.conversation });
    render();
  } catch (err) {
    if (ui.activeStream !== stream) return;
    stream.cancelling = false;
    if (stream.paused) {
      finish(stream, { status: 'cancelled' });
      render();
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

  // Keep the original draft until the server has accepted this send.
  saveDraft(conv.id, original, textarea?.selectionStart, textarea?.selectionEnd);
  const controller = new AbortController();
  ui.pendingSend = { id: conv.id, controller };
  if (textarea) textarea.readOnly = true;
  const button = document.querySelector<HTMLButtonElement>('#btn-send-msg');
  if (button) {
    button.disabled = true;
    button.textContent = '发送中…';
  }

  try {
    const res = await callTool<{ jobId: string; conversation: Conversation }>('qq_send_message', {
      conversationId: conv.id,
      content: text,
      providerId: conv.providerId,
      model: conv.model,
      temperature: conv.temperature,
      multiTurn: conv.multiTurn,
      ...(ui.groupChats.has(conv.id) ? { groupChat: true } : {}),
    }, { signal: controller.signal });
    if (controller.signal.aborted) return;
    if (!res.jobId || res.conversation?.id !== conv.id) throw new Error('发送响应无效');
    ui.pendingSend = null;
    if (!state.conversations.some(c => c.id === conv.id)) {
      render();
      return;
    }
    ui.drafts.delete(conv.id);
    if (ui.selectedConvId === conv.id) ui.autoScroll = true;
    updateConvSummary(res.conversation);
    ui.activeStream = {
      jobId: res.jobId,
      conversationId: res.conversation.id,
      content: '',
      reasoning: '',
      model: state.settings.demoMode ? 'demo-2008' : res.conversation.model,
      providerId: res.conversation.providerId,
      error: null,
    };
    render();
    startPolling(render, ui.activeStream);
  } catch (err) {
    if (controller.signal.aborted) return;
    ui.pendingSend = null;
    showToast(`发送失败：${err instanceof Error ? err.message : String(err)}`);
    render();
  }
}
