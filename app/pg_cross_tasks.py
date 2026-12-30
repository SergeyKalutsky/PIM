"""Установка задач по кроссам в транзакции pg_setup после схемы 006."""
from pathlib import Path


SCHEMA = Path(__file__).resolve().parents[1]/'database/postgres'
INSERT_FIELDS = {'public_id', 'kind', 'label', 'value', 'number_id', 'number_rev', 'comment', 'created_by'}
CLOSE_FIELDS = {'closed_by', 'closed_at', 'result'}


def _check_view(db, migration):
    # Сравниваем разобранные PostgreSQL представления, а не оформление SQL.
    if db.execute("SELECT to_regclass('catalog.data_job') IS NOT NULL AS jobs").fetchone()['jobs']:
        migration = (SCHEMA/'009_data_jobs.sql').read_text(encoding='utf-8-sig')
    select = migration.split('CREATE OR REPLACE VIEW audit.entries AS', 1)[1]
    db.execute('CREATE TEMP VIEW expected_task_entries AS '+select)
    same = db.execute("""
        SELECT pg_get_viewdef('audit.entries'::regclass) =
               pg_get_viewdef('pg_temp.expected_task_entries'::regclass) AS ok
    """).fetchone()['ok']
    db.execute('DROP VIEW pg_temp.expected_task_entries')
    if not same:
        raise ValueError('Перед обновлением сверьте представление истории audit.entries')


def _check_constraints(db, migration):
    # PostgreSQL нормализует выражения CHECK. Временная таблица даёт эталон
    # той же версии сервера. Ссылки на постоянные таблицы сверяем отдельно.
    definition=migration.split('CREATE TABLE catalog.cross_task',1)[1].split(';',1)[0]
    for link in (' REFERENCES catalog.article(public_id)',' REFERENCES catalog.article_number(id)'):
        definition=definition.replace(link,'')
    db.execute('CREATE TEMP TABLE expected_task'+definition)

    def constraints(table):
        return sorted(r['definition'] for r in db.execute("""
            SELECT pg_get_constraintdef(oid) AS definition FROM pg_constraint
            WHERE conrelid=%s::regclass AND convalidated AND contype IN ('c','p')
        """,(table,)))

    same=constraints('catalog.cross_task')==constraints('pg_temp.expected_task')
    db.execute('DROP TABLE pg_temp.expected_task')
    links=db.execute("""
        SELECT a.attname AS field,c.confrelid='catalog.article'::regclass AS article,
               b.attname AS target
        FROM pg_constraint c
        JOIN pg_attribute a ON c.conrelid=a.attrelid AND c.conkey=ARRAY[a.attnum]
        JOIN pg_attribute b ON c.confrelid=b.attrelid AND c.confkey=ARRAY[b.attnum]
        WHERE c.conrelid='catalog.cross_task'::regclass AND c.contype='f' AND c.convalidated
          AND c.confrelid IN ('catalog.article'::regclass,'catalog.article_number'::regclass)
          AND c.confdeltype='a' AND c.confupdtype='a' AND NOT c.condeferrable
    """)
    if not same or {(r['field'],r['article'],r['target']) for r in links}!={
            ('public_id',True,'public_id'),('number_id',False,'id')}:
        raise ValueError('Проверьте ограничения и ссылки задач по схеме 007')


def _verify(db, migration):
    columns = db.execute("""
        SELECT attname, attidentity,
               has_column_privilege('gs_pim_app',attrelid,attnum,'INSERT') AS can_add,
               has_column_privilege('gs_pim_app',attrelid,attnum,'UPDATE') AS can_close
        FROM pg_attribute WHERE attrelid='catalog.cross_task'::regclass
          AND attnum>0 AND NOT attisdropped
    """).fetchall()
    if ({r['attname'] for r in columns} != INSERT_FIELDS | CLOSE_FIELDS | {'id', 'created_at'}
            or {r['attname'] for r in columns if r['attidentity']=='a'} != {'id'}
            or {r['attname'] for r in columns if r['can_add']} != INSERT_FIELDS
            or {r['attname'] for r in columns if r['can_close']} != CLOSE_FIELDS):
        raise ValueError('Проверьте поля и права записи задач по схеме 007')
    state = db.execute("""
        SELECT has_table_privilege('gs_pim_app','catalog.cross_task','SELECT') AS readable,
               has_table_privilege('gs_pim_app','catalog.cross_task','DELETE,TRUNCATE,TRIGGER') AS unsafe,
               (SELECT count(*) FROM pg_trigger WHERE tgrelid='catalog.cross_task'::regclass
                  AND tgenabled IN ('O','A') AND tgqual IS NULL AND tgattr::text=''
                  AND ((tgname='record_cross_task' AND tgtype=21 AND tgfoid='audit.cross_task_write()'::regprocedure)
                    OR (tgname='keep_cross_tasks' AND tgtype=42 AND tgfoid='audit.reject_erasure()'::regprocedure))
               ) AS triggers, prosrc
        FROM pg_proc WHERE oid='audit.cross_task_write()'::regprocedure AND prosecdef
    """).fetchone()
    if (not state or not state['readable'] or state['unsafe']
            or state['triggers']!=2 or state['prosrc'].strip()!=migration.split('$$')[1].strip()):
        raise ValueError('Проверьте ограничения и защиту журнала задач по схеме 007')
    _check_constraints(db, migration)
    _check_view(db, migration)


def install(db):
    """Создать таблицу один раз, не изменяя существующие задачи при повторной установке."""
    if db.autocommit:
        raise ValueError('Для установки задач требуется транзакция')
    db.execute('SELECT pg_advisory_xact_lock(706702)')
    state = db.execute("""
        SELECT to_regclass('catalog.cross_task') IS NOT NULL AS installed, p.prosrc
        FROM pg_trigger t JOIN pg_proc p ON p.oid=t.tgfoid
        JOIN pg_attribute a ON a.attrelid=t.tgrelid AND a.attname='card_comment'
            AND NOT a.attisdropped AND a.atttypid='text'::regtype
        JOIN pg_constraint c ON c.conrelid=t.tgrelid AND c.conname='card_comment_length'
            AND c.convalidated AND c.conkey=ARRAY[a.attnum]
        WHERE t.tgrelid=to_regclass('catalog.article') AND t.tgname='record_article'
          AND t.tgfoid=to_regprocedure('audit.catalog_write()') AND t.tgenabled IN ('O','A')
          AND t.tgtype=29 AND t.tgqual IS NULL AND t.tgattr::text=''
          AND to_regclass('catalog.article_number') IS NOT NULL
          AND to_regclass('audit.entries') IS NOT NULL
    """).fetchone()
    card = (SCHEMA/'006_card_comment.sql').read_text(encoding='utf-8-sig')
    if not state or state['prosrc'].strip()!=card.split('$$')[1].strip():
        raise ValueError('Сначала установите и проверьте схему карточек 006')
    migration = (SCHEMA/'007_cross_tasks.sql').read_text(encoding='utf-8-sig')
    if not state['installed']:
        _check_view(db, (SCHEMA/'005_article_details.sql').read_text(encoding='utf-8-sig'))
        db.execute(migration)
    _verify(db, migration)
