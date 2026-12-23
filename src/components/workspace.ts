import { contacts, heading, recipient } from '../services/discussion';
import { captureSettings } from '../events/settings';
import { QQ_EMOJIS } from '../catalog';
import { bindEvents } from '../events/workspace';
import { state, ui, getSelectedConv, getMessages, getProvider, getApiStatusMeta, statusLabel } from '../store';
import { escapeHtml } from '../utils/html';
import { getHostMeta, isAntigravityHost, isWorkspaceHost } from '../services/host';
import { uiIconImg, resolveImg } from '../utils/media';
import { renderTreeContent } from './friends';
import { ICONS } from './icons';
import { mountMessages } from './messages';
import { renderModal } from './modals';
import { closeCustomSelect } from './select';

export function render() {
  closeCustomSelect();
  captureSettings();
  const root = document.getElementById('app');
  if (!root) return;
  if (!state) {
    root.innerHTML = `<div class="qq-loading">正在连接 QQ 2008 服务...</div>`;
    return;
  }

  const search = document.querySelector<HTMLInputElement>('#qq-search-input');
  const searchFocused = search && search === document.activeElement;
  const treeScroll = document.getElementById('qq-tree-list')?.scrollTop ?? 0;
  const previousBox = document.getElementById('qq-messages');
  const scrollTop = previousBox?.scrollTop ?? 0;
  const prevComposer = document.getElementById('qq-composer') as HTMLTextAreaElement | null;
  const previous = ui.drafts.get(prevComposer?.dataset.convId ?? '');
  if (previous && prevComposer) {
    previous.start = prevComposer.selectionStart;
    previous.end = prevComposer.selectionEnd;
  }
  const hadComposerFocus = prevComposer === document.activeElement;
  const conv = getSelectedConv();
  const draft = conv && ui.drafts.get(conv.id);
  const meta = getHostMeta(state);
  const wsHost = isWorkspaceHost(state);
  const agyHost = isAntigravityHost(state);
  const refreshLabel = wsHost ? '刷新 QQ 好友分组' : agyHost ? '同步 Antigravity' : '';
  const apiMeta = getApiStatusMeta();
  const curProv = conv ? getProvider(conv.providerId) || state.settings.providers[0] : state.settings.providers[0];
  const modelsList = curProv
    ? conv && conv.model && !curProv.models.includes(conv.model)
      ? [conv.model, ...curProv.models]
      : curProv.models
    : [];
  const tempVal = conv ? conv.temperature : 0.7;
  const tempPreset = tempVal <= 0.35 ? '0.2' : tempVal >= 0.85 ? '1.0' : '0.7';
  const isThisStreaming = Boolean(conv && ui.activeStream && ui.activeStream.conversationId === conv.id);
  const modern = meta.chatV2;
  const people = contacts();
  const target = ui.activeStream?.target || (conv && recipient(conv,draft?.text || '').target);
  const invited = conv && ui.invites.get(conv.id);
  const showGroupButton = !conv?.team && meta.id === 'deepseek' && !!conv;
  const groupChat = conv && (conv.team || ui.groupChats.has(conv.id) || ui.activeStream?.groupChat);
  const locked = ui.pendingSend || ui.activeStream;
  const roster = conv?.members ?? invited?.members ?? [];
  const teamLabel = conv?.team ? (target ? '@' + (people.get(target)?.name || '成员') : '全员讨论') :
    invited ? '临时请教 · ' + invited.members.map(k=>people.get(k)?.name).join('、') : '本轮邀请 2 位子代理';
  const directory = conv?.hostProjectPath || state.projects.find(p=>p.id===conv?.projectId)?.name || '';
  const modeLocked = isThisStreaming || ui.pendingSend?.id === conv?.id;
  const sendHintText = state.settings.sendKey === 'enter'
    ? '按 Enter 键发送消息，Shift+Enter 换行'
    : '按 Ctrl+Enter 键发送消息';
  const displayedCount = conv ? (conv.messageCount ?? getMessages(conv).length) : 0;

  root.innerHTML = `
  <div class="qq-desktop">
    <div class="qq-mobile-tabs">
      <button type="button" class="qq-mobile-tab${ui.mobileView === 'list' ? ' active' : ''}" data-mobile-view="list">👥 好友与分组</button>
      <button type="button" class="qq-mobile-tab${ui.mobileView === 'chat' ? ' active' : ''}" data-mobile-view="chat">💬 ${escapeHtml(conv?.name || '当前聊天')}</button>
    </div>

    <div class="qq-workspace" data-mobile-view="${ui.mobileView}">
      <!-- LEFT WINDOW: QQ 2008 MAIN PANEL -->
      <aside class="qq-window qq-main-panel">
        <div class="qq-titlebar">
          <div class="qq-title-left">
            <span class="qq-title-icon">${uiIconImg('ui_strip_penguin', 'QQ2008', 'qq-title-penguin')}</span>
            <span class="qq-title-text">QQ2008</span>
          </div>
          <div class="qq-win-btns">
            <button type="button" class="qq-win-btn" title="切换设置" data-action="open-settings">_</button>
            <button type="button" class="qq-win-btn" title="模型升级" data-action="open-upgrade">□</button>
            <button type="button" class="qq-win-btn close" title="切换到聊天窗口" data-mobile-view="chat">×</button>
          </div>
        </div>

        <div class="qq-profile-header">
          <div class="qq-my-avatar-frame" title="点击修改头像与个人资料" data-action="open-profile">
            <img class="qq-my-avatar" src="${escapeHtml(resolveImg(state.profile.avatar, 'qq_classic_01'))}" alt="${escapeHtml(state.profile.nickname)}" />
            <span class="qq-status-badge-dot status-${escapeHtml(state.profile.status)}"></span>
          </div>
          <div class="qq-profile-info">
            <div class="qq-profile-top">
              <span class="qq-profile-dot status-${escapeHtml(state.profile.status)}"></span>
              <span class="qq-profile-name" data-action="open-profile" title="点击修改资料">${escapeHtml(state.profile.nickname)}</span>
              <select class="qq-status-select" id="qq-status-select" title="切换在线状态">
                <option value="online"${state.profile.status === 'online' ? ' selected' : ''}>[在线]</option>
                <option value="away"${state.profile.status === 'away' ? ' selected' : ''}>[离开]</option>
                <option value="busy"${state.profile.status === 'busy' ? ' selected' : ''}>[忙碌]</option>
                <option value="invisible"${state.profile.status === 'invisible' ? ' selected' : ''}>[隐身]</option>
              </select>
            </div>
            <div class="qq-service-icons">
              <button type="button" class="qq-mini-service" title="模型升级" data-action="open-upgrade">${ICONS.badgeGold}</button>
              <button type="button" class="qq-mini-service" title="会员/VIP 统计" data-action="open-upgrade">${ICONS.badgeVip}</button>
              <button type="button" class="qq-mini-service" title="导出聊天记录" data-action="export-conv">${ICONS.badgeMail}</button>
              <button type="button" class="qq-mini-service" title="切换提示音 (${state.settings.soundEnabled ? '开' : '关'})" data-action="toggle-sound">${ICONS.badgeMusic}</button>
              <button type="button" class="qq-mini-service" title="API 设置" data-action="open-settings">${ICONS.badgeAi}</button>
            </div>
            <div class="qq-profile-sig" data-action="open-profile" title="${escapeHtml(state.profile.signature)}">${escapeHtml(state.profile.signature || '点击设置个性签名')}</div>
          </div>
          <div class="qq-weather-widget" title="今日晴转多云 · 2008 经典挂件">${ICONS.weather}</div>
        </div>

        <div class="qq-search-wrap">
          <div class="qq-search-box">
            <input id="qq-search-input" type="text" value="${escapeHtml(ui.searchQuery)}" placeholder="搜好友或项目，回车查正文" />
            <button type="button" class="qq-search-clear" id="qq-search-clear" title="清除"${ui.searchQuery ? '' : ' hidden'}>×</button>
            <span class="qq-search-icon">${ICONS.search}</span>
          </div>
        </div>

        <div class="qq-panel-body">
          <!-- Leftmost Vertical Icon Strip (1:1 QQ 2008 classic 5 icons) -->
          <div class="qq-left-strip" aria-label="快捷功能栏">
            <button type="button" class="qq-strip-btn${!ui.activeModal ? ' active' : ''}" title="QQ 好友与 Project 分组" data-set-list="friends">
              ${uiIconImg('ui_strip_penguin', 'QQ好友')}
            </button>
            <button type="button" class="qq-strip-btn${ui.activeModal?.type === 'upgrade' ? ' active' : ''}" title="模型升级 & 能力中心" data-action="open-upgrade">
              ${uiIconImg('ui_strip_cart', '模型升级')}
            </button>
            <button type="button" class="qq-strip-btn${ui.activeModal?.type === 'import' ? ' active' : ''}" title="导入中心（${agyHost ? 'Antigravity / ' : ''}本地文件 / 备份）" data-action="open-import">
              ${uiIconImg('ui_strip_globe_folder', '导入中心')}
            </button>
            <button type="button" class="qq-strip-btn${ui.activeModal?.type === 'conversation' ? ' active' : ''}" title="新建 AI 好友（新建对话）" data-action="new-conv">
              ${uiIconImg('ui_strip_notepad', '新建对话')}
            </button>
            <button type="button" class="qq-strip-btn${ui.activeModal?.type === 'settings' ? ' active' : ''}" title="系统设置 & API Key 配置" data-action="open-settings">
              ${uiIconImg('ui_strip_tools', '系统设置')}
              <span class="qq-strip-badge ${apiMeta.cls}"></span>
            </button>
          </div>

          <!-- White Friend Tree -->
          <div class="qq-tree-shell">
            <div class="qq-tree-header">
              <span>${({friends:'QQ 好友',contacts:'我的好友',teams:'我的群聊',recent:'最近联系人',pinned:'置顶对话'})[ui.listMode]}</span>
              <div style="display:flex;gap:2px">
                <button type="button" class="qq-tree-header-btn" title="新建 Project 分组" data-action="new-project">+</button>
              </div>
            </div>
            ${modern ? `<div class="qq-views">${[['friends','项目'],['contacts','好友'],['teams','群聊'],['recent','最近']].map(([key,label])=>`<button data-set-list="${key}" aria-pressed="${ui.listMode===key}">${label}</button>`).join('')}</div>` : ''}
            <div class="qq-tree-list" id="qq-tree-list">
              ${renderTreeContent()}
            </div>
            <button type="button" class="qq-accordion-bar${ui.listMode === 'pinned' ? ' active' : ''}" data-set-list="pinned">置顶对话</button>
            <button type="button" class="qq-accordion-bar" data-action="open-upgrade">模型与接口</button>
            <button type="button" class="qq-accordion-bar${ui.listMode === 'recent' ? ' active' : ''}" data-set-list="recent">最近联系人</button>
          </div>
        </div>

        <div class="qq-panel-footer">
          <div class="qq-footer-icons">
            <div class="qq-footer-icon-group">
              <button type="button" class="qq-footer-mini" title="新建 Project 分组" data-action="new-project">${ICONS.stripFolderPlus}</button>
              ${refreshLabel ? `<button type="button" class="qq-footer-mini${ui.syncingAgy ? ' qq-spin' : ''}" title="${refreshLabel}" data-action="sync-agy">${ICONS.stripSync}</button>` : ''}
              <button type="button" class="qq-footer-mini" title="快捷角色模板" data-action="open-personas">${ICONS.stripPersona}</button>
              <button type="button" class="qq-footer-mini" title="个人资料 & 96款经典头像" data-action="open-profile">${ICONS.stripAvatar}</button>
              <button type="button" class="qq-footer-mini" title="导出当前聊天记录" data-action="export-conv">${ICONS.stripExport}</button>
            </div>
            <button type="button" class="qq-api-pill ${apiMeta.cls}" data-action="open-settings" title="点击配置 API Key 或切换演示模式">
              <span class="dot"></span>${escapeHtml(apiMeta.label)}
            </button>
          </div>
          <div class="qq-footer-bottom">
            <div style="display:flex;gap:4px">
              <button type="button" class="qq-footer-btn" id="qq-focus-search">${ICONS.search} 查找</button>
              <button type="button" class="qq-footer-btn" data-action="open-import" title="打开导入中心">导入</button>
              <button type="button" class="qq-footer-btn" data-action="new-conv">+ 好友</button>
              ${modern && meta.id==='deepseek' ? '<button class="qq-footer-btn" data-action="invite">+ 群</button>' : ''}
            </div>
            <span style="font-size:10.5px;color:#0e4575;font-weight:700;opacity:0.85">${escapeHtml(statusLabel(state.profile.status))}</span>
          </div>
        </div>
      </aside>

      <!-- RIGHT WINDOW: QQ 2008 CHAT WINDOW -->
      <main class="qq-window qq-chat-window" id="qq-chat-window">
        <div class="qq-titlebar">
          <div class="qq-title-left">
            ${
              conv
                ? `<img class="qq-title-avatar" src="${escapeHtml(resolveImg(conv.avatar, 'avatar_friend_1'))}" alt="" />`
                : `<span class="qq-title-icon">${ICONS.penguin}</span>`
            }
            <span class="qq-title-text">${groupChat ? `群聊 · ${escapeHtml(conv.name)}` : conv ? `与 ${escapeHtml(heading(conv))} 聊天中` : 'QQ 2008 聊天窗口'}</span>
          </div>
          <div class="qq-win-btns">
            <button type="button" class="qq-win-btn" title="显示/隐藏右侧栏" data-action="toggle-show">_</button>
            <button type="button" class="qq-win-btn" title="模型升级" data-action="open-upgrade">□</button>
            <button type="button" class="qq-win-btn close" title="返回好友列表" data-mobile-view="list">×</button>
          </div>
        </div>

        <div class="qq-chat-tabs">
          ${conv?.team ? '<button class="qq-chat-tab active" data-action="team-settings">群设置</button>' : `<button type="button" class="qq-chat-tab${groupChat ? '' : ' active'}"${groupChat ? ' data-action="leave-group"' : ''}>${showGroupButton ? '单聊' : '聊天'}</button>`}
          ${showGroupButton ? `<button type="button" class="qq-chat-tab qq-group-tab${groupChat ? ' active' : ''}"
            data-action="start-group" aria-pressed="${groupChat}"${modeLocked ? ' disabled' : ''}
            title="使用 DeepSeek Harness 智能体团队，发送时邀请两位子代理">${groupChat ? '群聊中' : '发起群聊'}</button>` : ''}
          ${modern && conv ? `${showGroupButton?'<button class="qq-chat-tab" data-action="invite">邀请好友</button>':''}
          ${conv.team ? '<button class="qq-chat-tab" data-action="toggle-show">群成员</button>' : '<button class="qq-chat-tab" data-action="topic">新话题</button>'}
          <button class="qq-chat-tab" data-action="memory">记忆</button>
          <button class="qq-chat-tab" data-action="jobs">任务${ui.streams.size?' ('+ui.streams.size+')':''}</button>`:''}
          <button type="button" class="qq-chat-tab" data-action="edit-current-conv">角色设定</button>
          <button type="button" class="qq-chat-tab" data-action="open-upgrade">模型升级</button>
          <button type="button" class="qq-chat-tab" data-action="open-settings">系统设置</button>
        </div>

        <div class="qq-chat-toolbar">
          <div class="qq-toolbar-left">
            <div class="qq-tool-group">
              <button type="button" class="qq-tool-btn" data-action="new-conv" title="新建 AI 好友（新对话）">
                <span class="ico">${uiIconImg('ui_tb_av', '新对话')}</span>
                <span class="qq-tool-label">新对话</span>
              </button>
              <button type="button" class="qq-tool-caret" data-tb-menu="av" title="更多对话操作">▾</button>
              <div data-popup="av" hidden class="qq-tb-dropdown">
                <button type="button" class="qq-tb-menu-item" data-action="new-conv">新建 AI 好友（新对话）</button>
                <button type="button" class="qq-tb-menu-item" data-action="new-project">新建 Project 分组</button>
                ${
                  conv?.source === 'antigravity'
                    ? `<button type="button" class="qq-tb-menu-item" data-action="refresh-conv">从 Antigravity 刷新当前记录</button>`
                    : ''
                }
                ${modern && conv?.hostThreadId ? '<button class="qq-tb-menu-item" data-action="hide-thread">隐藏宿主记录</button>' : ''}
                <button type="button" class="qq-tb-menu-item" data-action="clear-conv">${conv?.hostThreadId?'仅清除 QQ 本地续聊':'清空当前聊天记录'}</button>
                <button type="button" class="qq-tb-menu-item" data-action="open-personas">快捷角色模板</button>
                <button type="button" class="qq-tb-menu-item" data-action="toggle-sound">切换提示音（${state.settings.soundEnabled ? '当前开' : '当前关'}）</button>
              </div>
            </div>

            <div class="qq-tool-group">
              <button type="button" class="qq-tool-btn" data-action="open-import" title="导入中心 / 传文件（${agyHost ? 'Antigravity · ' : ''}本地文件 · 备份）">
                <span class="ico">${uiIconImg('ui_tb_file', '传文件')}</span>
                <span class="qq-tool-label">导入</span>
              </button>
              <button type="button" class="qq-tool-caret" data-tb-menu="file" title="导入与备份选项">▾</button>
              <div data-popup="file" hidden class="qq-tb-dropdown">
                ${agyHost ? '<button type="button" class="qq-tb-menu-item" data-imp-open="antigravity">从 Antigravity 导入</button>' : ''}
                <button type="button" class="qq-tb-menu-item" data-imp-open="file">从本地文件导入 (JSON/MD)</button>
                ${refreshLabel ? `<button type="button" class="qq-tb-menu-item" data-action="sync-agy">${refreshLabel}</button>` : ''}
                <button type="button" class="qq-tb-menu-item" data-imp-open="backup">备份与迁移 (全量 JSON)</button>
              </div>
            </div>

            <button type="button" class="qq-tool-btn" data-action="export-conv" title="导出当前聊天记录 (.md)">
              <span class="ico">${uiIconImg('ui_tb_sms', '导记录')}</span>
              <span class="qq-tool-label">导记录</span>
            </button>
            <button type="button" class="qq-tool-btn" data-action="edit-current-conv" title="编辑当前好友角色设定与头像">
              <span class="ico">${uiIconImg('ui_tb_game', '角色')}</span>
              <span class="qq-tool-label">角色</span>
            </button>
            <button type="button" class="qq-tool-btn" data-action="open-settings" title="系统设置 & API Key 控制">
              <span class="ico">${uiIconImg('ui_tb_control', '控制')}</span>
              <span class="qq-tool-label">控制</span>
            </button>
          </div>
          <div class="qq-toolbar-right">
            ${wsHost && meta.badge ? `<span class="qq-agy-badge">${escapeHtml(meta.badge)}</span>` : conv?.source === 'antigravity' && agyHost ? '<span class="qq-agy-badge" title="已从 Antigravity 导入">AGY</span>' : ''}
            <span class="qq-mode-chip" title="当前续聊模型">${escapeHtml(state.settings.demoMode ? '离线演示' : conv?.model || '-')}</span>
          </div>
        </div>

        <div class="qq-chat-body">
          <section class="qq-chat-left">
            ${
              conv
                ? `
            ${groupChat ? `<div class="qq-group-bar" role="status">
              <span>${isThisStreaming ? '群聊 · 等待回复' : conv.team ? '群主转交 · 可能增加用量' : escapeHtml(teamLabel) + ' · 可能增加用量'}</span>
              ${conv.team ? `<select id="qq-route" aria-label="由群主转交" ${locked?'disabled':''}><option value="">全员讨论</option><option value="__leader__" ${target==='__leader__'?'selected':''}>仅群主回复</option>
              ${roster.map(k=>`<option value="${escapeHtml(k)}" ${target===k?'selected':''}>群主转交 @${escapeHtml(people.get(k)?.name||'已移除')}</option>`).join('')}</select>` : `
              <button type="button" data-action="leave-group"${modeLocked ? ' disabled' : ''}>退出群聊</button>`}
            </div>` : `
            <div class="qq-sig-bar" data-action="edit-current-conv" title="点击编辑好友信息与签名">
              <img class="qq-sig-avatar" src="${escapeHtml(resolveImg(conv.avatar, 'avatar_friend_1'))}" alt="" />
              <span class="qq-sig-name">${escapeHtml(conv.name)} :</span>
              ${modern && directory ? `<span class="qq-directory" title="${escapeHtml(directory)}">${escapeHtml(directory)}</span>`:''}
              <span class="qq-sig-text">${escapeHtml(conv.signature || '点击设置个性签名')}</span>
            </div>`}

            ${modern && conv.hostThreadId ? `<div class="qq-directory" style="max-width:100%">${escapeHtml(meta.name)} · 历史副本 ${escapeHtml(conv.hostSyncedAt || '')} · ${conv.localStartId?'原文已固定，续聊仅保存在 QQ':'续聊仅保存在 QQ'}</div>` : ''}
            <div class="qq-messages font-${escapeHtml(state.settings.fontSize)}" id="qq-messages"></div>

            <!-- MIDDLE SPLITTER TOOLBAR: MODEL SELECTOR & CHAT OPTIONS -->
            <div class="qq-splitter-bar">
              <button type="button" class="qq-split-icon-btn" title="切换字号 (${state.settings.fontSize})" data-action="cycle-font">${uiIconImg('ui_fmt_font', '字体', 'qq-fmt-icon') || 'A'}</button>
              <button type="button" class="qq-split-icon-btn" title="插入表情" id="btn-toggle-emoji" data-tb-menu="emoji">${uiIconImg('ui_fmt_emoji', '表情', 'qq-fmt-icon') || '☺'}</button>
              <button type="button" class="qq-split-icon-btn" title="魔法角色 / 快捷提示词" data-action="open-personas">${uiIconImg('ui_fmt_magic', '魔法角色', 'qq-fmt-icon') || '★'}</button>
              <button type="button" class="qq-split-icon-btn" title="发送窗口抖动！" id="btn-nudge">${uiIconImg('ui_fmt_nudge', '窗口抖动', 'qq-fmt-icon') || '⚡'}</button>
              <span class="qq-split-sep"></span>
              <button type="button" class="qq-split-icon-btn" title="导入文件 / 对话记录" data-action="open-import">${uiIconImg('ui_fmt_image', '导入文件', 'qq-fmt-icon') || '🖼'}</button>
              <button type="button" class="qq-split-icon-btn" title="插入代码块模板" data-action="insert-codeblock">${uiIconImg('ui_fmt_capture', '插入代码块', 'qq-fmt-icon') || '✂'}</button>
              <span class="qq-split-sep"></span>

              <select class="qq-xp-select" id="split-provider" title="选择大模型服务商">
                ${state.settings.providers
                  .map(
                    (p) =>
                      `<option value="${escapeHtml(p.id)}"${p.id === conv.providerId ? ' selected' : ''}>${escapeHtml(p.name)}</option>`
                  )
                  .join('')}
              </select>

              <select class="qq-xp-select" id="split-model" title="选择模型">
                ${modelsList
                  .map((m) => `<option value="${escapeHtml(m)}"${m === conv.model ? ' selected' : ''}>${escapeHtml(m)}</option>`)
                  .join('')}
              </select>

              <select class="qq-xp-select" id="split-temp"${curProv?.kind === 'codex' || curProv?.kind === 'opencode' || curProv?.kind === 'workbuddy' || curProv?.kind === 'deepseek' ? ' hidden' : ''} title="选择回复温度">
                <option value="0.2"${tempPreset === '0.2' ? ' selected' : ''}>0.2 精准</option>
                <option value="0.7"${tempPreset === '0.7' ? ' selected' : ''}>0.7 均衡</option>
                <option value="1.0"${tempPreset === '1.0' ? ' selected' : ''}>1.0 创意</option>
              </select>

              <button type="button" class="qq-toggle-pill${conv.multiTurn ? ' active' : ''}" id="split-multiturn" title="点击切换多轮上下文记忆">
                ${conv.multiTurn ? '多轮记忆' : '单轮对话'}
              </button>

              <span class="qq-split-spacer"></span>
              <button type="button" class="qq-split-icon-btn${state.settings.soundEnabled ? ' active' : ''}" title="切换提示音（${state.settings.soundEnabled ? '已开启' : '已关闭'}）" data-action="toggle-sound">${uiIconImg('ui_fmt_music', '提示音', 'qq-fmt-icon') || '♪'}</button>
              <button type="button" class="qq-split-icon-btn" title="系统设置与模型配置" data-action="open-settings">${uiIconImg('ui_fmt_bell', '系统设置', 'qq-fmt-icon') || '🔔'}</button>
              <button type="button" class="qq-split-icon-btn" title="模型升级与能力中心" data-action="open-upgrade">${uiIconImg('ui_fmt_gift', '模型升级', 'qq-fmt-icon') || '🎁'}</button>
              <button type="button" class="qq-split-text-btn qq-split-history-btn" data-action="${modern?'history':'export-conv'}" title="查看与导出聊天记录">${uiIconImg('ui_fmt_history', '聊天记录', 'qq-fmt-icon')}<span>聊天记录</span></button>
              <button type="button" class="qq-split-text-btn" data-action="toggle-show" title="展开/收起右侧形象栏">${ui.showPanelOpen ? '»' : '«'}</button>

              <div data-popup="emoji" hidden class="qq-emoji-popover" id="qq-emoji-popover">
                ${QQ_EMOJIS.map((em) => `<button type="button" class="qq-emoji-btn" data-emoji="${em}">${em}</button>`).join('')}
              </div>
            </div>

            <div class="qq-composer-wrap">
              <textarea id="qq-composer" data-conv-id="${escapeHtml(conv.id)}"${ui.pendingSend?.id === conv.id ? " readonly" : ""} class="qq-composer" placeholder="${conv.team ? '输入群聊任务，或用 @昵称 加空格点名一位群友' : groupChat ? '输入群聊任务，例如：请大家讨论两个方案的优缺点' : '在这里输入你想发送的消息...'}"></textarea>
            </div>

            <div class="qq-chat-footer">
              <span class="qq-send-hint">${escapeHtml(sendHintText)}</span>
              <div class="qq-footer-actions">
                <button type="button" class="qq-xp-btn" id="btn-close-clear" title="返回好友列表，保留草稿">关闭(C)</button>
                ${
                  isThisStreaming
                    ? `<button type="button" class="qq-xp-btn danger" data-action="cancel-stream">停止(S)</button>`
                    : `<div class="qq-send-split">
                        <button type="button" class="qq-xp-btn primary send-main" id="btn-send-msg"${ui.pendingSend?.id ? ' disabled' : ''}>${ui.pendingSend?.id === conv.id ? '发送中…' : '发送(S)'}</button>
                        <button type="button" class="qq-xp-btn primary send-arrow" id="btn-send-menu" data-tb-menu="send" title="发送键设置">▾</button>
                        <div data-popup="send" hidden class="qq-send-menu">
                          <button type="button" class="qq-send-menu-item" data-set-sendkey="enter">
                            <span>按 Enter 键发送消息</span><span>${state.settings.sendKey === 'enter' ? '✓' : ''}</span>
                          </button>
                          <button type="button" class="qq-send-menu-item" data-set-sendkey="ctrl+enter">
                            <span>按 Ctrl+Enter 键发送消息</span><span>${state.settings.sendKey === 'ctrl+enter' ? '✓' : ''}</span>
                          </button>
                        </div>
                      </div>`
                }
              </div>
            </div>
            `
                : `<div class="qq-welcome-empty">请选择或新建一个好友对话开始聊天</div>`
            }
          </section>

          ${
            conv
              ? `
          <aside class="qq-show-col"${ui.showPanelOpen ? '' : ' hidden'}>
            ${conv.team ? `<div class="qq-show-card">
              <div class="qq-show-header">群成员 (${roster.length})<button class="qq-mini-action" data-action="toggle-show">×</button></div>
              <div class="qq-team-members"><b>群公告</b><p>${escapeHtml(conv.announcement||'暂无公告')}</p>
              ${roster.map(id=>{
                const p=people.get(id);
                return `<button data-mention="${escapeHtml(id)}" ${locked?'disabled':''} title="由群主转交">
                  <img src="${escapeHtml(resolveImg(p?.avatar || '', 'avatar_friend_1'))}" alt="">
                  <span>@${escapeHtml(p?.name||'成员')}<small>${escapeHtml(p?.signature||'')}</small>
                  <small data-agent-status="${escapeHtml(id)}">${locked?'等待回报':'待命'}</small></span></button>`
              }).join('')}<p>点击成员，由群主转交下一条消息。</p>
              <button data-action="team-settings">编辑成员与公告</button></div></div>` : `<div class="qq-show-card">
              <div class="qq-show-header"><span>▾ 对方形象</span><span class="qq-show-star" style="opacity:0.7">☆</span><button type="button" class="qq-mini-action qq-show-close" title="收起 QQ 秀" data-action="toggle-show">×</button></div>
              <div class="qq-show-body" data-action="edit-current-conv" title="点击更换 QQ 秀">
                <img class="qq-show-img" src="${escapeHtml(resolveImg(conv.peerPortrait || state.profile.peerPortrait, 'qqshow_11'))}" alt="对方形象" />
                <div class="qq-show-hover-tip">点击更换 QQ 秀</div>
              </div>
              <div class="qq-show-footer">
                <span>${conv.vip ? '⭐ VIP' : conv.source === 'antigravity' ? 'AGY 对话' : '☆ 好友'}</span>
                <span>${displayedCount} 条记录</span>
              </div>
            </div>
            <div class="qq-show-card">
              <div class="qq-show-header"><span>▾ 我的形象</span><span style="opacity:0.7">●</span></div>
              <div class="qq-show-body" data-action="open-profile" title="点击更换 QQ 秀">
                <img class="qq-show-img" src="${escapeHtml(resolveImg(state.profile.myPortrait, 'qqshow_12'))}" alt="我的形象" />
                <div class="qq-show-hover-tip">点击更换 QQ 秀</div>
              </div>
              <div class="qq-show-footer">
                <span>${escapeHtml(state.profile.nickname)}</span>
                <span>${escapeHtml(statusLabel(state.profile.status))}</span>
              </div>
            </div>
          `}
          </aside>
          `
              : ''
          }
        </div>
      </main>
    </div>

    ${renderModal()}
  </div>`;

  if (conv) mountMessages(conv, previousBox);
  document.getElementById('qq-tree-list')!.scrollTop = treeScroll;
  bindEvents(render);
  const msgBox = document.getElementById('qq-messages');
  if (msgBox) msgBox.scrollTop = ui.autoScroll ? msgBox.scrollHeight : scrollTop;
  if (searchFocused && !ui.activeModal) {
    const nextSearch = document.querySelector<HTMLInputElement>('#qq-search-input');
    nextSearch?.focus();
    nextSearch?.setSelectionRange(search.selectionStart, search.selectionEnd);
  }
  const composer = document.querySelector<HTMLTextAreaElement>('#qq-composer');
  if (composer) {
    composer.value = draft?.text ?? '';
    if (draft) composer.setSelectionRange(draft.start, draft.end);
    if (hadComposerFocus && !ui.activeModal) composer.focus();
  }
}
