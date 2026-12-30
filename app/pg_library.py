"""Проверенные HTML-справочники во внутреннем каталоге PostgreSQL."""
from hashlib import sha256
from pathlib import Path

from flask import abort


REPORTS = Path(__file__).resolve().parents[1]/'reports'
# Страницы содержат исполняемые сценарии. Изменённый HTML требует отдельного выпуска.
DIGESTS = {
    'seal-search': 'de8b3afa2d3d298bb625802f830db3bce601929f596ecfe997fc57be200b2b5b',
    'profiles': '8e0f284eae85707c4928d7da0631211ab5f61ac09f225565402a477d438195a4',
    'materials': 'ff1e55706b2345d1ca38048b088d98718941a78a9ce8a2de77257521bd662b63',
}


def load(db, name, allowed):
    """Запрос панели не обращается к файлам и проверяет право до чтения HTML."""
    if name not in DIGESTS:
        abort(404)
    if 'page.'+name not in allowed:
        abort(403)
    row = db.execute('SELECT html,sha256 FROM catalog.library_page WHERE name=?', (name,)).fetchone()
    if not row or row['sha256']!=DIGESTS[name] or sha256(row['html'].encode('utf-8')).hexdigest()!=DIGESTS[name]:
        abort(503)
    return row['html']


def _reports(required):
    pages = []
    for name,digest in DIGESTS.items():
        try:
            data = (REPORTS/(name+'.html')).read_bytes()
        except FileNotFoundError:
            if required:
                raise ValueError('Для первой загрузки нужен справочник '+name+'.html') from None
            continue
        if sha256(data).hexdigest()!=digest:
            raise ValueError('Справочник изменился. Автоматическая замена отключена для '+name+'.html')
        # Сохраняем исходные переводы строк и метку UTF-8 без преобразований.
        pages.append((name,data.decode('utf-8'),digest))
    return pages


def _create(db, pages):
    db.execute("""
        CREATE TABLE catalog.library_page (
            name text PRIMARY KEY,
            html text NOT NULL,
            sha256 text NOT NULL CHECK (sha256=encode(pg_catalog.sha256(convert_to(html,'UTF8')),'hex'))
        );
        REVOKE ALL ON catalog.library_page FROM PUBLIC, gs_pim_app;
        GRANT SELECT ON catalog.library_page TO gs_pim_app;
    """)
    for page in pages:
        db.execute('INSERT INTO catalog.library_page(name,html,sha256) VALUES (%s,%s,%s)', page)
    db.execute("""
        CREATE TRIGGER keep_library_page BEFORE INSERT OR UPDATE OR DELETE OR TRUNCATE
        ON catalog.library_page FOR EACH STATEMENT EXECUTE FUNCTION audit.reject_erasure();
        INSERT INTO audit.change_log(entity,action,record_key,new_values)
        SELECT 'article_details','INSERT','library_page',jsonb_build_object('pages',count(*))
        FROM catalog.library_page
    """)


def _verify(db):
    state = db.execute("""
        SELECT has_table_privilege('gs_pim_app','catalog.library_page','SELECT') AS readable,
               has_table_privilege('gs_pim_app','catalog.library_page','DELETE,TRUNCATE,TRIGGER')
                 OR has_any_column_privilege('gs_pim_app','catalog.library_page','INSERT,UPDATE') AS unsafe,
               EXISTS (SELECT 1 FROM pg_trigger WHERE tgname='keep_library_page'
                   AND tgrelid='catalog.library_page'::regclass AND tgtype=62
                   AND tgenabled IN ('O','A') AND tgqual IS NULL AND tgattr::text=''
                   AND tgfoid='audit.reject_erasure()'::regprocedure) AS protected,
               (SELECT count(*) FROM audit.change_log WHERE entity='article_details'
                AND action='INSERT' AND record_key='library_page' AND actor IS NOT NULL
                AND new_values=jsonb_build_object('pages',3)) AS imports
    """).fetchone()
    if not state['readable'] or state['unsafe'] or not state['protected'] or state['imports']!=1:
        raise ValueError('Проверьте доступ, защиту и журнал загрузки справочников')
    rows = db.execute("""
        SELECT name,sha256,encode(pg_catalog.sha256(convert_to(html,'UTF8')),'hex') AS actual
        FROM catalog.library_page
    """).fetchall()
    if len(rows)!=len(DIGESTS) or {r['name']:r['actual'] for r in rows if r['actual']==r['sha256']}!=DIGESTS:
        raise ValueError('Состав или контрольные суммы справочников в PostgreSQL изменились')


def install(db):
    """Установить один раз. При повторном запуске достаточно сохранённых страниц."""
    if db.autocommit:
        raise ValueError('Для загрузки справочников требуется транзакция')
    db.execute('SELECT pg_advisory_xact_lock(706702)')
    state = db.execute("""
        SELECT to_regclass('catalog.reference_photo') IS NOT NULL AS ready,
               to_regclass('catalog.library_page') IS NOT NULL AS installed,
               nullif(current_setting('pim.actor',true),'') AS actor
    """).fetchone()
    if not state['ready'] or not state['actor']:
        raise ValueError('Сначала загрузите справочные фотографии и укажите автора загрузки')
    pages = _reports(required=not state['installed'])
    if not state['installed']:
        _create(db, pages)
    _verify(db)
    return len(DIGESTS)
