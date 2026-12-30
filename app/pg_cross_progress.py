"""Установка общей отметки проверки кроссов после задач по схеме 007."""
from pathlib import Path

import pg_cross_tasks


SCHEMA = Path(__file__).resolve().parents[1]/'database/postgres'


def _verify(db, migration):
    columns = db.execute("""
        SELECT a.attname, a.atttypid::regtype::text AS type_name, a.attnotnull,
               pg_get_expr(d.adbin,d.adrelid) AS default_expr,
               has_column_privilege('gs_pim_app',a.attrelid,a.attnum,'INSERT') AS can_add,
               has_column_privilege('gs_pim_app',a.attrelid,a.attnum,'UPDATE') AS can_edit
        FROM pg_attribute a LEFT JOIN pg_attrdef d ON d.adrelid=a.attrelid AND d.adnum=a.attnum
        WHERE a.attrelid='catalog.cross_progress'::regclass AND a.attnum>0 AND NOT a.attisdropped
    """).fetchall()
    expected = {'public_id': ('text',None), 'checked': ('boolean','false'), 'notes': ('text',"''::text")}
    if ({r['attname']:(r['type_name'],r['default_expr']) for r in columns} != expected
            or not all(r['attnotnull'] and r['can_add'] for r in columns)
            or {r['attname'] for r in columns if r['can_edit']} != {'checked','notes'}):
        raise ValueError('Проверьте поля и права записи отметок по схеме 008')
    state = db.execute("""
        SELECT has_table_privilege('gs_pim_app','catalog.cross_progress','SELECT') AS readable,
               has_table_privilege('gs_pim_app','catalog.cross_progress','DELETE,TRUNCATE,TRIGGER') AS unsafe,
               (SELECT count(*) FROM pg_constraint c
                JOIN pg_attribute a ON a.attrelid=c.conrelid AND c.conkey=ARRAY[a.attnum]
                WHERE c.conrelid='catalog.cross_progress'::regclass AND c.convalidated
                  AND ((a.attname='public_id' AND c.contype='p')
                    OR (a.attname='public_id' AND c.contype='f' AND c.confrelid='catalog.article'::regclass
                        AND c.confkey=ARRAY[(SELECT attnum FROM pg_attribute
                            WHERE attrelid=c.confrelid AND attname='public_id')])
                    OR (a.attname='notes' AND c.contype='c' AND c.conname='cross_progress_notes_length'
                        AND pg_get_expr(c.conbin,c.conrelid)='(char_length(notes) <= 1000)'))) AS guards,
               (SELECT count(*) FROM pg_trigger WHERE tgrelid='catalog.cross_progress'::regclass
                  AND tgenabled IN ('O','A') AND tgqual IS NULL AND tgattr::text=''
                  AND ((tgname='record_cross_progress' AND tgtype=21 AND tgfoid='audit.cross_progress_write()'::regprocedure)
                    OR (tgname='keep_cross_progress' AND tgtype=42 AND tgfoid='audit.reject_erasure()'::regprocedure))
               ) AS triggers,prosrc
        FROM pg_proc WHERE oid='audit.cross_progress_write()'::regprocedure AND prosecdef
    """).fetchone()
    if (not state or not state['readable'] or state['unsafe'] or state['guards']!=3
            or state['triggers']!=2 or state['prosrc'].strip()!=migration.split('$$')[1].strip()):
        raise ValueError('Проверьте ограничения и защиту журнала по схеме 008')


def install(db):
    """Повторный запуск проверяет схему, не меняя существующие отметки."""
    if db.autocommit:
        raise ValueError('Для установки отметок проверки требуется транзакция')
    db.execute('SELECT pg_advisory_xact_lock(706702)')
    state = db.execute("""
        SELECT to_regclass('catalog.cross_progress') IS NOT NULL AS installed,
               to_regclass('catalog.cross_task') IS NOT NULL AS tasks
    """).fetchone()
    if not state['tasks']:
        raise ValueError('Сначала установите задачи по схеме 007')
    pg_cross_tasks._verify(db,(SCHEMA/'007_cross_tasks.sql').read_text(encoding='utf-8-sig'))
    migration = (SCHEMA/'008_cross_progress.sql').read_text(encoding='utf-8-sig')
    if not state['installed']:
        db.execute(migration)
    _verify(db,migration)
