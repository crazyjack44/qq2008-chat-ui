import { state, ui } from '../store';
import { escapeHtml } from '../utils/html';
import { resolveImg } from '../utils/media';
import { ICONS } from './icons';
import { friendDirectory, isWorkspaceHost, type Friend } from '../services/host';

function renderFriendRow(c: Friend): string {
  const isActive = c.id === ui.selectedConvId;
  const isLive = ui.streams.has(c.id) || c.runState === 'RUN_STATE_RUNNING';
  const subText = (isLive ? (ui.streams.get(c.id)?.progress || '回复中') + ' · ' : '') + (c.lastMessagePreview || c.signature || '暂无消息');

  const legacyAttrs = state?.host === 'codex' && c.thread
    ? ` data-codex-project="${escapeHtml(c.thread.projectId)}" data-codex-thread="${escapeHtml(c.thread.id)}"`
    : '';
  const link = c.thread
    ? ` data-host-project="${escapeHtml(c.thread.projectId)}" data-host-thread="${escapeHtml(c.thread.id)}"${legacyAttrs}`
    : '';
  return `<div class="qq-friend-row${isActive ? ' active' : ''}" data-select-conv="${escapeHtml(c.id)}"${link}>
    <div class="qq-friend-avatar-wrap">
      <img class="qq-friend-avatar" src="${escapeHtml(resolveImg(c.avatar, 'qq_classic_02'))}" alt="${escapeHtml(c.name)}" />
    </div>
    <div class="qq-friend-meta">
      <div class="qq-friend-name-line">
        <span class="qq-friend-name${c.vip ? ' vip' : ''}" title="${escapeHtml(c.name)}">${escapeHtml(c.topic||c.name)}</span>
        ${ui.unread.has(c.id)?`<b class="qq-unread">${ui.unread.get(c.id)}</b>`:''}
        ${c.pinned ? `<span class="qq-star-badge" title="已置顶">${ICONS.vipStar}</span>` : ''}
        ${isLive ? '<span class="qq-streaming-dot" title="运行/回复中"></span>' : ''}
      </div>
      <div class="qq-friend-sig" title="${escapeHtml(subText)}">${!isActive && ui.drafts.has(c.id) ? '<span class="qq-draft">[草稿] </span>' : ''}${escapeHtml(subText)}</div>
    </div>
    ${c.previewOnly ? '' : `<div class="qq-friend-actions">
      <button type="button" class="qq-mini-action" title="编辑好友" data-edit-conv="${escapeHtml(c.id)}">✎</button>
      ${c.thread ? '' : `<button type="button" class="qq-mini-action danger" title="删除对话" data-del-conv="${escapeHtml(c.id)}">×</button>`}
    </div>`}
  </div>`;
}

export function renderTreeContent(): string {
  if (!state) return '';
  const { projects, conversations: all } = friendDirectory(state);
  const conversations=all.filter(c=>!c.hidden).sort((a,b)=>Number(b.pinned)-Number(a.pinned));
  const q = ui.searchQuery.trim().toLowerCase();
  const projectNames = new Map(projects.map(p => [p.id, p.name.toLowerCase()]));
  const matchConv = (c: Friend) => {
    if (!q) return true;
    return (
      c.topic?.toLowerCase().includes(q) ||
      c.name.toLowerCase().includes(q) ||
      c.signature.toLowerCase().includes(q) ||
      (c.lastMessagePreview || '').toLowerCase().includes(q) ||
      c.model.toLowerCase().includes(q) ||
      (projectNames.get(c.projectId)?.includes(q) ?? false)
    );
  };

  if (ui.listMode === 'teams') {
    const teams=conversations.filter(c=>c.team&&matchConv(c));
    return teams.map(renderFriendRow).join('')||'<div class="qq-empty-hint">选择好友后，点击「邀请好友」创建固定群。</div>';
  }
  if (ui.listMode === 'contacts') {
    const friends = new Map<string,Friend[]>();
    for (const c of state.conversations) {
      if(c.team || c.hostThreadId || c.antigravityId || c.hidden || !matchConv(c))continue;
      const key=c.friendId||c.id;
      if(!friends.has(key))friends.set(key,[]);
      friends.get(key)!.push(c);
    }
    return Array.from(friends.values(),topics=>topics.length===1 ? renderFriendRow(topics[0]) :
      `<details open><summary class="qq-topics">${escapeHtml(topics[0].name)} · ${topics.length} 个话题</summary>${topics.map(renderFriendRow).join('')}</details>`).join('')||'<div class="qq-empty-hint">暂无好友</div>';
  }
  if (ui.listMode === 'recent') {
    const recents = [...conversations]
      .filter(c => !c.previewOnly && matchConv(c))
      .sort((a, b) => Number(b.pinned)-Number(a.pinned) || (b.updatedAt || '').localeCompare(a.updatedAt || ''));
    if (recents.length === 0) return '<div class="qq-empty-hint">暂无匹配的最近联系人</div>';
    return recents.map(renderFriendRow).join('');
  }

  if (ui.listMode === 'pinned') {
    const pinned = conversations.filter((c) => c.pinned && matchConv(c));
    if (pinned.length === 0) return '<div class="qq-empty-hint">暂无置顶对话，编辑好友可勾选置顶</div>';
    return pinned.map(renderFriendRow).join('');
  }

  const byProject = new Map<string, Friend[]>();
  for (const c of conversations) {
    const list = byProject.get(c.projectId);
    if (list) list.push(c);
    else byProject.set(c.projectId, [c]);
  }
  const parts: string[] = [];
  if (isWorkspaceHost(state)) {
    if (ui.workspaceError) parts.push(`<div class="qq-error-box">${escapeHtml(ui.workspaceError)}</div>`);
    if (ui.loadingWorkspaces && !ui.workspaces) return '<div class="qq-empty-hint">正在读取好友分组…</div>';
  }
  for (const proj of projects) {
    const members = byProject.get(proj.id) ?? [];
    const filtered = members.filter(matchConv);
    const projMatch = q && proj.name.toLowerCase().includes(q);
    if (q && filtered.length === 0 && !projMatch) continue;
    const showItems = q ? true : proj.expanded;
    const shownMembers = q && !projMatch ? filtered : members;

    const extProjId = proj.hostProjectId || proj.codexProjectId;
    const legacyProjAttr = state.host === 'codex' && proj.codexProjectId
      ? ` data-codex-project="${escapeHtml(proj.codexProjectId)}"`
      : '';
    const link = extProjId ? ` data-host-project="${escapeHtml(extProjId)}"${legacyProjAttr}` : '';
    parts.push(`<div class="qq-group-row"${link} aria-expanded="${showItems}" data-toggle-proj="${escapeHtml(proj.id)}">
      <span class="qq-group-dot${showItems ? '' : ' collapsed'}"></span>
      <span class="qq-group-title" title="${escapeHtml(proj.name)}">${escapeHtml(proj.name)}<span class="qq-group-count">(${members.length})</span></span>
      <div class="qq-group-actions">
        <button type="button" class="qq-mini-action" title="在此分组添加好友" data-add-conv-proj="${escapeHtml(proj.id)}">+</button>
        ${extProjId ? '' : `<button type="button" class="qq-mini-action" title="重命名分组" data-rename-proj="${escapeHtml(proj.id)}">✎</button>
        <button type="button" class="qq-mini-action danger" title="删除分组" data-del-proj="${escapeHtml(proj.id)}">×</button>`}
      </div>
    </div>`);

    if (showItems) {
      if (shownMembers.length === 0) {
        parts.push(`<div class="qq-empty-hint" style="padding:6px 10px">空分组 · 悬停点击 + 新建好友</div>`);
      } else {
        parts.push(shownMembers.map(renderFriendRow).join(''));
      }
    }
  }
  return parts.join('') || '<div class="qq-empty-hint">没有匹配的好友或 Project</div>';
}
