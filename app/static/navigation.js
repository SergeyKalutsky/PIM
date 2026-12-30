// Ускоряем только отмеченные GET внутри одного раздела. Формы записи
// остаются обычными POST с проверкой CSRF, прав и редакции на сервере.
(() => {
  const nonce = document.currentScript.nonce;
  document.addEventListener('alpine:init', () => {
    Alpine.data('factorySearch', () => ({
      busy: false,
      hint() {
        const form = this.$root;
        form.elements.term.placeholder = form.elements.field.selectedOptions[0].dataset.hint;
      },
      submitting() { this.busy = true; },
      ready() { this.busy = false; },
    }));
  });

  document.addEventListener('DOMContentLoaded', () => {
    const start = document.querySelector('main[data-pim-scope]');
    if (!start || !window.htmx || !nonce || htmx.config.allowEval ||
        htmx.config.allowScriptTags || htmx.config.historyEnabled) return;
    const {pimScope, pimView} = start.dataset;
    const path = location.pathname;
    const samePage = url => url.origin === location.origin && url.pathname === path && !url.hash;
    let serial = 0;
    let pending = false;
    let returning = false;

    function loading(value) {
      pending = value;
      document.querySelector('main').setAttribute('aria-busy', String(value));
      // При «Назад» URL уже изменился. До ответа прежние поля не должны
      // ни принимать правки, ни отправлять их по новому адресу.
      if (returning) {
        for (const element of document.querySelectorAll('main, main dialog[open], #catalog-search')) {
          element.inert = value;
        }
      }
      window.dispatchEvent(new Event(value ? 'pim-pending' : 'pim-ready'));
    }

    function cancel() {
      ++serial;
      if (pending) {
        htmx.trigger(document.body, 'htmx:abort');
        loading(false);
      }
    }

    function render(xhr, url, restoring) {
      const current = document.querySelector('main');
      const policy = xhr.getResponseHeader('Content-Security-Policy') || '';
      const token = policy.match(/(?:^|;\s*)script-src 'nonce-([\w-]+)'(?:;|$)/);
      if (xhr.status !== 200 || xhr.getResponseHeader('X-PIM-Scope') !== pimScope ||
          !token || !samePage(url)) {
        location.replace(url);
        return;
      }
      // <template> инертен. HTMX сам не выполняет скрипты. Инициализаторы
      // принимаем только с одноразовым nonce именно этого ответа Flask.
      const template = document.createElement('template');
      template.innerHTML = xhr.responseText;
      const main = template.content.firstElementChild;
      if (template.content.childElementCount !== 1 || main?.tagName !== 'MAIN' ||
          main.dataset.pimScope !== pimScope || main.dataset.pimView !== pimView) {
        location.replace(url);
        return;
      }
      const scripts = [];
      for (const script of main.querySelectorAll('script')) {
        if (!script.hasAttribute('src') && !script.type && script.nonce === token[1]) {
          scripts.push(script.textContent);
        }
        script.remove();
      }
      const active = document.activeElement;
      const focus = active.id;
      const range = typeof active.selectionStart === 'number' ? [active.selectionStart,active.selectionEnd] : null;
      document.dispatchEvent(new Event('pim:before-swap'));
      window.pimPage.abort();
      window.pimPage = new AbortController();
      window.pimPageSignal = window.pimPage.signal;
      // В историю попадает только URL. Содержимое карточек и их HTML
      // ни в localStorage, ни в sessionStorage не копируется.
      if (restoring) history.replaceState({pim:true}, '', url);
      else if (url.href !== location.href) history.pushState({pim:true}, '', url);
      if (pimView === 'catalog') {
        const field = document.querySelector('#catalog-search input[name=q]');
        if (field) field.value = field.defaultValue = url.searchParams.get('q') || '';
      }
      htmx.swap(current, main.outerHTML, {swapStyle:'outerHTML',swapDelay:0,settleDelay:0});
      for (const text of scripts) {
        const script = document.createElement('script');
        script.nonce = nonce;
        script.textContent = text;
        document.querySelector('main').append(script);
        script.remove();
      }
      const next = focus && document.getElementById(focus);
      if (next && range && next.setSelectionRange) {
        next.focus({preventScroll:true});
        next.setSelectionRange(...range);
      }
      if (!restoring) window.scrollTo(0,0);
      document.dispatchEvent(new Event('pim:after-swap'));
    }

    function visit(url, restoring=false) {
      cancel();
      const id = serial;
      returning = restoring;
      loading(true);
      htmx.ajax('GET', url.href, {
        source:document.body, target:'main',
        handler(_, {xhr}) {
          if (id !== serial) return;
          const dest = new URL(xhr.responseURL || url.href);
          if (dest.origin !== location.origin) return location.reload();
          render(xhr, dest, restoring);
        }
      }).catch(() => {
        if (id === serial) location.assign(url);
      }).finally(() => {
        if (id === serial) loading(false);
      });
    }

    document.addEventListener('click', event => {
      if (event.defaultPrevented || event.button !== 0 || event.metaKey ||
          event.ctrlKey || event.shiftKey || event.altKey) return;
      const link = event.target.closest('a[href]');
      if (!link || link.target || link.hasAttribute('download')) return;
      const url = new URL(link.href);
      const cardTab = pimView === 'card' && link.closest('.part') && url.searchParams.has('tab');
      if (!samePage(url) || !(cardTab || link.matches('a[data-pim-nav],nav[data-pim-nav] a'))) return;
      event.preventDefault();
      visit(url);
    });
    document.addEventListener('submit', event => {
      const form = event.target;
      const button = event.submitter;
      if (pending && form.method === 'post') cancel();
      if (event.defaultPrevented || !form.matches('form[data-pim-nav]') ||
          form.method !== 'get' || form.target || button?.hasAttribute('formtarget') ||
          button?.hasAttribute('formmethod')) return;
      const url = new URL(button?.formAction && button.hasAttribute('formaction') ? button.formAction : form.action);
      if (!samePage(url)) return;
      url.search = new URLSearchParams(new FormData(form, button));
      event.preventDefault();
      visit(url);
    });
    // Медленный ответ на прежний запрос не должен стереть новый ввод.
    document.addEventListener('input', event => {
      const choice = event.target.matches?.('.filters select[form="catalog-search"]');
      if (pending && !returning && (event.isTrusted || choice)) cancel();
    }, true);
    window.addEventListener('popstate', () => {
      const url = new URL(location.href);
      if (samePage(url)) visit(url, true);
    });
    window.addEventListener('pageshow', event => { if (event.persisted) location.reload(); });
  });
})();
