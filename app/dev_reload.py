"""Автоматическое обновление локальной панели только при запуске с --dev."""
import os
from pathlib import Path
import secrets

from flask import g, request
from werkzeug.serving import WSGIRequestHandler, is_running_from_reloader


REVISION_PATH = '/_dev/revision'


class DevRequestHandler(WSGIRequestHandler):
    def log_request(self, code='-', size='-'):
        # Успешные фоновые проверки не должны вытеснять сообщения приложения.
        if str(code) == '200' and self.path == REVISION_PATH:
            return
        super().log_request(code, size)


def install(app):
    app.config['TEMPLATES_AUTO_RELOAD'] = True
    templates = Path(app.root_path) / app.template_folder
    generation = secrets.token_hex(12)

    def revision():
        # Новый процесс меняет поколение. Для правок вёрстки достаточно перечитать шаблон.
        files = []
        for path in sorted(templates.rglob('*')):
            if path.suffix not in ('.html', '.css', '.js'):
                continue
            try:
                info = path.stat()
            except FileNotFoundError:
                continue
            files.append((path, info.st_mtime_ns, info.st_size))
        return f'{generation}-{hash(tuple(files))}'

    @app.get(REVISION_PATH)
    def dev_revision():
        return {'revision': revision()}

    @app.context_processor
    def dev_context():
        # Страницы, отданные в ответ на POST, нельзя перезагружать автоматически.
        if request.method != 'GET':
            return {}
        g.script_nonce = secrets.token_urlsafe(24)
        return {'dev_revision': revision()}


def serve(app, port=5050):
    # Ключ живёт только в пределах одного запуска. При смене дочернего процесса
    # остаются действительными подпись сеанса и токены уже открытых форм.
    name = 'GS_PIM_DEV_SESSION_KEY'
    if is_running_from_reloader():
        app.secret_key = bytes.fromhex(os.environ.pop(name))
    else:
        os.environ[name] = app.secret_key.hex()
        print('Режим разработки. Автообновление панели включено.', flush=True)
    app.run(host='127.0.0.1', port=port, debug=False, use_debugger=False, request_handler=DevRequestHandler,
            use_reloader=True, reloader_type='stat', load_dotenv=False)
