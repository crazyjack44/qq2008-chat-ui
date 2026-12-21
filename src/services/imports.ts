import { ui, updateConvSummary, applyNewState } from '../store';
import { showToast } from '../utils/feedback';
import { callTool } from './mcp';
import type { Conversation, QQState, ScanResult } from '../types';

export async function handleScanAntigravity(render: () => void, includeArchived = ui.scanIncludeArchived) {
  ui.scanLoading = true;
  ui.scanError = '';
  ui.scanIncludeArchived = includeArchived;
  render();
  try {
    const res = await callTool<ScanResult>('qq_scan_antigravity', { includeArchived });
    ui.scanResult = res;
    ui.selectedImportIds.clear();
    for (const p of res.projects) {
      for (const c of p.conversations) {
        if (c.status === 'new' || c.status === 'updated') {
          ui.selectedImportIds.add(c.agyId);
        }
      }
    }
  } catch (err) {
    ui.scanError = err instanceof Error ? err.message : String(err);
  } finally {
    ui.scanLoading = false;
    render();
  }
}

export function openImportCenter(render: () => void, tab: 'antigravity' | 'file' | 'backup' = 'antigravity') {
  ui.activeModal = { type: 'import', tab };
  ui.scanError = '';
  if (tab === 'antigravity' && !ui.scanResult && !ui.scanLoading) {
    void handleScanAntigravity(render, ui.scanIncludeArchived);
  } else {
    render();
  }
}

export async function handleSyncAntigravity(render: () => void) {
  if (ui.syncingAgy) return;
  ui.syncingAgy = true;
  render();
  try {
    const res = await callTool<{
      mode: string;
      syncedProjects: number;
      syncedConversations: number;
      updatedTranscripts: number;
      state: QQState;
      activeConversation?: Conversation;
    }>('qq_sync_antigravity', {
      activeConversationId: ui.selectedConvId || undefined,
    });
    applyNewState(res.state);
    if (res.activeConversation) {
      updateConvSummary(res.activeConversation);
    }
    const modeLabel = res.mode === 'live' ? '实时同步' : '本地记录刷新';
    showToast(`${modeLabel}完成：${res.syncedProjects} 个 Project、${res.syncedConversations} 个对话（更新 ${res.updatedTranscripts} 份记录）`);
  } catch (err) {
    showToast(`同步失败：${err instanceof Error ? err.message : String(err)}`);
  } finally {
    ui.syncingAgy = false;
    render();
  }
}
