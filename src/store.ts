import type { WorkspaceList, UserStatus, ListMode, MobileView, ProviderConfig, ChatMessage, Conversation, QQState, ActiveStream, ModalKind, ScanResult, BackupResult, AvatarCategory } from './types';

export let state: QQState | null = null;
export const loadedMessages = new Map<string, ChatMessage[]>();
export const historyCursors = new WeakMap<ChatMessage[], number>();
export const loadingConvIds = new Set<string>();

export const ui = {
  selectedConvId: null as string | null,
  listMode: 'friends' as ListMode,
  mobileView: 'chat' as MobileView,
  searchQuery: '',
  showPanelOpen: true,
  workspaces: null as WorkspaceList | null,
  loadingWorkspaces: false,
  selection: 0,
  workspaceError: '',
  expandedProjects: new Set<string>(),
  avatarPickerTab: 'all' as AvatarCategory,
  activeModal: null as ModalKind,
  streams: new Map<string, ActiveStream>(),
  get activeStream(): ActiveStream | undefined { return this.streams.get(this.selectedConvId ?? ''); },
  unread: new Map<string, number>(),
  targets: new Map<string,string>(),
  invites: new Map<string,{ members: string[]; messageIds: string[] }>(),
  requests: new Map<string,{ key: string; signature: string }>(),
  localNotices: [] as Array<{ id: string; convId: string; text: string }>,
  settingsDraftProviderId: 'gemini',
  testResult: null as { ok: boolean; text: string } | null,
  testingProvider: false,
  syncingAgy: false,
  drafts: new Map<string, { text: string; start: number; end: number }>(),
  groupChats: new Set<string>(),
  pending: new Map<string, {id: string; controller: AbortController}>(),
  get pendingSend() { return this.pending.get(this.selectedConvId ?? ''); },
  autoScroll: true,
  scanLoading: false,
  scanError: '',
  scanResult: null as ScanResult | null,
  scanFilter: '',
  scanIncludeArchived: false,
  scanRemoveMocks: true,
  scanForceReparse: false,
  selectedImportIds: new Set<string>(),
  importBusy: false,
  impFileFormat: 'auto',
  impFilePath: '',
  impFileName: '',
  impFileContent: '',
  impTargetProj: '__auto__',
  impNewProjName: '',
  backupResult: null as BackupResult | null,
  backupBusy: false,
};

export function getSelectedConv(): Conversation | null {
  if (!state || state.conversations.length === 0) return null;
  const found = state.conversations.find((c) => c.id === ui.selectedConvId);
  if (found) return found;
  ui.selectedConvId = state.conversations[0].id;
  return state.conversations[0];
}

export function getMessages(conv: Conversation): ChatMessage[] {
  return loadedMessages.get(conv.id) || conv.messages || [];
}

export function updateConvSummary(conv: Conversation) {
  if (!state) return;
  const idx = state.conversations.findIndex(c => c.id === conv.id);
  if (idx < 0) return;
  const summary: Conversation = { ...conv };
  if (Array.isArray(conv.messages)) {
    // Older MCP processes can still send the former sidebar instructions.
    const isWs = Boolean(state.hostMeta?.supportsWorkspaces ?? (state.host === 'codex' || state.host === 'opencode' || state.host === 'workbuddy' || state.host === 'deepseek'));
    const messages = isWs && conv.id === 'conv_nere'
      ? conv.messages.map(m => m.model === '系统欢迎' && m.content.includes('展开右侧项目')
        ? { ...m, content: state!.hostMeta?.welcomeText || `嘿，上线啦！👋 欢迎回到 QQ 2008。\n\n已连接 ${state!.hostMeta?.name || state!.host}。在左侧「QQ 好友」展开项目，选择好友继续聊天。` }
        : m)
      : conv.messages;
    if (conv.before) historyCursors.set(messages, conv.before);
    loadedMessages.set(conv.id, messages);
    delete summary.before;
    delete summary.messages;
  }
  state.conversations[idx] = { ...state.conversations[idx], ...summary };
  state.stats.totalMessages = state.conversations.reduce((acc, c) => acc + (c.messageCount || 0), 0);
  state.stats.totalTokens = state.conversations.reduce((acc, c) => acc + (c.totalTokens || 0), 0);
}

export function getProvider(providerId: string): ProviderConfig | undefined {
  return state?.settings.providers.find((p) => p.id === providerId) || state?.settings.providers[0];
}

export function groupChatUnavailable(conv: Conversation): string {
  if (!state?.hostMeta?.supportsGroupChat) return '请重启 DeepSeek Harness 的 QQ2008 MCP 服务，再重新打开 QQ2008。';
  if (state.settings.demoMode) return '请先在系统设置中关闭离线演示模式。';
  if (getProvider(conv.providerId)?.kind !== 'deepseek') return '请先在输入框上方选择 DeepSeek Harness 原生服务。';
  return '';
}

export function getApiStatusMeta(): { cls: string; label: string; ready: boolean } {
  if (!state) return { cls: 'warn', label: '连接中', ready: false };
  if (state.settings.demoMode) return { cls: 'demo', label: '演示模式', ready: true };
  const conv = getSelectedConv();
  const prov = getProvider(conv?.providerId || state.settings.activeProviderId);
  if (!prov) return { cls: 'warn', label: '未设 Key', ready: false };
  if (prov.kind === 'codex') {
    return prov.hasKey
      ? { cls: 'ok', label: 'Codex 原生', ready: true }
      : { cls: 'warn', label: '检查 Codex 登录', ready: false };
  }
  if (prov.kind === 'opencode') {
    return prov.hasKey
      ? { cls: 'ok', label: 'OpenCode 原生', ready: true }
      : { cls: 'warn', label: '检查 OpenCode', ready: false };
  }
  if (prov.kind === 'workbuddy') {
    return prov.hasKey
      ? { cls: 'ok', label: 'WorkBuddy 原生', ready: true }
      : { cls: 'warn', label: '需装 codebuddy CLI', ready: false };
  }
  if (prov.kind === 'deepseek') {
    return prov.hasKey
      ? { cls: 'ok', label: 'DeepSeek 原生', ready: true }
      : { cls: 'warn', label: '需安装 DeepSeek Harness', ready: false };
  }
  if (prov.kind === 'antigravity') {
    return prov.hasKey
      ? { cls: 'ok', label: 'Antigravity 原生', ready: true }
      : { cls: 'warn', label: '需 agy 登录', ready: false };
  }
  const isLocal = /localhost|127\.0\.0\.1/i.test(prov.baseUrl);
  if (prov.hasKey || isLocal) {
    return { cls: 'ok', label: prov.name.replace('Google ', ''), ready: true };
  }
  return { cls: 'warn', label: '未配 Key', ready: false };
}

export function statusLabel(s: UserStatus): string {
  if (s === 'away') return '离开';
  if (s === 'busy') return '忙碌';
  if (s === 'invisible') return '隐身';
  return '在线';
}

export function applyNewState(newState: QQState) {
  state = newState;
  const ids = new Set(state.conversations.map(c => c.id));
  for (const cache of [ui.drafts, loadedMessages, ui.groupChats, ui.unread, ui.invites, ui.targets, ui.requests]) {
    for (const id of cache.keys()) if (!ids.has(id)) cache.delete(id);
  }
  for (const conv of state.conversations) {
    if (ui.groupChats.has(conv.id) && groupChatUnavailable(conv)) ui.groupChats.delete(conv.id);
  }
  if (!ui.selectedConvId || !state.conversations.some((c) => c.id === ui.selectedConvId)) {
    ui.selectedConvId = state.conversations[0]?.id || null;
  }
}

export function saveDraft(id: string, text: string, start = text.length, end = start) {
  if (text) ui.drafts.set(id, { text, start, end });
  else ui.drafts.delete(id);
}
