import { render } from './components/workspace';
import { loadConversation } from './services/conversations';
import { app, callTool, connectHost } from './services/mcp';
import { resumeJobs, stopPolling } from './services/streaming';
import { state, ui, updateConvSummary, applyNewState } from './store';
import { escapeHtml } from './utils/html';
import type { Conversation, QQState } from './types';

app.ontoolinput = () => {};

app.ontoolresult = (result) => {
  const sc = (result?.structuredContent || {}) as {
    state?: QQState;
    running?: import('./types').ActiveStream[];
    selectedConversationId?: string | null;
    activeConversation?: Conversation | null;
  };
  if (sc.state) {
    ++ui.selection;
    applyNewState(sc.state);
    if (sc.selectedConversationId) {
      ui.selectedConvId = sc.selectedConversationId;
    }
    if (sc.activeConversation) {
      updateConvSummary(sc.activeConversation);
    }
    resumeJobs(render, sc.running ?? []);
    render();
  }
};

app.ontoolcancelled = () => {
  for (const item of ui.pending.values()) item.controller.abort();
  ui.pending.clear();
  stopPolling();
  ui.streams.clear();
  if (state) render();
};

app.onhostcontextchanged = () => {};

async function init() {
  try {
    await connectHost();
    if (!state) {
      const res = await callTool<{ state: QQState; running?: import('./types').ActiveStream[] }>('qq_get_state', {});
      if (res.state) {
        applyNewState(res.state);
        resumeJobs(render, res.running ?? []);
        render();
        if (ui.selectedConvId) {
          void loadConversation(render, ui.selectedConvId, true);
        }
      }
    }
  } catch (err) {
    const root = document.getElementById('app');
    if (root) {
      root.innerHTML = `<div class="qq-loading" style="flex-direction:column;gap:8px;padding:24px;text-align:center">
        <div>无法连接到 QQ 2008 MCP 服务</div>
        <div style="font-size:12px;opacity:0.8">${escapeHtml(err instanceof Error ? err.message : String(err))}</div>
      </div>`;
    }
  }
}

void init();
