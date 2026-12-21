// Menus live in the current workspace. Opening one must not replace the composer.
export function closeMenus() {
  document.querySelectorAll<HTMLElement>('[data-popup]:not([hidden])').forEach(el => el.hidden = true);
  document.querySelectorAll('[aria-expanded=true][data-tb-menu]').forEach(el => el.setAttribute('aria-expanded', 'false'));
}

export function bindMenus() {
  document.onclick = closeMenus;
  document.querySelectorAll<HTMLElement>('[data-tb-menu]').forEach(btn => {
    const popup = document.querySelector<HTMLElement>('[data-popup="' + btn.dataset.tbMenu + '"]');
    if (!popup) return;
    btn.setAttribute('aria-expanded', 'false');
    btn.onclick = ev => {
      ev.stopPropagation();
      const opening = popup.hidden;
      closeMenus();
      popup.hidden = !opening;
      btn.setAttribute('aria-expanded', String(opening));
    };
  });
}
