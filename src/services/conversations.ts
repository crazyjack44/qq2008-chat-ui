import { patchMessagesOnly } from '../components/messages';
import { loadedMessages, loadingConvIds, ui, updateConvSummary } from '../store';
import { showToast } from '../utils/feedback';
import { callTool } from './mcp';
import type { Conversation } from '../types';

export async function loadConversation(render: () => void, convId: string, refreshTranscript = true, forceReparse = false, showFeedback = false) {
  if (!convId || loadingConvIds.has(convId)) return;
  const previous = loadedMessages.get(convId);
  loadingConvIds.add(convId);
  if (ui.selectedConvId === convId && !loadedMessages.has(convId)) {
    patchMessagesOnly();
  }
  try {
    const res = await callTool<{ conversation?: Conversation }>('qq_get_conversation', {
      conversationId: convId,
      refreshTranscript,
      forceReparse,
    });
    // Ignore a slow read superseded by a send, clear or newer host transcript.
    if (loadedMessages.get(convId) !== previous) return;
    if (res.conversation?.id === convId) {
      updateConvSummary(res.conversation);
      if (showFeedback) {
        showToast(`已刷新聊天记录（共 ${res.conversation.messageCount ?? res.conversation.messages?.length ?? 0} 条）`);
      }
    }
  } catch (err) {
    if (showFeedback || ui.selectedConvId === convId) {
      showToast(`刷新失败：${err instanceof Error ? err.message : String(err)}`);
    }
  } finally {
    loadingConvIds.delete(convId);
    if (ui.selectedConvId === convId) {
      render();
    }
  }
}
