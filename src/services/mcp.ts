import { App } from '@modelcontextprotocol/ext-apps';

declare global {
  interface Window {
    __QQ_HTTP_BRIDGE__?: { token: string };
  }
}

export const app = new App({ name: 'QQ 2008', version: '1.3.0' }, {});

function getHttpBridge(): { token: string } | null {
  if (typeof window === 'undefined') return null;
  const b = window.__QQ_HTTP_BRIDGE__;
  return b && typeof b.token === 'string' && b.token ? b : null;
}

export function isHttpBridgeMode(): boolean {
  return Boolean(getHttpBridge());
}

export async function connectHost(): Promise<void> {
  if (getHttpBridge()) return;
  await app.connect();
}

export async function callTool<T = Record<string, unknown>>(
  name: string,
  args: Record<string, unknown> = {},
  options?: Parameters<typeof app.callServerTool>[1],
): Promise<T> {
  const bridge = getHttpBridge();
  if (bridge) {
    const resp = await fetch('/api/tool/' + encodeURIComponent(name), {
      method: 'POST',
      headers: {
        'Content-Type': 'application/json',
        'X-QQ-Token': bridge.token,
      },
      body: JSON.stringify(args),
      signal: options?.signal,
    });
    const data = (await resp.json().catch(() => ({}))) as Record<string, unknown>;
    if (!resp.ok) {
      throw new Error(String(data.error || `HTTP ${resp.status}`));
    }
    return data as T;
  }

  const res = await app.callServerTool({ name, arguments: args }, options);
  if (res.isError) {
    const txt = (res.content?.[0] && 'text' in res.content[0] ? String(res.content[0].text) : '') || '调用失败';
    throw new Error(txt);
  }
  return (res.structuredContent || {}) as T;
}
