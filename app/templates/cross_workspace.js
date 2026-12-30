(() => {
  const root = document.querySelector('.xw');
  const signal = window.pimPageSignal;
  const one = (selector) => root.querySelector(selector);
  const rail = one('.x-rail');
  const listButton = one('[data-toggle-list]');
  listButton.onclick = () => {
    rail.hidden = !rail.hidden;
    listButton.setAttribute('aria-expanded', String(!rail.hidden));
  };
  const current = rail.querySelector('[aria-current]');
  const nav = rail.querySelector('nav');
  function centerCurrent() {
    if (!current || !nav.clientHeight) return;
    const box = current.getBoundingClientRect();
    nav.scrollTop += box.top - nav.getBoundingClientRect().top - (nav.clientHeight - box.height) / 2;
  }
  if (current) {
    const observer = new ResizeObserver(centerCurrent);
    observer.observe(nav);
    observer.observe(current);
    document.fonts.ready.then(centerCurrent);
    window.addEventListener('pageshow', centerCurrent, {signal});
    signal?.addEventListener('abort', () => observer.disconnect(), {once:true});
  }
  const top = one('.x-top');
  const topObserver = new ResizeObserver(() => root.style.setProperty('--top', top.offsetHeight + 'px'));
  topObserver.observe(top);
  signal?.addEventListener('abort', () => topObserver.disconnect(), {once:true});
  const filters = top.querySelector('form');
  const toggleFilters = filters.querySelector('.x-filter-toggle');
  const picker = filters.querySelector('#x-filters');
  const locate = filters.querySelector('[name=locate]');
  function closeFilters() {
    toggleFilters.setAttribute('aria-expanded', 'false');
  }
  toggleFilters.onclick = () => {
    const opening = toggleFilters.getAttribute('aria-expanded') !== 'true';
    toggleFilters.setAttribute('aria-expanded', String(opening));
    if (opening) picker.querySelector('select').focus();
  };
  document.addEventListener('pointerdown', e => {
    if (!picker.contains(e.target) && !toggleFilters.contains(e.target)) closeFilters();
  }, {signal});
  filters.addEventListener('focusout', e => {
    if (e.relatedTarget && !picker.contains(e.relatedTarget) && e.relatedTarget !== toggleFilters) closeFilters();
  });
  filters.addEventListener('keydown', e => {
    if (e.key === 'Escape' && toggleFilters.getAttribute('aria-expanded') === 'true') {
      closeFilters();
      toggleFilters.focus();
    }
  });
  one('[data-unchecked]').onchange = e => {
    filters.elements.namedItem('checked').value = e.target.checked ? '0' : '';
    filters.requestSubmit(locate);
  };
  filters.addEventListener('change', e => {
    if (e.target.tagName === 'SELECT') filters.requestSubmit(locate);
  });
  const thumb = one('.x-photo img');
  const gallery = one('[data-show-photo]');
  if (gallery) {
    const picture = thumb.cloneNode();
    picture.style.cssText = 'display:block;width:min(100%,520px);height:36vh;object-fit:contain;margin-bottom:8px';
    gallery.prepend(picture);
  }
  root.addEventListener('click', event => {
    if (event.target.closest('[data-dismiss]')) event.target.closest('dialog').close();
    const button = event.target.closest('[data-open]');
    if (!button) return;
    const dialog = document.getElementById(button.dataset.open);
    if (dialog.id === 'x-photo' && !dialog.querySelector('img')) dialog.append(thumb.cloneNode());
    const row = button.closest('[data-id]');
    if (row) {
      const {id, rev, brand, value} = row.dataset;
      const form = dialog.querySelector('form');
      form.reset();
      form.elements.number_id.value = id;
      form.elements.number_rev.value = rev;
      if (dialog.id === 'x-edit') {
        form.elements.brand.value = brand;
        form.elements.number.value = value;
      } else {
        form.querySelector('[data-reference]').textContent = brand + ' ' + value;
      }
    }
    dialog.showModal();
  });
  one('[data-suggested]')?.showModal();
  const copy = one('[data-copy]');
  copy.onclick = async () => {
    const text = one('[data-summary]');
    try {
      await navigator.clipboard.writeText(text.value);
      copy.textContent = 'Скопировано';
      setTimeout(() => { copy.textContent = 'Скопировать сводку'; }, 1800);
    } catch {
      text.hidden = false;
      text.readOnly = true;
      text.select();
    }
  };
  const search = one('[data-number-filter]');
  if (!search) return;
  const disputed = one('[data-disputed]');
  if (disputed) {
    search.value = disputed.dataset.value;
    disputed.style.background = '#fff3da';
  }
  const state = one('[data-number-state]');
  const bulk = one('#x-bulk');
  const rejectSelected = one('[data-reject-selected]');
  const sections = [...root.querySelectorAll('[data-oe-section]')];
  const firstGroup = root.querySelector('[data-number-group]')?.dataset.numberGroup;
  let section = sections.length ? (firstGroup || 'direct') : undefined;
  for (const button of sections) button.setAttribute('aria-pressed',String(button.dataset.oeSection === section));
  for (const button of root.querySelectorAll('[popovertarget]')) {
    const menu = document.getElementById(button.getAttribute('popovertarget'));
    menu.addEventListener('beforetoggle', e => {
      if (e.newState !== 'open') return;
      const box = button.getBoundingClientRect();
      menu.style.left = Math.max(4, box.right - 158) + 'px';
      menu.style.top = (box.bottom + 58 < innerHeight ? box.bottom + 3 : box.top - 52) + 'px';
    });
  }
  function update() {
    let total = 0;
    const text = search.value.toLowerCase().trim();
    for (const group of root.querySelectorAll('[data-number-group]')) {
      let count = 0, selected = 0;
      for (const row of group.querySelectorAll('[data-status]')) {
        row.hidden = (section && group.dataset.numberGroup !== section) ||
          (state.value && state.value !== row.dataset.status) || !row.textContent.toLowerCase().includes(text);
        const box = row.querySelector('[name=targets]');
        if (row.hidden && box) box.checked = false;
        if (!row.hidden) count++;
        if (box?.checked) selected++;
      }
      group.hidden = !count;
      group.querySelector('[data-row-count]').textContent = count;
      total += count;
      const all = group.querySelector('[data-all]');
      if (all) {
        all.checked = selected === count && !!count;
        all.indeterminate = selected > 0 && selected < count;
      }
    }
    one('[data-no-numbers]').hidden = total > 0;
    if (bulk) {
      const selected = [...root.querySelectorAll('[name=targets]:checked')];
      const n = selected.length;
      bulk.hidden = !n;
      one('[data-selected]').textContent = 'Выбрано · ' + n;
      const states = new Set(selected.map(box => box.closest('tr').dataset.status));
      const incomplete = selected.some(box => {
        const row = box.closest('tr').dataset;
        return !row.value.trim() || (!section && !row.brand.trim());
      });
      for (const action of bulk.querySelectorAll('[name=action],[data-reject-selected]')) {
        const approving = action.value.startsWith('approve_');
        const routing = ['direct_oe','assembly_oe','unlink_oe'].includes(action.value);
        action.hidden = (section === 'unlinked' && (approving || action.value === 'unlink_oe')) ||
          (section === 'direct' && action.value === 'direct_oe') ||
          (section === 'assembly' && action.value === 'assembly_oe');
        action.disabled = action.hidden || n > 500 || (approving && incomplete) ||
          states.has(approving ? 'confirmed' : 'rejected') ||
          (routing && states.has('confirmed') && !bulk.querySelector('[value=approve_oe]'));
      }
      one('[data-bulk-message]').textContent = n > 500 ? 'Выберите не более 500 номеров.' :
        section === 'unlinked' ? 'Перед подтверждением привяжите OE к детали или к узлу.' :
        bulk.querySelector('button:disabled:not([hidden])') ? 'Для части номеров это действие недоступно.' : '';
    }
  }
  search.oninput = update;
  function chooseSection(value) {
    section = value;
    for (const button of sections) button.setAttribute('aria-pressed',String(button.dataset.oeSection === value));
    update();
  }
  for (const button of sections) button.onclick = () => {
    state.value = '';
    chooseSection(button.dataset.oeSection);
  };
  state.onchange = () => {
    if (sections.length && state.value === 'rejected') chooseSection('rejected');
    else if (section === 'rejected') chooseSection('direct');
    else update();
  };
  root.addEventListener('change', e => {
    if (e.target.matches('[data-all]')) {
      for (const box of e.target.closest('table').querySelectorAll('tr:not([hidden]) [name=targets]')) box.checked = e.target.checked;
    }
    if (e.target.matches('[data-all],[name=targets]')) update();
  });
  bulk?.addEventListener('submit', event => {
    if (!event.submitter || event.submitter.disabled || event.submitter.name !== 'action') event.preventDefault();
  });
  rejectSelected?.addEventListener('click', () => {
    const selected = root.querySelectorAll('input[form=x-bulk][name=targets]:checked');
    if (!selected.length || selected.length > 500) return;
    const dialog = one('#x-bulk-reject');
    const targets = dialog.querySelector('[data-reject-targets]');
    targets.replaceChildren();
    for (const box of selected) {
      const input = document.createElement('input');
      input.type = 'hidden';
      input.name = 'targets';
      input.value = box.value;
      targets.append(input);
    }
    dialog.querySelector('[data-reject-count]').textContent = 'Будет отклонено номеров — ' + selected.length;
    const note = dialog.querySelector('textarea');
    note.value = '';
    note.setCustomValidity('');
    note.oninput = () => note.setCustomValidity(note.value.trim() ? '' : 'Укажите причину отклонения');
    dialog.showModal();
  });
  update();
})();
