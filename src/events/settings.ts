import { ui, applyNewState, getProvider } from '../store';
import { isNativeProvider } from '../services/host';
import { callTool } from '../services/mcp';
import { showToast } from '../utils/feedback';
import type { QQState, ProviderKind, SendKey } from '../types';

type Field = HTMLInputElement | HTMLTextAreaElement | HTMLSelectElement;
const shared = new Set(['set-default-provider', 'set-send-key', 'set-demo-mode', 'set-sound']);
const edits = new Map<string, string | boolean>();
let currentTest = 0;

// The modal owns unsaved values. Never interpolate API keys into HTML or persist them.
function visitFields(visit: (key: string, element: Field) => void) {
  const id = document.querySelector<HTMLElement>('[data-set-tab].active')?.dataset.setTab;
  if (!id) return;
  document.querySelectorAll<Field>('.qq-modal [id^="set-"]').forEach(field => {
    visit(shared.has(field.id) ? field.id : id + '/' + field.id, field);
  });
}

export function captureSettings() {
  if (ui.activeModal?.type !== 'settings') {
    edits.clear();
    currentTest++;
    ui.testingProvider = false;
    ui.testResult = null;
    return;
  }
  visitFields((key, field) => {
    // Unmodified native model fields should pick up the refreshed server catalog.
    if ((field.id === 'set-default-model' || field.id === 'set-models') &&
        field.value === (field as HTMLInputElement | HTMLTextAreaElement).defaultValue) {
      edits.delete(key);
    } else {
      edits.set(key, field instanceof HTMLInputElement && field.type === 'checkbox' ? field.checked : field.value);
    }
  });
}

function restoreSettings() {
  visitFields((key, field) => {
    const value = edits.get(key);
    if (typeof value === 'boolean' && field instanceof HTMLInputElement) field.checked = value;
    else if (typeof value === 'string') field.value = value;
  });
}

function updateTestDisplay(isNative: boolean) {
  const btn = document.querySelector<HTMLButtonElement>('#btn-test-provider');
  const result = document.getElementById('provider-test-result');
  if (!btn || !result) return;
  btn.disabled = ui.testingProvider;
  btn.textContent = ui.testingProvider ? '检测中...' : isNative ? '检测登录并刷新模型' : '测试连接';
  result.hidden = !ui.testResult;
  result.className = 'qq-test-result ' + (ui.testResult?.ok ? 'ok' : 'err');
  result.textContent = ui.testResult?.text ?? '';
}

export function bindSettings(render: () => void) {
  restoreSettings();
  const id = ui.settingsDraftProviderId;
  const provider = getProvider(id);
  const native = isNativeProvider(provider);
  const value = (field: string) => document.querySelector<Field>('#set-' + field)?.value ?? '';
  const connection = () => ({
    baseUrl: value('base-url').trim(),
    kind: value('kind') as ProviderKind,
    ...(value('api-key').trim() ? { apiKey: value('api-key').trim() } : {}),
  });
  updateTestDisplay(native);
  document.querySelectorAll<HTMLElement>('[data-set-tab]').forEach(btn => {
    btn.onclick = () => {
      currentTest++;
      ui.testingProvider = false;
      ui.settingsDraftProviderId = btn.dataset.setTab!;
      ui.testResult = null;
      render();
    };
  });
  for (const field of ['base-url', 'kind', 'api-key']) {
    document.getElementById('set-' + field)?.addEventListener('input', invalidate);
    document.getElementById('set-' + field)?.addEventListener('change', invalidate);
  }
  function invalidate() {
    currentTest++;
    ui.testingProvider = false;
    ui.testResult = null;
    updateTestDisplay(native);
  }
  document.getElementById('btn-clear-key')?.addEventListener('click', async () => {
    try {
      const res = await callTool<{ state: QQState }>('qq_save_settings', { provider: { id, clearKey: true } });
      applyNewState(res.state);
      showToast('已清除已保存的 API Key');
      render();
    } catch (err) {
      showToast(err instanceof Error ? err.message : '清除失败');
    }
  });

  document.getElementById('btn-test-provider')?.addEventListener('click', async () => {
    const token = ++currentTest;
    ui.testingProvider = true;
    ui.testResult = null;
    updateTestDisplay(native);
    let refresh = false;
    try {
      const res = await callTool<{
        ok: boolean; latencyMs?: number; modelCount?: number; error?: string; accountHint?: string;
      }>('qq_test_provider', { providerId: id, ...(native ? {} : connection()) });
      if (token !== currentTest) return;
      if (res.ok && native) {
        const next = await callTool<{ state: QQState }>('qq_get_state');
        if (token !== currentTest) return;
        if (next.state) applyNewState(next.state);
        refresh = true;
      }
      const label = native ? '已连接 ' + provider.name + ' 原生账号 ' + (res.accountHint ?? '') : '连接成功';
      ui.testResult = res.ok
        ? { ok: true, text: label + '！延迟 ' + (res.latencyMs ?? 0) + ' ms，检测到 ' + (res.modelCount ?? 0) + ' 个模型。' }
        : { ok: false, text: res.error || '连接失败' };
    } catch (err) {
      if (token === currentTest) ui.testResult = { ok: false, text: err instanceof Error ? err.message : '测试异常' };
    } finally {
      if (token === currentTest) {
        ui.testingProvider = false;
        if (refresh) render();
        else updateTestDisplay(native);
      }
    }
  });

  document.getElementById('btn-save-settings')?.addEventListener('click', async () => {
    const modal = ui.activeModal;
    try {
      const res = await callTool<{ state: QQState }>('qq_save_settings', {
        activeProviderId: value('default-provider'),
        sendKey: value('send-key') as SendKey,
        demoMode: document.querySelector<HTMLInputElement>('#set-demo-mode')!.checked,
        soundEnabled: document.querySelector<HTMLInputElement>('#set-sound')!.checked,
        provider: {
          id, defaultModel: value('default-model').trim(), models: value('models'),
          ...(native ? {} : connection()),
        },
      });
      applyNewState(res.state);
      if (ui.activeModal === modal && ui.settingsDraftProviderId === id) ui.activeModal = null;
      showToast('系统设置已保存');
      render();
    } catch (err) {
      showToast(err instanceof Error ? err.message : '保存失败');
    }
  });
}
