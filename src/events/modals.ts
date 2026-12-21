import { friendDirectory, getWorkspaceToolNames } from '../services/host';
import { bindSettings } from './settings';
import { PERSONA_TEMPLATES } from '../catalog';
import { bindAvatarCategoryTabs, getQqShowLabel } from '../components/pickers';
import { handleScanAntigravity, openImportCenter } from '../services/imports';
import { callTool } from '../services/mcp';
import { state, loadedMessages, ui, getSelectedConv, updateConvSummary, getProvider, applyNewState } from '../store';
import { showToast, copyText } from '../utils/feedback';
import { resizeImageFile } from '../utils/media';
import type { Conversation, QQState, BackupResult } from '../types';

export function bindModalEvents(render: () => void) {
  if (!ui.activeModal || !state) return;

  const backdrop = document.querySelector<HTMLElement>('[data-modal-backdrop]');
  backdrop?.addEventListener('click', (ev) => {
    if (ev.target === backdrop) {
      ui.activeModal = null;
      ui.testResult = null;
      render();
    }
  });

  if (ui.activeModal.type === 'settings') bindSettings(render);

  if (ui.activeModal.type === 'import') {
    document.querySelectorAll<HTMLElement>('[data-imp-tab]').forEach((btn) => {
      btn.onclick = () => {
        const nextTab = btn.getAttribute('data-imp-tab') as 'antigravity' | 'file' | 'backup';
        openImportCenter(render, nextTab);
      };
    });

    if (ui.activeModal.tab === 'antigravity') {
      document.getElementById('btn-imp-rescan')?.addEventListener('click', () => {
        void handleScanAntigravity(render, ui.scanIncludeArchived);
      });
      const filterEl = document.getElementById('imp-scan-filter') as HTMLInputElement | null;
      filterEl?.addEventListener('input', () => {
        ui.scanFilter = filterEl.value;
        const pos = filterEl.selectionStart ?? ui.scanFilter.length;
        render();
        const nf = document.getElementById('imp-scan-filter') as HTMLInputElement | null;
        if (nf) {
          nf.focus();
          try { nf.setSelectionRange(pos, pos); } catch { /* ignore */ }
        }
      });
      document.getElementById('btn-imp-sel-all')?.addEventListener('click', () => {
        if (!ui.scanResult) return;
        for (const p of ui.scanResult.projects) {
          for (const c of p.conversations) ui.selectedImportIds.add(c.agyId);
        }
        render();
      });
      document.getElementById('btn-imp-sel-new')?.addEventListener('click', () => {
        if (!ui.scanResult) return;
        ui.selectedImportIds.clear();
        for (const p of ui.scanResult.projects) {
          for (const c of p.conversations) {
            if (c.status === 'new' || c.status === 'updated') ui.selectedImportIds.add(c.agyId);
          }
        }
        render();
      });
      document.getElementById('btn-imp-sel-none')?.addEventListener('click', () => {
        ui.selectedImportIds.clear();
        render();
      });
      document.querySelectorAll<HTMLInputElement>('[data-imp-proj]').forEach((chk) => {
        chk.onchange = () => {
          if (!ui.scanResult) return;
          const pid = chk.getAttribute('data-imp-proj')!;
          const p = ui.scanResult.projects.find((x) => x.agyProjectId === pid);
          if (!p) return;
          for (const c of p.conversations) {
            if (chk.checked) ui.selectedImportIds.add(c.agyId);
            else ui.selectedImportIds.delete(c.agyId);
          }
          render();
        };
      });
      document.querySelectorAll<HTMLInputElement>('[data-imp-conv]').forEach((chk) => {
        chk.onchange = () => {
          const cid = chk.getAttribute('data-imp-conv')!;
          if (chk.checked) ui.selectedImportIds.add(cid);
          else ui.selectedImportIds.delete(cid);
          render();
        };
      });
      document.getElementById('imp-inc-archived')?.addEventListener('change', (ev) => {
        const checked = (ev.target as HTMLInputElement).checked;
        void handleScanAntigravity(render, checked);
      });
      document.getElementById('imp-remove-mocks')?.addEventListener('change', (ev) => {
        ui.scanRemoveMocks = (ev.target as HTMLInputElement).checked;
      });
      document.getElementById('imp-force-reparse')?.addEventListener('change', (ev) => {
        ui.scanForceReparse = (ev.target as HTMLInputElement).checked;
      });
      document.getElementById('btn-imp-agy-submit')?.addEventListener('click', async () => {
        if (ui.selectedImportIds.size === 0 || ui.importBusy) return;
        ui.importBusy = true;
        render();
        try {
          const res = await callTool<{
            mode: string;
            importedProjects: number;
            importedConversations: number;
            updatedTranscripts: number;
            selectedConversationId?: string;
            state: QQState;
            activeConversation?: Conversation;
          }>('qq_import_antigravity', {
            conversationIds: Array.from(ui.selectedImportIds),
            includeArchived: ui.scanIncludeArchived,
            removeDefaultMocks: ui.scanRemoveMocks,
            forceReparse: ui.scanForceReparse,
            activeConversationId: ui.selectedConvId || undefined,
          });
          applyNewState(res.state);
          if (res.activeConversation) {
            updateConvSummary(res.activeConversation);
            ui.selectedConvId = res.activeConversation.id;
            ui.mobileView = 'chat';
          }
          ui.scanResult = null;
          ui.activeModal = null;
          showToast(`已导入 ${res.importedConversations} 个对话（涉及 ${res.importedProjects} 个 Project）`);
        } catch (err) {
          showToast(`导入失败：${err instanceof Error ? err.message : String(err)}`);
        } finally {
          ui.importBusy = false;
          render();
        }
      });
    } else if (ui.activeModal.tab === 'file') {
      document.getElementById('imp-file-format')?.addEventListener('change', (ev) => {
        ui.impFileFormat = (ev.target as HTMLSelectElement).value;
      });
      const targetSel = document.getElementById('imp-target-proj') as HTMLSelectElement | null;
      const newWrap = document.getElementById('imp-new-proj-wrap');
      targetSel?.addEventListener('change', () => {
        ui.impTargetProj = targetSel.value;
        if (newWrap) newWrap.style.display = ui.impTargetProj === '__new__' ? 'block' : 'none';
      });
      document.getElementById('imp-new-proj-name')?.addEventListener('input', (ev) => {
        ui.impNewProjName = (ev.target as HTMLInputElement).value;
      });
      document.getElementById('imp-file-path')?.addEventListener('input', (ev) => {
        ui.impFilePath = (ev.target as HTMLInputElement).value;
      });
      document.getElementById('imp-file-content')?.addEventListener('input', (ev) => {
        ui.impFileContent = (ev.target as HTMLTextAreaElement).value;
      });
      const fileInput = document.getElementById('imp-file-input') as HTMLInputElement | null;
      fileInput?.addEventListener('change', () => {
        const f = fileInput.files?.[0];
        if (!f) return;
        if (f.size > 3.5 * 1024 * 1024) {
          showToast('文件大于 3.5 MiB，请填写「本地文件路径」直接导入');
          return;
        }
        const reader = new FileReader();
        reader.onload = () => {
          ui.impFileName = f.name;
          ui.impFileContent = String(reader.result || '');
          showToast(`已读取文件：${f.name}`);
          render();
        };
        reader.onerror = () => showToast('读取文件失败');
        reader.readAsText(f, 'utf-8');
      });
      document.getElementById('btn-imp-file-submit')?.addEventListener('click', async () => {
        if (ui.importBusy) return;
        const fp = ui.impFilePath.trim();
        const ct = ui.impFileContent.trim();
        if (!fp && !ct) return showToast('请选择文件、填写本地路径或粘贴文本内容');
        if (ui.impTargetProj === '__new__' && !ui.impNewProjName.trim()) {
          return showToast('请输入新 Project 分组名称');
        }
        ui.importBusy = true;
        render();
        try {
          const args: Record<string, unknown> = {
            format: ui.impFileFormat,
            filename: ui.impFileName || undefined,
          };
          if (fp) args.filePath = fp;
          else args.content = ui.impFileContent;
          if (ui.impTargetProj === '__new__') args.newProjectName = ui.impNewProjName.trim();
          else if (ui.impTargetProj !== '__auto__') args.targetProjectId = ui.impTargetProj;

          const res = await callTool<{
            detectedFormat: string;
            importedProjects: number;
            importedConversations: number;
            importedMessages: number;
            selectedConversationId?: string;
            state: QQState;
            activeConversation?: Conversation;
          }>('qq_import_file', args);
          applyNewState(res.state);
          if (res.activeConversation) {
            updateConvSummary(res.activeConversation);
            ui.selectedConvId = res.activeConversation.id;
            ui.mobileView = 'chat';
          }
          ui.impFileContent = '';
          ui.impFileName = '';
          ui.impFilePath = '';
          ui.activeModal = null;
          showToast(`导入成功 (${res.detectedFormat})：${res.importedConversations} 个对话，${res.importedMessages} 条消息`);
        } catch (err) {
          showToast(`导入失败：${err instanceof Error ? err.message : String(err)}`);
        } finally {
          ui.importBusy = false;
          render();
        }
      });
    } else {
      document.getElementById('btn-run-backup')?.addEventListener('click', async () => {
        if (ui.backupBusy) return;
        ui.backupBusy = true;
        render();
        try {
          ui.backupResult = await callTool<BackupResult>('qq_export_backup', { includeMessages: true });
          showToast(`备份已生成：${ui.backupResult.filename}`);
        } catch (err) {
          showToast(`备份失败：${err instanceof Error ? err.message : String(err)}`);
        } finally {
          ui.backupBusy = false;
          render();
        }
      });
      document.getElementById('btn-copy-backup-path')?.addEventListener('click', () => {
        if (ui.backupResult) void copyText(ui.backupResult.path);
      });
      document.getElementById('btn-dl-backup')?.addEventListener('click', () => {
        if (!ui.backupResult?.jsonText) return;
        const blob = new Blob([ui.backupResult.jsonText], { type: 'application/json;charset=utf-8' });
        const url = URL.createObjectURL(blob);
        const a = document.createElement('a');
        a.href = url;
        a.download = ui.backupResult.filename;
        document.body.appendChild(a);
        a.click();
        a.remove();
        URL.revokeObjectURL(url);
        showToast('已开始下载备份 JSON');
      });
    }
  }

  if (ui.activeModal.type === 'upgrade') {
    document.querySelectorAll<HTMLElement>('[data-open-set-prov]').forEach((btn) => {
      btn.onclick = () => {
        ui.settingsDraftProviderId = btn.getAttribute('data-open-set-prov')!;
        ui.testResult = null;
        ui.activeModal = { type: 'settings' };
        render();
      };
    });
    document.querySelectorAll<HTMLElement>('[data-activate-prov]').forEach((btn) => {
      btn.onclick = async () => {
        const pid = btn.getAttribute('data-activate-prov')!;
        const p = getProvider(pid);
        const res = await callTool<{ state: QQState }>('qq_save_settings', { activeProviderId: pid });
        applyNewState(res.state);
        if (ui.selectedConvId && p) {
          const r2 = await callTool<{ state: QQState }>('qq_save_conversation', {
            action: 'update',
            conversationId: ui.selectedConvId,
            providerId: pid,
            model: p.defaultModel,
          });
          applyNewState(r2.state);
        }
        showToast(`已切换默认服务商为 ${p?.name || pid}`);
        render();
      };
    });
  }

  if (ui.activeModal.type === 'project') {
    const mode = ui.activeModal.mode;
    const projectId = ui.activeModal.projectId;
    document.getElementById('btn-save-project')?.addEventListener('click', async () => {
      const name = (document.getElementById('proj-name-input') as HTMLInputElement).value.trim();
      if (!name) return showToast('请输入分组名称');
      try {
        const res = await callTool<{ state: QQState }>('qq_save_project', {
          action: mode,
          projectId,
          name,
        });
        applyNewState(res.state);
        ui.activeModal = null;
        showToast(mode === 'rename' ? '分组已重命名' : 'Project 分组已创建');
        render();
      } catch (err) {
        showToast(err instanceof Error ? err.message : '操作失败');
      }
    });
  }

  if (ui.activeModal.type === 'conversation') {
    const mode = ui.activeModal.mode;
    const convId = ui.activeModal.conversationId;
    const provSelect = document.getElementById('conv-provider') as HTMLSelectElement | null;
    const modelInput = document.getElementById('conv-model') as HTMLInputElement | null;
    const projSelect = document.getElementById('conv-project') as HTMLSelectElement | null;
    const agyWrap = document.getElementById('conv-create-agy-wrap');

    provSelect?.addEventListener('change', () => {
      const p = getProvider(provSelect.value);
      if (p && modelInput) modelInput.value = p.defaultModel;
    });
    projSelect?.addEventListener('change', () => {
      if (!agyWrap || !state) return;
      const pObj = state.projects.find((x) => x.id === projSelect.value);
      const show = Boolean(state.antigravityConnected && pObj?.antigravityProjectId);
      agyWrap.style.display = show ? 'inline-flex' : 'none';
    });

    const avatarVal = document.getElementById('conv-avatar-val') as HTMLInputElement;
    bindAvatarCategoryTabs('conv');
    document.querySelectorAll<HTMLElement>('[data-pick-avatar]').forEach((btn) => {
      btn.onclick = () => {
        avatarVal.value = btn.getAttribute('data-pick-avatar') || 'qq_classic_02';
        document.querySelectorAll('[data-pick-avatar]').forEach((b) => b.classList.remove('active'));
        btn.classList.add('active');
      };
    });
    const avatarUpload = document.getElementById('conv-avatar-upload') as HTMLInputElement | null;
    avatarUpload?.addEventListener('change', async () => {
      const file = avatarUpload.files?.[0];
      if (!file) return;
      try {
        avatarVal.value = await resizeImageFile(file, 96, 96, false);
        document.querySelectorAll('[data-pick-avatar]').forEach((b) => b.classList.remove('active'));
        showToast('自定义头像已就绪，点击保存生效');
      } catch (err) {
        showToast(err instanceof Error ? err.message : '图片处理失败');
      }
    });
    const portraitVal = document.getElementById('conv-portrait-val') as HTMLInputElement;
    const portraitTip = document.getElementById('conv-portrait-tip');
    document.querySelectorAll<HTMLElement>('[data-pick-conv-show]').forEach((btn) => {
      btn.onclick = () => {
        const key = btn.getAttribute('data-pick-conv-show') || 'qqshow_11';
        portraitVal.value = key;
        document.querySelectorAll('[data-pick-conv-show]').forEach((b) => b.classList.remove('active'));
        btn.classList.add('active');
        if (portraitTip) portraitTip.textContent = getQqShowLabel(key);
      };
    });
    const portraitUpload = document.getElementById('conv-portrait-upload') as HTMLInputElement | null;
    portraitUpload?.addEventListener('change', async () => {
      const file = portraitUpload.files?.[0];
      if (!file) return;
      try {
        portraitVal.value = await resizeImageFile(file, 144, 216, true);
        document.querySelectorAll('[data-pick-conv-show]').forEach((b) => b.classList.remove('active'));
        if (portraitTip) portraitTip.textContent = '已选自定义图片';
      } catch (err) {
        showToast(err instanceof Error ? err.message : '图片处理失败');
      }
    });
    document.getElementById('btn-reset-conv-portrait')?.addEventListener('click', () => {
      portraitVal.value = 'qqshow_11';
      document.querySelectorAll<HTMLElement>('[data-pick-conv-show]').forEach((b) => {
        b.classList.toggle('active', b.getAttribute('data-pick-conv-show') === 'qqshow_11');
      });
      if (portraitTip) portraitTip.textContent = getQqShowLabel('qqshow_11');
    });

    const saveButton = document.getElementById('btn-save-conv') as HTMLButtonElement | null;
    saveButton?.addEventListener('click', async () => {
      const name = (document.getElementById('conv-name') as HTMLInputElement).value.trim();
      if (!name) return showToast('请输入好友昵称');
      const createAgyEl = document.getElementById('conv-create-agy') as HTMLInputElement | null;
      if (!state || !projSelect) return;
      const project = friendDirectory(state).projects.find(p => p.id === projSelect.value);
      saveButton.disabled = true;
      let created: Conversation | undefined;
      try {
        const fields = {
          name,
          signature: (document.getElementById('conv-signature') as HTMLInputElement).value.trim(),
          providerId: (document.getElementById('conv-provider') as HTMLSelectElement).value,
          model: (document.getElementById('conv-model') as HTMLInputElement).value.trim(),
          temperature: Number((document.getElementById('conv-temp') as HTMLInputElement).value || 0.7),
          systemPrompt: (document.getElementById('conv-system') as HTMLTextAreaElement).value.trim(),
          avatar: avatarVal.value,
          peerPortrait: portraitVal.value,
          vip: (document.getElementById('conv-vip') as HTMLInputElement).checked,
          pinned: (document.getElementById('conv-pinned') as HTMLInputElement).checked,
          multiTurn: (document.getElementById('conv-multiturn') as HTMLInputElement).checked,
          ...(mode === 'create' && createAgyEl?.checked ? { createInAntigravity: true } : {}),
        };
        let projectId = projSelect.value;
        const extProjId = project?.hostProjectId || project?.codexProjectId;
        // Only the host open tool can bind a new chat to the project's working directory.
        if (mode === 'create' && extProjId) {
          const opened = await callTool<{state: QQState; conversation: Conversation}>(
            getWorkspaceToolNames(state).open, { projectId: extProjId });
          created = opened.conversation;
          projectId = created.projectId;
          applyNewState(opened.state);
          ui.expandedProjects.add(extProjId);
        }
        const res = await callTool<{ conversation?: Conversation; state: QQState }>('qq_save_conversation', {
          ...fields, projectId, conversationId: created?.id ?? convId,
          action: mode === 'edit' || created ? 'update' : 'create',
        });
        applyNewState(res.state);
        if (created) {
          ui.searchQuery = '';
          ui.listMode = 'friends';
        }
        if (res.conversation?.id) {
          if (Array.isArray(res.conversation.messages)) {
            loadedMessages.set(res.conversation.id, res.conversation.messages);
          }
          ui.selectedConvId = res.conversation.id;
          ui.mobileView = 'chat';
        }
        ui.activeModal = null;
        showToast(mode === 'edit' ? '好友设定已更新' : '新 AI 好友已添加');
        render();
      } catch (err) {
        if (created) {
          // Retry as an edit, so a failed second call cannot create a duplicate friend.
          ui.selectedConvId = created.id;
          ui.activeModal = { type: 'conversation', mode: 'edit', conversationId: created.id };
          render();
          showToast('对话已创建，好友设定未保存，请重新编辑');
        } else showToast(err instanceof Error ? err.message : '保存失败');
      } finally {
        saveButton.disabled = false;
      }
    });
  }

  if (ui.activeModal.type === 'profile') {
    const avatarVal = document.getElementById('prof-avatar-val') as HTMLInputElement;
    bindAvatarCategoryTabs('prof');
    document.querySelectorAll<HTMLElement>('[data-pick-prof-avatar]').forEach((btn) => {
      btn.onclick = () => {
        avatarVal.value = btn.getAttribute('data-pick-prof-avatar') || 'qq_classic_01';
        document.querySelectorAll('[data-pick-prof-avatar]').forEach((b) => b.classList.remove('active'));
        btn.classList.add('active');
      };
    });
    const profUpload = document.getElementById('prof-avatar-upload') as HTMLInputElement | null;
    profUpload?.addEventListener('change', async () => {
      const file = profUpload.files?.[0];
      if (!file) return;
      try {
        avatarVal.value = await resizeImageFile(file, 96, 96, false);
        showToast('自定义头像已就绪');
      } catch (err) {
        showToast(err instanceof Error ? err.message : '上传失败');
      }
    });
    const myPortVal = document.getElementById('prof-my-portrait-val') as HTMLInputElement;
    const myPortTip = document.getElementById('prof-portrait-tip');
    document.querySelectorAll<HTMLElement>('[data-pick-prof-show]').forEach((btn) => {
      btn.onclick = () => {
        const key = btn.getAttribute('data-pick-prof-show') || 'qqshow_12';
        myPortVal.value = key;
        document.querySelectorAll('[data-pick-prof-show]').forEach((b) => b.classList.remove('active'));
        btn.classList.add('active');
        if (myPortTip) myPortTip.textContent = getQqShowLabel(key);
      };
    });
    const myPortUpload = document.getElementById('prof-my-portrait-upload') as HTMLInputElement | null;
    myPortUpload?.addEventListener('change', async () => {
      const file = myPortUpload.files?.[0];
      if (!file) return;
      try {
        myPortVal.value = await resizeImageFile(file, 144, 216, true);
        document.querySelectorAll('[data-pick-prof-show]').forEach((b) => b.classList.remove('active'));
        if (myPortTip) myPortTip.textContent = '已选自定义图片';
        showToast('自定义 QQ 秀已就绪');
      } catch (err) {
        showToast(err instanceof Error ? err.message : '上传失败');
      }
    });
    document.getElementById('btn-reset-my-portrait')?.addEventListener('click', () => {
      myPortVal.value = 'qqshow_12';
      document.querySelectorAll<HTMLElement>('[data-pick-prof-show]').forEach((b) => {
        b.classList.toggle('active', b.getAttribute('data-pick-prof-show') === 'qqshow_12');
      });
      if (myPortTip) myPortTip.textContent = getQqShowLabel('qqshow_12');
      showToast('已恢复默认 QQ 秀');
    });
    document.getElementById('btn-save-profile')?.addEventListener('click', async () => {
      try {
        const res = await callTool<{ state: QQState }>('qq_save_profile', {
          nickname: (document.getElementById('prof-nickname') as HTMLInputElement).value.trim(),
          status: (document.getElementById('prof-status') as HTMLSelectElement).value,
          signature: (document.getElementById('prof-signature') as HTMLInputElement).value.trim(),
          avatar: avatarVal.value,
          myPortrait: myPortVal.value,
        });
        applyNewState(res.state);
        ui.activeModal = null;
        showToast('个人资料已保存');
        render();
      } catch (err) {
        showToast(err instanceof Error ? err.message : '保存失败');
      }
    });
  }

  if (ui.activeModal.type === 'personas') {
    document.querySelectorAll<HTMLElement>('[data-use-persona]').forEach((btn) => {
      btn.onclick = async () => {
        const t = PERSONA_TEMPLATES[Number(btn.getAttribute('data-use-persona'))];
        if (!t) return;
        const projId = getSelectedConv()?.projectId || state!.projects[0]?.id;
        try {
          const res = await callTool<{ conversation?: Conversation; state: QQState }>('qq_save_conversation', {
            action: 'create',
            projectId: projId,
            name: t.name,
            signature: t.signature,
            avatar: t.avatar,
            vip: t.vip,
            temperature: t.temperature,
            systemPrompt: t.systemPrompt,
          });
          applyNewState(res.state);
          if (res.conversation?.id) {
            loadedMessages.set(res.conversation.id, res.conversation.messages || []);
            ui.selectedConvId = res.conversation.id;
            ui.mobileView = 'chat';
          }
          ui.activeModal = null;
          showToast(`已添加角色好友：${t.name}`);
          render();
        } catch (err) {
          showToast(err instanceof Error ? err.message : '添加失败');
        }
      };
    });
  }

  if (ui.activeModal.type === 'export') {
    const { filename, markdown } = ui.activeModal;
    document.getElementById('btn-copy-export')?.addEventListener('click', () => copyText(markdown));
    document.getElementById('btn-download-export')?.addEventListener('click', () => {
      const blob = new Blob([markdown], { type: 'text/markdown;charset=utf-8' });
      const url = URL.createObjectURL(blob);
      const a = document.createElement('a');
      a.href = url;
      a.download = filename;
      document.body.appendChild(a);
      a.click();
      a.remove();
      URL.revokeObjectURL(url);
      showToast('已开始下载 Markdown');
    });
  }
}
