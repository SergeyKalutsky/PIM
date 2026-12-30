"""Перенос номеров и характеристик в уже установленный каталог GS.

Вызывающая сторона задаёт pim.actor и берёт блокировки 706701 и 706702.
Снимок источника сохраняется отдельно от редактируемых значений.
"""
import json
import sqlite3
from contextlib import closing
from pathlib import Path


ROOT=Path(__file__).resolve().parents[1]
SCHEMA=ROOT/'database/postgres/005_article_details.sql'
CLAIMS="""SELECT c.* FROM claim c JOIN article a ON a.id=c.article_id
          WHERE a.brand='GS' AND c.kind IN ('oe','oe_text','aftermarket','technical')"""
# Весь исходный граф доступен только установщику. Порядок нужен для сверки снимка.
ARCHIVE={
    'article':"""SELECT a.id,i.public_id,a.code,a.category_code FROM article a
                 LEFT JOIN article_identity i ON i.article_id=a.id WHERE a.brand='GS' ORDER BY a.id""",
    'claim':CLAIMS+' ORDER BY c.id',
    'evidence':f'SELECT * FROM evidence WHERE claim_id IN (SELECT id FROM ({CLAIMS})) ORDER BY rowid',
    'review':f'SELECT * FROM review WHERE claim_id IN (SELECT id FROM ({CLAIMS})) ORDER BY id',
    'source':'SELECT * FROM source ORDER BY id',
    'match_basis':'SELECT * FROM match_basis ORDER BY rowid',
    'kit_archive':'SELECT * FROM kit_archive ORDER BY rowid',
    'assembly_pair':'SELECT * FROM assembly_pair ORDER BY parent,child',
    'assembly_review':'SELECT * FROM assembly_review ORDER BY id',
    'specification':'SELECT * FROM specification ORDER BY id',
    'attribute':'SELECT * FROM attribute ORDER BY id',
    'characteristic':'SELECT * FROM characteristic ORDER BY code',
    'allowed_value':'SELECT * FROM allowed_value ORDER BY characteristic,value',
    'observation_mapping':'SELECT * FROM observation_mapping ORDER BY label,characteristic',
    'category_rule':'SELECT * FROM category_rule ORDER BY category_code,characteristic',
    'template_review':'SELECT * FROM template_review ORDER BY category_code',
    'change_log':'SELECT * FROM change_log ORDER BY id',
}


def snapshot(db):
    """Данные закрытого архива и отдельные проекции для рабочих таблиц."""
    for section,query in ARCHIVE.items():
        yield section,[dict(row) for row in db.execute(query)]

    evidence={}
    for row in db.execute("""SELECT e.claim_id,s.origin,e.locator FROM evidence e
            JOIN source s ON s.id=e.source_id JOIN claim c ON c.id=e.claim_id
            WHERE e.active=1 AND c.kind IN ('oe','aftermarket') AND c.audit_only=0
            ORDER BY e.claim_id,e.source_id,e.locator"""):
        evidence.setdefault(row['claim_id'],[]).append({'origin':row['origin'],'locator':row['locator']})
    numbers=[]
    for row in db.execute("""SELECT c.id,i.public_id,c.kind,c.label,c.value,c.search_key,c.relationship,
            c.status,c.reviewer,c.note,c.reviewed_at FROM cross_reference c
            JOIN article_identity i ON i.article_id=c.article_id WHERE c.brand='GS' ORDER BY c.id"""):
        if row['id'] in evidence:
            numbers.append(dict(row,evidence=evidence[row['id']]))
    yield 'article_number',numbers

    allowed={}
    for key,value in db.execute('SELECT characteristic,value FROM allowed_value ORDER BY characteristic,value'):
        allowed.setdefault(key,[]).append(value)
    templates=[]
    for row in db.execute("""SELECT category_code,characteristic,name,unit,required,value_type,integral,positive
                              FROM category_template ORDER BY category_code,characteristic"""):
        item=dict(row,allowed=allowed.get(row['characteristic'],[]))
        for field in ('required','integral','positive'):
            item[field]=bool(item[field])
        templates.append(item)
    yield 'spec_template',templates

    yield 'spec_observation',[dict(r) for r in db.execute("""
        SELECT i.public_id,c.category_code,c.characteristic,c.claim_id,c.raw_value,c.status
        FROM article_characteristic c JOIN article_identity i ON i.article_id=c.article_id
        WHERE c.brand='GS' AND c.claim_id IS NOT NULL AND EXISTS (
            SELECT 1 FROM evidence e WHERE e.claim_id=c.claim_id AND e.active=1)
        ORDER BY i.public_id,c.category_code,c.characteristic,c.claim_id""")]


# Миграция 005 относится к установленному полному выпуску пилота v8.
EXPECTED={'article':344,'claim':28355,'review':5158,'evidence':30492,
          'article_number':8989,'spec_template':248,'spec_observation':1456}


def _installed_counts(db):
    """Без файлов сверяем защищённый архив с исходным событием загрузки и живыми ключами."""
    counts={r['section']:r['n'] for r in db.execute("""
        SELECT section,jsonb_array_length(payload) AS n FROM staging.article_details""")}
    if set(counts)!=set(ARCHIVE)|set(EXPECTED) or any(counts.get(k)!=v for k,v in EXPECTED.items()):
        raise ValueError('Неполный архив карточек v8')
    if db.execute("""SELECT 1 FROM staging.article_details s
            CROSS JOIN LATERAL jsonb_to_recordset(s.payload) AS a(public_id text,code text)
            LEFT JOIN catalog.article c ON c.public_id=a.public_id AND c.brand='GS' AND c.code=a.code
            WHERE s.section='article' AND c.public_id IS NULL LIMIT 1""").fetchone():
        raise ValueError('Не совпадают постоянные идентификаторы и коды GS')
    return counts


def archive(db,src,fresh):
    counts={}
    for section,rows in snapshot(src):
        counts[section]=len(rows)
        if section in EXPECTED and counts[section]!=EXPECTED[section]:
            raise ValueError('Состав снимка v8 отличается от проверенного выпуска: '+section)
        if section=='article':
            pairs={(r['public_id'],r['code']) for r in rows}
            actual={(r['public_id'],r['code']) for r in db.execute(
                "SELECT public_id,code FROM catalog.article WHERE brand='GS'")}
            if not rows or len(pairs)!=len(rows) or not pairs.issubset(actual):
                raise ValueError('Не совпадают постоянные идентификаторы и коды GS')
        data=json.dumps(rows,ensure_ascii=False,allow_nan=False,separators=(',',':'))
        if fresh:
            db.execute('INSERT INTO staging.article_details(section,payload) VALUES(%s,%s::jsonb)',
                       (section,data))
        if not db.execute("""SELECT 1 FROM staging.article_details
                             WHERE section=%s AND payload=%s::jsonb""",(section,data)).fetchone():
            raise ValueError('Снимок изменился. Автоматическая замена отключена для '+section)
    if db.execute('SELECT count(*) AS n FROM staging.article_details').fetchone()['n']!=len(counts):
        raise ValueError('Не совпадает состав снимка')
    return counts


def populate(db,counts):
    db.execute("""INSERT INTO catalog.article_number
                   (id,public_id,kind,label,value,search_key,relationship,status,evidence,reviewer,note,reviewed_at)
        SELECT id,public_id,kind,label,value,search_key,relationship,status,evidence,reviewer,note,reviewed_at
        FROM jsonb_populate_recordset(NULL::catalog.article_number,
            (SELECT payload FROM staging.article_details WHERE section='article_number')) ORDER BY id""")
    # Новые номера не пересекаются даже с архивными идентификаторами источника.
    db.execute("""SELECT setval(pg_get_serial_sequence('catalog.article_number','id'),
        coalesce(max((r->>'id')::bigint),0)+1,false)
        FROM staging.article_details s CROSS JOIN LATERAL jsonb_array_elements(s.payload) AS r
        WHERE s.section='claim'""")
    for table in ('spec_template','spec_observation'):
        db.execute(f"""INSERT INTO catalog.{table}
            SELECT * FROM jsonb_populate_recordset(NULL::catalog.{table},
                (SELECT payload FROM staging.article_details WHERE section=%s))""",(table,))
    for table in ('staging.article_details','catalog.spec_template','catalog.spec_observation'):
        db.execute(f"""CREATE TRIGGER keep_snapshot BEFORE INSERT OR UPDATE OR DELETE OR TRUNCATE
                       ON {table} FOR EACH STATEMENT EXECUTE FUNCTION audit.reject_erasure()""")
    db.execute("""INSERT INTO audit.change_log(entity,action,record_key,new_values)
                  VALUES('article_details','INSERT','sqlite-v8',%s::jsonb)""",(json.dumps(counts),))


def verify(db,counts):
    for table in ('spec_template','spec_observation'):
        if db.execute(f"""WITH expected AS (
            SELECT * FROM jsonb_populate_recordset(NULL::catalog.{table},
                (SELECT payload FROM staging.article_details WHERE section=%s)))
            (SELECT * FROM expected EXCEPT ALL SELECT * FROM catalog.{table})
            UNION ALL (SELECT * FROM catalog.{table} EXCEPT ALL SELECT * FROM expected)
            LIMIT 1""",(table,)).fetchone():
            raise ValueError('Не совпадают исходные данные '+table)

    # Сравниваем с начальной редакцией только те номера, которые не правили в PIM.
    if db.execute("""WITH original AS (
            SELECT * FROM jsonb_populate_recordset(NULL::catalog.article_number,
                (SELECT payload FROM staging.article_details WHERE section='article_number'))),
        edited AS (
            SELECT DISTINCT (new_values->>'id')::bigint AS id FROM audit.change_log
            WHERE entity='article_number' AND action='UPDATE')
        SELECT 1 FROM original s LEFT JOIN catalog.article_number n USING(id)
        LEFT JOIN edited e ON e.id=s.id
        WHERE n.id IS NULL OR (s.public_id,s.kind) IS DISTINCT FROM (n.public_id,n.kind)
           OR (e.id IS NULL AND (to_jsonb(s)-'rev') IS DISTINCT FROM (to_jsonb(n)-'rev'))
        LIMIT 1""").fetchone():
        raise ValueError('Нарушена связь импортированных номеров с карточками')
    result=db.execute("""SELECT count(*) AS n FROM audit.change_log a
        JOIN audit.change_log m ON m.batch=a.batch AND a.id<m.id AND m.entity='article_details'
          AND m.record_key='sqlite-v8' AND m.action='INSERT'
        JOIN staging.article_number_history h ON h.event_id=a.id AND h.number_id=(a.new_values->>'id')::bigint
        WHERE m.new_values=%s::jsonb AND m.actor IS NOT NULL AND a.actor IS NOT NULL
          AND a.entity='article_number' AND a.action='INSERT'""",(json.dumps(counts),)).fetchone()
    if result['n']!=counts['article_number']:
        raise ValueError('Не подтверждён пакет загрузки номеров')
    if db.execute("""SELECT count(*) AS n FROM pg_trigger WHERE tgenabled IN ('O','A')
        AND (tgrelid,tgname) IN (
            ('catalog.article_number'::regclass,'record_number'),('catalog.article_spec'::regclass,'record_spec'),
            ('catalog.article_number'::regclass,'keep_numbers'),('catalog.article_spec'::regclass,'keep_specs'),
            ('staging.article_number_history'::regclass,'keep_decisions'),
            ('staging.article_details'::regclass,'keep_snapshot'),('catalog.spec_template'::regclass,'keep_snapshot'),
            ('catalog.spec_observation'::regclass,'keep_snapshot'))""").fetchone()['n']!=8:
        raise ValueError('Не все триггеры защиты и истории включены')


def migrate(db,path):
    """Первый запуск создаёт таблицы, повторный только сверяет их. Без собственного COMMIT."""
    if db.autocommit or not db.execute("SELECT nullif(current_setting('pim.actor',true),'') AS actor").fetchone()['actor']:
        raise ValueError('Требуются транзакция и автор миграции')
    fresh=not db.execute("SELECT to_regclass('staging.article_details') AS snapshot").fetchone()['snapshot']
    if not path.exists():
        if fresh:
            raise ValueError('Для первой загрузки карточек нужен снимок pim.sqlite3 версии 8')
        counts=_installed_counts(db)
        db.execute("SET LOCAL TIME ZONE 'UTC'")
        verify(db,counts)
        return counts
    with closing(sqlite3.connect(path.resolve().as_uri()+'?mode=ro',uri=True)) as src:
        src.row_factory=sqlite3.Row
        src.execute('BEGIN')
        if src.execute('PRAGMA user_version').fetchone()[0]!=8 or src.execute('PRAGMA foreign_key_check').fetchone():
            raise ValueError('Ожидается целостная база PIM версии 8')
        if fresh:
            db.execute(SCHEMA.read_text(encoding='utf-8-sig'))
        counts=archive(db,src,fresh)
    # Метки времени SQLite CURRENT_TIMESTAMP записаны в UTC.
    db.execute("SET LOCAL TIME ZONE 'UTC'")
    if fresh:
        populate(db,counts)
    verify(db,counts)
    return counts
