"""Локальная панель сотрудников PIM GS."""
import json
from hashlib import sha256
import re
import secrets
import sqlite3
import history
import breadcrumbs
import time
from contextlib import closing
from datetime import timedelta
from getpass import getpass
from pathlib import Path
from urllib.parse import urlencode

from argon2 import PasswordHasher
from argon2.exceptions import VerifyMismatchError
from flask import Flask, abort, flash, g, redirect, render_template, request, send_file, session
from werkzeug.serving import is_running_from_reloader
from ru import ArgumentParser

ROOT = Path(__file__).resolve().parents[1]
PASSWORD = PasswordHasher()
CATEGORIES = dict(air_spring='Баллоны', compressor='Компрессоры', strut='Стойки', valve_block='Блоки клапанов')
PAGES = {'seal-search': 'Поиск сальников', 'profiles': 'Профили', 'materials': 'Материалы'}
CATALOG_ACTIONS=('vehicle.read','cross.read','procurement.suppliers','article.spec',
                 'cross.oe','cross.propose','cross.approve','cross.reject')
ADMIN_RIGHTS = {
    'admin.access': 'Доступ к панели администратора',
    'users.read': 'Просматривать список сотрудников',
    'users.create': 'Создавать сотрудников без прав',
    'users.edit': 'Изменять имена сотрудников',
    'audit.read': 'Читать журнал доступа',
    'history.read': 'Видеть историю изменений всех разделов и категорий',
}
GROUPS = {
    'Администрирование': ADMIN_RIGHTS,
    'Каталог GS': {'catalog.read': 'Просматривать артикулы', 'vehicle.read': 'Искать по автомобилю',
                   'cross.read': 'Искать и просматривать номера OE и кроссы',
                   'procurement.suppliers': 'Искать коды из заказов, видеть поставщиков и заводские артикулы',
                   'catalog.export': 'Выгружать каталог в XLSX и получать выборку через API (JSON)',
                   **{'category.'+k: v for k,v in CATEGORIES.items()}},
    'Карточки GS': {'article.create':'Создавать артикулы','article.description':'Изменять название, категорию и комментарий GS',
                     'article.history':'Просматривать историю доступных артикулов',
                     'article.spec':'Редактировать технические характеристики',
                     'article.archive':'Архивировать и возвращать в черновики'},
    'Номера OE и кроссы': {'cross.oe':'Добавлять и изменять номера OE',
                           'cross.propose':'Предлагать и изменять кроссы',
                           'cross.approve':'Подтверждать кроссы','cross.reject':'Отклонять кроссы'},
    'Справочники': {'page.'+k: v for k,v in PAGES.items()},
}
PLANNED = {
    'Согласование карточек': {'article.approve':'Утверждение'},
    'Применяемость': {'vehicle.edit':'Изменение связей','vehicle.approve':'Утверждение связей'},
    'Конструкторский отдел': {'design.spec':'Изменение допусков','design.create':'Создание чертежей',
                            'design.download':'Скачивание оригиналов','design.approve':'Утверждение редакций'},
    'Заводы': {'factory.read':'Просмотр рецептур','factory.edit':'Ввод рецептур','factory.test':'Регистрация испытаний',
               'factory.approve':'Допуск смеси','factory.revoke':'Отзыв допуска'},
    'Закупки': {'procurement.prices':'Просмотр цен',
                'procurement.offer':'Запись предложений','procurement.order':'Создание заказа','procurement.approve':'Согласование заказа'},
    'Обмен': {'sync.import':'Импорт из 1С','sync.conflicts':'Разрешение конфликтов','sync.prepare':'Подготовка выпуска',
              'sync.publish':'Публикация на сайт','sync.rollback':'Откат выпуска'},
}
GROUPS.update(PLANNED)
RIGHTS = {k:v for group in GROUPS.values() for k,v in group.items()}
DEFAULT_ROLES=[('Каталогизатор',['catalog.read',*('category.'+k for k in CATEGORIES)]),
                              ('Конструктор',['page.'+k for k in PAGES])]
SCHEMA = """
CREATE TABLE roles(id INTEGER PRIMARY KEY, title TEXT UNIQUE, grants TEXT NOT NULL, rev INTEGER DEFAULT 1);
CREATE TABLE users(id INTEGER PRIMARY KEY, login TEXT UNIQUE NOT NULL, name TEXT NOT NULL,
 password TEXT NOT NULL, owner INTEGER DEFAULT 0, active INTEGER DEFAULT 1,
 role INTEGER REFERENCES roles, overrides TEXT DEFAULT '{}', reset INTEGER DEFAULT 1,
 nonce TEXT, rev INTEGER DEFAULT 1);
CREATE TABLE audit(id INTEGER PRIMARY KEY, stamp TEXT DEFAULT CURRENT_TIMESTAMP,
 actor TEXT, event TEXT, target TEXT, detail TEXT);
CREATE TABLE failures(stamp INTEGER, login TEXT);
PRAGMA user_version=1;
"""


def connect(path):
    db = sqlite3.connect(path.resolve().as_uri()+'?mode=rw',uri=True)
    db.row_factory = sqlite3.Row
    db.execute('PRAGMA foreign_keys=ON')
    return db


def initialize(path, login, password):
    if not re.fullmatch('[a-z0-9._-]{3,48}',login) or not 14 <= len(password) <= 128:
        raise ValueError('Логин — 3–48 символов a–z, 0–9, точка, дефис или подчёркивание. Пароль — 14–128 символов.')
    digest = PASSWORD.hash(password)
    path.touch(exist_ok=False)
    with closing(connect(path)) as db, db:
        db.executescript('BEGIN;\n'+SCHEMA)
        history.context(db,login,'Инициализация')
        history.install(db)
        db.execute('INSERT INTO users(login,name,password,owner,reset) VALUES(?,?,?,1,0)',(login,'Владелец',digest))
        db.execute("INSERT INTO audit(actor,event,target) VALUES(?,?,?)",(login,'Создан владелец',login))
        for title, grants in DEFAULT_ROLES:
            db.execute('INSERT INTO roles(title,grants) VALUES(?,?)',(title,json.dumps(grants)))


def effective(user):
    if user['owner']:
        return set(RIGHTS)
    result = set(json.loads(user['grants'] or '[]')) & RIGHTS.keys()
    for key, state in json.loads(user['overrides']).items():
        if state=='allow' and key in RIGHTS:
            result.add(key)
        else:
            result.discard(key)
    # Проверяем после личных исключений, чтобы запрет перекрывал всю группу.
    if 'admin.access' not in result:
        result.difference_update(ADMIN_RIGHTS)
    return result


USER = 'SELECT u.*,r.title,r.grants FROM users u LEFT JOIN roles r ON r.id=u.role '


def create_app(path=None,store_factory=None,*,dev=False):
    use_pg=path is None
    if use_pg:
        import pg_store
        store_factory=store_factory or pg_store.Store
    else:
        with closing(connect(path)) as db, db:
            db.execute('BEGIN IMMEDIATE')
            history.install(db)
    app = Flask(__name__,static_folder=None)
    app.config.update(SECRET_KEY=secrets.token_bytes(32), SESSION_COOKIE_NAME='gs_access',
                      SESSION_COOKIE_SAMESITE='Lax', SESSION_COOKIE_HTTPONLY=True,
                      PERMANENT_SESSION_LIFETIME=timedelta(hours=8), MAX_CONTENT_LENGTH=65536,
                      TRUSTED_HOSTS=['127.0.0.1','localhost'])
    if dev:
        import dev_reload
        dev_reload.install(app)
    dummy = PASSWORD.hash(secrets.token_urlsafe(24))

    def one(sql,*args):
        return g.db.execute(sql,args).fetchone()

    def identify(actor):
        if use_pg:
            g.db.context(actor,request.path)
        else:
            history.context(g.db,actor,request.path)

    def log(event,target,detail=''):
        g.db.execute('INSERT INTO audit(actor,event,target,detail) VALUES(?,?,?,?)',
                     (g.user['login'],event,target,detail))

    def require(key):
        if key not in g.allowed:
            abort(403)

    def owner():
        if not g.user['owner']:
            abort(403)

    def page(view,**values):
        if view in ('card','crosses','catalog','factories','procurement_demo'):
            g.script_nonce=secrets.token_urlsafe(24)
        csrf=session.setdefault('csrf',secrets.token_urlsafe())
        # Подменяем только рабочую область одного экрана с тем же сеансом и правами.
        if (request.method=='GET' and request.endpoint in ('catalog','card','factories','cross_workflow','procurement_demo')
                and view in ('card','catalog','factories','crosses','procurement_demo') and g.get('user')):
            scope=[csrf,g.user['id'],sorted(g.allowed),view,bool(values.get('workspace'))]
            g.pim_scope=sha256(json.dumps(scope).encode()).hexdigest()
            g.pim_fragment=request.headers.get('HX-Request')=='true'
        return render_template('admin.html',view=view,groups=GROUPS,planned=PLANNED,rights=RIGHTS,use_pg=use_pg,
                               trail=breadcrumbs.trail(view,values),
                               pages=PAGES,csrf=csrf,procurement_demo_enabled=dev,**values)

    @app.get('/static/pim/<asset>')
    def pim_script(asset):
        scripts={'htmx-2.0.11.min.js':'vendor/htmx-2.0.11.min.js',
                 'alpine-csp-3.17.6.min.js':'vendor/alpine-csp-3.17.6.min.js',
                 'navigation.js':'navigation.js'}
        if asset not in scripts:
            abort(404)
        return send_file(ROOT/'app/static'/scripts[asset],mimetype='text/javascript')

    @app.get('/static/favicon.ico')
    def pim_icon():
        return send_file(ROOT/'app/static/favicon.ico',mimetype='image/x-icon')

    @app.before_request
    def before():
        if request.endpoint in (None,'dev_revision','pim_icon','pim_script'):
            return
        # Предпросмотр файла и выбор позиций не пишут в БД. Для остальных форм
        # сохраняем лимит 64 КБ и блокировку перед проверкой прав на запись.
        picking=request.endpoint in ('cross_file','cross_selection')
        if picking:
            request.max_content_length=2*1024*1024+65536 if request.endpoint=='cross_file' else 500000
        if request.endpoint=='catalog_upload':
            request.max_content_length=2*1024*1024+65536
            request.max_form_memory_size=2*1024*1024
        if request.endpoint=='create_job':
            request.max_content_length=500000
        if request.method=='POST':
            if not session.get('csrf') or request.form.get('csrf')!=session['csrf']:
                abort(403)
        g.db=store_factory() if use_pg else connect(path)
        if request.method=='POST' and not picking:
            # Для пилота сериализуем запись до проверки сеанса и версии записи.
            g.db.execute('SELECT pg_advisory_xact_lock(706702)' if use_pg else 'BEGIN IMMEDIATE')
        g.user=one(USER+'WHERE u.id=? AND u.active=1 AND u.nonce=?',session.get('uid'),session.get('nonce'))
        g.allowed=effective(g.user) if g.user else set()
        # Учитываем состояние реестра и при перезапуске дочернего процесса --dev.
        if use_pg and g.allowed:
            registered=set(CATALOG_ACTIONS)|{'catalog.read','catalog.export','article.description',
                        'article.create','article.archive','article.history',*('category.'+k for k in CATEGORIES)}
            enabled=g.db.execute('SELECT code FROM permissions WHERE enabled AND code=ANY(?)',
                                 (sorted(registered),))
            g.allowed.difference_update(registered-{r['code'] for r in enabled})
        g.categories=[k for k in CATEGORIES if 'category.'+k in g.allowed]
        if request.method=='POST' and not picking:
            actor=g.user['login'] if g.user and request.endpoint!='login' else 'Без авторизации'
            identify(actor)
        if request.endpoint=='login':
            return
        if not g.user:
            return redirect('/login')
        if g.user['reset'] and request.endpoint not in ('password','logout'):
            return redirect('/password')

    @app.after_request
    def finish(response):
        if 'db' in g and response.status_code<400:
            g.db.commit()
        response.headers['Cache-Control']='no-store'
        if 'pim_scope' in g:
            response.vary.add('HX-Request')
            if g.pim_fragment and response.status_code==200:
                response.headers['X-PIM-Scope']=g.pim_scope
        response.headers['X-Content-Type-Options']='nosniff'
        response.headers['Referrer-Policy']='no-referrer'
        policy="default-src 'none'; style-src 'unsafe-inline'; frame-ancestors 'none'; base-uri 'none'; form-action 'self'"
        if request.endpoint=='library':
            policy+="; sandbox allow-scripts; script-src 'unsafe-inline'; img-src data:"
        else:
            policy+="; img-src 'self'"
            if request.endpoint in ('card','cross_workflow'):
                policy+=" data:"
            if 'script_nonce' in g:
                policy+=f"; script-src 'nonce-{g.script_nonce}'; connect-src 'self'"
        response.headers['Content-Security-Policy']=policy
        return response

    @app.teardown_request
    def close(error):
        if 'db' in g:
            g.db.close()

    @app.errorhandler(413)
    def too_large(error):
        message='Размер файла не должен превышать 2 МБ.' if request.endpoint=='cross_file' else 'Слишком большой объём данных.'
        return page('error',message=message),413

    @app.errorhandler(400)
    @app.errorhandler(403)
    @app.errorhandler(404)
    @app.errorhandler(409)
    def denied(error):
        return page('error',message={400:'Проверьте заполнение полей.',403:'Доступ запрещён или сеанс истёк.',
                    404:'Запись не найдена.',409:'Запись изменилась или такое имя уже занято. Обновите страницу.'}[error.code]),error.code

    if use_pg:
        from psycopg.errors import UndefinedTable, UndefinedColumn, InsufficientPrivilege

        @app.errorhandler(UndefinedTable)
        @app.errorhandler(UndefinedColumn)
        @app.errorhandler(InsufficientPrivilege)
        @app.errorhandler(503)
        def schema_unavailable(error):
            return page('error',message='Данные недоступны. Проверьте установку и права PostgreSQL.'),503

    def authenticate(digest):
        try:
            return PASSWORD.verify(digest,request.form.get('password','')[:129])
        except VerifyMismatchError:
            return False

    @app.route('/login',methods=['GET','POST'])
    def login():
        if request.method=='GET':
            return page('login')
        name=request.form['login'].strip().lower()[:49]
        now=int(time.time())
        g.db.execute('DELETE FROM failures WHERE stamp<?',(now-600,))
        if one('SELECT count(*) AS total FROM failures WHERE login=?',name)['total']>=6 or one('SELECT count(*) AS total FROM failures')['total']>=50:
            return page('login',message='Слишком много попыток. Повторите через 10 минут.'),429
        user=one('SELECT * FROM users WHERE login=?',name)
        if not authenticate(user['password'] if user else dummy) or not user or not user['active']:
            g.db.execute('INSERT INTO failures(stamp,login) VALUES(?,?)',(now,name))
            g.db.commit()
            return page('login',message='Неверный логин или пароль, либо доступ закрыт.'),401
        identify(user['login'])
        g.db.execute('DELETE FROM failures WHERE login=?',(name,))
        session.clear()
        session.permanent=True
        session.update(uid=user['id'],nonce=secrets.token_urlsafe())
        g.db.execute('UPDATE users SET nonce=? WHERE id=?',(session['nonce'],user['id']))
        g.user=user
        log('Вход',name)
        return redirect('/password' if user['reset'] else '/')

    @app.post('/logout')
    def logout():
        g.db.execute('UPDATE users SET nonce=NULL WHERE id=?',(g.user['id'],))
        log('Выход',g.user['login'])
        session.clear()
        return redirect('/login')

    @app.route('/password',methods=['GET','POST'])
    def password():
        if request.method=='POST':
            new=request.form['new']
            if not authenticate(g.user['password']) or not 14<=len(new)<=128 or new!=request.form['repeat'] or new==request.form['password']:
                return page('password',message='Проверьте текущий пароль и повтор нового. Нужен другой пароль длиной 14–128 символов.'),400
            g.db.execute('UPDATE users SET password=?,reset=0,nonce=NULL,rev=rev+1 WHERE id=?',
                         (PASSWORD.hash(new),g.user['id']))
            log('Смена пароля',g.user['login'])
            session.clear()
            return redirect('/login')
        return page('password')

    @app.get('/')
    def home():
        if use_pg and 'catalog.read' in g.allowed and g.categories:
            return redirect('/catalog')
        if 'users.read' in g.allowed:
            return redirect('/users')
        return page('home')

    @app.get('/references')
    def references():
        return page('home')

    @app.get('/users')
    def users():
        require('users.read')
        return page('users',people=g.db.execute('SELECT u.id,login,name,active,owner,reset,title FROM users u LEFT JOIN roles r ON r.id=u.role ORDER BY owner DESC,login').fetchall())

    def text_field(key):
        value=request.form[key].strip()
        if not 1<=len(value)<=80:
            abort(400)
        return value

    def temporary():
        value=request.form['temporary']
        if not 14<=len(value)<=128:
            abort(400)
        return PASSWORD.hash(value)

    @app.route('/new',methods=['GET','POST'])
    def new():
        require('users.create')
        if request.method=='GET':
            return page('new')
        name=text_field('login').lower()
        if not re.fullmatch('[a-z0-9._-]{3,48}',name):
            abort(400)
        if one('SELECT id FROM users WHERE login=?',name):
            abort(409)
        uid=g.db.execute('INSERT INTO users(login,name,password) VALUES(?,?,?) RETURNING id',
                         (name,text_field('name'),temporary())).fetchone()['id']
        log('Создана учётная запись',name)
        flash('Учётная запись создана без прав. При входе потребуется новый пароль.')
        return redirect('/user/'+str(uid) if g.user['owner'] else '/')

    def check_rev(row):
        if request.form.get('rev')!=str(row['rev']):
            abort(409)

    def summarize(keys):
        keys=set(keys)
        return ', '.join(group+' / '+name for group,items in GROUPS.items()
                         for key,name in items.items() if key in keys) or 'нет'

    @app.route('/user/<int:uid>',methods=['GET','POST'])
    def edit(uid):
        require('users.read')
        user=one(USER+'WHERE u.id=?',uid)
        if not user:
            abort(404)
        if user['owner']:
            abort(403)
        if request.method=='GET':
            if not g.user['owner']:
                require('users.edit')
                return page('rename',person=user)
            return page('edit',person=user,roles=g.db.execute('SELECT * FROM roles ORDER BY title').fetchall(),
                        overrides=json.loads(user['overrides']),base=json.loads(user['grants'] or '[]'),actual=effective(user))
        check_rev(user)
        action=request.form['action']
        detail=''
        if action=='name':
            require('users.edit')
            value=text_field('name')
            g.db.execute('UPDATE users SET name=?,rev=rev+1 WHERE id=?',(value,uid))
            event='Изменено имя'
        else:
            owner()
            if action=='access':
                role=request.form['role']
                if role and (not re.fullmatch('[0-9]{1,18}',role) or not one('SELECT id FROM roles WHERE id=?',role)):
                    abort(400)
                overrides={k:request.form[k] for k in RIGHTS if request.form[k]!='inherit'}
                if set(overrides.values())-{'allow','deny'}:
                    abort(400)
                g.db.execute('UPDATE users SET role=?,overrides=?,nonce=NULL,rev=rev+1 WHERE id=?',
                             (role or None,json.dumps(overrides),uid))
                changed=one(USER+'WHERE u.id=?',uid)
                old=json.loads(user['overrides'])
                detail=' · '.join([
                    (user['title'] or 'Без роли')+' → '+(changed['title'] or 'Без роли'),
                    'Добавлены: '+summarize(effective(changed)-effective(user)),
                    'Сняты: '+summarize(effective(user)-effective(changed)),
                    *[label+summarize(k for k in RIGHTS if old.get(k)!=overrides.get(k) and overrides.get(k)==value)
                      for value,label in [('allow','Явно разрешено: '),('deny','Явно запрещено: '),(None,'По роли: ')]]
                ])
                event='Изменены права'
            elif action=='reset':
                g.db.execute('UPDATE users SET password=?,reset=1,nonce=NULL,rev=rev+1 WHERE id=?',(temporary(),uid))
                event='Выдан временный пароль'
            elif action=='toggle':
                g.db.execute('UPDATE users SET active=1-active,nonce=NULL,rev=rev+1 WHERE id=?',(uid,))
                event='Доступ закрыт' if user['active'] else 'Доступ открыт'
            else:
                abort(400)
        log(event,user['login'],detail)
        flash('Изменения сохранены.')
        return redirect(request.path)

    @app.route('/roles',methods=['GET','POST'])
    @app.route('/roles/<int:rid>',methods=['GET','POST'])
    def roles(rid=None):
        owner()
        role=one('SELECT * FROM roles WHERE id=?',rid) if rid else None
        if rid is not None and not role:
            abort(404)
        if request.method=='GET':
            return page('roles',roles=g.db.execute('SELECT r.*,count(u.id) AS members FROM roles r LEFT JOIN users u ON u.role=r.id GROUP BY r.id ORDER BY title').fetchall(),
                        role=role,base=json.loads(role['grants']) if role else [])
        title=text_field('title')
        if one('SELECT id FROM roles WHERE title=? AND id<>?',title,rid or 0):
            abort(409)
        grants=set(request.form.getlist('grant'))
        if grants-RIGHTS.keys():
            abort(400)
        data=json.dumps(sorted(grants))
        if role:
            check_rev(role)
            g.db.execute('UPDATE roles SET title=?,grants=?,rev=rev+1 WHERE id=?',(title,data,rid))
            g.db.execute('UPDATE users SET nonce=NULL,rev=rev+1 WHERE role=?',(rid,))
        else:
            rid=g.db.execute('INSERT INTO roles(title,grants) VALUES(?,?) RETURNING id',(title,data)).fetchone()['id']
        log('Изменена роль' if role else 'Создана роль',title,summarize(grants))
        flash('Роль сохранена.')
        return redirect('/roles/'+str(rid))

    @app.get('/audit')
    def audit():
        require('audit.read')
        return page('audit',events=g.db.execute('SELECT * FROM audit ORDER BY id DESC LIMIT 200').fetchall())

    @app.get('/history')
    def changes():
        require('history.read')
        filters=request.args.to_dict()
        area=filters.get('area','')
        if area and area not in history.SOURCES:
            abort(400)
        events=[]
        missing=[]
        locations=[('legacy' if use_pg else 'pim',ROOT/'data/pim.sqlite3'),('range',ROOT/'data/range.sqlite3')]
        if use_pg:
            # В перенесённых исходных снимках журналов ещё не было.
            locations=[]
            try:
                events.extend(pg_store.events(g.db,filters))
            except (ValueError,OverflowError):
                abort(400)
        else:
            locations.append(('access',path))
        for origin,location in locations:
            if area and area!=origin:
                continue
            try:
                with closing(sqlite3.connect(location.resolve().as_uri()+'?mode=ro',uri=True)) as db:
                    db.row_factory=sqlite3.Row
                    events.extend(history.search(db,filters,origin))
            except sqlite3.OperationalError:
                missing.append(history.SOURCES[origin])
            except (ValueError,OverflowError):
                abort(400)
        rows,cursor=history.combine(events)
        more=urlencode(dict(filters,before=cursor)) if cursor else None
        return page('history',rows=rows,more=more,filters=filters,missing=missing,
                    journal=history,format_value=history_value)

    def history_value(key,value):
        if value is None:
            return '—'
        if key in ('grants','overrides'):
            settings=json.loads(value)
            if isinstance(settings,list):
                return summarize(settings)
            return ' · '.join(label+summarize(k for k in settings if settings[k]==state)
                              for state,label in [('allow','Разрешено: '),('deny','Запрещено: ')])
        if key in ('owner','active','reset'):
            return 'Да' if value else 'Нет'
        return value

    @app.get('/<name>.html')
    def library(name):
        if name not in PAGES:
            abort(404)
        require('page.'+name)
        if use_pg:
            import pg_library
            return pg_library.load(g.db,name,g.allowed)
        return send_file(ROOT/'reports'/(name+'.html'),conditional=False)

    @app.get('/catalog/brands/<make>.png')
    def car_logo(make):
        require('catalog.read')
        require('vehicle.read')
        if not g.categories:
            abort(403)
        name={'FORD USA':'ford','LIXIANG':'li-auto','VW':'volkswagen'}.get(make,make.lower().replace(' ','-'))
        if not re.fullmatch('[a-z0-9-]{1,40}',name):
            abort(404)
        path=ROOT/'app/static/brands'/(name+'.png')
        if not path.is_file():
            abort(404)
        return send_file(path,mimetype='image/png')

    @app.get('/catalog')
    @app.get('/catalog.json',endpoint='catalog_api')
    @app.get('/catalog/vehicle-options',endpoint='vehicle_options')
    def catalog():
        from catalogue import listing, vehicle_options
        require('catalog.read')
        as_json=request.endpoint=='catalog_api'
        if as_json:
            require('catalog.export')
        if not g.categories:
            abort(403)
        pilot=ROOT/'data/pim.sqlite3'
        if request.endpoint=='vehicle_options':
            require('vehicle.read')
            return vehicle_options(pilot,use_pg=use_pg)
        return listing(page,as_json,CATEGORIES,pilot,use_pg=use_pg)

    from catalogue import register
    register(app,page,require,check_rev,CATEGORIES,ROOT/'data/pim.sqlite3',use_pg=use_pg)
    import factories
    factories.register(app,page,require,CATEGORIES,ROOT/'data/pim.sqlite3',use_pg=use_pg)
    if dev:
        import procurement_demo
        procurement_demo.register(app,page,require)
    if use_pg:
        import catalog_export, catalog_upload, data_jobs
        catalog_export.register(app,require,CATEGORIES)
        catalog_upload.register(app,page,require)
        data_jobs.register(app,require)

        @app.get('/data/exchange')
        def exchange():
            require('catalog.read')
            if not g.categories or g.allowed.isdisjoint({'catalog.export','article.description'}):
                abort(403)
            return page('exchange',export_categories={k:CATEGORIES[k] for k in g.categories})
    return app


def check_setup():
    from pg_store import Store
    with closing(Store()) as db:
        registry={r['code']:r['enabled'] for r in db.execute('SELECT code,enabled FROM permissions')}
        if set(registry)!=set(RIGHTS):
            raise SystemExit('Проверьте версию справочника прав PostgreSQL')
        if not all(registry[code] for code in CATALOG_ACTIONS):
            raise SystemExit('Обновите справочник прав каталога по инструкции docs/POSTGRES.md')
        if not db.execute("""SELECT 1 WHERE to_regclass('catalog.article_number') IS NOT NULL
                         AND to_regclass('catalog.spec_template') IS NOT NULL
                         AND to_regclass('catalog.spec_observation') IS NOT NULL
                         AND to_regclass('catalog.article_spec') IS NOT NULL
                         AND to_regclass('catalog.cross_task') IS NOT NULL
                         AND to_regclass('catalog.cross_progress') IS NOT NULL
                         AND to_regclass('catalog.data_job') IS NOT NULL
                         AND to_regclass('catalog.data_job_item') IS NOT NULL
                         AND to_regclass('catalog.factory_book') IS NOT NULL
                         AND to_regclass('catalog.factory_row') IS NOT NULL
                         AND to_regclass('audit.export_number_changes') IS NOT NULL
                         AND to_regclass('catalog.reference_photo') IS NOT NULL
                         AND to_regclass('catalog.library_page') IS NOT NULL
                         AND to_regclass('reference.article') IS NOT NULL
                         AND to_regclass('reference.current_claim') IS NOT NULL
                         AND to_regclass('reference.vehicle') IS NOT NULL
                         AND EXISTS (SELECT 1 FROM pg_attribute WHERE attrelid='catalog.article'::regclass
                                     AND attname='card_comment' AND NOT attisdropped)""").fetchone():
            raise SystemExit('Обновите схему каталога по инструкции docs/POSTGRES.md')
        if not db.execute('SELECT 1 FROM users WHERE owner=1').fetchone():
            print('Первый запуск. Создайте владельца PIM.')
            login=input('Логин владельца: ').strip().lower()
            password=getpass('Пароль (14–128 символов): ')
            if not re.fullmatch('[a-z0-9._-]{3,48}',login) or not 14<=len(password)<=128 or password!=getpass('Повторите пароль: '):
                raise SystemExit('Проверьте логин и пароль. Повторите запуск.')
            db.context(login,'Первый запуск')
            db.execute('SELECT accounts.first_owner(?,?)',(login,PASSWORD.hash(password)))
            db.commit()


def run(*,dev=False):
    if not (dev and is_running_from_reloader()):
        check_setup()
    app=create_app(dev=dev)
    if dev:
        import dev_reload
        dev_reload.serve(app)
    else:
        app.run(host='127.0.0.1',port=5050,debug=False)


if __name__=='__main__':
    run()
