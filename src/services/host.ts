import { applyNewState, getSelectedConv, state, ui, updateConvSummary } from '../store';
import type { Conversation, HostMeta, ProjectGroup, ProviderConfig, QQState, WorkspaceList } from '../types';
import { showToast } from '../utils/feedback';
import { callTool } from './mcp';

export type Friend = Pick<Conversation, 'id' | 'name' | 'projectId' | 'signature' | 'model' |
  'avatar' | 'team' | 'members' | 'hidden' | 'friendId' | 'topic' | 'vip' | 'pinned' | 'runState' | 'lastMessagePreview' | 'updatedAt'> & {
    thread?: { projectId: string; id: string };
    previewOnly?: boolean;
  };

const DEFAULT_META: Record<string, HostMeta> = {
  antigravity: {
    id: 'antigravity',
    name: 'Antigravity',
    badge: 'AGY',
    supportsWorkspaces: false,
    supportsAntigravitySync: true,
    supportsTemperature: true,
    loginHint: 'agy login',
    bannerHint: '直接复用桌面端登录态与原生多轮对话能力。',
    providerKind: 'antigravity',
    welcomeText: '嘿，上线啦！👋 欢迎回到 **QQ 2008**。',
  },
  codex: {
    id: 'codex',
    name: 'Codex',
    badge: 'Codex',
    supportsWorkspaces: true,
    supportsAntigravitySync: false,
    supportsTemperature: false,
    loginHint: 'codex login',
    bannerHint: '使用本机登录和 QQ 会话历史，聊天不会修改工作区文件。',
    providerKind: 'codex',
    welcomeText: '嘿，上线啦！👋 欢迎回到 **QQ 2008**。\n\n已连接 Codex。在左侧「QQ 好友」展开项目，选择好友继续聊天。',
  },
  opencode: {
    id: 'opencode',
    name: 'OpenCode',
    badge: 'OpenCode',
    supportsWorkspaces: true,
    supportsAntigravitySync: false,
    supportsTemperature: false,
    loginHint: 'opencode auth login',
    bannerHint: '使用本机 OpenCode 模型与历史会话，聊天使用只读 Plan 模式且不修改工作区文件。',
    providerKind: 'opencode',
    welcomeText: '嘿，上线啦！👋 欢迎回到 **QQ 2008**。\n\n已连接 OpenCode。在左侧「QQ 好友」展开项目，选择会话继续聊天。',
  },
  workbuddy: {
    id: 'workbuddy',
    name: 'WorkBuddy',
    badge: 'WorkBuddy',
    supportsWorkspaces: true,
    supportsAntigravitySync: false,
    supportsTemperature: false,
    loginHint: 'npm i -g @tencent-ai/codebuddy-code && codebuddy',
    bannerHint: '已接入 WorkBuddy 工作区与历史会话；安装 codebuddy CLI 后支持免 Key 原生 ACP 续聊，也可随时切换 Gemini / OpenAI 兼容 API。',
    providerKind: 'workbuddy',
    welcomeText: '嘿，上线啦！👋 欢迎回到 **QQ 2008**。\n\n已连接 WorkBuddy。在左侧「QQ 好友」展开项目，选择历史对话继续聊天。',
  },
  deepseek: {
    id: 'deepseek',
    name: 'DeepSeek Harness',
    badge: 'DeepSeek',
    supportsWorkspaces: true,
    supportsAntigravitySync: false,
    supportsTemperature: false,
    loginHint: '打开 DeepSeek Harness Desktop 登录账号，或设置 QQ2008_DEEPSEEK_BIN',
    bannerHint: '已接入 DeepSeek Harness 工作区与历史会话（含 zstd 记录），复用 Desktop 登录态进行免 Key 原生 ACP 对话，也可随时切换 Gemini / OpenAI 兼容 API。',
    providerKind: 'deepseek',
    welcomeText: '嘿，上线啦！👋 欢迎回到 **QQ 2008**。\n\n已连接 DeepSeek Harness。在左侧「QQ 好友」展开工作区，选择历史对话继续聊天。',
  },
  generic: {
    id: 'generic',
    name: 'QQ 2008',
    badge: '',
    supportsWorkspaces: false,
    supportsAntigravitySync: false,
    supportsTemperature: true,
    loginHint: '',
    bannerHint: '',
    providerKind: null,
    welcomeText: '嘿，上线啦！👋 欢迎回到 **QQ 2008**。\n\n打开「系统设置」填入 Gemini / OpenAI 兼容 API Key（或开启演示模式），即可开始聊天。',
  },
};

export function getHostMeta(s: QQState | null = state): HostMeta {
  if (s?.hostMeta) return s.hostMeta;
  const id = s?.host || 'antigravity';
  return DEFAULT_META[id] || DEFAULT_META.generic;
}

export function isWorkspaceHost(s: QQState | null = state): boolean {
  return Boolean(getHostMeta(s).supportsWorkspaces);
}

export function isAntigravityHost(s: QQState | null = state): boolean {
  return Boolean(getHostMeta(s).supportsAntigravitySync);
}

export function isNativeProvider<T extends Pick<ProviderConfig, 'kind'>>(
  p?: T | null,
): p is T & { kind: 'antigravity' | 'codex' | 'opencode' | 'workbuddy' | 'deepseek' } {
  return (
    p?.kind === 'antigravity'
    || p?.kind === 'codex'
    || p?.kind === 'opencode'
    || p?.kind === 'workbuddy'
    || p?.kind === 'deepseek'
  );
}

export function getProviderNativeLabel(p: Pick<ProviderConfig, 'kind'>): string {
  if (p.kind === 'codex') return 'Codex';
  if (p.kind === 'opencode') return 'OpenCode';
  if (p.kind === 'workbuddy') return 'WorkBuddy';
  if (p.kind === 'deepseek') return 'DeepSeek Harness';
  return 'Antigravity';
}

export function getProviderLoginHint(p: Pick<ProviderConfig, 'kind'>): string {
  if (p.kind === 'codex') return 'codex login';
  if (p.kind === 'opencode') return 'opencode auth login';
  if (p.kind === 'workbuddy') return 'npm i -g @tencent-ai/codebuddy-code && codebuddy';
  if (p.kind === 'deepseek') return DEFAULT_META.deepseek.loginHint;
  return 'agy login';
}

export function getProviderBannerHint(p: Pick<ProviderConfig, 'kind'>): string {
  if (p.kind === 'codex') return DEFAULT_META.codex.bannerHint;
  if (p.kind === 'opencode') return DEFAULT_META.opencode.bannerHint;
  if (p.kind === 'workbuddy') return DEFAULT_META.workbuddy.bannerHint;
  if (p.kind === 'deepseek') return DEFAULT_META.deepseek.bannerHint;
  return DEFAULT_META.antigravity.bannerHint;
}

export function getWorkspaceToolNames(s: QQState | null = state): { list: string; open: string } {
  if (s?.host === 'codex') return { list: 'qq_codex_workspaces', open: 'qq_codex_open' };
  return { list: 'qq_host_workspaces', open: 'qq_host_open' };
}

const demoGroups = new Set(['proj_friends', 'proj_dev', 'proj_ideas']);
const demoPreviews = new Map([
  ['conv_nere', '嘿，上线啦！欢迎回到 QQ 2008。'], ['conv_assistant', '嗨！有什么我可以帮你的吗？'],
  ['conv_arch', ''], ['conv_python', ''], ['conv_frontend', ''], ['conv_writer', '']
]);

function isDemo(c: Conversation) {
  const preview = demoPreviews.get(c.id);
  return preview !== undefined && demoGroups.has(c.projectId) && !c.customName && !c.customAvatar &&
    !ui.drafts.has(c.id) && c.messageCount === (preview ? 1 : 0) && c.lastMessagePreview === preview;
}

function previewAvatar(id: string) {
  let hash = 0;
  for (const ch of id) hash = (hash * 31 + ch.charCodeAt(0)) % 38;
  return 'qq_animal_' + String(hash + 1).padStart(2, '0');
}

// Catalog entries are display-only until opened. Never put temporary IDs into the saved QQ state.
export function friendDirectory(local: QQState): { projects: ProjectGroup[]; conversations: Friend[] } {
  const catalog = ui.workspaces;
  if (!isWorkspaceHost(local) || !catalog?.projects.length) return local;
  const meta = getHostMeta(local);
  const hostId = meta.id;
  const projPrefix = hostId + '-project:';
  const threadPrefix = hostId + '-thread:';
  const extProjOf = (p: ProjectGroup) => p.hostProjectId || p.codexProjectId;
  const extProjOfConv = (c: Conversation) => c.hostProjectId || c.codexProjectId;
  const extThreadOfConv = (c: Conversation) => c.hostThreadId || c.codexThreadId;

  const groups = new Map(local.projects.filter(p => extProjOf(p)).map(p => [extProjOf(p)!, p]));
  const copies = new Map(local.conversations.filter(c => extThreadOfConv(c)).map(c => [extThreadOfConv(c)!, c]));
  const projectIds = new Map<string, string>();
  const listed = new Set<string>();
  const conversations: Friend[] = [];
  const projects: ProjectGroup[] = catalog.projects.map(p => {
    const projectId = groups.get(p.id)?.id ?? (projPrefix + p.id);
    projectIds.set(p.id, projectId);
    for (const t of p.threads) {
      if (listed.has(t.id)) continue;
      listed.add(t.id);
      const copy = copies.get(t.id);
      const thread = { projectId: p.id, id: t.id };
      conversations.push(copy ? { ...copy, projectId, thread } : {
        id: threadPrefix + t.id, projectId, name: t.name, thread, previewOnly: true,
        avatar: previewAvatar(t.id), signature: `${meta.name} · ${p.name}`, model: meta.name,
        vip: false, pinned: false, updatedAt: ''
      });
    }
    return {
      id: projectId,
      name: p.name,
      hostProjectId: p.id,
      ...(hostId === 'codex' ? { codexProjectId: p.id } : {}),
      expanded: ui.expandedProjects.has(p.id),
    };
  });
  const occupied = new Set<string>();
  for (const c of local.conversations) {
    const extThread = extThreadOfConv(c);
    if ((extThread && listed.has(extThread)) || isDemo(c)) continue;
    const extProj = extProjOfConv(c);
    const projectId = (extProj && projectIds.get(extProj)) || c.projectId;
    occupied.add(projectId);
    conversations.push({ ...c, projectId });
  }
  for (const p of local.projects) {
    const extProj = extProjOf(p);
    if (extProj && projectIds.has(extProj)) continue;
    if (demoGroups.has(p.id) && !p.customName && !occupied.has(p.id)) continue;
    projects.push({ ...p, hostProjectId: undefined, codexProjectId: undefined });
  }
  return { projects, conversations };
}

export async function refreshWorkspaces(redraw: () => void) {
  if (!isWorkspaceHost(state) || ui.loadingWorkspaces) return;
  ui.loadingWorkspaces = true;
  ui.workspaceError = '';
  redraw();
  try {
    const tools = getWorkspaceToolNames(state);
    const data = await callTool<WorkspaceList>(tools.list);
    if (!Array.isArray(data.projects)) throw new Error('无法读取项目，请重新连接 MCP。');
    if (!ui.workspaces?.projects.length) {
      const sel = getSelectedConv();
      const selected = sel?.hostProjectId || sel?.codexProjectId;
      const current = data.projects.find(p => p.id === selected)
        ?? data.projects.find(p => p.id === data.activeId) ?? data.projects[0];
      if (current) ui.expandedProjects.add(current.id);
    }
    ui.workspaces = data;
  } catch (err) {
    const detail = err && typeof err === 'object' && 'message' in err ? String(err.message) : '';
    ui.workspaceError = detail || '获取好友分组失败，请刷新。';
  } finally {
    ui.loadingWorkspaces = false;
    redraw();
  }
}

export async function openHostFriend(render: () => void, projectId: string, threadId: string) {
  const selection = ++ui.selection;
  try {
    const tools = getWorkspaceToolNames(state);
    const res = await callTool<{ state: QQState; conversation: Conversation }>(
      tools.open, { projectId, threadId });
    if (selection !== ui.selection) return;
    applyNewState(res.state);
    ui.unread.delete(res.conversation.id);
    updateConvSummary(res.conversation);
    ui.selectedConvId = res.conversation.id;
    ui.mobileView = 'chat';
    ui.autoScroll = true;
    ui.expandedProjects.add(projectId);
    render();
  } catch (err) {
    showToast(err instanceof Error ? err.message : '打开好友对话失败');

  }
}

export const openCodexFriend = openHostFriend;
