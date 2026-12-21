import { ui } from '../store';
import { escapeHtml } from '../utils/html';
import { resolveImg } from '../utils/media';
import type { AvatarCategory, AvatarEntry } from '../types';

const QQ_AVATAR_CATALOG: AvatarEntry[] = [
  ...Array.from({ length: 3 }, (_, i) => ({ key: `qq_classic_${String(i + 1).padStart(2, '0')}`, cat: 'classic' as const })),
  ...Array.from({ length: 38 }, (_, i) => ({ key: `qq_animal_${String(i + 1).padStart(2, '0')}`, cat: 'animal' as const })),
  ...Array.from({ length: 26 }, (_, i) => ({ key: `qq_girl_${String(i + 1).padStart(2, '0')}`, cat: 'girl' as const })),
  ...Array.from({ length: 29 }, (_, i) => ({ key: `qq_boy_${String(i + 1).padStart(2, '0')}`, cat: 'boy' as const })),
];

const AVATAR_CAT_TABS: Array<{ id: AvatarCategory; label: string }> = [
  { id: 'all', label: '全部 (96)' },
  { id: 'classic', label: '经典 (3)' },
  { id: 'animal', label: '动物 (38)' },
  { id: 'girl', label: '女生 (26)' },
  { id: 'boy', label: '男生 (29)' },
];

export function renderAvatarPickerHtml(selected: string, dataPickAttr: string, gridId: string, scope: string): string {
  const tabs = AVATAR_CAT_TABS.map(
    (t) =>
      `<button type="button" class="qq-avatar-tab${ui.avatarPickerTab === t.id ? ' active' : ''}" data-avatar-scope="${scope}" data-avatar-tab="${t.id}">${t.label}</button>`
  ).join('');
  const choices = QQ_AVATAR_CATALOG.map((item) => {
    const hidden = ui.avatarPickerTab !== 'all' && ui.avatarPickerTab !== item.cat;
    return `<button type="button" class="qq-avatar-choice${selected === item.key ? ' active' : ''}" ${dataPickAttr}="${item.key}" data-avatar-cat="${item.cat}" title="${item.key}"${hidden ? ' style="display:none"' : ''}>
      <img src="${escapeHtml(resolveImg(item.key, 'qq_classic_01'))}" alt="${item.key}" loading="lazy" />
    </button>`;
  }).join('');
  return `<div class="qq-avatar-tabs" data-avatar-tabs="${scope}">${tabs}</div>
    <div class="qq-avatar-grid" id="${gridId}" data-avatar-grid="${scope}">${choices}</div>`;
}

export function bindAvatarCategoryTabs(scope: string) {
  const tabBtns = document.querySelectorAll<HTMLElement>(`[data-avatar-scope="${scope}"][data-avatar-tab]`);
  const grid = document.querySelector<HTMLElement>(`[data-avatar-grid="${scope}"]`);
  tabBtns.forEach((btn) => {
    btn.onclick = () => {
      const cat = (btn.getAttribute('data-avatar-tab') || 'all') as AvatarCategory;
      ui.avatarPickerTab = cat;
      tabBtns.forEach((b) => b.classList.toggle('active', b === btn));
      grid?.querySelectorAll<HTMLElement>('.qq-avatar-choice[data-avatar-cat]').forEach((el) => {
        const itemCat = el.getAttribute('data-avatar-cat');
        el.style.display = cat === 'all' || itemCat === cat ? '' : 'none';
      });
    };
  });
}

const QQ_SHOW_CATALOG: Array<{ key: string; label: string }> = [
  { key: 'qqshow_01', label: '唱片店紫衣潮女' },
  { key: 'qqshow_02', label: '花房卷发甜妹' },
  { key: 'qqshow_03', label: '樱花草坪短发妹' },
  { key: 'qqshow_04', label: '银杏书店文艺男' },
  { key: 'qqshow_05', label: '棒球帽鬼脸萌妹' },
  { key: 'qqshow_06', label: '雪夜摩天轮暖女' },
  { key: 'qqshow_07', label: '泳池甜心红发妹' },
  { key: 'qqshow_08', label: '球场07号篮球男' },
  { key: 'qqshow_09', label: '海滩红帽墨镜姐' },
  { key: 'qqshow_10', label: '街角草帽潮女' },
  { key: 'qqshow_11', label: '泡泡糖丸子头' },
  { key: 'qqshow_12', label: '天台蓝挑染摇滚男' },
  { key: 'qqshow_13', label: '雪夜情书围巾男' },
  { key: 'qqshow_14', label: '海滨滑板阳光男' },
  { key: 'qqshow_15', label: '街头背带裤潮妹' },
];

export function getQqShowLabel(key: string): string {
  const hit = QQ_SHOW_CATALOG.find((x) => x.key === key);
  return hit ? hit.label : key.startsWith('data:') ? '自定义图片' : '复古 QQ 秀';
}

export function renderShowPickerHtml(selected: string, dataPickAttr: string, gridId: string): string {
  const cards = QQ_SHOW_CATALOG.map(
    (item) =>
      `<button type="button" class="qq-show-choice${selected === item.key ? ' active' : ''}" ${dataPickAttr}="${item.key}" title="${escapeHtml(item.label)}">
        <img src="${escapeHtml(resolveImg(item.key, 'qqshow_11'))}" alt="${escapeHtml(item.label)}" loading="lazy" />
      </button>`
  ).join('');
  return `<div class="qq-show-picker-grid" id="${gridId}">${cards}</div>`;
}
