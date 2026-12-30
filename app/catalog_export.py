"""Внутренняя выборка GS в XLSX. Файл строится в транзакции чтения панели."""
from datetime import datetime, timezone
import re
from tempfile import SpooledTemporaryFile

from flask import abort, g, request, send_file
from openpyxl import Workbook
from openpyxl.cell import WriteOnlyCell
from openpyxl.styles import Font, PatternFill
from openpyxl.utils import get_column_letter

import article_numbers
import article_specs


CONTENT_TYPE = 'application/vnd.openxmlformats-officedocument.spreadsheetml.sheet'
REQUIRED = {'catalog.read', 'catalog.export'}
ARTICLE_SHEET = 'Артикулы'
ARTICLE_HEADERS = ('Артикул GS', 'Бренд', 'Группа', 'Название')
EDIT_HEADERS = (*ARTICLE_HEADERS, 'Версия', 'Ключ GS')
SHEETS = {
    'article': (ARTICLE_SHEET, ARTICLE_HEADERS),
    'editable': (ARTICLE_SHEET, EDIT_HEADERS),
    'spec': ('Характеристики', ('Артикул GS', 'Характеристика', 'Значение', 'Источник')),
    'number': ('Номера', ('Артикул GS', 'Тип', 'Марка', 'Номер', 'Вид связи')),
    'vehicle': ('Применяемость', ('Артикул GS', 'Справочник', 'ID версии', 'Марка', 'Модель',
                                'Модификация', 'Двигатель', 'л. с.', 'С', 'По', 'Ограничения')),
}

# Закрытая история решений остаётся недоступной приложению. Изъятие номера
# из опубликованных учитываем по прежнему состоянию, в том числе при отказе.
NUMBER_CHANGES = """
    SELECT h.record_key AS public_id,h.stamp
    FROM audit.change_log h JOIN staging.article_number_history d ON d.event_id=h.id
    WHERE h.entity='article_number'
      AND (d.old_decision->>'status'='confirmed' OR d.new_decision->>'status'='confirmed')
      AND (d.old_decision->>'status',h.old_values->>'label',h.old_values->>'value',
           h.old_values->>'relationship') IS DISTINCT FROM
          (d.new_decision->>'status',h.new_values->>'label',h.new_values->>'value',
           h.new_values->>'relationship')
"""


def install(db):
    """Вызов из транзакции pg_setup после установки истории карточек."""
    if not db.execute("SELECT to_regclass('audit.export_number_changes') AS rel").fetchone()['rel']:
        db.execute('CREATE VIEW audit.export_number_changes WITH (security_barrier=true) AS '+NUMBER_CHANGES)
        db.execute('REVOKE ALL ON audit.export_number_changes FROM PUBLIC,gs_pim_app')
        db.execute('GRANT SELECT ON audit.export_number_changes TO gs_pim_app')
    db.execute('CREATE TEMP VIEW expected_number_changes AS '+NUMBER_CHANGES)
    # pg_dump сохраняет SQL, полученный через pg_get_viewdef. Повторный разбор
    # может изменить скобки в сравнении строк. Строим второй эталон только из
    # собственного запроса, никогда из определения проверяемого представления.
    dumped = db.execute("""
        SELECT pg_get_viewdef('pg_temp.expected_number_changes'::regclass) AS definition
    """).fetchone()['definition']
    db.execute('CREATE TEMP VIEW restored_number_changes AS '+dumped)
    valid = db.execute("""
        SELECT 1 FROM pg_class WHERE oid='audit.export_number_changes'::regclass
          AND relkind='v' AND reloptions @> ARRAY['security_barrier=true']
          AND has_table_privilege('gs_pim_app',oid,'SELECT')
          AND pg_get_viewdef(oid) IN (pg_get_viewdef('pg_temp.expected_number_changes'::regclass),
                                      pg_get_viewdef('pg_temp.restored_number_changes'::regclass))
    """).fetchone()
    db.execute('DROP VIEW pg_temp.expected_number_changes,pg_temp.restored_number_changes')
    if not valid:
        raise ValueError('Проверьте представление изменений подтверждённых номеров GS')


# Один запрос даёт единый снимок карточек и всех листов. Изменение только rev
# (например, служебная заметка в подборе) не считается правкой каталога.
BASE = """
    WITH selected AS (
        SELECT a.public_id,a.code,a.brand,a.category_code,a.category,a.name,a.rev
        FROM catalog.article a
        WHERE a.brand='GS' AND a.lifecycle<>'archived' AND a.category_code=ANY(%(categories)s)
          AND (%(since)s::timestamptz IS NULL OR EXISTS (
              SELECT 1 FROM audit.entries h
              WHERE h.area='pim' AND h.record_key->>'key'=a.public_id AND h.stamp>=%(since)s::timestamptz
                AND (h.entity='article_spec'
                     OR (h.entity='article' AND (h.action='INSERT' OR
                        jsonb_exists_any(h.changes,ARRAY['code','brand','category','category_code',
                                                         'name','lifecycle','card_comment']))))
          ) OR (%(numbers)s AND EXISTS (
              SELECT 1 FROM audit.export_number_changes n
              WHERE n.public_id=a.public_id AND n.stamp>=%(since)s::timestamptz
          )))
    )
    SELECT a.code,CASE WHEN %(editable)s THEN 'editable' ELSE 'article' END AS section,
        CASE WHEN %(editable)s THEN jsonb_build_array(a.brand,a.category,a.name,a.rev,a.public_id)
             ELSE jsonb_build_array(a.brand,a.category,a.name) END AS cells
    FROM selected a
    UNION ALL
    SELECT a.code,'spec',jsonb_build_array(t.name,t.characteristic,t.unit,s.value,'GS')
    FROM selected a JOIN catalog.article_spec s
      ON s.public_id=a.public_id AND s.category_code=a.category_code
    JOIN catalog.spec_template t ON t.category_code=s.category_code AND t.characteristic=s.characteristic
    WHERE s.value IS NOT NULL AND btrim(s.value)<>''
    UNION ALL
    SELECT DISTINCT a.code,'spec',jsonb_build_array(t.name,t.characteristic,t.unit,o.raw_value,'Подтверждено')
    FROM selected a JOIN catalog.spec_observation o
      ON o.public_id=a.public_id AND o.category_code=a.category_code
    JOIN catalog.spec_template t ON t.category_code=o.category_code AND t.characteristic=o.characteristic
    WHERE o.status='confirmed' AND btrim(o.raw_value)<>''
"""
NUMBERS = """
    UNION ALL
    SELECT DISTINCT a.code,'number',jsonb_build_array(n.kind,n.label,n.value,n.relationship)
    FROM selected a JOIN catalog.article_number n ON n.public_id=a.public_id
    WHERE n.status='confirmed' AND n.kind IN ('oe','aftermarket')
"""
VEHICLES = """
    UNION ALL
    SELECT DISTINCT a.code,'vehicle',jsonb_build_array(v.provider,v.external_id,v.make,v.model,v.variant,
        v.engine_codes,v.hp,CASE WHEN d.vehicle_id IS NULL THEN v.start_month END,
        CASE WHEN d.vehicle_id IS NULL THEN v.end_month END,f.restrictions)
    FROM selected a JOIN reference.article_identity i ON i.public_id=a.public_id
    JOIN reference.article r ON r.id=i.article_id AND r.brand=a.brand AND r.code=a.code
        AND r.category_code=a.category_code
    JOIN reference.fitment f ON f.article_id=r.id
    JOIN reference.vehicle v ON v.id=f.vehicle_id
    LEFT JOIN reference.vehicle_date_issue d ON d.vehicle_id=v.id
    WHERE v.provider IN ('ABCP','AutoDoc')
"""


def _since(value):
    if not value:
        return None
    if not re.fullmatch(r'[0-9]{4}-[0-9]{2}-[0-9]{2}T[0-9]{2}:[0-9]{2}(:[0-9]{2})?', value):
        abort(400)
    try:
        return datetime.fromisoformat(value).replace(tzinfo=timezone.utc)
    except ValueError:
        abort(400)


def _scope(categories):
    # Не доверяем категории из формы и не используем выключенные права реестра.
    enabled = {r['code'] for r in g.db.execute('SELECT code FROM accounts.permissions WHERE enabled')}
    rights = g.allowed & enabled
    scope = [k for k in g.categories if k in categories and 'category.'+k in rights]
    choice = request.args.get('category')
    if not REQUIRED <= rights or not scope or (choice and choice not in scope):
        abort(403)
    return [choice] if choice else scope, rights


def _values(row):
    cells = row['cells']
    if row['section']=='spec':
        name, code, unit, value, origin = cells
        if origin=='GS' and code=='position':
            value = article_specs.POSITIONS.get(value,value)
        else:
            value = article_specs._display(code,unit,value)
        cells = [name,value,origin]
    elif row['section']=='number':
        kind, brand, value, relation = cells
        cells = ['OE' if kind=='oe' else 'Аналог',brand,value,
                 article_numbers.RELATIONS.get(relation,'Не указано')]
    return [row['code'],*cells]


def _cell(sheet, value):
    if isinstance(value,str):
        # XLSX хранит формулы отдельным типом. Даже номера вида «=…» остаются текстом.
        if len(value)>32767 or re.search(r'[\x00-\x08\x0b\x0c\x0e-\x1f\ufffe\uffff]',value):
            raise ValueError('Значение не помещается в ячейку Excel.')
        cell = WriteOnlyCell(sheet,value=value)
        cell.data_type = 's'
        return cell
    return value


def _workbook(rows, sections, output):
    book = Workbook(write_only=True)
    sheets = {}
    sizes = {}
    for key in sections:
        name, titles = SHEETS[key]
        sheet = sheets[key] = book.create_sheet(name)
        sizes[key] = 1
        sheet.freeze_panes = 'B2'
        header = []
        for index,title in enumerate(titles,1):
            sheet.column_dimensions[get_column_letter(index)].width = (
                45 if title in ('Название','Ограничения','Модификация','Значение') else 24)
            cell = _cell(sheet,title)
            cell.font = Font(bold=True,color='FFFFFF')
            cell.fill = PatternFill('solid',fgColor='105B5D')
            header.append(cell)
        sheet.append(header)
    try:
        for row in rows:
            key = row['section']
            sizes[key] += 1
            if sizes[key]>1048576:
                raise ValueError('Слишком много строк. Выберите группу или более позднюю дату.')
            sheet = sheets[key]
            sheet.append([_cell(sheet,v) for v in _values(row)])
    finally:
        # save закрывает и удаляет временные XML-листы также при прерывании чтения.
        for key,sheet in sheets.items():
            end = get_column_letter(len(SHEETS[key][1]))
            sheet.auto_filter.ref = f'A1:{end}{sizes[key]}'
        book.save(output)


def register(app,require,categories):
    @app.get('/data/export.xlsx')
    def catalog_export():
        require('catalog.read')
        require('catalog.export')
        if any(k not in ('category','since') or len(request.args.getlist(k))!=1 for k in request.args):
            abort(400)
        scope, rights = _scope(categories)
        since = _since(request.args.get('since'))
        editable = 'article.description' in rights
        sections = ['editable' if editable else 'article','spec']
        query = BASE
        if 'cross.read' in rights:
            query += NUMBERS
            sections.append('number')
        if 'vehicle.read' in rights:
            query += VEHICLES
            sections.append('vehicle')
        params = dict(categories=scope,since=since,numbers='number' in sections,editable=editable)
        # Серверный курсор читается до завершения запроса Flask. После commit
        # клиенту передаётся готовый файл без открытой транзакции.
        output = SpooledTemporaryFile(max_size=4*1024*1024, mode='w+b')
        try:
            with g.db.raw.cursor(name='catalog_export') as rows:
                rows.itersize = 512
                rows.execute(query+' ORDER BY 1,2,3',params)
                _workbook(rows,sections,output)
            output.seek(0)
            stamp = datetime.now(timezone.utc).strftime('%Y%m%d-%H%M%SZ')
            return send_file(output,mimetype=CONTENT_TYPE,as_attachment=True,
                             download_name=f'GS-{stamp}.xlsx',conditional=False)
        except ValueError as exc:
            output.close()
            abort(400,description=str(exc))
        except Exception:
            output.close()
            raise
