"""Перенос категорий и артикулов GS в локальную базу gs_pim. Повторный запуск только сверяет строки."""
from contextlib import closing
import json
import os
from pathlib import Path
import sqlite3
import subprocess

from ru import ArgumentParser

ROOT=Path(__file__).resolve().parents[1]
QUERIES={
    'category':'SELECT code,parent,name,name_ru FROM category ORDER BY code',
    'article':"""SELECT i.public_id,a.brand,a.code,a.category,a.name,a.lifecycle,a.order_row,a.category_code
                 FROM article a LEFT JOIN article_identity i ON a.id=i.article_id
                 WHERE a.brand='GS' ORDER BY a.code""",
}


def snapshot(path):
    with closing(sqlite3.connect(path.resolve().as_uri()+'?mode=ro',uri=True)) as db:
        db.row_factory=sqlite3.Row
        db.execute('BEGIN')
        if db.execute('PRAGMA user_version').fetchone()[0]!=8:
            raise ValueError('Ожидается база PIM версии 8')
        data={name:[dict(row) for row in db.execute(sql)] for name,sql in QUERIES.items()}
        if (len(data['category'])!=53 or len(data['article'])!=344
                or not all(a['public_id'] for a in data['article'])):
            raise ValueError('Неполная выборка каталога или отсутствуют постоянные ключи')
        return data


def commands(data, check=False):
    yield """BEGIN ISOLATION LEVEL REPEATABLE READ;
SET LOCAL search_path=pg_catalog;
SET LOCAL lock_timeout='5s';
SELECT pg_advisory_xact_lock(706701);
"""
    if check:
        yield r'\set fresh false'
    else:
        yield r"""SELECT to_regnamespace('catalog') IS NULL AS fresh \gset
\if :fresh"""
        yield (ROOT/'database/postgres/001_catalog.sql').read_text(encoding='utf-8-sig')
        yield (ROOT/'database/postgres/002_guard.sql').read_text(encoding='utf-8-sig')
        yield r'\endif'
    for name in QUERIES:
        # Входные строки не могут стать командами psql или SQL.
        fields=','.join(data[name][0])
        encoded=json.dumps(data[name],ensure_ascii=False).encode('utf-8').hex()
        yield f"""CREATE TEMP TABLE src_{name} ON COMMIT DROP AS
          SELECT {fields} FROM jsonb_populate_recordset(NULL::catalog.{name},
          convert_from(decode('{encoded}','hex'),'UTF8')::jsonb);"""
        yield r'\if :fresh'
        yield f'INSERT INTO catalog.{name}({fields}) SELECT * FROM pg_temp.src_{name};'
        yield r'\endif'
        yield f"""DO $$ BEGIN
          IF EXISTS ((SELECT {fields} FROM catalog.{name} EXCEPT ALL SELECT * FROM pg_temp.src_{name})
               UNION ALL (SELECT * FROM pg_temp.src_{name} EXCEPT ALL SELECT {fields} FROM catalog.{name})) THEN
            RAISE EXCEPTION 'Данные различаются в таблице {name}. Автоматическая замена отключена';
          END IF;
        END $$;"""
    yield """DO $$ BEGIN
      IF EXISTS (
          SELECT 'article',public_id FROM catalog.article
          UNION ALL SELECT 'category',code FROM catalog.category
          EXCEPT ALL SELECT entity,record_key FROM audit.change_log WHERE action='INSERT'
      )
      THEN RAISE EXCEPTION 'Неполная история загрузки'; END IF;
      IF (SELECT count(*) FROM pg_trigger WHERE tgenabled IN ('O','A') AND
          (tgrelid,tgname) IN (('catalog.article'::regclass,'record_article'),
          ('catalog.category'::regclass,'record_category'),('catalog.article'::regclass,'keep_articles'),
          ('catalog.category'::regclass,'keep_categories'),('audit.change_log'::regclass,'keep_history')))<>5
      THEN RAISE EXCEPTION 'Проверьте триггеры истории'; END IF;
    END $$;"""
    yield 'SET CONSTRAINTS ALL IMMEDIATE;'
    yield 'COMMIT;'


if __name__=='__main__':
    parser=ArgumentParser(description=__doc__)
    parser.add_argument('--psql',default='psql',help='Путь к программе psql')
    parser.add_argument('--check',action='store_true',help='Только сверка с существующими таблицами')
    args=parser.parse_args()
    data=snapshot(ROOT/'data/pim.sqlite3')
    env=dict(os.environ, PGCLIENTENCODING='UTF8',PGAPPNAME='gs_pim_import',PGCONNECT_TIMEOUT='5')
    env.pop('PGHOSTADDR',None)
    env.pop('PGSERVICE',None)
    result=subprocess.run([args.psql,'-X','-q','-w','-h','127.0.0.1','-p','5432','-d','gs_pim',
                           '-v','ON_ERROR_STOP=1','-f','-'],env=env,
                          input=('\n'.join(commands(data,args.check))+'\n').encode('utf-8'))
    if result.returncode:
        raise SystemExit('Загрузка или проверка завершилась ошибкой')
    print('Сверены категории и артикулы GS —',len(data['category']),len(data['article']))

