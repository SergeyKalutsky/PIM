# Локальные библиотеки интерфейса

Браузер загружает сборки с сервера панели. Для работы не нужны npm, CDN или сетевой доступ к сторонним сайтам. Версии закреплены в именах файлов, списке разрешённых ресурсов в `app/admin.py` и шаблоне `admin.html`.

| Пакет npm | Файл из архива | Лицензия | SHA-256 файла JS |
|---|---|---|---|
| [htmx.org 2.0.11](https://registry.npmjs.org/htmx.org/2.0.11) | `dist/htmx.min.js` | [0BSD](htmx-2.0.11.LICENSE.txt) | `d6fdc75f204e6bdefa99b69bf1e6d4ac69b8a364f77929f45c13476b4000f717` |
| [@alpinejs/csp 3.17.6](https://registry.npmjs.org/@alpinejs%2fcsp/3.17.6) | `dist/cdn.min.js` | [MIT](alpine-csp-3.17.6.LICENSE.txt) | `4f1fac7f289fcd8ef4d00f8d0d99a002afe0bcc98c8807bc585b0992bf7fc892` |

Перед извлечением сверили SHA-512 архивов npm с `dist.integrity`. Лицензия HTMX взята из архива, [лицензия Alpine](https://github.com/alpinejs/alpine/blob/v3.17.6/LICENSE.md) из той же версии проекта. При обновлении используйте [сборку Alpine для CSP](https://alpinejs.dev/advanced/csp) и проверьте [настройки HTMX](https://htmx.org/docs/#config). Выполните `python -B -m unittest -q tests.test_partial_navigation`. Для проверки в Edge нужны Playwright и переменная среды `PIM_EDGE_TEST=1`.
