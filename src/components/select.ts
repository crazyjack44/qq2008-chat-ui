import { closeMenus } from './menus';
import { escapeHtml } from '../utils/html';

let openCustomSelect: { select: HTMLSelectElement; btn: HTMLButtonElement; portal: HTMLDivElement } | null = null;
let customSelectGlobalBound = false;

export function closeCustomSelect() {
  if (!openCustomSelect) return;
  openCustomSelect.portal.remove();
  openCustomSelect.btn.classList.remove('open');
  openCustomSelect = null;
}

function ensureCustomSelectGlobalListeners() {
  if (customSelectGlobalBound) return;
  customSelectGlobalBound = true;
  document.addEventListener('pointerdown', (ev) => {
    if (!openCustomSelect) return;
    const target = ev.target as Node | null;
    if (target && (openCustomSelect.portal.contains(target) || openCustomSelect.btn.contains(target))) {
      return;
    }
    closeCustomSelect();
  });
  document.addEventListener('keydown', (ev) => {
    if (!openCustomSelect) return;
    if (ev.key === 'Escape') {
      ev.preventDefault();
      closeCustomSelect();
      return;
    }
    const items = Array.from(openCustomSelect.portal.querySelectorAll<HTMLButtonElement>('.qq-cselect-opt'));
    if (items.length === 0) return;
    const curIdx = items.findIndex((el) => el.classList.contains('highlighted'));
    if (ev.key === 'ArrowDown') {
      ev.preventDefault();
      const next = (curIdx + 1) % items.length;
      items.forEach((el, i) => el.classList.toggle('highlighted', i === next));
      items[next].scrollIntoView({ block: 'nearest' });
    } else if (ev.key === 'ArrowUp') {
      ev.preventDefault();
      const prev = curIdx <= 0 ? items.length - 1 : curIdx - 1;
      items.forEach((el, i) => el.classList.toggle('highlighted', i === prev));
      items[prev].scrollIntoView({ block: 'nearest' });
    } else if (ev.key === 'Enter' && curIdx >= 0) {
      ev.preventDefault();
      items[curIdx].click();
    }
  });
  window.addEventListener('resize', () => closeCustomSelect());
}

function openCustomSelectFor(select: HTMLSelectElement, btn: HTMLButtonElement) {
  if (openCustomSelect?.select === select) {
    closeCustomSelect();
    return;
  }
  closeCustomSelect();

  closeMenus();

  const portal = document.createElement('div');
  portal.id = 'qq-cselect-portal';
  portal.className = 'qq-cselect-portal';
  portal.setAttribute('role', 'listbox');
  portal.style.top = '0px';
  portal.style.left = '0px';
  portal.style.visibility = 'hidden';

  const options = Array.from(select.options);
  options.forEach((opt) => {
    const isSel = opt.value === select.value;
    const item = document.createElement('button');
    item.type = 'button';
    item.className = `qq-cselect-opt${isSel ? ' selected highlighted' : ''}`;
    item.setAttribute('role', 'option');
    item.setAttribute('aria-selected', isSel ? 'true' : 'false');
    item.setAttribute('data-val', opt.value);
    const lbl = document.createElement('span');
    lbl.className = 'qq-cselect-opt-label';
    lbl.textContent = opt.textContent || opt.label || opt.value;
    item.appendChild(lbl);
    if (isSel) {
      const ck = document.createElement('span');
      ck.className = 'qq-cselect-opt-check';
      ck.textContent = '✓';
      item.appendChild(ck);
    }
    item.addEventListener('pointerdown', (ev) => ev.stopPropagation());
    item.addEventListener('click', (ev) => {
      ev.preventDefault();
      ev.stopPropagation();
      const nextVal = opt.value;
      const changed = select.value !== nextVal;
      select.value = nextVal;
      const textSpan = btn.querySelector('.qq-cselect-text');
      if (textSpan) textSpan.textContent = opt.textContent || opt.label || nextVal;
      closeCustomSelect();
      if (changed) {
        select.dispatchEvent(new Event('change', { bubbles: true }));
      }
    });
    portal.appendChild(item);
  });

  const rect = btn.getBoundingClientRect();
  const desiredMinW = select.id === 'split-model' ? Math.max(rect.width, 220) : Math.max(rect.width, 130);
  portal.style.minWidth = `${Math.min(desiredMinW, Math.max(120, window.innerWidth - 16))}px`;
  portal.style.maxWidth = `${Math.max(160, Math.min(340, window.innerWidth - 16))}px`;
  document.body.appendChild(portal);

  const naturalH = portal.offsetHeight;
  const spaceBelow = window.innerHeight - rect.bottom - 8;
  const spaceAbove = rect.top - 8;
  const openUpward = spaceBelow < Math.min(240, naturalH) && spaceAbove > spaceBelow;
  let top: number;
  let maxHeight: number;
  if (openUpward) {
    maxHeight = Math.max(96, Math.min(280, Math.floor(spaceAbove)));
    top = Math.max(8, Math.round(rect.top - 2 - Math.min(naturalH, maxHeight)));
  } else {
    maxHeight = Math.max(96, Math.min(280, Math.floor(spaceBelow)));
    top = Math.round(rect.bottom + 2);
  }
  portal.style.maxHeight = `${maxHeight}px`;
  const w = portal.offsetWidth;
  const left = Math.max(8, Math.min(Math.round(rect.left), window.innerWidth - w - 8));
  portal.style.top = `${top}px`;
  portal.style.left = `${left}px`;
  portal.style.visibility = 'visible';

  const selEl = portal.querySelector<HTMLElement>('.qq-cselect-opt.selected');
  if (selEl) selEl.scrollIntoView({ block: 'nearest' });

  btn.classList.add('open');
  openCustomSelect = { select, btn, portal };
}

export function enhanceCustomSelects() {
  ensureCustomSelectGlobalListeners();
  document.querySelectorAll<HTMLSelectElement>('#app select').forEach((select) => {
    if (select.hidden || select.id === 'qq-route') return;
    if (select.dataset.qqEnhanced === '1') return;
    select.dataset.qqEnhanced = '1';
    select.classList.add('qq-native-select-hidden');

    const btn = document.createElement('button');
    btn.type = 'button';
    btn.disabled = select.disabled;
    btn.className = 'qq-cselect-btn';
    if (select.classList.contains('qq-xp-select')) {
      btn.classList.add('qq-cselect-xp');
      if (select.id === 'split-model') btn.classList.add('qq-cselect-model');
    } else if (select.classList.contains('qq-status-select')) {
      btn.classList.add('qq-cselect-status');
    } else {
      btn.classList.add('qq-cselect-field');
    }
    if (select.title) btn.title = select.title;

    const selectedOpt = select.options[select.selectedIndex] || select.options[0];
    const selectedLabel = selectedOpt ? (selectedOpt.textContent || selectedOpt.label || selectedOpt.value) : '';
    btn.innerHTML = `<span class="qq-cselect-text">${escapeHtml(selectedLabel)}</span><span class="qq-cselect-arrow">▾</span>`;

    select.insertAdjacentElement('afterend', btn);
    btn.addEventListener('pointerdown', (ev) => ev.stopPropagation());
    btn.addEventListener('click', (ev) => {
      ev.preventDefault();
      ev.stopPropagation();
      openCustomSelectFor(select, btn);
    });
  });
}
