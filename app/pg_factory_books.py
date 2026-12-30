"""Неизменяемые выпуски каталогов поставщиков. Связи по заказам не меняют карточки GS."""
import json
import re
from collections import defaultdict
from hashlib import sha256
from pathlib import Path

from article_numbers import key
from factories import BOOKS


ROOT = Path(__file__).resolve().parents[2]/'suspention_parts_data'/'data'/'source'
DIGESTS = {
    'struts':'2a984d40d6b3b64a06a7afb967bd62ed01f7707b693167c396a3ede0ea5eb153',
    'compressors-old':'7477717a9c051d126503c40022f6ab8e34edc4279b8926f5b4936479bd367fee',
    'springs':'62a39535556c684665b08c8626550e77bbb20f55a7478bd407b62764ead7a47f',
    'valves-old':'15aaecd7baf1d65e491a72dbc7ccb56a4cb6b27d60ffe810f9784f9e4695f26b',
    'compressors-new':'19a22f8531887d624faecae7ae3a096b7e07fd853fa0ee58d074f441dae88976',
    'suspension':'f1a8755cbd307f9b4b6ecc0bc0690356ceeb24ced2bc8094ea9f53efeede9d5d',
    'valves-new':'f9cbfeba11e968398dd7b10bb65dc7ae71f0590770dc649b4ab6724d88d50be0',
    'parts':'ce1f4f76eda385300044e18a90d14020c18818e23d805bc58f371e23898f441e',
}
TYPES = {
    'Air Strut':'strut', 'Air Spring':'air_spring', 'Front Air Spring':'air_spring',
    'Rear Air Spring':'air_spring', 'Air Compressor':'compressor', 'Valve Block':'valve_block',
    'Height Sensor':'height_sensor', 'Shock Absorber':'shock_absorber',
    'Spring Shock Absorber':'shock_absorber',
}
OLD = {'struts':'strut','compressors-old':'compressor','springs':'air_spring','valves-old':'valve_block'}


def _text(value):
    if isinstance(value,float) and value.is_integer():
        return str(int(value))
    return '' if value is None else str(value).strip()


def _sheet(path):
    # У этих восьми выпусков только первый лист непустой. У старых XLS ячейки
    # OE и описаний иногда объединены по вертикали. Учитываем их точный адрес.
    merged = {}
    if path.suffix=='.xls':
        import xlrd
        book = xlrd.open_workbook(str(path),formatting_info=True)
        sheet = book.sheet_by_index(0)
        for start,end,col,right in sheet.merged_cells:
            if right==col+1:
                for i in range(start+1,end):
                    merged[i+1,col] = start+1
        rows = [sheet.row_values(i) for i in range(sheet.nrows)]
        return sheet.name,rows,merged
    import openpyxl
    from zipfile import ZipFile
    from openpyxl.utils import column_index_from_string
    with ZipFile(path) as archive:
        xml = archive.read('xl/worksheets/sheet1.xml')
        for col,first,last in re.findall(rb'<mergeCell ref="([A-Z]+)(\d+):\1(\d+)"',xml):
            for i in range(int(first)+1,int(last)+1):
                merged[i,column_index_from_string(col.decode())-1] = int(first)
    book = openpyxl.load_workbook(path,read_only=True,data_only=True)
    try:
        sheet = book.worksheets[0]
        return sheet.title,list(sheet.iter_rows(max_col=10,values_only=True)),merged
    finally:
        book.close()


def _supplier(raw):
    # Не превращаем пояснения вроде «Premium Edition» в артикулы.
    for cell in re.split(r'[()（）\r\n]+',raw):
        value = cell.strip().removeprefix('之前编码')
        if re.fullmatch(r'[A-Za-z]+[0-9][A-Za-z0-9-]*',value):
            yield value.rstrip('-')
        elif re.fullmatch(r'[A-Za-z]+[0-9][A-Za-z0-9-]*[\u4e00-\u9fff]+',value):
            yield value


def _oe(raw):
    # В проверенных книгах есть перенос внутри номера и две маркировки
    # на одной строке. Оригинал целиком остаётся в oe_raw.
    raw = raw.replace(',4\nL0698007,',',4L0698007,')
    for item in re.split(r'[\r\n,，、;/；]+',raw):
        item = re.sub(r'^\([LR]\)\s*','',item.strip())
        item = re.sub(r'^WABCO\s+','',item)
        item = item.replace('970358 15108 97035815107','97035815108 97035815107')
        tokens = item.replace('(',' ').replace(')',' ').split()
        if tokens and all(re.fullmatch(r'[a-zA-Z0-9.-]{6,25}',t) and re.search(r'\d',t) for t in tokens):
            yield from tokens
        elif (re.fullmatch(r'[a-zA-Z0-9.-]{1,9}(?:\s+[a-zA-Z0-9.-]{1,9})*',item)
              and sum(ch.isdigit() for ch in item)>=5):
            yield item


def _positions(book,path):
    sheet,rows,merged = _sheet(path)
    brand = ''
    for n,row in enumerate(rows,1):
        if n<=(5 if book in OLD else 2):
            continue
        cells = [_text(rows[merged.get((n,i),n)-1][i]) for i in range(len(row))]
        if book=='parts':
            # Строки-продолжения внутри объединённой позиции описывают её шасси.
            if not row[7]:
                continue
            category,sku,oe,pos = TYPES[cells[1]],7,9,cells[5]
            details = [cells[i] for i in (1,8,2,3,4)]
            for j in range(n+1,len(rows)+1):
                if merged.get((j,7))!=n:
                    break
                details.extend(map(_text,rows[j-1][3:5]))
        elif book in OLD:
            brand = cells[0]
            category,sku,oe,pos = OLD[book],1,2,cells[3]
            details = [cells[4]]
        else:
            if cells[0] and not any(cells[1:]) and not (book=='valves-new' and any(_supplier(cells[0]))):
                brand = cells[0]
                continue
            if book=='valves-new':
                category,sku,oe,pos = 'valve_block',0,1,''
                details = cells[3:5]
            elif book=='compressors-new':
                category,sku,oe,pos = 'compressor',1,2,cells[7]
                details = cells[4:7]
            else:
                category,sku,oe,pos = TYPES[cells[0]],1,2,cells[6]
                details = [cells[0],cells[4],cells[5]]
        if not cells[sku] and not cells[oe]:
            continue
        numbers = []
        for kind,index,parse in [('supplier',sku,_supplier),('oe',oe,_oe)]:
            address = f'{sheet}!{chr(65+index)}{merged.get((n,index),n)}'
            values = dict.fromkeys(parse(cells[index]))
            if kind=='supplier' and cells[index] and not values:
                raise ValueError(f'Не распознан артикул поставщика {book} {address}')
            for ordinal,value in enumerate(values,1):
                numbers.append((kind,value,key(value),address,ordinal))
        description = '\n'.join(dict.fromkeys(filter(None,details)))
        yield (book,sheet,n,category,brand,description,pos,cells[sku],cells[oe]),numbers


_LINKS = """
    SELECT DISTINCT o.name,si.order_code,a.code,a.category_code,i.public_id,
                    src.id AS source_id,src.location,src.revision,e.locator
    FROM reference.sourcing s
    JOIN reference.supplier_item si ON si.id=s.item_id
    JOIN reference.organization o ON o.id=si.supplier_id
    JOIN reference.article a ON a.id=s.article_id AND a.brand='GS'
    JOIN reference.article_identity i ON i.article_id=a.id
    JOIN reference.current_claim c ON c.id=s.identifier_claim AND c.article_id=a.id
    JOIN reference.current_claim item ON item.article_id=a.id
    JOIN reference.evidence e ON e.claim_id=item.id AND e.active=1
    JOIN reference.source src ON src.id=e.source_id AND src.origin=o.name
    WHERE a.lifecycle<>'archived' AND s.status IN ('unverified','qualified')
      AND c.kind='identifier' AND c.audit_only=0 AND c.label=o.name AND c.value=si.order_code
      AND c.status IN ('candidate','needs_review','confirmed')
      AND item.audit_only=0 AND item.status IN ('candidate','needs_review','confirmed')
      AND EXISTS (SELECT 1 FROM reference.evidence oe JOIN reference.source os ON os.id=oe.source_id
                  WHERE oe.claim_id=c.id AND oe.active=1 AND os.origin='Factory order')
    ORDER BY source_id,e.locator
"""


def _links(records):
    books = {(name,'data/source/'+filename):book for name,group in BOOKS.items()
             for book,(filename,*_) in group.items()}
    links = defaultdict(dict)
    for r in records:
        book = books.get((r['name'],r['location']))
        if not book:
            continue
        # У XLS зарегистрировано несколько версий. Координата из снимка сама
        # по себе не доказывает связь — перепроверяем полный код заказа в строке.
        if book not in ('compressors-old','springs') and r['revision']!=DIGESTS[book]:
            raise ValueError('Другая редакция источника '+book)
        loc = re.fullmatch(r'(.+)!([A-Z]+)(\d+)(?::\2(\d+))?',r['locator'] or '')
        if not loc:
            continue
        sheet,_,start,end = loc.groups()
        for n in range(int(start),int(end or start)+1):
            for value in _supplier(r['order_code']):
                rows = links[book,sheet,n,value.casefold()]
                rows.setdefault(r['public_id'],(r['public_id'],r['code'],r['category_code'],
                                                r['source_id'],r['locator']))
    return links


def _matches(row,numbers,links):
    matches = {}
    for kind,value,*_ in numbers:
        if kind=='supplier':
            matches.update(links.get((*row[:3],value.casefold()),{}))
    return list(matches.values())


_DDL = """
    CREATE TABLE catalog.factory_book (
        book text PRIMARY KEY, org_id bigint NOT NULL REFERENCES reference.organization,
        source_sha256 text NOT NULL UNIQUE
    );
    CREATE TABLE catalog.factory_row (
        id bigint PRIMARY KEY, book text NOT NULL REFERENCES catalog.factory_book,
        sheet text NOT NULL, row_no integer NOT NULL CHECK(row_no>0), category_code text NOT NULL,
        brand text NOT NULL, description text NOT NULL, position text NOT NULL,
        supplier_raw text NOT NULL, oe_raw text NOT NULL,
        photo bytea CHECK(octet_length(photo) BETWEEN 1 AND 500000),
        photo_sha256 text GENERATED ALWAYS AS (encode(pg_catalog.sha256(photo),'hex')) STORED,
        UNIQUE(book,sheet,row_no)
    );
    CREATE INDEX factory_row_category ON catalog.factory_row(book,category_code,row_no);
    CREATE TABLE catalog.factory_number (
        row_id bigint REFERENCES catalog.factory_row, kind text CHECK(kind IN ('supplier','oe')),
        value text NOT NULL, search_key text NOT NULL, locator text NOT NULL, ordinal integer,
        PRIMARY KEY(row_id,kind,ordinal)
    );
    CREATE INDEX factory_number_search ON catalog.factory_number(search_key);
    CREATE TABLE catalog.factory_gs (
        row_id bigint REFERENCES catalog.factory_row, public_id text REFERENCES catalog.article,
        code text NOT NULL, category_code text NOT NULL, source_id bigint NOT NULL REFERENCES reference.source,
        locator text NOT NULL, PRIMARY KEY(row_id,public_id)
    );
    CREATE INDEX factory_gs_article ON catalog.factory_gs(public_id);
    CREATE TABLE catalog.factory_image (
        row_id bigint REFERENCES catalog.factory_row, ordinal integer CHECK(ordinal>=2),
        photo bytea NOT NULL CHECK(octet_length(photo) BETWEEN 1 AND 500000),
        photo_sha256 text GENERATED ALWAYS AS (encode(pg_catalog.sha256(photo),'hex')) STORED,
        PRIMARY KEY(row_id,ordinal)
    );
"""

_TABLES = {
    'factory_book':('book,org_id,source_sha256','book'),
    'factory_row':('id,book,sheet,row_no,category_code,brand,description,position,supplier_raw,oe_raw,photo','id'),
    'factory_number':('row_id,kind,value,search_key,locator,ordinal','row_id,kind,ordinal'),
    'factory_gs':('row_id,public_id,code,category_code,source_id,locator','row_id,public_id'),
    'factory_image':('row_id,ordinal,photo','row_id,ordinal'),
}


def _create(db,paths):
    from factory_images import extract
    orgs = {r['name']:r['id'] for r in db.execute('SELECT id,name FROM reference.organization')}
    links = _links(db.execute(_LINKS))
    db.execute(_DDL)
    row_id = 0
    for name,group in BOOKS.items():
        for book in group:
            batch = {t:[] for t in _TABLES}
            batch['factory_book'].append((book,orgs[name],DIGESTS[book]))
            path = paths[book]
            photos = extract(path)
            for row,numbers in _positions(book,path):
                row_id += 1
                images = photos.pop(row[1:3],[])
                if isinstance(images,bytes):
                    images = [images]
                batch['factory_row'].append((row_id,*row,images[0] if images else None))
                batch['factory_number'].extend((row_id,*num) for num in numbers)
                batch['factory_gs'].extend((row_id,*link) for link in _matches(row,numbers,links))
                batch['factory_image'].extend((row_id,i,img) for i,img in enumerate(images[1:],2))
            if photos:
                raise ValueError(f'Есть фотографии без строки каталога {book}')
            for table,(columns,_) in _TABLES.items():
                with db.cursor().copy(f'COPY catalog.{table} ({columns}) FROM STDIN') as cp:
                    for record in batch[table]:
                        cp.write_row(record)
    for table in _TABLES:
        access = ('(id,book,sheet,row_no,category_code,brand,description,position,photo,photo_sha256)'
                  if table=='factory_row' else '')
        db.execute(f"""
            REVOKE ALL ON catalog.{table} FROM PUBLIC,gs_pim_app;
            GRANT SELECT {access} ON catalog.{table} TO gs_pim_app;
            CREATE TRIGGER keep_{table} BEFORE INSERT OR UPDATE OR DELETE OR TRUNCATE
            ON catalog.{table} FOR EACH STATEMENT EXECUTE FUNCTION audit.reject_erasure()
        """)


def _manifest(db):
    result = {}
    for table,(columns,order) in _TABLES.items():
        checks = db.execute("""
            SELECT has_table_privilege('gs_pim_app',oid,'DELETE,TRUNCATE,TRIGGER')
                OR has_any_column_privilege('gs_pim_app',oid,'INSERT,UPDATE') AS unsafe,
                EXISTS (SELECT FROM pg_trigger WHERE tgrelid=pg_class.oid AND tgtype=62
                    AND tgenabled IN ('O','A') AND tgqual IS NULL AND tgattr::text=''
                    AND tgfoid='audit.reject_erasure()'::regprocedure) AS protected,
                NOT EXISTS (SELECT FROM pg_attribute WHERE attrelid=pg_class.oid AND attnum>0
                    AND NOT attisdropped AND has_column_privilege('gs_pim_app',attrelid,attnum,'SELECT')
                        IS DISTINCT FROM (attname NOT IN ('supplier_raw','oe_raw'))) AS readable
            FROM pg_class WHERE oid=%s::regclass
        """,('catalog.'+table,)).fetchone()
        if checks['unsafe'] or not checks['protected'] or not checks['readable']:
            raise ValueError('Нарушена защита таблицы '+table)
        fields = columns.replace(',photo',',photo_sha256')
        result[table] = db.execute(f"""
            SELECT count(*) AS rows,encode(pg_catalog.sha256(convert_to(
                string_agg(jsonb_build_array({fields})::text,chr(10) ORDER BY {order}),'UTF8')),'hex') AS sha256
            FROM catalog.{table}
        """).fetchone()
    books = {r['book']:r['source_sha256'] for r in db.execute('SELECT book,source_sha256 FROM catalog.factory_book')}
    images = db.execute('SELECT count(photo) AS n FROM catalog.factory_row').fetchone()['n']
    if (books!=DIGESTS or images!=3335 or result['factory_row']['rows']!=3618
            or result['factory_gs']['rows']!=835 or result['factory_image']['rows']!=1):
        raise ValueError('Проверьте состав позиций, фотографий и связей с GS по заказам')
    return result


def install(db):
    """Первый запуск требует все восемь проверенных книг. Далее достаточно PostgreSQL."""
    if db.autocommit:
        raise ValueError('Для загрузки каталогов нужна транзакция')
    db.execute('SELECT pg_advisory_xact_lock(706702)')
    state = db.execute("""
        SELECT to_regclass('catalog.library_page') IS NOT NULL AS ready,
               to_regclass('catalog.factory_book') IS NOT NULL AS installed,
               nullif(current_setting('pim.actor',true),'') AS actor
    """).fetchone()
    if not state['ready'] or not state['actor']:
        raise ValueError('Сначала загрузите справочники и укажите автора загрузки')
    paths = {book:ROOT/filename for group in BOOKS.values() for book,(filename,*_) in group.items()}
    if paths.keys()!=DIGESTS.keys():
        raise ValueError('Изменился перечень каталогов поставщиков')
    for book,path in paths.items():
        if not path.exists():
            if not state['installed']:
                raise ValueError('Для первой загрузки нужен каталог '+book)
        elif sha256(path.read_bytes()).hexdigest()!=DIGESTS[book]:
            raise ValueError('Изменилась редакция каталога '+book)
    if not state['installed']:
        _create(db,paths)
    manifest = _manifest(db)
    if not state['installed']:
        db.execute("""INSERT INTO audit.change_log(entity,action,record_key,new_values)
            VALUES ('article_details','INSERT','factory_books',%s::jsonb)""",(json.dumps(manifest),))
    journal = db.execute("""SELECT actor,new_values FROM audit.change_log
        WHERE entity='article_details' AND action='INSERT' AND record_key='factory_books'""").fetchall()
    if len(journal)!=1 or not journal[0]['actor'] or journal[0]['new_values']!=manifest:
        raise ValueError('Нарушена целостность каталогов поставщиков или журнала загрузки')
    return {table:stats['rows'] for table,stats in manifest.items()}
