"""Задания по подборкам GS, схема 009. Установка в транзакции pg_setup."""
import pg_cross_progress
import pg_cross_tasks
from pg_cross_tasks import SCHEMA


_RIGHTS = {
    'data_job': ({'kind','title','created_by'}, {'closed_by','closed_at','result'}),
    'data_job_item': ({'job_id','public_id','ordinal','done'}, {'done'}),
}


def _definition(db,relation):
    columns = db.execute("""
        SELECT a.attname,a.atttypid,a.attnotnull,a.attidentity,a.attgenerated,
               pg_get_expr(d.adbin,d.adrelid) AS default_expr
        FROM pg_attribute a LEFT JOIN pg_attrdef d ON d.adrelid=a.attrelid AND d.adnum=a.attnum
        WHERE a.attrelid=%s::regclass AND a.attnum>0 AND NOT a.attisdropped ORDER BY a.attnum
    """,(relation,)).fetchall()
    constraints = db.execute("""
        SELECT pg_get_constraintdef(oid) AS definition FROM pg_constraint
        WHERE conrelid=%s::regclass AND convalidated AND contype IN ('c','p','u')
        ORDER BY definition
    """,(relation,)).fetchall()
    return columns,constraints


def _check_table(db,table,sql):
    # Сравниваем разобранные PostgreSQL поля, ограничения и значения по умолчанию.
    relation = 'catalog.'+table
    definition = sql.split('CREATE TABLE '+relation+' (',1)[1].split(';',1)[0]
    for foreign in (' REFERENCES catalog.data_job(id)',' REFERENCES catalog.article(public_id)'):
        definition = definition.replace(foreign,'')

    def expected(ddl):
        db.execute('CREATE TEMP TABLE expected_'+table+' ('+ddl)
        result = _definition(db,'pg_temp.expected_'+table)
        db.execute('DROP TABLE pg_temp.expected_'+table)
        return result

    actual = _definition(db,relation)
    if actual!=expected(definition):
        # pg_dump раскрывает BETWEEN. После pg_restore PostgreSQL объединяет
        # вложенные AND. Сверяем второй эталон только для этой формы CHECK.
        restored = definition.replace('char_length(title) BETWEEN 1 AND 150',
                                      'char_length(title)>=1 AND char_length(title)<=150')
        if restored==definition or actual!=expected(restored):
            raise ValueError('Изменились поля или ограничения '+relation)
    rights = db.execute("""
        SELECT attname,has_column_privilege('gs_pim_app',attrelid,attnum,'INSERT') AS can_add,
               has_column_privilege('gs_pim_app',attrelid,attnum,'UPDATE') AS can_edit
        FROM pg_attribute WHERE attrelid=%s::regclass AND attnum>0 AND NOT attisdropped
    """,(relation,)).fetchall()
    if tuple({r['attname'] for r in rights if r[flag]} for flag in ('can_add','can_edit'))!=_RIGHTS[table]:
        raise ValueError('Изменились права записи '+relation)
    guards = db.execute("""
        SELECT has_table_privilege('gs_pim_app',oid,'SELECT') AS readable,
               has_table_privilege('gs_pim_app',oid,'DELETE,TRUNCATE,TRIGGER') AS unsafe,
               (SELECT count(*) FROM pg_trigger WHERE tgrelid=pg_class.oid
                    AND tgenabled IN ('O','A') AND tgqual IS NULL AND tgattr::text=''
                    AND ((tgname='record_'||relname AND tgtype=21 AND tgfoid='audit.data_job_write()'::regprocedure)
                      OR (tgname='keep_'||relname AND tgtype=42 AND tgfoid='audit.reject_erasure()'::regprocedure))
               ) AS triggers
        FROM pg_class WHERE oid=%s::regclass AND relkind='r'
    """,(relation,)).fetchone()
    if not guards or not guards['readable'] or guards['unsafe'] or guards['triggers']!=2:
        raise ValueError('Проверьте права и защиту '+relation)


def _verify(db,sql):
    for table in _RIGHTS:
        _check_table(db,table,sql)
    links = db.execute("""
        SELECT a.attname AS field,c.confrelid='catalog.article'::regclass AS article,b.attname AS target
        FROM pg_constraint c
        JOIN pg_attribute a ON c.conrelid=a.attrelid AND c.conkey=ARRAY[a.attnum]
        JOIN pg_attribute b ON c.confrelid=b.attrelid AND c.confkey=ARRAY[b.attnum]
        WHERE c.conrelid='catalog.data_job_item'::regclass AND c.contype='f' AND c.convalidated
          AND c.confrelid IN ('catalog.article'::regclass,'catalog.data_job'::regclass)
          AND c.confdeltype='a' AND c.confupdtype='a' AND NOT c.condeferrable
    """)
    if {(r['field'],r['article'],r['target']) for r in links}!={
            ('public_id',True,'public_id'),('job_id',False,'id')}:
        raise ValueError('Проверьте ссылки позиций заданий по схеме 009')
    function = db.execute("""
        SELECT prosrc FROM pg_proc WHERE oid=to_regprocedure('audit.data_job_write()')
          AND prosecdef AND proconfig=ARRAY['search_path=pg_catalog']
          AND NOT has_function_privilege('gs_pim_app',oid,'EXECUTE')
    """).fetchone()
    if not function or function['prosrc'].strip()!=sql.split('$$')[1].strip():
        raise ValueError('Изменилась защита журнала заданий по схеме 009')
    pg_cross_tasks._check_view(db,sql)


def install(db):
    if db.autocommit:
        raise ValueError('Для установки заданий требуется транзакция')
    db.execute('SELECT pg_advisory_xact_lock(706702)')
    state = db.execute("""
        SELECT to_regclass('catalog.cross_progress') IS NOT NULL AS ready,
               to_regclass('catalog.data_job') IS NOT NULL AS jobs,
               to_regclass('catalog.data_job_item') IS NOT NULL AS items
    """).fetchone()
    if not state['ready']:
        raise ValueError('Сначала установите отметки по схеме 008')
    if state['jobs']!=state['items']:
        raise ValueError('Обнаружена неполная схема заданий 009')
    pg_cross_progress._verify(db,(SCHEMA/'008_cross_progress.sql').read_text(encoding='utf-8-sig'))
    sql = (SCHEMA/'009_data_jobs.sql').read_text(encoding='utf-8-sig')
    if not state['jobs']:
        pg_cross_tasks._check_view(db,(SCHEMA/'007_cross_tasks.sql').read_text(encoding='utf-8-sig'))
        db.execute(sql)
    _verify(db,sql)
