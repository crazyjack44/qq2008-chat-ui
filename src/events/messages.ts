import { messageActions } from '../services/discussion';
import { state, getMessages } from '../store';
import { showOlder } from '../components/messages';
import { app, callTool } from '../services/mcp';
import { cancelStream, reconnect } from '../services/streaming';
import { applyNewState, getSelectedConv, ui } from '../store';
import { copyText, showToast } from '../utils/feedback';
import type { QQState } from '../types';

export function bindMessageClicks(render: () => void, box: HTMLElement) {
  function menu(id?:string) {
    const conv=getSelectedConv();
    if(!conv || !id || !state?.hostMeta?.chatV2)return false;
    const m=getMessages(conv).find(x=>x.id===id);
    if(!m)return false;
    messageActions(conv,m,render);
    return true;
  }
  box.oncontextmenu=event=>{
    if(window.getSelection()?.toString())return;
    if(menu((event.target as Element).closest<HTMLElement>('[data-mid]')?.dataset.mid))event.preventDefault();
  };
  box.onclick = async event => {
    const el = (event.target as Element).closest<HTMLElement>('button, a');
    if (!el || !box.contains(el)) return;
    event.stopPropagation();
    if(menu(el.dataset.message))return;
    const { copyCode, copyText: text, extLink, action } = el.dataset;
    if (copyCode !== undefined || text !== undefined) {
      await copyText(copyCode ?? text ?? '');
    } else if (extLink) {
      event.preventDefault();
      try {
        await app.openLink({ url: extLink });
      } catch {
        window.open(extLink, '_blank', 'noopener');
      }
    } else if (el.hasAttribute('data-older')) {
      try { await showOlder(box); } catch (error) { showToast('读取历史失败，' + String(error)); }
    } else if (el.hasAttribute('data-retry-stream')) {
      reconnect(render);
    } else if (action === 'cancel-stream') {
      await cancelStream(render);
    } else if (action === 'open-settings') {
      ui.settingsDraftProviderId = getSelectedConv()?.providerId || 'gemini';
      ui.activeModal = { type: 'settings' };
      render();
    } else if (action === 'enable-demo') {
      try {
        const res = await callTool<{ state: QQState }>('qq_save_settings', { demoMode: true });
        applyNewState(res.state);
        showToast('已开启离线演示模式，现在可以试着发消息啦！');
        render();
      } catch {
        showToast('演示模式开启失败，请重试');
      }
    }
  };
}
