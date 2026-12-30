"""Перенос проверенных справочных миниатюр GS в PostgreSQL без оригиналов."""
import base64
from contextlib import closing
from hashlib import sha256
import sqlite3

import article_photos


# Контрольная сумма отсортированных строк «артикул,хеш» без заголовка.
# Новый перечень требует отдельной проверки перед выпуском.
INDEX_HASH = '12861a816ff152070b62d870fc45c229e661189cd92ee8b496fe103c1ad8e5ba'
EXCLUDED = {'SHA2074', 'SHA2075', 'SHA2081', 'SHA2082'}
# Независимая подпись перечня из 305 фактически разрешённых пар код GS — SHA-256 оригинала.
APPROVED_HASH = 'd0e34ea584eeba5f24239337f8009e0d4483daae36cbad040f0d9e191cbda01b'


def _digest(pairs):
    normalized = ''.join(f'{code},{digest}\n' for code,digest in sorted(pairs))
    return sha256(normalized.encode()).hexdigest()


def _checked_index():
    article_photos._pilot_index.cache_clear()
    index = article_photos._pilot_index()
    if _digest(index.items())!=INDEX_HASH:
        raise ValueError('Изменился перечень разрешённых фотографий. Требуется сверка')
    return index


def _snapshot():
    index = _checked_index()
    expected = index.keys()-EXCLUDED
    result = {}
    path = article_photos.ROOT/'data/pim.sqlite3'
    with closing(sqlite3.connect(path.as_uri()+'?mode=ro', uri=True)) as src:
        src.row_factory = sqlite3.Row
        src.execute('BEGIN')
        for item in src.execute("""
            SELECT a.id,i.public_id,a.code,a.category_code FROM article a
            JOIN article_identity i ON i.article_id=a.id WHERE a.brand='GS'
        """):
            code = item['code']
            if code not in expected:
                continue
            image = article_photos.preview(src,item['id'],item)
            if not image:
                raise ValueError('Нарушена привязка справочного фото для '+code)
            content = base64.b64decode(image.split(',',1)[1], validate=True)
            result[item['public_id']] = (code,item['category_code'],index[code],sha256(content).hexdigest(),content)
    if len(result)!=305 or {r[0] for r in result.values()}!=expected:
        raise ValueError('Состав снимка фотографий не совпадает с проверенным перечнем')
    return result


def _create(db, snapshot):
    db.execute("""
        CREATE TABLE catalog.reference_photo (
            public_id text PRIMARY KEY REFERENCES catalog.article(public_id),
            code text NOT NULL UNIQUE,
            category_code text NOT NULL REFERENCES catalog.category(code),
            source_sha256 text NOT NULL CHECK (length(source_sha256)=64),
            thumbnail_sha256 text NOT NULL CHECK (length(thumbnail_sha256)=64),
            thumbnail bytea NOT NULL CHECK (octet_length(thumbnail) BETWEEN 12 AND 4194304),
            approved boolean NOT NULL CHECK (approved)
        );
        REVOKE ALL ON catalog.reference_photo FROM PUBLIC, gs_pim_app;
        GRANT SELECT ON catalog.reference_photo TO gs_pim_app;
    """)
    with db.cursor() as cursor:
        cursor.executemany("""
            INSERT INTO catalog.reference_photo
                (public_id,code,category_code,source_sha256,thumbnail_sha256,thumbnail,approved)
            VALUES (%s,%s,%s,%s,%s,%s,true)
        """, [(uid,*fields) for uid,fields in snapshot.items()])
    db.execute("""
        CREATE TRIGGER keep_reference_photo BEFORE INSERT OR UPDATE OR DELETE OR TRUNCATE
        ON catalog.reference_photo FOR EACH STATEMENT EXECUTE FUNCTION audit.reject_erasure();
        INSERT INTO audit.change_log(entity,action,record_key,new_values)
        SELECT 'article_details','INSERT','reference_photo',jsonb_build_object('photos',count(*))
        FROM catalog.reference_photo
    """)


def _verify(db, snapshot=None):
    state = db.execute("""
        SELECT has_table_privilege('gs_pim_app','catalog.reference_photo','SELECT') AS readable,
               has_table_privilege('gs_pim_app','catalog.reference_photo','DELETE,TRUNCATE,TRIGGER')
                 OR has_any_column_privilege('gs_pim_app','catalog.reference_photo','INSERT,UPDATE') AS unsafe,
               EXISTS (SELECT 1 FROM pg_trigger WHERE tgname='keep_reference_photo'
                   AND tgrelid='catalog.reference_photo'::regclass AND tgtype=62
                   AND tgenabled IN ('O','A') AND tgqual IS NULL AND tgattr::text=''
                   AND tgfoid='audit.reject_erasure()'::regprocedure) AS protected,
               (SELECT count(*) FROM audit.change_log WHERE entity='article_details'
                AND action='INSERT' AND record_key='reference_photo' AND actor IS NOT NULL
                AND new_values=jsonb_build_object('photos',305)) AS imports
    """).fetchone()
    if not state['readable'] or state['unsafe'] or not state['protected'] or state['imports']!=1:
        raise ValueError('Проверьте права, защиту и журнал загрузки справочных фото')
    rows = db.execute("""
        SELECT p.public_id,p.code,p.category_code,p.source_sha256,p.thumbnail_sha256,p.approved,
               encode(sha256(p.thumbnail),'hex') AS actual,
               a.public_id IS NOT NULL AND live.public_id IS NOT NULL AS linked
        FROM catalog.reference_photo p
        LEFT JOIN jsonb_to_recordset((SELECT payload FROM staging.article_details WHERE section='article'))
            AS a(public_id text,code text,category_code text)
            ON (a.public_id,a.code,a.category_code)=(p.public_id,p.code,p.category_code)
        LEFT JOIN catalog.article live ON live.public_id=p.public_id AND live.code=p.code AND live.brand='GS'
    """).fetchall()
    if len(rows)!=305 or _digest((r['code'],r['source_sha256']) for r in rows)!=APPROVED_HASH:
        raise ValueError('Не совпадает перечень исходных фотографий GS')
    if any(not r['linked'] or not r['approved'] or r['actual']!=r['thumbnail_sha256'] for r in rows):
        raise ValueError('Нарушена целостность или привязка миниатюр GS')
    if snapshot is not None and any(snapshot.get(r['public_id'], ())[:4] !=
            (r['code'],r['category_code'],r['source_sha256'],r['thumbnail_sha256']) for r in rows):
        raise ValueError('Справочные фото изменились. Автоматическая замена отключена')
    return len(rows)


def install(db):
    """Первый запуск переносит миниатюры, повторный только сверяет их."""
    if db.autocommit:
        raise ValueError('Для загрузки фотографий требуется транзакция')
    db.execute('SELECT pg_advisory_xact_lock(706702)')
    state = db.execute("""
        SELECT to_regclass('catalog.cross_progress') IS NOT NULL AS ready,
               to_regclass('catalog.reference_photo') IS NOT NULL AS installed,
               nullif(current_setting('pim.actor',true),'') AS actor
    """).fetchone()
    if not state['ready'] or not state['actor']:
        raise ValueError('Установите схему 008 и укажите автора загрузки')
    if state['installed']:
        if (article_photos.ROOT/'data/reference_photos.csv').exists():
            _checked_index()
        return _verify(db)
    snapshot = _snapshot()
    _create(db, snapshot)
    return _verify(db, snapshot)
