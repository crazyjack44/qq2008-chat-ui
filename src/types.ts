export type ProviderKind = 'codex' | 'opencode' | 'workbuddy' | 'deepseek' | 'antigravity' | 'gemini' | 'openai';
export type HostId = 'codex' | 'opencode' | 'workbuddy' | 'deepseek' | 'antigravity' | 'generic';

export interface HostMeta {
  id: HostId;
  name: string;
  badge: string;
  supportsWorkspaces: boolean;
  supportsAntigravitySync: boolean;
  supportsTemperature: boolean;
  chatV2?: boolean;
  supportsGroupChat?: boolean;
  loginHint: string;
  bannerHint: string;
  providerKind: ProviderKind | null;
  welcomeText: string;
}
export type UserStatus = 'online' | 'away' | 'busy' | 'invisible';
export type SendKey = 'ctrl+enter' | 'enter';
export type FontSize = 'small' | 'normal' | 'large';
export type ListMode = 'friends' | 'recent' | 'pinned' | 'teams' | 'contacts';
export type MobileView = 'list' | 'chat';

export interface ProviderConfig {
  id: string;
  name: string;
  kind: ProviderKind;
  baseUrl: string;
  models: string[];
  defaultModel: string;
  hasKey: boolean;
  keyHint: string;
  keySource: 'codex' | 'opencode' | 'workbuddy' | 'deepseek' | 'saved' | 'env' | 'antigravity' | 'none';
}

export interface UsageInfo {
  inputTokens: number;
  outputTokens: number;
  totalTokens: number;
}

export interface ChatMessage {
  starred?: boolean;
  turnId?: string;
  leadText?: string;
  leadName?: string;
  agentId?: string;
  friendId?: string;
  id: string;
  role: 'user' | 'assistant' | 'system';
  sender: string;
  content: string;
  time: string;
  timestamp: number;
  model?: string;
  providerId?: string;
  reasoning?: string;
  usage?: UsageInfo;
  error?: boolean;
  origin?: string;
}

export interface Conversation {
  before?: number;
  hostSyncedAt?: string;
  localStartId?: string;
  friendId?: string;
  topic?: string;
  team?: boolean;
  members?: string[];
  announcement?: string;
  friendMemory?: string;
  memory?: string;
  hidden?: boolean;
  customName?: boolean;
  customAvatar?: boolean;
  hostProjectId?: string;
  hostThreadId?: string;
  hostProjectPath?: string;
  codexProjectId?: string;
  codexThreadId?: string;
  id: string;
  projectId: string;
  name: string;
  signature: string;
  avatar: string;
  peerPortrait: string;
  vip: boolean;
  pinned: boolean;
  systemPrompt: string;
  providerId: string;
  model: string;
  temperature: number;
  multiTurn: boolean;
  updatedAt: string;
  source?: 'antigravity' | 'local';
  antigravityId?: string;
  antigravityProjectId?: string;
  runState?: string;
  messageCount?: number;
  lastMessagePreview?: string;
  totalTokens?: number;
  messages?: ChatMessage[];
}

export interface ProjectGroup {
  memory?: string;
  hostProjectId?: string;
  hostProjectPath?: string;
  codexProjectId?: string;
  id: string;
  name: string;
  expanded: boolean;
  source?: 'antigravity' | 'local';
  antigravityProjectId?: string;
  customName?: boolean;
}

export interface UserProfile {
  nickname: string;
  status: UserStatus;
  signature: string;
  avatar: string;
  myPortrait: string;
  peerPortrait: string;
  qqNumber?: string;
}

export interface AppSettings {
  activeProviderId: string;
  sendKey: SendKey;
  fontSize: FontSize;
  soundEnabled: boolean;
  demoMode: boolean;
  providers: ProviderConfig[];
}

export interface AppStats {
  projectCount: number;
  conversationCount: number;
  totalMessages: number;
  totalTokens: number;
}

export interface WorkspaceList {
  activeId: string | null;
  projects: Array<{ id: string; name: string; paths: string[]; threads: Array<{ id: string; name: string }> }>;
}

export interface QQState {
  host?: HostId;
  hostMeta?: HostMeta;
  profile: UserProfile;
  settings: AppSettings;
  projects: ProjectGroup[];
  conversations: Conversation[];
  stats: AppStats;
  antigravityConnected?: boolean;
  lastAntigravitySync?: string | null;
}

export interface ActiveStream {
  target?: string;
  participants?: Record<string,string>;
  cursor?: Record<string,number>;
  progress?: string;
  groupChat?: boolean;
  members?: ChatMessage[];
  jobId: string;
  conversationId: string;
  content: string;
  reasoning: string;
  model: string;
  providerId: string;
  error: string | null;
  paused?: boolean;
  cancelling?: boolean;
}

export type ModalKind =
  | null
  | { type: 'settings'; providerId?: string }
  | { type: 'upgrade' }
  | { type: 'import'; tab: 'antigravity' | 'file' | 'backup' }
  | { type: 'project'; mode: 'create' | 'rename'; projectId?: string; name?: string }
  | { type: 'conversation'; mode: 'create' | 'edit'; conversationId?: string; projectId?: string }
  | { type: 'profile' }
  | { type: 'personas' }
  | { type: 'export'; filename: string; markdown: string };

export interface ScanConvItem {
  agyId: string;
  title: string;
  summary: string;
  updatedAt: string;
  status: 'new' | 'updated' | 'synced';
  pinned: boolean;
  runState: string;
  importedConvId?: string;
  messageCount?: number;
}

export interface ScanProjectItem {
  agyProjectId: string;
  name: string;
  conversations: ScanConvItem[];
}

export interface ScanResult {
  mode: 'live' | 'disk';
  totalProjects: number;
  totalConversations: number;
  newCount: number;
  updatedCount: number;
  projects: ScanProjectItem[];
}

export interface BackupResult {
  path: string;
  filename: string;
  sizeKiB: number;
  projectCount: number;
  conversationCount: number;
  messageCount: number;
  jsonText?: string;
}

export interface PersonaTemplate {
  name: string;
  signature: string;
  avatar: string;
  vip: boolean;
  temperature: number;
  systemPrompt: string;
}

export type AvatarCategory = 'all' | 'classic' | 'animal' | 'girl' | 'boy';

export interface AvatarEntry {
  key: string;
  cat: Exclude<AvatarCategory, 'all'>;
}
