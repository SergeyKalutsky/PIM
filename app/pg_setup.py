"""Перенос пользователей и прав из пилота. Сеансы при переносе закрываются."""
import json
import os
import sqlite3
from contextlib import closing
from pathlib import Path

import admin

ROOT=Path(__file__).resolve().parents[1]
TABLES={
    'roles':'id,title,grants,rev',
    'users':'id,login,name,password,owner,active,role,overrides,reset,rev',
    'audit':'id,stamp,actor,event,target,detail',
    'failures':'stamp,login',
    'change_log':'id,stamp,actor,source,batch,entity,action,record_key,changes'
}


CATALOG_ACTIONS=admin.CATALOG_ACTIONS
NEW_ACTIONS={'article.create','article.archive','article.description','article.history','admin.access',*CATALOG_ACTIONS}


def read_access(path):
    if not path.exists():
        return None
    with closing(sqlite3.connect(path.resolve().as_uri()+'?mode=ro',uri=True)) as db:
        db.execute('BEGIN')
        if db.execute('PRAGMA user_version').fetchone()[0]!=1 or db.execute('PRAGMA foreign_key_check').fetchone():
            raise ValueError('Проверьте версию и связи в базе доступа')
        tables={r[0] for r in db.execute("SELECT name FROM sqlite_schema WHERE type='table'")}
        data={t:db.execute(f'SELECT {cols} FROM {t}').fetchall() for t,cols in TABLES.items()
              if t!='change_log' or t in tables}
        if sum(r[4] for r in data['users'])!=1:
            raise ValueError('Нужен один владелец')
        for role in data['roles']:
            if set(json.loads(role[2])) & NEW_ACTIONS:
                raise ValueError('Пересмотрите новые разрешения в роли № '+str(role[0]))
            if set(json.loads(role[2]))-admin.RIGHTS.keys():
                raise ValueError('Неизвестные права роли')
        for user in data['users']:
            overrides=json.loads(user[7])
            if any(overrides.get(k)=='allow' for k in NEW_ACTIONS):
                raise ValueError('Пересмотрите отложенные разрешения сотрудника № '+str(user[0]))
            if overrides.keys()-admin.RIGHTS.keys() or set(overrides.values())-{'allow','deny'}:
                raise ValueError('Неизвестные личные права')
        return data


def populate(db,data,*,temporary=False):
    if data is None:
        for title,keys in admin.DEFAULT_ROLES:
            db.execute('INSERT INTO accounts.roles(title,grants) VALUES(%s,%s)',(title,json.dumps(keys)))
        return
    for table,rows in data.items():
        dest='audit.access_archive' if table=='change_log' else 'accounts.'+table
        if temporary:
            target='pg_temp.'+dest.split('.')[1]
            db.execute(f'CREATE TEMP TABLE {target} (LIKE {dest} INCLUDING ALL) ON COMMIT DROP')
            dest=target
        columns=TABLES[table]
        params=','.join(['%s']*len(columns.split(',')))
        with db.cursor() as cur:
            cur.executemany(f'INSERT INTO {dest}({columns}) VALUES({params})',rows)
        if db.execute(f'SELECT count(*) AS n FROM {dest}').fetchone()['n']!=len(rows):
            raise ValueError('Количество записей не совпало в '+dest)
        if table in ('users','roles','audit') and rows:
            db.execute(f"SELECT setval(pg_get_serial_sequence('{dest}','id'),max(id)) FROM {dest}")


def update_admin_rights(db):
    db.execute('SELECT pg_advisory_xact_lock(706702)')
    existing={r['code'] for r in db.execute('SELECT code FROM accounts.permissions')}
    if existing | {'admin.access','article.history'} != set(admin.RIGHTS):
        raise ValueError('Проверьте версию справочника прав PostgreSQL')
    if 'article.history' not in existing and assigned(db,'article.history'):
        raise ValueError('Пересмотрите отложенные разрешения article.history у сотрудников и ролей')
    db.execute("SELECT set_config('pim.actor','Обновление PIM',true)")
    query=(ROOT/'database/postgres/004_admin_access.sql').read_text(encoding='utf-8-sig')
    for code,label in admin.ADMIN_RIGHTS.items():
        db.execute(query,(code,label))
    # Новое право доступно для назначения, роли и личные исключения не меняем.
    # При повторном запуске сохраняем явное отключение в реестре.
    db.execute("""INSERT INTO accounts.permissions AS p(code,section,label,enabled)
                  VALUES (%s,%s,%s,true)
                  ON CONFLICT (code) DO UPDATE SET section=excluded.section,label=excluded.label
                  WHERE (p.section,p.label) IS DISTINCT FROM (excluded.section,excluded.label)""",
               ('article.history','Карточки GS',admin.RIGHTS['article.history']))


def assigned(db,code):
    return db.execute("""
        SELECT 1 FROM accounts.roles WHERE jsonb_exists(grants::jsonb,%s)
        UNION ALL SELECT 1 FROM accounts.users WHERE jsonb_extract_path_text(overrides::jsonb,%s)='allow'
        LIMIT 1""",(code,code)).fetchone() is not None


def update_catalog_rights(db):
    # Не превращаем старую настройку «В планах» в фактический доступ без проверки.
    db.execute('SELECT pg_advisory_xact_lock(706702)')
    for code in CATALOG_ACTIONS:
        permission=db.execute("SELECT enabled FROM accounts.permissions WHERE code=%s",(code,)).fetchone()
        if not permission:
            raise ValueError('Не найдено право '+code)
        if not permission['enabled'] and assigned(db,code):
            raise ValueError('Пересмотрите отложенные разрешения '+code+' у сотрудников и ролей')
    db.execute("SELECT set_config('pim.actor','Обновление PIM',true)")
    for code in CATALOG_ACTIONS:
        section=next(title for title,actions in admin.GROUPS.items() if code in actions)
        label=admin.GROUPS[section][code]
        db.execute("""UPDATE accounts.permissions SET section=%s,label=%s,enabled=true
                      WHERE code=%s AND (section,label,enabled) IS DISTINCT FROM (%s,%s,true)""",
                   (section,label,code,section,label))
    # Новые действия используют существующие права. Решение об их отключении сохраняем.
    for code in ('article.description','catalog.export'):
        label=admin.RIGHTS[code]
        db.execute("""UPDATE accounts.permissions SET label=%s
                      WHERE code=%s AND label IS DISTINCT FROM %s""",(label,code,label))


def install_card_comment(db):
    """Расширение схемы 005 без изменения карточек и ранее записанной истории."""
    if db.autocommit:
        raise ValueError('Для обновления карточки требуется транзакция')
    db.execute('SELECT pg_advisory_xact_lock(706702)')
    schema=ROOT/'database/postgres'
    def state():
        return db.execute("""
            SELECT p.prosrc, a.atttypid='text'::regtype AND NOT a.attnotnull AS valid_type,
                   a.attnum, co.convalidated, pg_get_expr(co.conbin,co.conrelid) AS length_check,
                   has_column_privilege('gs_pim_app',t.tgrelid,a.attnum,'INSERT') AND
                   has_column_privilege('gs_pim_app',t.tgrelid,a.attnum,'UPDATE') AS writable
            FROM pg_trigger t JOIN pg_proc p ON p.oid=t.tgfoid
            LEFT JOIN pg_attribute a ON a.attrelid=t.tgrelid AND a.attname='card_comment' AND NOT a.attisdropped
            LEFT JOIN pg_constraint co ON co.conrelid=t.tgrelid AND co.conname='card_comment_length'
                  AND co.conkey=ARRAY[a.attnum] AND co.contype='c'
            WHERE t.tgrelid='catalog.article'::regclass AND t.tgname='record_article'
              AND t.tgfoid='audit.catalog_write()'::regprocedure AND t.tgenabled IN ('O','A')
              -- Построчный AFTER INSERT OR UPDATE OR DELETE без условий и отбора столбцов.
              AND t.tgtype=29 AND t.tgqual IS NULL AND t.tgattr::text=''
              AND to_regclass('catalog.article_spec') IS NOT NULL""").fetchone()

    version=state()
    if not version:
        raise ValueError('Требуются схема 005 и работающий журнал карточек')
    migration=(schema/'006_card_comment.sql').read_text(encoding='utf-8-sig')
    if version['attnum'] is None:
        # Не заменяем вручную изменённую функцию аудита.
        original=(schema/'001_catalog.sql').read_text(encoding='utf-8-sig')
        if version['prosrc'].strip()!=original.split('FUNCTION audit.catalog_write()',1)[1].split('$$')[1].strip():
            raise ValueError('Перед обновлением сверьте функцию аудита карточек со схемой 001')
        db.execute(migration)
        version=state()
    if not (version and version['valid_type'] and version['convalidated'] and version['writable']
            and version['length_check']=='((char_length(card_comment) >= 1) AND (char_length(card_comment) <= 1000))'
            and version['prosrc'].strip()==migration.split('$$')[1].strip()):
        raise ValueError('Проверьте поле комментария, его ограничение, права и аудит по схеме 006')


def install_catalog(db):
    import pg_cross_tasks, pg_cross_progress
    import pg_photos, pg_reference, pg_library, pg_data_jobs, pg_factory_books, catalog_export
    from pg_article_details import migrate
    migrate(db,ROOT/'data/pim.sqlite3')
    install_card_comment(db)
    pg_cross_tasks.install(db)
    pg_cross_progress.install(db)
    pg_reference.install(db)
    pg_photos.install(db)
    pg_library.install(db)
    pg_factory_books.install(db)
    pg_data_jobs.install(db)
    catalog_export.install(db)


def install(path):
    from psycopg import sql
    from pg_store import connection

    with connection('postgres') as db:
        db.execute('SELECT pg_advisory_xact_lock(706701)')
        db.execute('SELECT pg_advisory_xact_lock(706702)')
        if db.execute("SELECT to_regclass('accounts.users') AS ready").fetchone()['ready']:
            update_admin_rights(db)
            update_catalog_rights(db)
            install_catalog(db)
            print('Права, каталог, задачи и справочники проверены. Пользователи и роли сохранены.')
            return
        data=read_access(path)
        key=os.environ['PIM_DB_PASSWORD'].encode('ascii')
        encrypted=db.pgconn.encrypt_password(key,b'gs_pim_app',b'scram-sha-256').decode()
        db.execute(sql.SQL('CREATE ROLE gs_pim_app LOGIN PASSWORD {}').format(sql.Literal(encrypted)))
        db.execute((ROOT/'database/postgres/003_accounts.sql').read_text(encoding='utf-8-sig'))
        db.execute("SELECT set_config('pim.actor','Установка PIM',true)")
        for section,actions in admin.GROUPS.items():
            for code,label in actions.items():
                db.execute('INSERT INTO accounts.permissions VALUES(%s,%s,%s,%s)',
                           (code,section,label,section not in admin.PLANNED))
        populate(db,data)
        install_catalog(db)
        if data is None:
            print('Исходной базы учётных записей нет. Установлены начальные роли.')
        else:
            print('Перенесено пользователей',len(data['users']))


if __name__=='__main__':
    install(ROOT/'data/access.sqlite3')

