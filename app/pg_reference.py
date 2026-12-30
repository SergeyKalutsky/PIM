"""Неизменяемые снимки пилота и ассортимента внутри gs_pim. Транзакцией управляет pg_setup."""
from contextlib import closing
from hashlib import sha256
import json
from pathlib import Path
import sqlite3
import struct


ROOT = Path(__file__).resolve().parents[1]
# Белый список схем SQLite. Для колонок i/r/t обозначают INTEGER/REAL/TEXT,
# ! означает NOT NULL. После колонок указаны первичный и дополнительные уникальные ключи.
TABLES = {
    'reference': {
        'allowed_value': ('characteristic:t! value:t!', 'characteristic value'),
        'article': ('id:i brand:t! code:t! category:t! name:t lifecycle:t! order_row:i category_code:t', 'id', 'brand code'),
        'article_identity': ('article_id:i public_id:t!', 'article_id', 'public_id'),
        'assembly_pair': ('parent:i child:i facts:t active:i', 'parent child'),
        'assembly_review': ('id:i parent:i child:i status:t linked_numbers:t reviewer:t note:t reviewed_at:t', 'id'),
        'attachment': ('id:i revision_id:i! article_id:i sourcing_id:i factory_id:i source_id:i locator:t scope:t', 'id'),
        'attribute': ('id:i name:t! unit:t value_type:t!', 'id', 'name'),
        'category': ('code:t! parent:t name:t! name_ru:t!', 'code'),
        'category_rule': ('category_code:t! characteristic:t! required:i!', 'category_code characteristic'),
        'change_log': ('id:i stamp:t! actor:t! source:t! batch:t! entity:t! action:t! record_key:t! changes:t!', 'id'),
        'characteristic': ('code:t! attribute_id:i! description:t! integral:i! positive:i!', 'code', 'attribute_id'),
        'claim': ('id:i article_id:i! kind:t! relationship:t qualifiers:t label:t value:t! search_key:t audit_only:i!', 'id'),
        'design': ('id:i product_id:i! version:t! author:t! notes:t category_code:t', 'id', 'product_id version'),
        'design_file': ('design_id:i! revision_id:i!', 'design_id revision_id'),
        'design_release': ('design_id:i approved_by:t! approved_at:t!', 'design_id'),
        'dimension_candidate': ('title_id:i! axis:i! component:i! raw_token:t! magnitude:r! unit:t characteristic:t', 'title_id axis component'),
        'document': ('id:i kind:t! document_number:t! title:t owner_id:i', 'id', 'owner_id document_number'),
        'evidence': ('claim_id:i! source_id:i! locator:t raw:t active:i!', ''),
        'factory': ('id:i operator_id:i! site:t! address:t country:t quality_notes:t', 'id', 'operator_id site'),
        'factory_formula': ('id:i factory_id:i! local_code:t! version:t! family:t! grade:t! reference_grade:t hardness:r! scale:t! lower_limit:r! upper_limit:r! method:t! temp_min:r! temp_max:r! transient_max:r cure_system:t disclosure:t! declaration_id:i! recipe_revision:i', 'id', 'factory_id local_code version'),
        'fitment': ('article_id:i vehicle_id:i source_id:i! restrictions:t', 'article_id vehicle_id source_id'),
        'formula_review': ('id:i test_id:i! design_id:i! sourcing_id:i! min_c:r! max_c:r! decision:t! reviewer:t! basis:t! reviewed_at:t!', 'id'),
        'formula_test': ('id:i formula_id:i! lot:t! fluid_id:t! exact_fluid:t! test_method:t! exposure_c:r! hours:r! initial_hardness:r! final_hardness:r! volume_change_pct:r! report_id:i!', 'id'),
        'grade_fluid': ('grade_id:t! fluid_id:t! rating:t! max_c:r exposure_c:r hours:r volume_change_pct:r hardness_delta_a:r note:t! source_url:t!', 'grade_id fluid_id'),
        'grade_hardness': ('grade_id:t! scale:t! nominal:r! tolerance:r method:t source_url:t!', 'grade_id scale'),
        'identity_review': ('id:i record_id:i! candidate_id:i! decision:t! reviewer:t! reason:t! decided_at:t!', 'id'),
        'kit_archive': ('claim_id:i source_id:i locator:t raw:t brand:t number:t search_key:t', ''),
        'managed_brand': ('brand:t!', 'brand'),
        'match_basis': ('claim_id:i search_key:t number:t source_id:i basis:t active:i', 'claim_id search_key source_id basis'),
        'material_grade': ('id:t! maker:t! family:t! grade:t! scope:t! temp_min:r! temp_max:r! transient_min:r transient_max:r temp_note:t! source_url:t!', 'id', 'maker grade scope'),
        'observation_mapping': ('label:t! characteristic:t!', 'label characteristic'),
        'organization': ('id:i name:t! legal_name:t country:t', 'id', 'name'),
        'price_break': ('quote_id:i! from_qty:i! unit_price_micros:i!', 'quote_id from_qty'),
        'product': ('id:i engineering_code:t! name:t!', 'id', 'engineering_code'),
        'product_link': ('article_id:i! product_id:i! status:t! reviewer:t reason:t', 'article_id product_id'),
        'profile_model': ('label:t! edition:t! rev:i! base:t! backing:t dust:i springs:i external_steel:i catalogue_page:i! lip_form:t! section_kind:t!', 'label edition rev'),
        'profile_reference': ('label:t! edition:t! rev:i! source_url:t! printed_page:i! drawing:t! feature:t! description:t! example_gs:t! asset:t! sha256:t!', 'label edition rev', 'asset'),
        'quotation': ('id:i sourcing_id:i! reference:t! quoted_on:t! valid_until:t currency:t! order_unit:t! min_qty:i! pack_multiple:i! lead_days:i incoterm:t named_place:t payment_terms:t drawing_revision_id:i quote_file_id:i design_id:i', 'id'),
        'quote_formula': ('quote_id:i review_id:i!', 'quote_id'),
        'range_item': ('id:i brand:t! code:t!', 'id', 'brand code'),
        'range_title': ('id:i item_id:i! title:t! category_code:t file:t! sheet:t! row_no:i!', 'id', 'item_id title'),
        'requirement': ('design_id:i! attribute_id:i! text_value:t target:r minimum:r maximum:r unit:t method:t', 'design_id attribute_id'),
        'review': ('id:i claim_id:i! status:t! reviewer:t! note:t reviewed_at:t!', 'id'),
        'revision': ('id:i document_id:i! version:t! uri:t! media_type:t sha256:t source_id:i status:t! approved_by:t approved_at:t', 'id', 'document_id version'),
        'seal_callout': ('design_id:i! attribute_id:i! revision_id:i! sheet:t! mark:t!', 'design_id attribute_id', 'design_id revision_id sheet mark'),
        'seal_candidate': ('title_id:i application:t! profile_label:t suffix:t id_um:i! od_um:i! od2_um:i h_um:i! h2_um:i unit_basis:t! review_reason:t', 'title_id'),
        'seal_compound': ('code:t! family:t! grade:t! hardness:r scale:t datasheet_revision:i', 'code'),
        'seal_fluid': ('id:t! name:t!', 'id', 'name'),
        'seal_model_review': ('design_id:i! label:t! edition:t! rev:i! reviewer:t! evidence:t! reviewed_at:t!', 'design_id label edition rev'),
        'seal_profile': ('code:t! description:t! lip_count:i dust_lip:i spring_loaded:i case_construction:t rotation:t', 'code'),
        'seal_spec': ('design_id:i profile_code:t! lip_compound:t! case_material:t spring_material:t fluid:t pressure_condition:t speed_condition:t', 'design_id'),
        'source': ('id:i origin:t! location:t revision:t', 'id'),
        'source_article': ('id:i system_name:t! external_id:t! reported_brand:t! reported_code:t! source_version:t article_id:i', 'id', 'system_name external_id'),
        'sourcing': ('id:i article_id:i! item_id:i! factory_id:i identifier_claim:i manufacturer_code:t status:t!', 'id', 'id article_id', 'article_id item_id factory_id'),
        'specification': ('id:i article_id:i! sourcing_id:i attribute_id:i! text_value:t numeric_value:r lower_limit:r upper_limit:r revision_id:i claim_id:i', 'id'),
        'supplier_item': ('id:i supplier_id:i! order_code:t! description:t', 'id', 'supplier_id order_code'),
        'template_review': ('category_code:t! approved_by:t approved_at:t', 'category_code'),
        'vehicle': ('id:i provider:t! external_id:t! make:t! model:t! variant:t start_month:t end_month:t engine_codes:t body:t drive:t gearbox:t fuel:t hp:i cc:i', 'id', 'provider external_id'),
        'vehicle_date_issue': ('vehicle_id:i raw_start:t raw_end:t', 'vehicle_id'),
    },
    'assortment': {
        'change_log': ('id:i stamp:t! actor:t! source:t! batch:t! entity:t! action:t! record_key:t! changes:t!', 'id'),
        'description': ('file:t sheet:t row_no:i brand:t code:t related_brand:t related_code:t title:t flag:t', 'file sheet row_no'),
        'inventory': ('file:t sheet:t rows:i missing_key:i', 'file sheet'),
        'occurrence': ('file:t brand:t code:t hits:i', 'file brand code'),
    },
}
REFERENCES = (
    ('allowed_value', 'characteristic', 'characteristic', 'code'),
    ('article', 'category_code', 'category', 'code'),
    ('article_identity', 'article_id', 'article', 'id'),
    ('assembly_pair', 'child', 'article', 'id'),
    ('assembly_pair', 'parent', 'article', 'id'),
    ('assembly_review', 'parent child', 'assembly_pair', 'parent child'),
    ('attachment', 'source_id', 'source', 'id'),
    ('attachment', 'factory_id', 'factory', 'id'),
    ('attachment', 'sourcing_id', 'sourcing', 'id'),
    ('attachment', 'article_id', 'article', 'id'),
    ('attachment', 'revision_id', 'revision', 'id'),
    ('category', 'parent', 'category', 'code'),
    ('category_rule', 'characteristic', 'characteristic', 'code'),
    ('category_rule', 'category_code', 'category', 'code'),
    ('characteristic', 'attribute_id', 'attribute', 'id'),
    ('claim', 'article_id', 'article', 'id'),
    ('design', 'category_code', 'category', 'code'),
    ('design', 'product_id', 'product', 'id'),
    ('design_file', 'revision_id', 'revision', 'id'),
    ('design_file', 'design_id', 'design', 'id'),
    ('design_release', 'design_id', 'design', 'id'),
    ('dimension_candidate', 'characteristic', 'characteristic', 'code'),
    ('dimension_candidate', 'title_id', 'range_title', 'id'),
    ('document', 'owner_id', 'organization', 'id'),
    ('evidence', 'source_id', 'source', 'id'),
    ('evidence', 'claim_id', 'claim', 'id'),
    ('factory', 'operator_id', 'organization', 'id'),
    ('factory_formula', 'recipe_revision', 'revision', 'id'),
    ('factory_formula', 'declaration_id', 'revision', 'id'),
    ('factory_formula', 'reference_grade', 'material_grade', 'id'),
    ('factory_formula', 'factory_id', 'factory', 'id'),
    ('fitment', 'source_id', 'source', 'id'),
    ('fitment', 'vehicle_id', 'vehicle', 'id'),
    ('fitment', 'article_id', 'article', 'id'),
    ('formula_review', 'sourcing_id', 'sourcing', 'id'),
    ('formula_review', 'design_id', 'design_release', 'design_id'),
    ('formula_review', 'test_id', 'formula_test', 'id'),
    ('formula_test', 'report_id', 'revision', 'id'),
    ('formula_test', 'fluid_id', 'seal_fluid', 'id'),
    ('formula_test', 'formula_id', 'factory_formula', 'id'),
    ('grade_fluid', 'fluid_id', 'seal_fluid', 'id'),
    ('grade_fluid', 'grade_id', 'material_grade', 'id'),
    ('grade_hardness', 'grade_id', 'material_grade', 'id'),
    ('identity_review', 'candidate_id', 'article', 'id'),
    ('identity_review', 'record_id', 'source_article', 'id'),
    ('kit_archive', 'source_id', 'source', 'id'),
    ('kit_archive', 'claim_id', 'claim', 'id'),
    ('match_basis', 'source_id', 'source', 'id'),
    ('match_basis', 'claim_id', 'claim', 'id'),
    ('observation_mapping', 'characteristic', 'characteristic', 'code'),
    ('price_break', 'quote_id', 'quotation', 'id'),
    ('product_link', 'product_id', 'product', 'id'),
    ('product_link', 'article_id', 'article', 'id'),
    ('profile_model', 'label edition rev', 'profile_reference', 'label edition rev'),
    ('quotation', 'design_id', 'design_release', 'design_id'),
    ('quotation', 'quote_file_id', 'revision', 'id'),
    ('quotation', 'drawing_revision_id', 'revision', 'id'),
    ('quotation', 'sourcing_id', 'sourcing', 'id'),
    ('quote_formula', 'review_id', 'formula_review', 'id'),
    ('quote_formula', 'quote_id', 'quotation', 'id'),
    ('range_title', 'category_code', 'category', 'code'),
    ('range_title', 'item_id', 'range_item', 'id'),
    ('requirement', 'attribute_id', 'attribute', 'id'),
    ('requirement', 'design_id', 'design', 'id'),
    ('review', 'claim_id', 'claim', 'id'),
    ('revision', 'source_id', 'source', 'id'),
    ('revision', 'document_id', 'document', 'id'),
    ('seal_callout', 'design_id revision_id', 'design_file', 'design_id revision_id'),
    ('seal_callout', 'design_id attribute_id', 'requirement', 'design_id attribute_id'),
    ('seal_candidate', 'title_id', 'range_title', 'id'),
    ('seal_compound', 'datasheet_revision', 'revision', 'id'),
    ('seal_model_review', 'label edition rev', 'profile_model', 'label edition rev'),
    ('seal_model_review', 'design_id', 'seal_spec', 'design_id'),
    ('seal_spec', 'lip_compound', 'seal_compound', 'code'),
    ('seal_spec', 'profile_code', 'seal_profile', 'code'),
    ('seal_spec', 'design_id', 'design', 'id'),
    ('source_article', 'article_id', 'article', 'id'),
    ('sourcing', 'identifier_claim', 'claim', 'id'),
    ('sourcing', 'factory_id', 'factory', 'id'),
    ('sourcing', 'item_id', 'supplier_item', 'id'),
    ('sourcing', 'article_id', 'article', 'id'),
    ('specification', 'sourcing_id article_id', 'sourcing', 'id article_id'),
    ('specification', 'claim_id', 'claim', 'id'),
    ('specification', 'revision_id', 'revision', 'id'),
    ('specification', 'attribute_id', 'attribute', 'id'),
    ('specification', 'sourcing_id', 'sourcing', 'id'),
    ('specification', 'article_id', 'article', 'id'),
    ('supplier_item', 'supplier_id', 'organization', 'id'),
    ('template_review', 'category_code', 'category', 'code'),
    ('vehicle_date_issue', 'vehicle_id', 'vehicle', 'id'),
)

SOURCES = {
    # SHA-256 по списку (имя, CREATE TABLE) в порядке имён, включая ограничения.
    'reference': ('pim.sqlite3',8,'f524aa7920dbd50ae90f2bb6a2b76518095f2201f66d06b44ebf0a13001ca306'),
    'assortment': ('range.sqlite3',0,'fa1191cac39f3d12d01936eac78970de9445bd5aeac0c02811d4294c00dbd3ea'),
}
READ = {
    'article':'id brand code name category category_code lifecycle',
    'article_identity':'article_id public_id',
    'organization':'id name country legal_name',
    'factory':'id operator_id site country',
    'supplier_item':'id supplier_id order_code',
    'sourcing':'id article_id item_id factory_id identifier_claim manufacturer_code status',
    'current_claim':'id article_id kind relationship label value search_key audit_only status',
    'evidence':'claim_id source_id locator active',
    'source':'id origin location',
    'vehicle':'id provider external_id make model variant start_month end_month engine_codes body drive gearbox fuel hp cc',
    'vehicle_date_issue':'vehicle_id',
    'fitment':'article_id vehicle_id source_id restrictions',
    'assembly_pair':'parent child active',
    'assembly_review':'id parent child status',
    'attachment':'revision_id article_id',
    'revision':'id document_id version sha256 status approved_by approved_at',
    'document':'id kind document_number',
    'product_link':'article_id product_id status',
    'design':'id product_id category_code',
    'design_release':'design_id',
    'design_file':'design_id revision_id',
}
INDEXES = (
    ('claim','article_id kind'), ('claim','kind search_key'), ('review','claim_id id'),
    ('evidence','claim_id active'), ('evidence','source_id active'), ('source','origin location'),
    ('fitment','vehicle_id article_id'), ('vehicle','make model'), ('attachment','article_id'),
    ('assembly_review','parent child id'), ('assembly_pair','child'),
    ('sourcing','article_id'), ('sourcing','identifier_claim'), ('article','category_code'),
)
# Только поля действующих записей для панели. Не выдаём сырые утверждения и основания решений.
VIEW = """
    SELECT c.id,c.article_id,c.kind,c.relationship,c.label,c.value,c.search_key,c.audit_only,
           coalesce(r.status,'candidate') AS status
    FROM reference.claim c
    LEFT JOIN (SELECT DISTINCT ON (claim_id) claim_id,status FROM reference.review
               ORDER BY claim_id,id DESC) r ON r.claim_id=c.id
    WHERE c.audit_only=0 AND coalesce(r.status,'candidate')<>'rejected'"""
TYPES = {'t':'text','i':'bigint','r':'double precision'}


def _names(fields):
    return ','.join('"'+name+'"' for name in fields.split())


def _layout(definition):
    fields,primary,*unique = definition
    columns = dict(field.split(':') for field in fields.split())
    parts = ['"'+name+'" '+TYPES[kind[0]]+(' NOT NULL' if kind.endswith('!') else '')
             for name,kind in columns.items()]
    if primary:
        parts.append('PRIMARY KEY ('+_names(primary)+')')
    parts.extend('UNIQUE ('+_names(key)+')' for key in unique)
    return columns, ','.join(parts)


def _source(src,schema):
    src.execute('PRAGMA trusted_schema=OFF')
    src.execute('BEGIN')
    _,version,expected = SOURCES[schema]
    tables = src.execute("SELECT name,sql FROM sqlite_master WHERE type='table' ORDER BY name").fetchall()
    digest = sha256(json.dumps(tables,ensure_ascii=False).encode()).hexdigest()
    if (src.execute('PRAGMA user_version').fetchone()[0]!=version or digest!=expected
            or set(TABLES[schema])!={name for name,_ in tables}):
        raise ValueError('Изменилась схема исходной базы '+schema)
    if src.execute('PRAGMA foreign_key_check').fetchone() or src.execute('PRAGMA quick_check').fetchall()!=[('ok',)]:
        raise ValueError('Нарушена целостность исходной базы '+schema)


def _blocks(src,query,columns):
    # COPY BINARY PostgreSQL: байты UTF-8, int8 и float8 в сетевом порядке.
    # Не преобразуем числа через десятичный текст и не смешиваем пустую строку с NULL.
    buffer=bytearray(b'PGCOPY\n\xff\r\n\0'+bytes(8))
    width=struct.pack('!h',len(columns))
    writers={'i':struct.Struct('!iq').pack, 'r':struct.Struct('!id').pack}
    layout=[writers.get(t[0]) for t in columns.values()]
    length=struct.Struct('!i').pack
    count=0
    for row in src.execute(query):
        buffer.extend(width)
        for write,value in zip(layout,row):
            if value is None:
                buffer.extend(b'\xff'*4)
            elif write:
                buffer.extend(write(8,value))
            else:
                data=value.encode('utf-8')
                buffer.extend(length(len(data)))
                buffer.extend(data)
        count+=1
        if len(buffer)>=262144:
            yield count,bytes(buffer)
            buffer.clear()
    buffer.extend(b'\xff\xff')
    yield count,bytes(buffer)


def _transfer(db,src,schema,table,definition,fresh):
    full=schema+'."'+table+'"'
    columns,ddl=_layout(definition)
    if fresh:
        db.execute('CREATE TABLE '+full+' ('+ddl+')')
    fields=_names(' '.join(columns))
    # Для двух таблиц без ключа сортируем по всем полям. Повторы не удаляем.
    keys=definition[1].split() or columns.keys()
    ordering=','.join('"'+k+'"'+(' COLLATE "C"' if columns[k][0]=='t' else '')+
                      ' NULLS FIRST' for k in keys)
    query='SELECT '+fields+' FROM '+full+' ORDER BY '+ordering
    if src is not None:
        source_query='SELECT '+fields+' FROM "'+table+'" ORDER BY '+ordering.replace(' COLLATE "C"','')
        expected=sha256()
        if fresh:
            with db.cursor() as cur, cur.copy('COPY '+full+' ('+fields+') FROM STDIN (FORMAT BINARY)') as stream:
                for count,block in _blocks(src,source_query,columns):
                    expected.update(block)
                    stream.write(block)
        else:
            for count,block in _blocks(src,source_query,columns):
                expected.update(block)
    actual=sha256()
    with db.cursor() as cur, cur.copy('COPY ('+query+') TO STDOUT (FORMAT BINARY)') as stream:
        for block in stream:
            actual.update(block)
    n=db.execute('SELECT count(*) AS n FROM '+full).fetchone()['n']
    if src is not None and (n!=count or actual.digest()!=expected.digest()):
        raise ValueError('Не совпадают строки или контрольная сумма '+full)
    values=(schema,table,SOURCES[schema][1],n,actual.hexdigest())
    if fresh:
        db.execute('INSERT INTO staging.reference_manifest VALUES(%s,%s,%s,%s,%s)',values)
        db.execute('ANALYZE '+full)
    elif not db.execute("""SELECT 1 FROM staging.reference_manifest
            WHERE schema_name=%s AND table_name=%s AND source_version=%s AND row_count=%s AND sha256=%s""",
            values).fetchone():
        raise ValueError('Изменился исходный снимок '+full+'. Автоматическая замена отключена.')
    return n


def _seal(db,table):
    db.execute('CREATE TRIGGER keep_reference BEFORE INSERT OR UPDATE OR DELETE OR TRUNCATE ON '+
               table+' FOR EACH STATEMENT EXECUTE FUNCTION audit.reject_erasure()')


def _finish(db,counts):
    for table,keys,target,referenced in REFERENCES:
        db.execute(f'ALTER TABLE reference."{table}" ADD FOREIGN KEY ({_names(keys)}) '
                   f'REFERENCES reference."{target}" ({_names(referenced)})')
    for table,keys in INDEXES:
        db.execute(f'CREATE INDEX ON reference."{table}" ({_names(keys)})')
    db.execute('CREATE VIEW reference.current_claim AS '+VIEW)
    db.execute('GRANT USAGE ON SCHEMA reference TO gs_pim_app')
    for table,fields in READ.items():
        db.execute(f'GRANT SELECT ({_names(fields)}) ON reference."{table}" TO gs_pim_app')
    for schema,tables in TABLES.items():
        for table in tables:
            _seal(db,schema+'."'+table+'"')
    _seal(db,'staging.reference_manifest')
    totals={schema:sum(records.values()) for schema,records in counts.items()}
    db.execute("""INSERT INTO audit.change_log(entity,action,record_key,actor,new_values)
        VALUES('article_details','INSERT','reference-v8-assortment-v0',
               coalesce(nullif(current_setting('pim.actor',true),''),session_user),%s::jsonb)""",
               (json.dumps(totals),))


def _verify(db):
    if not db.execute("""
        SELECT 1 WHERE NOT EXISTS (
            SELECT FROM reference.article a LEFT JOIN reference.article_identity i ON i.article_id=a.id
            LEFT JOIN catalog.article c ON c.public_id=i.public_id AND c.brand=a.brand AND c.code=a.code
            WHERE a.brand='GS' AND c.public_id IS NULL)
        AND (SELECT count(*) FROM staging.reference_manifest)=%s
        AND EXISTS (SELECT FROM audit.change_log WHERE entity='article_details'
                    AND record_key='reference-v8-assortment-v0' AND actor IS NOT NULL
                    AND new_values=(SELECT jsonb_object_agg(schema_name,total) FROM (
                        SELECT schema_name,sum(row_count) AS total FROM staging.reference_manifest
                        GROUP BY schema_name) AS totals))
        AND NOT has_schema_privilege('gs_pim_app','assortment','USAGE')
        AND has_schema_privilege('gs_pim_app','reference','USAGE')
        AND (SELECT count(*) FROM pg_constraint WHERE contype='f' AND convalidated
             AND connamespace='reference'::regnamespace
             AND conrelid IN (SELECT to_regclass(format('reference.%%I',table_name))
                              FROM staging.reference_manifest WHERE schema_name='reference'))=%s
        """,(sum(map(len,TABLES.values())),len(REFERENCES))).fetchone():
        raise ValueError('Проверьте связи, доступ и журнал переноса справочников')
    rows=db.execute("""
        SELECT n.nspname AS area,c.relname AS entity,a.attname AS field,
               a.atttypid::regtype::text AS type_name,a.attnotnull AS mandatory,
               has_column_privilege('gs_pim_app',c.oid,a.attnum,'SELECT') AS readable,
               has_column_privilege('gs_pim_app',c.oid,a.attnum,'INSERT,UPDATE,REFERENCES') AS writable,
               has_table_privilege('gs_pim_app',c.oid,'DELETE,TRUNCATE,TRIGGER') AS unsafe,
               EXISTS(SELECT FROM pg_trigger t WHERE t.tgrelid=c.oid AND tgname='keep_reference'
                      AND t.tgfoid='audit.reject_erasure()'::regprocedure AND t.tgenabled IN ('O','A')
                      AND t.tgtype=62) AS locked
        FROM pg_class c JOIN pg_namespace n ON n.oid=c.relnamespace
        JOIN pg_attribute a ON a.attrelid=c.oid AND a.attnum>0 AND NOT a.attisdropped
        WHERE n.nspname IN ('reference','assortment','staging') AND c.relkind IN ('r','v')
    """)
    names={(s,t) for s,tables in TABLES.items() for t in tables}
    names.add(('staging','reference_manifest'))
    seen=set()
    columns={}
    for row in rows:
        key=row['area'],row['entity']
        view=key==('reference','current_claim')
        if key not in names and not view:
            continue
        seen.add(key)
        columns.setdefault(key,{})[row['field']]=(row['type_name'],row['mandatory'])
        permitted=key[0]=='reference' and row['field'] in READ.get(key[1],'').split()
        if (row['writable'] or row['unsafe'] or row['readable']!=permitted
                or not view and not row['locked']):
            raise ValueError('Проверьте защиту таблицы '+'.'.join(key))
    if seen!=names|{('reference','current_claim')}:
        raise ValueError('Не найдены таблицы справочников')
    for schema,tables in TABLES.items():
        for table,definition in tables.items():
            fields,_=_layout(definition)
            primary=definition[1].split()
            expected={k:(TYPES[v[0]],v.endswith('!') or k in primary) for k,v in fields.items()}
            if columns[schema,table]!=expected:
                raise ValueError('Изменились поля справочника '+schema+'.'+table)
    db.execute('CREATE TEMP VIEW expected_reference_claim AS '+VIEW)
    same=db.execute("""SELECT pg_get_viewdef('reference.current_claim'::regclass)=
                              pg_get_viewdef('pg_temp.expected_reference_claim'::regclass) AS ok""").fetchone()['ok']
    db.execute('DROP VIEW pg_temp.expected_reference_claim')
    if not same:
        raise ValueError('Изменилось представление действующих сведений')


def install(db):
    """Первая загрузка из двух файлов. Повторный запуск только проверяет снимки."""
    if db.autocommit:
        raise ValueError('Для установки справочников требуется транзакция')
    db.execute('SELECT pg_advisory_xact_lock(706702)')
    state=db.execute("""SELECT to_regclass('staging.reference_manifest') IS NOT NULL AS installed,
            to_regclass('catalog.cross_progress') IS NOT NULL AS ready,
            current_setting('server_encoding')='UTF8' AND current_setting('client_encoding')='UTF8' AS utf8""").fetchone()
    if not state['ready'] or not state['utf8']:
        raise ValueError('Сначала установите схему 008 и проверьте кодировку UTF-8')
    fresh=not state['installed']
    if fresh:
        db.execute("""CREATE SCHEMA reference;
            CREATE SCHEMA assortment;
            REVOKE ALL ON SCHEMA reference,assortment FROM PUBLIC,gs_pim_app;
            CREATE TABLE staging.reference_manifest (
                schema_name text,table_name text,source_version integer NOT NULL,
                row_count bigint NOT NULL,sha256 text NOT NULL,
                PRIMARY KEY(schema_name,table_name))""")
    counts={}
    for schema,tables in TABLES.items():
        path=ROOT/'data'/SOURCES[schema][0]
        counts[schema]={}
        if fresh or path.exists():
            with closing(sqlite3.connect(path.resolve().as_uri()+'?mode=ro',uri=True)) as src:
                _source(src,schema)
                for table,definition in tables.items():
                    counts[schema][table]=_transfer(db,src,schema,table,definition,fresh)
        else:
            for table,definition in tables.items():
                counts[schema][table]=_transfer(db,None,schema,table,definition,False)
    if fresh:
        _finish(db,counts)
    _verify(db)
    return counts
