import { renderTreeContent } from '../components/friends';
import { openHostFriend, refreshWorkspaces } from '../services/host';
import { loadConversation } from '../services/conversations';
import { callTool } from '../services/mcp';
import { state, loadedMessages, ui, applyNewState } from '../store';
import { showToast } from '../utils/feedback';
import type { QQState } from '../types';

function redrawTree(render: () => void) {
  const tree = document.getElementById('qq-tree-list');
  if (!tree) return;
  const top = tree.scrollTop;
  tree.innerHTML = renderTreeContent();
  tree.scrollTop = top;
  bindTreeEvents(render);
}

export function refreshFriendGroups(render: () => void) {
  return refreshWorkspaces(() => redrawTree(render));
}

export function bindTreeEvents(render: () => void) {
  if (!state) return;
  document.querySelectorAll<HTMLElement>('[data-toggle-proj]').forEach((row) => {
    row.onclick = async (ev) => {
      if ((ev.target as HTMLElement).closest('button')) return;
      const project = row.dataset.hostProject || row.dataset.codexProject;
      if (project) {
        if (!ui.expandedProjects.delete(project)) ui.expandedProjects.add(project);
        redrawTree(render);
        return;
      }
      const pid = row.getAttribute('data-toggle-proj')!;
      try {
        const res = await callTool<{ state: QQState }>('qq_save_project', { action: 'toggle', projectId: pid });
        applyNewState(res.state);
        render();
      } catch (err) {
        showToast(err instanceof Error ? err.message : '操作失败');
      }
    };
  });
  document.querySelectorAll<HTMLElement>('[data-add-conv-proj]').forEach((btn) => {
    btn.onclick = (ev) => {
      ev.stopPropagation();
      ui.activeModal = { type: 'conversation', mode: 'create', projectId: btn.getAttribute('data-add-conv-proj')! };
      render();
    };
  });
  document.querySelectorAll<HTMLElement>('[data-rename-proj]').forEach((btn) => {
    btn.onclick = (ev) => {
      ev.stopPropagation();
      const pid = btn.getAttribute('data-rename-proj')!;
      const p = state!.projects.find((x) => x.id === pid);
      ui.activeModal = { type: 'project', mode: 'rename', projectId: pid, name: p?.name || '' };
      render();
    };
  });
  document.querySelectorAll<HTMLElement>('[data-del-proj]').forEach((btn) => {
    btn.onclick = async (ev) => {
      ev.stopPropagation();
      const pid = btn.getAttribute('data-del-proj')!;
      const project=state!.projects.find(p=>p.id===pid);
      const others=state!.projects.filter(p=>p.id!==pid);
      const destination=others.find(p=>!p.hostProjectId) || others[0];
      if(!destination)return showToast('请至少保留一个分组');
      const count=state!.conversations.filter(c=>c.projectId===pid).length;
      if(!confirm(`删除「${project?.name}」及其项目记忆？${count} 个会话将移至「${destination.name}」，后续使用目标项目的记忆和目录。`))return;
      try {
        const res = await callTool<{ state: QQState }>('qq_save_project', { action: 'delete', projectId: pid });
        applyNewState(res.state);
        showToast('已删除分组（组内好友已移至默认分组）');
        render();
      } catch (err) {
        showToast(err instanceof Error ? err.message : '删除失败');
      }
    };
  });
  document.querySelectorAll<HTMLElement>('[data-select-conv]').forEach((row) => {
    row.onclick = (ev) => {
      if ((ev.target as HTMLElement).closest('button')) return;
      ++ui.selection;
      const hostProject = row.dataset.hostProject || row.dataset.codexProject;
      const hostThread = row.dataset.hostThread || row.dataset.codexThread;
      if (hostProject && hostThread) {
        void openHostFriend(render, hostProject, hostThread);
        return;
      }
      const cid = row.getAttribute('data-select-conv')!;
      ui.unread.delete(cid);
      ui.selectedConvId = cid;
      ui.mobileView = 'chat';
      ui.autoScroll = true;
      render();
      void loadConversation(render, cid, true);
    };
  });
  document.querySelectorAll<HTMLElement>('[data-edit-conv]').forEach((btn) => {
    btn.onclick = (ev) => {
      ev.stopPropagation();
      ui.activeModal = { type: 'conversation', mode: 'edit', conversationId: btn.getAttribute('data-edit-conv')! };
      render();
    };
  });
  document.querySelectorAll<HTMLElement>('[data-del-conv]').forEach((btn) => {
    btn.onclick = async (ev) => {
      ev.stopPropagation();
      const cid = btn.getAttribute('data-del-conv')!;
      const c=state?.conversations.find(x=>x.id===cid);
      if(!c || !confirm(`删除「${c.topic||c.name}」和 ${c.messageCount||0} 条本地消息？无法撤销。`))return;
      try {
        const res = await callTool<{ state: QQState }>('qq_save_conversation', { action: 'delete', conversationId: cid });
        loadedMessages.delete(cid);
        applyNewState(res.state);
        showToast('已删除好友对话');
        render();
      } catch (err) {
        showToast(err instanceof Error ? err.message : '删除失败');
      }
    };
  });
}
