import { escapeHtml } from './html';

function loadAssets(): Record<string, string> {
  try {
    const el = document.getElementById('qq-assets-data');
    if (!el || !el.textContent) return {};
    return JSON.parse(el.textContent) as Record<string, string>;
  } catch {
    return {};
  }
}

const ASSETS = loadAssets();

export function uiIconImg(key: string, alt: string, cls = 'qq-ui-img'): string {
  const src = ASSETS[key] || '';
  if (!src) return '';
  return `<img class="${cls}" src="${escapeHtml(src)}" alt="${escapeHtml(alt)}" draggable="false" />`;
}

export function resolveImg(ref: string | undefined, fallbackKey: string): string {
  if (!ref) return ASSETS[fallbackKey] || ASSETS.qq_classic_01 || '';
  if (ref.startsWith('data:image/')) return ref;
  return ASSETS[ref] || ASSETS[fallbackKey] || ASSETS.qq_classic_01 || '';
}
export function resizeImageFile(file: File, width: number, height: number, portraitCrop = false): Promise<string> {
  return new Promise((resolve, reject) => {
    const reader = new FileReader();
    reader.onerror = () => reject(new Error('读取图片失败'));
    reader.onload = () => {
      const img = new Image();
      img.onerror = () => reject(new Error('图片格式不支持'));
      img.onload = () => {
        const canvas = document.createElement('canvas');
        canvas.width = width;
        canvas.height = height;
        const ctx = canvas.getContext('2d');
        if (!ctx) return reject(new Error('Canvas 不可用'));
        const scale = Math.max(width / img.width, height / img.height);
        const sw = width / scale;
        const sh = height / scale;
        const sx = (img.width - sw) / 2;
        const sy = portraitCrop ? (img.height - sh) * 0.2 : (img.height - sh) / 2;
        ctx.drawImage(img, sx, sy, sw, sh, 0, 0, width, height);
        let dataUrl = canvas.toDataURL('image/webp', 0.84);
        if (!dataUrl.startsWith('data:image/webp')) {
          dataUrl = canvas.toDataURL('image/jpeg', 0.84);
        }
        resolve(dataUrl);
      };
      img.src = String(reader.result);
    };
    reader.readAsDataURL(file);
  });
}
