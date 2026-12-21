import { state } from '../store';

let toastTimer: number | null = null;
export function playChime() {
  if (!state?.settings.soundEnabled) return;
  try {
    const AudioCtx = window.AudioContext || (window as unknown as { webkitAudioContext: typeof AudioContext }).webkitAudioContext;
    if (!AudioCtx) return;
    const ctx = new AudioCtx();
    const now = ctx.currentTime;
    [880, 1175].forEach((freq, idx) => {
      const osc = ctx.createOscillator();
      const gain = ctx.createGain();
      osc.type = 'sine';
      osc.frequency.setValueAtTime(freq, now + idx * 0.08);
      gain.gain.setValueAtTime(0.06, now + idx * 0.08);
      gain.gain.exponentialRampToValueAtTime(0.0001, now + idx * 0.08 + 0.14);
      osc.connect(gain);
      gain.connect(ctx.destination);
      osc.start(now + idx * 0.08);
      osc.stop(now + idx * 0.08 + 0.15);
    });
  } catch {
    // Ignore audio errors
  }
}

export function showToast(msg: string) {
  if (toastTimer !== null) window.clearTimeout(toastTimer);
  const existing = document.getElementById('qq-toast-el');
  if (existing) existing.remove();
  const el = document.createElement('div');
  el.id = 'qq-toast-el';
  el.className = 'qq-toast';
  el.textContent = msg;
  document.body.appendChild(el);
  toastTimer = window.setTimeout(() => {
    el.remove();
    toastTimer = null;
  }, 2600);
}
export async function copyText(text: string) {
  try {
    await navigator.clipboard.writeText(text);
    showToast('已复制到剪贴板');
  } catch {
    const ta = document.createElement('textarea');
    ta.value = text;
    ta.style.position = 'fixed';
    ta.style.opacity = '0';
    document.body.appendChild(ta);
    ta.select();
    document.execCommand('copy');
    ta.remove();
    showToast('已复制');
  }
}
