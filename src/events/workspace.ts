import { recipient, jobsDialog, historyDialog, memoryDialog, teamDialog, topicDialog } from '../services/discussion';
import { bindMenus, closeMenus } from '../components/menus';
import { renderTreeContent } from '../components/friends';
import { bindMessageClicks } from './messages';
import { patchMessagesOnly } from '../components/messages';
import { enhanceCustomSelects } from '../components/select';
import { loadConversation } from '../services/conversations';
import { isAntigravityHost, isWorkspaceHost } from '../services/host';
import { openImportCenter, handleSyncAntigravity } from '../services/imports';
import { callTool } from '../services/mcp';
import { cancelStream, handleSend } from '../services/streaming';
import { saveDraft, state, loadedMessages, ui, getSelectedConv, getProvider, applyNewState, groupChatUnavailable } from '../store';
import { playChime, showToast } from '../utils/feedback';
import { bindTreeEvents, refreshFriendGroups } from './friends';
import { bindModalEvents } from './modals';
import type { SendKey, FontSize, ListMode, MobileView, QQState } from '../types';

export function bindEvents(render: () => void) {
  if (!state) return;

  bindMenus();
  if (isWorkspaceHost(state) && !ui.workspaces && !ui.loadingWorkspaces && !ui.workspaceError) {
    void refreshFriendGroups(render);
  }

  document.querySelectorAll<HTMLElement>('[data-imp-open]').forEach((btn) => {
    btn.onclick = (ev) => {
      ev.stopPropagation();
      const tab = btn.getAttribute('data-imp-open') as 'antigravity' | 'file' | 'backup';
      closeMenus();
      openImportCenter(render, tab);
    };
  });

  document.querySelectorAll<HTMLElement>('button[data-mobile-view]').forEach((el) => {
    el.onclick = () => {
      const v = el.getAttribute('data-mobile-view') as MobileView;
      if (v === 'list' || v === 'chat') {
        ui.mobileView = v;
        const workspace = document.querySelector<HTMLElement>('.qq-workspace');
        if (workspace) workspace.dataset.mobileView = v;
        document.querySelectorAll<HTMLElement>('.qq-mobile-tab').forEach(tab => {
          tab.classList.toggle('active', tab.dataset.mobileView === v);
        });
        const box = document.getElementById('qq-messages');
        if (v === 'chat' && box && ui.autoScroll) box.scrollTop = box.scrollHeight;
      }
    };
  });

  const searchInput = document.getElementById('qq-search-input') as HTMLInputElement | null;
  searchInput?.addEventListener('keydown',e=>{
    const c=getSelectedConv();
    if(c && state?.hostMeta?.chatV2 && e.key==='Enter' && !e.isComposing)historyDialog(c,render,true);
  });
  searchInput?.addEventListener('input', () => {
    ui.searchQuery = searchInput.value;
    document.getElementById('qq-search-clear')!.hidden = !ui.searchQuery;
    const tree = document.getElementById('qq-tree-list');
    if (tree) {
      tree.innerHTML = renderTreeContent();
      bindTreeEvents(render);
    }
  });
  document.getElementById('qq-search-clear')?.addEventListener('click', () => {
    if (!searchInput) return;
    searchInput.value = '';
    searchInput.dispatchEvent(new Event('input'));
    searchInput.focus();
  });
  document.getElementById('qq-focus-search')?.addEventListener('click', () => {
    searchInput?.focus();
    searchInput?.select();
  });

  const statusSelect = document.getElementById('qq-status-select') as HTMLSelectElement | null;
  statusSelect?.addEventListener('change', async () => {
    try {
      const res = await callTool<{ state: QQState }>('qq_save_profile', { status: statusSelect.value });
      applyNewState(res.state);
      render();
    } catch (err) {
      showToast(err instanceof Error ? err.message : '状态切换失败');
    }
  });

  document.querySelectorAll<HTMLElement>('[data-set-list]').forEach((btn) => {
    btn.onclick = () => {
      ui.listMode = btn.getAttribute('data-set-list') as ListMode;
      render();
    };
  });

  bindTreeEvents(render);

  document.querySelectorAll<HTMLElement>('[data-action]').forEach((el) => {
    if (el.closest('#qq-messages')) return;
    el.onclick = async (ev) => {
      ev.stopPropagation();
      closeMenus();
      const action = el.getAttribute('data-action');
      if (action==='jobs')return jobsDialog(render);
      if (action==='hide-thread') {
        const cur=getSelectedConv();
        if(!cur)return;
        const res=await callTool<{state:QQState}>('qq_workspace',{action:'hide',conversationId:cur.id,value:true});
        applyNewState(res.state);
        render();
        showToast('已隐藏，可在「任务」中恢复');
        return;
      }
      if (['invite','team-settings','memory','history','topic'].includes(action || '')) {
        const c=getSelectedConv();
        if (!c) return showToast('请先选择好友或话题。');
        if (action==='memory') return memoryDialog(c,render);
        if (action==='topic') return topicDialog(c,render);
        if (action==='history') return historyDialog(c,render);
        return teamDialog(c,render,action==='team-settings');
      }
      if (action === 'close-modal') {
        ui.activeModal = null;
        ui.testResult = null;
        render();
      } else if (action === 'open-import') {
        openImportCenter(render, isAntigravityHost(state) ? 'antigravity' : 'file');
      } else if (action === 'sync-agy') {
        if (isWorkspaceHost(state)) {
          ui.activeModal = null;
          ui.mobileView = 'list';
          ui.listMode = 'friends';
          render();
          void refreshFriendGroups(render);
        } else if (isAntigravityHost(state)) {
          void handleSyncAntigravity(render);
        }
      } else if (action === 'refresh-conv') {
        const cur = getSelectedConv();
        if (cur) {
          void loadConversation(render, cur.id, true, true, true);
        }
      } else if (action === 'open-settings') {
        ui.testResult = null;
        ui.settingsDraftProviderId = getSelectedConv()?.providerId || state!.settings.activeProviderId;
        ui.activeModal = { type: 'settings' };
        render();
      } else if (action === 'open-upgrade') {
        ui.activeModal = { type: 'upgrade' };
        render();
      } else if (action === 'open-profile') {
        ui.activeModal = { type: 'profile' };
        render();
      } else if (action === 'open-personas') {
        ui.activeModal = { type: 'personas' };
        render();
      } else if (action === 'new-project') {
        ui.activeModal = { type: 'project', mode: 'create', name: '' };
        render();
        window.setTimeout(() => (document.getElementById('proj-name-input') as HTMLInputElement | null)?.focus(), 20);
      } else if (action === 'new-conv') {
        const cur = getSelectedConv();
        ui.activeModal = { type: 'conversation', mode: 'create', projectId: cur?.projectId || state!.projects[0]?.id };
        render();
      } else if (action === 'start-group' || action === 'leave-group') {
        const cur = getSelectedConv();
        if (!cur) return;
        if (ui.pendingSend?.id === cur.id || ui.activeStream?.conversationId === cur.id) {
          showToast('请先等待本轮结束或停止生成。');
          return;
        }
        if (action === 'start-group') {
          const reason = groupChatUnavailable(cur);
          if (reason) return showToast(reason);
          ui.groupChats.add(cur.id);
        } else {
          ui.groupChats.delete(cur.id);
          ui.invites.delete(cur.id);
        }
        render();
        document.getElementById('qq-composer')?.focus();
      } else if (action === 'edit-current-conv') {
        const cur = getSelectedConv();
        if (cur) {
          ui.activeModal = { type: 'conversation', mode: 'edit', conversationId: cur.id };
          render();
        }
      } else if (action === 'toggle-show') {
        const narrow = window.matchMedia?.('(max-width: 980px)').matches;
        const visible = ui.showPanelOpen && (!narrow || document.querySelector('.qq-chat-body .overlay:not([hidden])'));
        ui.showPanelOpen = !visible;
        const panel = document.querySelector<HTMLElement>('.qq-show-col');
        if (panel) {
          panel.hidden = !ui.showPanelOpen;
          panel.classList.toggle('overlay', !!narrow && ui.showPanelOpen);
        }
        const toggle = document.querySelector<HTMLElement>('.qq-split-text-btn[data-action=toggle-show]');
        if (toggle) toggle.textContent = ui.showPanelOpen ? '»' : '«';
      } else if (action === 'toggle-sound') {
        const res = await callTool<{ state: QQState }>('qq_save_settings', { soundEnabled: !state!.settings.soundEnabled });
        applyNewState(res.state);
        showToast(res.state.settings.soundEnabled ? '已开启提示音' : '已关闭提示音');
        render();
      } else if (action === 'cycle-font') {
        const order: FontSize[] = ['small', 'normal', 'large'];
        const next = order[(order.indexOf(state!.settings.fontSize) + 1) % order.length];
        const res = await callTool<{ state: QQState }>('qq_save_settings', { fontSize: next });
        applyNewState(res.state);
        render();
      } else if (action === 'clear-conv') {
        const cur = getSelectedConv();
        if (!cur || !confirm(cur.hostThreadId ? '仅清除 QQ 本地续聊？宿主原始记录将保留。' : `确认清空「${cur.name}」的 ${cur.messageCount||0} 条聊天记录？无法撤销。`)) return;
        if(ui.streams.has(cur.id)||ui.pending.has(cur.id))return showToast('请先停止任务。');
        const res = await callTool<{ state: QQState }>('qq_save_conversation', {
          action: 'clear',
          conversationId: cur.id,
        });
        applyNewState(res.state);
        loadedMessages.set(cur.id, []);
        if(cur.hostThreadId)void loadConversation(render,cur.id,false);
        ui.localNotices = ui.localNotices.filter((n) => n.convId !== cur.id);
        showToast(cur.hostThreadId?'已清除 QQ 本地续聊':'已清空当前对话记录');
        render();
      } else if (action === 'export-conv') {
        const cur = getSelectedConv();
        if (!cur) return;
        const res = await callTool<{ filename: string; markdown: string }>('qq_export_conversation', {
          conversationId: cur.id,
        });
        ui.activeModal = { type: 'export', filename: res.filename, markdown: res.markdown };
        render();
      } else if (action === 'cancel-stream') {
        await cancelStream(render);
      } else if (action === 'insert-codeblock') {
        const cur = getSelectedConv();
        const ta = document.getElementById('qq-composer') as HTMLTextAreaElement | null;
        if (cur && ta && !ta.readOnly) {
          const start = ta.selectionStart ?? ta.value.length;
          const end = ta.selectionEnd ?? ta.value.length;
          const selected = ta.value.slice(start, end);
          const snippet = selected ? `\`\`\`\n${selected}\n\`\`\`` : `\`\`\`\n\n\`\`\``;
          ta.value = ta.value.slice(0, start) + snippet + ta.value.slice(end);
          const cursorPos = selected ? start + snippet.length : start + 4;
          ta.setSelectionRange(cursorPos, cursorPos);
          saveDraft(cur.id, ta.value, cursorPos);
          ta.focus();
        }
      }
    };
  });

  const msgBox = document.getElementById('qq-messages');
  if (msgBox) {
    msgBox.onscroll = () => {
      ui.autoScroll = msgBox.scrollHeight - msgBox.scrollTop - msgBox.clientHeight < 42;
    };
    bindMessageClicks(render, msgBox);
  }

  const conv = getSelectedConv();
  const route=document.querySelector<HTMLSelectElement>('#qq-route');
  if (route && conv) {
    route.onchange=()=>{
      if(route.value)ui.targets.set(conv.id,route.value);else ui.targets.delete(conv.id);
      render();
      document.getElementById('qq-composer')?.focus();
    };
    document.querySelectorAll<HTMLButtonElement>('[data-mention]').forEach(button=>{
      button.onclick=()=>{route.value=button.dataset.mention!;route.dispatchEvent(new Event('change'))};
    });
  }
  const splitProv = document.getElementById('split-provider') as HTMLSelectElement | null;
  splitProv?.addEventListener('change', async () => {
    if (!conv) return;
    const pid = splitProv.value;
    if(conv.team && pid !== 'deepseek') {
      splitProv.value=conv.providerId;
      showToast('固定群仅支持 DeepSeek Harness。');
      render();
      return;
    }
    if(state?.hostMeta?.chatV2 && conv.multiTurn && conv.messageCount && pid!==conv.providerId && !confirm('切换服务后，后续请求会将本话题上下文和已保存的记忆交给新服务。继续吗？')){
      render();return;
    }
    const p = getProvider(pid);
    const nextModel = p?.defaultModel || conv.model;
    try {
      const res = await callTool<{ state: QQState }>('qq_save_conversation', {
        action: 'update',
        conversationId: conv.id,
        providerId: pid,
        model: nextModel,
      });
      applyNewState(res.state);
      render();
    } catch (err) {
      showToast(err instanceof Error ? err.message : '切换服务商失败');
    }
  });

  const splitModel = document.getElementById('split-model') as HTMLSelectElement | null;
  splitModel?.addEventListener('change', async () => {
    if (!conv) return;
    try {
      const res = await callTool<{ state: QQState }>('qq_save_conversation', {
        action: 'update',
        conversationId: conv.id,
        model: splitModel.value,
      });
      applyNewState(res.state);
      render();
    } catch (err) {
      showToast(err instanceof Error ? err.message : '切换模型失败');
    }
  });

  const splitTemp = document.getElementById('split-temp') as HTMLSelectElement | null;
  splitTemp?.addEventListener('change', async () => {
    if (!conv) return;
    try {
      const res = await callTool<{ state: QQState }>('qq_save_conversation', {
        action: 'update',
        conversationId: conv.id,
        temperature: Number(splitTemp.value),
      });
      applyNewState(res.state);
    } catch (err) {
      showToast(err instanceof Error ? err.message : '温度修改失败');
    }
  });

  document.getElementById('split-multiturn')?.addEventListener('click', async () => {
    if (!conv) return;
    try {
      const res = await callTool<{ state: QQState }>('qq_save_conversation', {
        action: 'update',
        conversationId: conv.id,
        multiTurn: !conv.multiTurn,
      });
      applyNewState(res.state);
      showToast(!conv.multiTurn ? '已开启多轮上下文记忆' : '已切换为单轮无记忆模式');
      render();
    } catch (err) {
      showToast(err instanceof Error ? err.message : '切换失败');
    }
  });

  document.querySelectorAll<HTMLElement>('[data-emoji]').forEach((btn) => {
    btn.onclick = (ev) => {
      ev.stopPropagation();
      const em = btn.getAttribute('data-emoji') || '';
      const ta = document.getElementById('qq-composer') as HTMLTextAreaElement | null;
      if (ta && !ta.readOnly && conv) {
        const start = ta.selectionStart ?? ta.value.length;
        const end = ta.selectionEnd ?? ta.value.length;
        ta.value = ta.value.slice(0, start) + em + ta.value.slice(end);
        ta.setSelectionRange(start + em.length, start + em.length);
        saveDraft(conv.id, ta.value, ta.selectionStart);
      }
      closeMenus();
      (document.getElementById('qq-composer') as HTMLTextAreaElement | null)?.focus();
    };
  });

  document.getElementById('btn-nudge')?.addEventListener('click', () => {
    const win = document.getElementById('qq-chat-window');
    if (win) {
      win.classList.remove('shaking');
      void win.offsetWidth;
      win.classList.add('shaking');
    }
    playChime();
    if (conv) {
      ui.localNotices.push({
        id: String(Date.now()),
        convId: conv.id,
        text: `${state!.profile.nickname} 给 ${conv.name} 发送了一个窗口抖动！`,
      });
      ui.autoScroll = true;
      patchMessagesOnly();
    }
  });

  const composer = document.getElementById('qq-composer') as HTMLTextAreaElement | null;
  composer?.addEventListener('input', () => {
    if (conv) saveDraft(conv.id, composer.value, composer.selectionStart, composer.selectionEnd);
    if (conv?.team && route && !route.disabled) {
      const {target,error} = recipient(conv,composer.value);
      if (error) route.selectedIndex = -1;
      else route.value = target || '';
      route.title = error || '由群主转交';
    }
  });
  composer?.addEventListener('keydown', (ev) => {
    if (ev.isComposing) return;
    const mode = state!.settings.sendKey;
    if (mode === 'ctrl+enter' && (ev.ctrlKey || ev.metaKey) && ev.key === 'Enter') {
      ev.preventDefault();
      void handleSend(render);
    } else if (mode === 'enter' && ev.key === 'Enter' && !ev.shiftKey) {
      ev.preventDefault();
      void handleSend(render);
    }
  });
  document.getElementById('btn-send-msg')?.addEventListener('click', () => void handleSend(render));
  document.getElementById('btn-close-clear')?.addEventListener('click', () => {
    if (!conv || ui.pendingSend?.id === conv.id) return;
    ui.mobileView='list';
    ui.listMode='friends';
    render();
    document.getElementById('qq-search-input')?.focus();
  });
  document.querySelectorAll<HTMLElement>('[data-set-sendkey]').forEach((btn) => {
    btn.onclick = async (ev) => {
      ev.stopPropagation();
      const sk = btn.getAttribute('data-set-sendkey') as SendKey;
      closeMenus();
      try {
        const res = await callTool<{ state: QQState }>('qq_save_settings', { sendKey: sk });
        applyNewState(res.state);
        showToast(sk === 'enter' ? '已切换为按 Enter 发送' : '已切换为按 Ctrl+Enter 发送');
        render();
      } catch {
        showToast('发送键设置失败，请重试');
      }
    };
  });

  bindModalEvents(render);
  enhanceCustomSelects();
}
