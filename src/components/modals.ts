import {
  friendDirectory,
  getHostMeta,
  getProviderBannerHint,
  getProviderLoginHint,
  getProviderNativeLabel,
  isAntigravityHost,
  isNativeProvider,
  isWorkspaceHost,
} from '../services/host';
import { PERSONA_TEMPLATES } from '../catalog';
import { state, ui, getProvider } from '../store';
import { escapeHtml } from '../utils/html';
import { resolveImg } from '../utils/media';
import { ICONS } from './icons';
import { renderAvatarPickerHtml, getQqShowLabel, renderShowPickerHtml } from './pickers';

export function renderModal(): string {
  if (!ui.activeModal || !state) return '';

  if (ui.activeModal.type === 'settings') {
    const pid = ui.settingsDraftProviderId || state.settings.activeProviderId;
    const prov = state.settings.providers.find((p) => p.id === pid) || state.settings.providers[0];
    ui.settingsDraftProviderId = prov.id;
    const tabs = state.settings.providers
      .map(
        (p) =>
          `<button type="button" class="qq-subtab${p.id === prov.id ? ' active' : ''}" data-set-tab="${escapeHtml(p.id)}">
            <span>${escapeHtml(p.name)}</span>
            <span style="font-size:10px;opacity:0.85">${p.hasKey ? '●' : '○'}</span>
          </button>`
      )
      .join('');
    const isNative = isNativeProvider(prov);
    const nativeLabel = getProviderNativeLabel(prov);
    const loginHint = getProviderLoginHint(prov);
    const bannerHint = getProviderBannerHint(prov);
    const keyStatus = prov.hasKey
      ? `已保存 (${escapeHtml(prov.keyHint)}${prov.keySource === 'env' ? ' · 来自环境变量' : ''})，留空保存将保留原 Key`
      : '尚未配置 API Key（本地 Ollama 无需 Key）';

    const providerFieldsHtml = isNative
      ? `<div class="qq-native-banner ${prov.hasKey ? 'ok' : 'warn'}">
            <div style="font-weight:700;margin-bottom:3px">${prov.hasKey ? '已接入 ' + nativeLabel + ' 原生系统（免 API Key）' : nativeLabel + ' 暂未就绪'}</div>
            <div class="qq-hint" style="margin:0;color:inherit">${prov.hasKey ? `${escapeHtml(prov.keyHint)} · ${escapeHtml(bannerHint)}` : `${escapeHtml(prov.keyHint)}（请在 PowerShell 运行 <code>${escapeHtml(loginHint)}</code> 后点击下方「检测登录并刷新模型」）。`}</div>
          </div>
          <div class="qq-field">
            <label>设为全局默认服务商</label>
            <select id="set-default-provider">
              ${state.settings.providers
                .map(
                  (p) =>
                    `<option value="${escapeHtml(p.id)}"${p.id === state!.settings.activeProviderId ? ' selected' : ''}>${escapeHtml(p.name)}</option>`
                )
                .join('')}
            </select>
          </div>`
      : `<div class="qq-field-row">
            <div class="qq-field">
              <label>协议类型</label>
              <select id="set-kind">
                <option value="gemini"${prov.kind === 'gemini' ? ' selected' : ''}>Google Gemini REST SSE</option>
                <option value="openai"${prov.kind === 'openai' ? ' selected' : ''}>OpenAI 兼容接口</option>
              </select>
            </div>
            <div class="qq-field">
              <label>设为全局默认服务商</label>
              <select id="set-default-provider">
                ${state.settings.providers
                  .map(
                    (p) =>
                      `<option value="${escapeHtml(p.id)}"${p.id === state!.settings.activeProviderId ? ' selected' : ''}>${escapeHtml(p.name)}</option>`
                  )
                  .join('')}
              </select>
            </div>
          </div>
          <div class="qq-field">
            <label>API Base URL</label>
            <input id="set-base-url" type="text" value="${escapeHtml(prov.baseUrl)}" placeholder="https://generativelanguage.googleapis.com/v1beta" />
          </div>
          <div class="qq-field">
            <label>API Key（仅保存在本地插件 secrets.json，不会回显明文）</label>
            <div style="display:flex;gap:6px">
              <input id="set-api-key" type="password" placeholder="${prov.hasKey ? '已保存，输入新 Key 可覆盖' : '粘贴你的 API Key'}" />
              ${prov.hasKey && prov.keySource === 'saved' ? `<button type="button" class="qq-xp-btn" id="btn-clear-key">清除</button>` : ''}
            </div>
            <div class="qq-hint">${keyStatus}</div>
          </div>`;

    return `<div class="qq-modal-backdrop" data-modal-backdrop="1">
      <div class="qq-window qq-modal wide" role="dialog" aria-label="系统设置">
        <div class="qq-titlebar">
          <div class="qq-title-left"><span class="qq-title-icon">${ICONS.stripSettings}</span><span class="qq-title-text">QQ 2008 系统设置 & 模型引擎配置</span></div>
          <div class="qq-win-btns"><button type="button" class="qq-win-btn close" data-action="close-modal">×</button></div>
        </div>
        <div class="qq-modal-body">
          <div class="qq-provider-tabs">${tabs}</div>
          ${providerFieldsHtml}
          <div class="qq-field-row">
            <div class="qq-field">
              <label>默认模型 ID</label>
              <input id="set-default-model" type="text" value="${escapeHtml(prov.defaultModel)}" />
            </div>
            <div class="qq-field">
              <label>发送快捷键</label>
              <select id="set-send-key">
                <option value="ctrl+enter"${state.settings.sendKey === 'ctrl+enter' ? ' selected' : ''}>Ctrl+Enter 发送 / Enter 换行</option>
                <option value="enter"${state.settings.sendKey === 'enter' ? ' selected' : ''}>Enter 发送 / Shift+Enter 换行</option>
              </select>
            </div>
          </div>
          <div class="qq-field">
            <label>可选模型列表（每行一个或逗号分隔）</label>
            <textarea id="set-models">${escapeHtml(prov.models.join('\n'))}</textarea>
          </div>
          <div class="qq-check-row">
            <label class="qq-check-label">
              <input type="checkbox" id="set-demo-mode"${state.settings.demoMode ? ' checked' : ''} />
              开启离线演示模式（无需 Key 也能体验流式打字）
            </label>
            <label class="qq-check-label">
              <input type="checkbox" id="set-sound"${state.settings.soundEnabled ? ' checked' : ''} />
              开启 QQ 滴答提示音
            </label>
          </div>
          <div id="provider-test-result" role="status" hidden></div>
        </div>
        <div class="qq-modal-footer">
          <button type="button" class="qq-xp-btn" id="btn-test-provider"${ui.testingProvider ? ' disabled' : ''}>${ui.testingProvider ? '检测中...' : isNative ? '检测登录并刷新模型' : '测试连接'}</button>
          <button type="button" class="qq-xp-btn" data-action="close-modal">取消</button>
          <button type="button" class="qq-xp-btn primary" id="btn-save-settings">保存设置</button>
        </div>
      </div>
    </div>`;
  }

  if (ui.activeModal.type === 'import') {
    const tab = ui.activeModal.tab;
    let bodyHtml = '';
    let footerHtml = `<button type="button" class="qq-xp-btn" data-action="close-modal">关闭</button>`;

    if (tab === 'antigravity') {
      const q = ui.scanFilter.trim().toLowerCase();
      let treeHtml = '';
      if (ui.scanLoading) {
        treeHtml = '<div class="qq-loading-inline">正在扫描 Antigravity 项目与历史对话...</div>';
      } else if (ui.scanError) {
        treeHtml = `<div class="qq-error-box" style="margin:10px">${escapeHtml(ui.scanError)}</div>`;
      } else if (ui.scanResult) {
        const rows: string[] = [];
        for (const p of ui.scanResult.projects) {
          const matching = p.conversations.filter((c) => {
            if (!q) return true;
            return (
              p.name.toLowerCase().includes(q) ||
              c.title.toLowerCase().includes(q) ||
              c.summary.toLowerCase().includes(q)
            );
          });
          if (matching.length === 0) continue;
          const allChecked = matching.every((c) => ui.selectedImportIds.has(c.agyId));
          rows.push(`<label class="qq-imp-proj-row">
            <input type="checkbox" data-imp-proj="${escapeHtml(p.agyProjectId)}"${allChecked ? ' checked' : ''} />
            <span style="flex:1;min-width:0;overflow:hidden;text-overflow:ellipsis;white-space:nowrap">${escapeHtml(p.name)}</span>
            <span style="font-weight:400;font-size:11px;color:#4a6b8a">(${matching.length})</span>
          </label>`);
          for (const c of matching) {
            const checked = ui.selectedImportIds.has(c.agyId);
            const badgeText = c.status === 'new' ? '未导入' : c.status === 'updated' ? '有更新' : '已最新';
            const meta = c.messageCount ? `${c.messageCount} 条 · ${c.updatedAt}` : c.updatedAt;
            rows.push(`<label class="qq-imp-conv-row">
              <input type="checkbox" data-imp-conv="${escapeHtml(c.agyId)}"${checked ? ' checked' : ''} />
              <div class="qq-imp-conv-info">
                <div class="qq-imp-conv-title">${c.pinned ? '⭐ ' : ''}${escapeHtml(c.title)}</div>
                <div class="qq-imp-conv-sub">${escapeHtml(meta)}${c.summary ? ` · ${escapeHtml(c.summary)}` : ''}</div>
              </div>
              <span class="qq-imp-status ${c.status}">${badgeText}</span>
            </label>`);
          }
        }
        treeHtml = rows.join('') || '<div class="qq-empty-hint">未找到匹配的对话</div>';
      }

      const summaryText = ui.scanResult
        ? `发现 <strong>${ui.scanResult.totalProjects}</strong> 个 Project、<strong>${ui.scanResult.totalConversations}</strong> 个对话 · 未导入 <strong>${ui.scanResult.newCount}</strong> · 有更新 <strong>${ui.scanResult.updatedCount}</strong>（${ui.scanResult.mode === 'live' ? '实时连接' : '本地扫描'}）`
        : '点击「重新扫描」检测可导入的 Antigravity 对话';

      bodyHtml = `
        <div class="qq-import-summary">
          <span>${summaryText}</span>
          <button type="button" class="qq-xp-btn" id="btn-imp-rescan"${ui.scanLoading ? ' disabled' : ''}>${ui.scanLoading ? '扫描中...' : '重新扫描'}</button>
        </div>
        <div class="qq-import-toolbar">
          <input type="text" id="imp-scan-filter" value="${escapeHtml(ui.scanFilter)}" placeholder="过滤 Project 或对话标题..." />
          <button type="button" class="qq-xp-btn" id="btn-imp-sel-all">全选</button>
          <button type="button" class="qq-xp-btn" id="btn-imp-sel-new">仅新增/更新</button>
          <button type="button" class="qq-xp-btn" id="btn-imp-sel-none">全不选</button>
        </div>
        <div class="qq-import-tree">${treeHtml}</div>
        <div class="qq-check-row">
          <label class="qq-check-label"><input type="checkbox" id="imp-inc-archived"${ui.scanIncludeArchived ? ' checked' : ''} /> 包含已归档对话</label>
          <label class="qq-check-label"><input type="checkbox" id="imp-remove-mocks"${ui.scanRemoveMocks ? ' checked' : ''} /> 清理默认示例好友</label>
          <label class="qq-check-label"><input type="checkbox" id="imp-force-reparse"${ui.scanForceReparse ? ' checked' : ''} /> 强制重新解析全文</label>
        </div>`;

      footerHtml = `
        <button type="button" class="qq-xp-btn" data-action="close-modal">取消</button>
        <button type="button" class="qq-xp-btn primary" id="btn-imp-agy-submit"${ui.importBusy || ui.selectedImportIds.size === 0 ? ' disabled' : ''}>${ui.importBusy ? '导入中...' : `导入所选 (${ui.selectedImportIds.size})`}</button>`;
    } else if (tab === 'file') {
      const targetOpts = [
        `<option value="__auto__"${ui.impTargetProj === '__auto__' ? ' selected' : ''}>自动匹配 / 创建默认分组</option>`,
        ...state.projects.map(
          (p) => `<option value="${escapeHtml(p.id)}"${ui.impTargetProj === p.id ? ' selected' : ''}>${escapeHtml(p.name)}</option>`
        ),
        `<option value="__new__"${ui.impTargetProj === '__new__' ? ' selected' : ''}>+ 新建 Project 分组...</option>`,
      ].join('');

      bodyHtml = `
        <div class="qq-field-row">
          <div class="qq-field">
            <label>文件格式</label>
            <select id="imp-file-format">
              <option value="auto"${ui.impFileFormat === 'auto' ? ' selected' : ''}>自动识别（推荐）</option>
              <option value="qq_backup"${ui.impFileFormat === 'qq_backup' ? ' selected' : ''}>QQ 2008 备份 JSON</option>
              <option value="chatgpt"${ui.impFileFormat === 'chatgpt' ? ' selected' : ''}>ChatGPT conversations.json</option>
              <option value="markdown"${ui.impFileFormat === 'markdown' ? ' selected' : ''}>QQ 2008 导出 Markdown / 文本</option>
              <option value="json"${ui.impFileFormat === 'json' ? ' selected' : ''}>通用 JSON 对话</option>
            </select>
          </div>
          <div class="qq-field">
            <label>导入到 Project 分组</label>
            <select id="imp-target-proj">${targetOpts}</select>
          </div>
        </div>
        <div class="qq-field" id="imp-new-proj-wrap" style="display:${ui.impTargetProj === '__new__' ? 'block' : 'none'}">
          <label>新分组名称</label>
          <input type="text" id="imp-new-proj-name" value="${escapeHtml(ui.impNewProjName)}" placeholder="例如：ChatGPT 历史记录" />
        </div>
        <div class="qq-field">
          <label>方式一：选择本地文件（≤ 3.5 MiB，支持 .json / .md / .txt）</label>
          <div class="qq-check-row">
            <label class="qq-xp-btn" style="display:inline-flex;align-items:center;cursor:pointer">
              选择文件
              <input type="file" id="imp-file-input" accept=".json,.md,.markdown,.txt" style="display:none" />
            </label>
            <span class="qq-hint" id="imp-file-tip">${ui.impFileName ? `已读取：${escapeHtml(ui.impFileName)}（${(ui.impFileContent.length / 1024).toFixed(1)} KB）` : '未选择文件'}</span>
          </div>
        </div>
        <div class="qq-field">
          <label>方式二：填写本地文件路径（大文件推荐，无 4 MiB 限制，最大 50 MiB）</label>
          <input type="text" id="imp-file-path" value="${escapeHtml(ui.impFilePath)}" placeholder="例如：/path/to/conversations.json 或 C:\\Users\\demo\\Downloads\\conversations.json" />
        </div>
        <div class="qq-field">
          <label>方式三：直接粘贴 Markdown 或 JSON 内容</label>
          <textarea id="imp-file-content" style="min-height:110px;font-family:Consolas,monospace;font-size:11.5px" placeholder="粘贴 QQ 2008 导出的 Markdown、ChatGPT JSON 或 [{&quot;role&quot;:&quot;user&quot;,&quot;content&quot;:&quot;...&quot;}]...">${escapeHtml(ui.impFileContent)}</textarea>
        </div>`;

      footerHtml = `
        <button type="button" class="qq-xp-btn" data-action="close-modal">取消</button>
        <button type="button" class="qq-xp-btn primary" id="btn-imp-file-submit"${ui.importBusy ? ' disabled' : ''}>${ui.importBusy ? '导入中...' : '开始导入'}</button>`;
    } else {
      bodyHtml = `
        <div class="qq-stats-grid" style="grid-template-columns:repeat(3,1fr)">
          <div class="qq-stat-card"><div class="qq-stat-val">${state.stats.projectCount}</div><div class="qq-stat-lbl">Project 分组</div></div>
          <div class="qq-stat-card"><div class="qq-stat-val">${state.stats.conversationCount}</div><div class="qq-stat-lbl">对话总数</div></div>
          <div class="qq-stat-card"><div class="qq-stat-val">${state.stats.totalMessages}</div><div class="qq-stat-lbl">消息总数</div></div>
        </div>
        <div class="qq-hint" style="line-height:1.6">
          生成包含全部 Project 分组、好友设定及聊天记录的全量 JSON 备份文件（保存在插件数据目录 <code>backups/</code> 下）。<br/>
          出于安全考虑，备份文件<strong>不包含</strong>任何 API Key（<code>secrets.json</code>）。<br/>
          恢复时只需在「从本地文件导入」中选择或填写该备份文件路径即可。
        </div>
        <div style="margin-top:12px">
          <button type="button" class="qq-xp-btn primary" id="btn-run-backup"${ui.backupBusy ? ' disabled' : ''}>${ui.backupBusy ? '正在生成备份...' : '一键生成全量 JSON 备份'}</button>
        </div>
        ${
          ui.backupResult
            ? `<div class="qq-backup-card">
                <div style="font-weight:700;color:#145c2f;margin-bottom:4px">✅ 备份已保存（${ui.backupResult.sizeKiB} KiB）</div>
                <div class="qq-hint" style="margin-bottom:6px">包含 ${ui.backupResult.projectCount} 个 Project、${ui.backupResult.conversationCount} 个对话、${ui.backupResult.messageCount} 条消息</div>
                <div style="font-family:Consolas,monospace;font-size:11.5px;background:#f4f8fc;padding:5px 8px;border:1px solid #cce0f2;border-radius:3px;word-break:break-all">${escapeHtml(ui.backupResult.path)}</div>
                <div style="display:flex;gap:8px;margin-top:8px">
                  <button type="button" class="qq-xp-btn" id="btn-copy-backup-path">复制路径</button>
                  ${ui.backupResult.jsonText ? '<button type="button" class="qq-xp-btn primary" id="btn-dl-backup">直接下载 .json</button>' : '<span class="qq-hint">（文件较大，请直接从上方路径取用）</span>'}
                </div>
              </div>`
            : ''
        }`;
    }

    return `<div class="qq-modal-backdrop" data-modal-backdrop="1">
      <div class="qq-window qq-modal wide" role="dialog" aria-label="导入中心">
        <div class="qq-titlebar">
          <div class="qq-title-left"><span class="qq-title-icon">${ICONS.stripImport}</span><span class="qq-title-text">QQ 2008 导入中心</span></div>
          <div class="qq-win-btns"><button type="button" class="qq-win-btn close" data-action="close-modal">×</button></div>
        </div>
        <div class="qq-modal-body">
          <div class="qq-provider-tabs">
            ${isAntigravityHost(state) ? `<button type="button" class="qq-subtab${tab === 'antigravity' ? ' active' : ''}" data-imp-tab="antigravity">从 Antigravity 导入</button>` : ''}
            <button type="button" class="qq-subtab${tab === 'file' ? ' active' : ''}" data-imp-tab="file">从本地文件导入</button>
            <button type="button" class="qq-subtab${tab === 'backup' ? ' active' : ''}" data-imp-tab="backup">备份与迁移</button>
          </div>
          ${bodyHtml}
        </div>
        <div class="qq-modal-footer">${footerHtml}</div>
      </div>
    </div>`;
  }

  if (ui.activeModal.type === 'upgrade') {
    const directory = friendDirectory(state);
    const meta = getHostMeta(state);
    const wsHost = isWorkspaceHost(state);
    const agyHost = isAntigravityHost(state);
    const provCards = state.settings.providers
      .map((p) => {
        const isDefault = p.id === state!.settings.activeProviderId;
        const isNat = isNativeProvider(p);
        const natLabel = getProviderNativeLabel(p);
        const isLocal = !isNat && /localhost|127\.0\.0\.1/i.test(p.baseUrl);
        const ready = p.hasKey || isLocal;
        const badgeLabel = isNat
          ? ready
            ? '原生免 Key'
            : `需 ${natLabel} 登录`
          : ready
            ? p.hasKey
              ? 'Key 已配置'
              : '本地免 Key'
            : '未配置 Key';
        const subText = isNat
          ? `本机 ${natLabel} 原生引擎（免 API Key） · 默认模型: <strong>${escapeHtml(p.defaultModel)}</strong>`
          : `${escapeHtml(p.baseUrl)} · 默认模型: <strong>${escapeHtml(p.defaultModel)}</strong>`;
        return `<div class="qq-provider-card">
          <div style="min-width:0">
            <div class="qq-provider-card-title">
              <span>${escapeHtml(p.name)}</span>
              ${isDefault ? '<span class="qq-badge info">当前默认</span>' : ''}
              <span class="qq-badge ${ready ? 'ok' : 'warn'}">${badgeLabel}</span>
            </div>
            <div class="qq-hint" style="word-break:break-all">${subText}</div>
          </div>
          <div style="display:flex;gap:5px;flex-shrink:0">
            <button type="button" class="qq-xp-btn" data-open-set-prov="${escapeHtml(p.id)}">配置</button>
            <button type="button" class="qq-xp-btn primary" data-activate-prov="${escapeHtml(p.id)}">切换默认</button>
          </div>
        </div>`;
      })
      .join('');

    return `<div class="qq-modal-backdrop" data-modal-backdrop="1">
      <div class="qq-window qq-modal wide" role="dialog" aria-label="模型升级与能力中心">
        <div class="qq-titlebar">
          <div class="qq-title-left"><span class="qq-title-icon">${ICONS.stripUpgrade}</span><span class="qq-title-text">模型升级 & 能力中心</span></div>
          <div class="qq-win-btns"><button type="button" class="qq-win-btn close" data-action="close-modal">×</button></div>
        </div>
        <div class="qq-modal-body">
          <div class="qq-stats-grid">
            <div class="qq-stat-card"><div class="qq-stat-val">${directory.projects.length}</div><div class="qq-stat-lbl">Project 分组</div></div>
            <div class="qq-stat-card"><div class="qq-stat-val">${directory.conversations.length}</div><div class="qq-stat-lbl">对话总数</div></div>
            <div class="qq-stat-card"><div class="qq-stat-val">${state.stats.totalMessages}</div><div class="qq-stat-lbl">累计消息</div></div>
            <div class="qq-stat-card"><div class="qq-stat-val">${state.stats.totalTokens.toLocaleString()}</div><div class="qq-stat-lbl">累计 Token</div></div>
          </div>
          <div style="font-weight:700;color:#124270;margin-bottom:6px">大模型服务商总览</div>
          ${provCards}
          <div class="qq-hint" style="margin-top:8px">
            ${wsHost ? `在「QQ 好友」中按项目查看 ${escapeHtml(meta.name)} 对话。QQ 保存独立副本。` : agyHost ? `Antigravity 上次同步：<strong>${escapeHtml(state.lastAntigravitySync || '尚未同步')}</strong>（${state.antigravityConnected ? '已连接实时服务' : '本地记录刷新模式'}）。` : '当前为通用 API 模式，可在「系统设置」配置 Gemini / OpenAI 兼容接口。'}<br/>
            当前版本：<strong>QQ 2008 MCP App v1.3.0</strong>。历史消息分片存于 <code>messages/</code>，API Key 独立保存在 <code>secrets.json</code>。
          </div>
        </div>
        <div class="qq-modal-footer">
          ${wsHost ? `<button type="button" class="qq-xp-btn" data-action="sync-agy"${ui.syncingAgy ? ' disabled' : ''}>刷新 QQ 好友分组</button>` : agyHost ? `<button type="button" class="qq-xp-btn" data-action="sync-agy"${ui.syncingAgy ? ' disabled' : ''}>同步 Antigravity</button>` : ''}
          <button type="button" class="qq-xp-btn" data-action="open-settings">打开 API 设置</button>
          <button type="button" class="qq-xp-btn primary" data-action="close-modal">关闭</button>
        </div>
      </div>
    </div>`;
  }

  if (ui.activeModal.type === 'project') {
    const isRename = ui.activeModal.mode === 'rename';
    return `<div class="qq-modal-backdrop" data-modal-backdrop="1">
      <div class="qq-window qq-modal" style="max-width:380px" role="dialog">
        <div class="qq-titlebar">
          <div class="qq-title-left"><span class="qq-title-icon">${ICONS.stripFolderPlus}</span><span class="qq-title-text">${isRename ? '重命名 Project 分组' : '新建 Project 分组'}</span></div>
          <div class="qq-win-btns"><button type="button" class="qq-win-btn close" data-action="close-modal">×</button></div>
        </div>
        <div class="qq-modal-body">
          <div class="qq-field">
            <label>分组名称（每个分组即一个 Project）</label>
            <input id="proj-name-input" type="text" value="${escapeHtml(ui.activeModal.name || '')}" placeholder="例如：工作项目、学习笔记" autofocus />
          </div>
        </div>
        <div class="qq-modal-footer">
          <button type="button" class="qq-xp-btn" data-action="close-modal">取消</button>
          <button type="button" class="qq-xp-btn primary" id="btn-save-project">确定</button>
        </div>
      </div>
    </div>`;
  }

  if (ui.activeModal.type === 'conversation') {
    const isEdit = ui.activeModal.mode === 'edit';
    const { conversationId } = ui.activeModal;
    const existing = isEdit ? state.conversations.find((c) => c.id === conversationId) : null;
    const directory = friendDirectory(state);
    const projects = isEdit ? state.projects : directory.projects;
    const defProj = existing?.projectId || ui.activeModal.projectId || projects[0]?.id || '';
    const selectedProjObj = projects.find((p) => p.id === defProj);
    const canCreateInAgy = !isEdit && Boolean(state.antigravityConnected && selectedProjObj?.antigravityProjectId);
    const defAvatar = existing?.avatar || 'qq_classic_02';
    const defPortrait = existing?.peerPortrait || state.profile.peerPortrait || 'qqshow_11';
    const defProvId = existing?.providerId || state.settings.activeProviderId;
    const prov = getProvider(defProvId) || state.settings.providers[0];
    const defModel = existing?.model || prov.defaultModel;

    return `<div class="qq-modal-backdrop" data-modal-backdrop="1">
      <div class="qq-window qq-modal wide" role="dialog">
        <div class="qq-titlebar">
          <div class="qq-title-left"><span class="qq-title-icon">${ICONS.stripAddFriend}</span><span class="qq-title-text">${isEdit ? '编辑 AI 好友 / 对话设定' : '添加 AI 好友（新建对话）'}</span></div>
          <div class="qq-win-btns"><button type="button" class="qq-win-btn close" data-action="close-modal">×</button></div>
        </div>
        <div class="qq-modal-body">
          <div class="qq-field-row">
            <div class="qq-field">
              <label>好友昵称（对话名称）</label>
              <input id="conv-name" type="text" value="${escapeHtml(existing?.name || '')}" placeholder="例如：架构师阿明" />
            </div>
            <div class="qq-field">
              <label>所属 Project 分组</label>
              <select id="conv-project">
                ${projects
                  .filter(p => !(existing?.hostProjectId || existing?.codexProjectId) || p.id === defProj)
                  .map((p) => `<option value="${escapeHtml(p.id)}"${p.id === defProj ? ' selected' : ''}>${escapeHtml(p.name)}</option>`)
                  .join('')}
              </select>
            </div>
          </div>
          <div class="qq-field">
            <label>个性签名（显示在好友列表与聊天窗顶部）</label>
            <input id="conv-signature" type="text" value="${escapeHtml(existing?.signature || '')}" placeholder="例如：代码即艺术" />
          </div>
          <div class="qq-field-row">
            <div class="qq-field">
              <label>服务商（QQ 内续聊使用）</label>
              <select id="conv-provider">
                ${state.settings.providers
                  .map((p) => `<option value="${escapeHtml(p.id)}"${p.id === defProvId ? ' selected' : ''}>${escapeHtml(p.name)}</option>`)
                  .join('')}
              </select>
            </div>
            <div class="qq-field">
              <label>模型 ID</label>
              <input id="conv-model" type="text" value="${escapeHtml(defModel)}" />
            </div>
            <div class="qq-field" style="max-width:110px">
              <label>温度</label>
              <input id="conv-temp" type="number" step="0.1" min="0" max="2" value="${existing?.temperature ?? 0.7}" />
            </div>
          </div>
          <div class="qq-field">
            <label>角色 System Prompt（可选）</label>
            <textarea id="conv-system" placeholder="设定这位 AI 好友的性格、专业领域和回答风格...">${escapeHtml(existing?.systemPrompt || '')}</textarea>
          </div>
          <div class="qq-field">
            <label>选择经典 QQ 2008 头像（共 96 款，或上传本地图片）</label>
            <input type="hidden" id="conv-avatar-val" value="${escapeHtml(defAvatar)}" />
            ${renderAvatarPickerHtml(defAvatar, 'data-pick-avatar', 'conv-avatar-picker', 'conv')}
            <div class="qq-check-row" style="margin-top:6px">
              <label class="qq-xp-btn" style="display:inline-flex;align-items:center;cursor:pointer">
                上传自定义头像
                <input type="file" id="conv-avatar-upload" accept="image/*" style="display:none" />
              </label>
            </div>
          </div>
          <div class="qq-field">
            <label>对方 QQ 秀（共 15 款复古像素风，或上传自定义图片）</label>
            <input type="hidden" id="conv-portrait-val" value="${escapeHtml(defPortrait)}" />
            ${renderShowPickerHtml(defPortrait, 'data-pick-conv-show', 'conv-show-picker')}
            <div class="qq-check-row" style="margin-top:6px">
              <label class="qq-xp-btn" style="display:inline-flex;align-items:center;cursor:pointer">
                上传自定义 QQ 秀
                <input type="file" id="conv-portrait-upload" accept="image/*" style="display:none" />
              </label>
              <button type="button" class="qq-xp-btn" id="btn-reset-conv-portrait">恢复默认</button>
              <span class="qq-hint" id="conv-portrait-tip">${escapeHtml(getQqShowLabel(defPortrait))}</span>
            </div>
          </div>
          <div class="qq-check-row">
            <label class="qq-check-label"><input type="checkbox" id="conv-vip"${existing?.vip ? ' checked' : ''} /> 会员红名 (VIP)</label>
            <label class="qq-check-label"><input type="checkbox" id="conv-pinned"${existing?.pinned ? ' checked' : ''} /> 标星置顶</label>
            <label class="qq-check-label"><input type="checkbox" id="conv-multiturn"${(existing?.multiTurn ?? true) ? ' checked' : ''} /> 开启多轮上下文记忆</label>
            ${
              !isEdit && isAntigravityHost(state)
                ? `<label class="qq-check-label" id="conv-create-agy-wrap" style="display:${canCreateInAgy ? 'inline-flex' : 'none'}">
                    <input type="checkbox" id="conv-create-agy" /> 同时在 Antigravity 创建新对话
                  </label>`
                : ''
            }
          </div>
        </div>
        <div class="qq-modal-footer">
          <button type="button" class="qq-xp-btn" data-action="close-modal">取消</button>
          <button type="button" class="qq-xp-btn primary" id="btn-save-conv">${isEdit ? '保存修改' : '添加好友'}</button>
        </div>
      </div>
    </div>`;
  }

  if (ui.activeModal.type === 'profile') {
    const p = state.profile;
    return `<div class="qq-modal-backdrop" data-modal-backdrop="1">
      <div class="qq-window qq-modal" role="dialog">
        <div class="qq-titlebar">
          <div class="qq-title-left"><span class="qq-title-icon">${ICONS.stripAvatar}</span><span class="qq-title-text">个人资料 & 头像形象管理</span></div>
          <div class="qq-win-btns"><button type="button" class="qq-win-btn close" data-action="close-modal">×</button></div>
        </div>
        <div class="qq-modal-body">
          <div class="qq-field-row">
            <div class="qq-field">
              <label>我的昵称</label>
              <input id="prof-nickname" type="text" value="${escapeHtml(p.nickname)}" />
            </div>
            <div class="qq-field">
              <label>在线状态</label>
              <select id="prof-status">
                <option value="online"${p.status === 'online' ? ' selected' : ''}>在线</option>
                <option value="away"${p.status === 'away' ? ' selected' : ''}>离开</option>
                <option value="busy"${p.status === 'busy' ? ' selected' : ''}>忙碌</option>
                <option value="invisible"${p.status === 'invisible' ? ' selected' : ''}>隐身</option>
              </select>
            </div>
          </div>
          <div class="qq-field">
            <label>我的个性签名</label>
            <input id="prof-signature" type="text" value="${escapeHtml(p.signature)}" />
          </div>
          <div class="qq-field">
            <label>我的头像（经典 QQ 2008 共 96 款，或上传自定义图片）</label>
            <input type="hidden" id="prof-avatar-val" value="${escapeHtml(p.avatar)}" />
            ${renderAvatarPickerHtml(p.avatar, 'data-pick-prof-avatar', 'prof-avatar-picker', 'prof')}
            <div class="qq-check-row" style="margin-top:6px">
              <label class="qq-xp-btn" style="display:inline-flex;align-items:center;cursor:pointer">
                上传自定义头像
                <input type="file" id="prof-avatar-upload" accept="image/*" style="display:none" />
              </label>
            </div>
          </div>
          <div class="qq-field">
            <label>我的 QQ 秀（共 15 款复古像素风，右下角「我的形象」）</label>
            <input type="hidden" id="prof-my-portrait-val" value="${escapeHtml(p.myPortrait)}" />
            ${renderShowPickerHtml(p.myPortrait, 'data-pick-prof-show', 'prof-show-picker')}
            <div class="qq-check-row" style="margin-top:6px">
              <label class="qq-xp-btn" style="display:inline-flex;align-items:center;cursor:pointer">
                上传我的 QQ 秀
                <input type="file" id="prof-my-portrait-upload" accept="image/*" style="display:none" />
              </label>
              <button type="button" class="qq-xp-btn" id="btn-reset-my-portrait">恢复默认</button>
              <span class="qq-hint" id="prof-portrait-tip">${escapeHtml(getQqShowLabel(p.myPortrait))}</span>
            </div>
          </div>
        </div>
        <div class="qq-modal-footer">
          <button type="button" class="qq-xp-btn" data-action="close-modal">取消</button>
          <button type="button" class="qq-xp-btn primary" id="btn-save-profile">保存资料</button>
        </div>
      </div>
    </div>`;
  }

  if (ui.activeModal.type === 'personas') {
    return `<div class="qq-modal-backdrop" data-modal-backdrop="1">
      <div class="qq-window qq-modal wide" role="dialog">
        <div class="qq-titlebar">
          <div class="qq-title-left"><span class="qq-title-icon">${ICONS.stripPersona}</span><span class="qq-title-text">快捷角色模板（点击一键添加到当前分组）</span></div>
          <div class="qq-win-btns"><button type="button" class="qq-win-btn close" data-action="close-modal">×</button></div>
        </div>
        <div class="qq-modal-body">
          <div class="qq-persona-grid">
            ${PERSONA_TEMPLATES.map(
              (t, idx) => `<button type="button" class="qq-persona-card" data-use-persona="${idx}">
                <img src="${escapeHtml(resolveImg(t.avatar, 'qq_classic_02'))}" alt="${escapeHtml(t.name)}" />
                <div style="min-width:0">
                  <div style="font-weight:700;color:${t.vip ? '#dc1414' : '#113b67'}">${escapeHtml(t.name)}</div>
                  <div class="qq-hint" style="margin-top:2px">${escapeHtml(t.signature)}</div>
                </div>
              </button>`
            ).join('')}
          </div>
        </div>
        <div class="qq-modal-footer">
          <button type="button" class="qq-xp-btn primary" data-action="close-modal">关闭</button>
        </div>
      </div>
    </div>`;
  }

  if (ui.activeModal.type === 'export') {
    return `<div class="qq-modal-backdrop" data-modal-backdrop="1">
      <div class="qq-window qq-modal wide" role="dialog">
        <div class="qq-titlebar">
          <div class="qq-title-left"><span class="qq-title-icon">${ICONS.stripExport}</span><span class="qq-title-text">聊天记录导出 - ${escapeHtml(ui.activeModal.filename)}</span></div>
          <div class="qq-win-btns"><button type="button" class="qq-win-btn close" data-action="close-modal">×</button></div>
        </div>
        <div class="qq-modal-body">
          <div class="qq-field">
            <label>Markdown 预览</label>
            <textarea id="export-md-area" style="min-height:280px;font-family:Consolas,monospace;font-size:12px" readonly>${escapeHtml(ui.activeModal.markdown)}</textarea>
          </div>
        </div>
        <div class="qq-modal-footer">
          <button type="button" class="qq-xp-btn" id="btn-copy-export">复制全文</button>
          <button type="button" class="qq-xp-btn primary" id="btn-download-export">下载 .md 文件</button>
          <button type="button" class="qq-xp-btn" data-action="close-modal">关闭</button>
        </div>
      </div>
    </div>`;
  }

  return '';
}
