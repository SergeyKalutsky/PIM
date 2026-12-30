"""Возврат названий GS из выгрузки. Изменения подтверждаются в том же сеансе."""
from hashlib import sha256
from io import BytesIO
import json
import re
import zipfile
import zlib

from defusedxml import ElementTree as xml
from defusedxml.common import DefusedXmlException
from flask import abort, flash, g, redirect, request, session, url_for
from itsdangerous import BadData, URLSafeTimedSerializer

from catalog_export import ARTICLE_SHEET, EDIT_HEADERS
from cross_files import MAX_BYTES, MAX_UNPACKED, _sheet_rows, _strings


MAX_ROWS = 500
REQUIRED = {'catalog.read', 'article.description'}


class Invalid(ValueError):
    """Безопасное пояснение для сотрудника, без содержимого ячеек."""


def _read(book, name):
    depth = count = 0
    with book.open(name) as part:
        events = xml.iterparse(part, events=('start', 'end'), forbid_dtd=True)
        for event, node in events:
            if event == 'end':
                depth -= 1
                continue
            depth += 1
            count += 1
            if depth > 40 or count > 180_000:
                raise Invalid('Слишком сложная книга. Оставьте только лист «Артикулы».')
            tag = node.tag.rsplit('}', 1)[-1]
            if tag in ('f', 'formula', 'calculatedColumnFormula'):
                raise Invalid('На листе «Артикулы» не должно быть формул. Вставьте только значения.')
            if tag == 'externalReference' or node.get('TargetMode','').lower() == 'external':
                raise Invalid('Уберите внешние ссылки из книги.')
        return events.root


def _rows(book):
    parts = book.infolist()
    if (len(parts) > 256 or len({p.filename.casefold() for p in parts}) != len(parts)
            or sum(p.file_size for p in parts) > MAX_UNPACKED
            or any(p.flag_bits & 1 or p.compress_type not in (0, 8)
                   or p.filename.lower().endswith('.bin') or p.filename.lower().startswith('xl/externallinks/')
                   for p in parts)):
        raise Invalid('Нужна обычная книга XLSX без макросов, шифрования и внешних связей, до 16 МБ после распаковки.')
    sheets = _read(book, 'xl/workbook.xml').findall('{*}sheets/{*}sheet')
    if ([s.get('name') for s in sheets].count(ARTICLE_SHEET) != 1
            or sheets[0].get('name') != ARTICLE_SHEET or sheets[0].get('state','visible') != 'visible'):
        raise Invalid('Первым должен быть видимый лист «Артикулы» из выгрузки GS.')
    rid = sheets[0].get('{http://schemas.openxmlformats.org/officeDocument/2006/relationships}id')
    refs = [r for r in _read(book,'xl/_rels/workbook.xml.rels') if r.get('Id') == rid]
    if not rid or len(refs) != 1 or not refs[0].get('Type','').endswith('/worksheet'):
        raise Invalid('Не удалось определить лист «Артикулы».')
    target = refs[0].get('Target','')
    if not re.fullmatch(r'(?:/xl/)?worksheets/sheet[0-9]+\.xml', target):
        raise Invalid('Неизвестный формат листа «Артикулы».')
    # Другие листы выгрузки могут содержать тысячи применяемостей. Их не открываем.
    shared = []
    if 'xl/sharedStrings.xml' in book.namelist():
        shared = [_strings(node) for node in _read(book,'xl/sharedStrings.xml').findall('{*}si')]
    sheet = _read(book, target[1:] if target.startswith('/') else 'xl/' + target)
    if sheet.find('{*}mergeCells') is not None:
        raise Invalid('Уберите объединённые ячейки на листе «Артикулы».')
    records = sheet.findall('{*}sheetData/{*}row')
    previous = 0
    for record, values in zip(records, _sheet_rows(sheet,shared)):
        number = record.get('r','')
        if not re.fullmatch('[1-9][0-9]{0,6}', number) or int(number) <= previous:
            raise Invalid('Нарушена нумерация строк листа.')
        previous = int(number)
        for cell in record.findall('{*}c'):
            if not re.fullmatch('[A-Z]{1,3}' + number,cell.get('r','')):
                raise Invalid('Адрес ячейки не соответствует строке.')
        if any(value is None for value in values):
            raise Invalid(f'Строка {number} содержит логическое значение.')
        if any(values):
            yield previous, values


def parse(data):
    if len(data) > MAX_BYTES:
        raise Invalid('Размер файла не должен превышать 2 МБ.')
    try:
        with zipfile.ZipFile(BytesIO(data)) as book:
            rows = _rows(book)
            if next(rows,None) != (1,list(EDIT_HEADERS)):
                raise Invalid('Нужна выгрузка для редактирования с колонками «Версия» и «Ключ GS». Сохраните порядок столбцов.')
            result = []
            seen = set()
            for n, values in rows:
                if len(result) >= MAX_ROWS:
                    raise Invalid('За один раз можно загрузить до 500 артикулов.')
                if len(values) != 6:
                    raise Invalid(f'Строка {n}. Ожидается шесть столбцов из выгрузки.')
                code, brand, group, name, rev, uid = values
                if (brand != 'GS' or not re.fullmatch('[0-9a-f]{32}',uid)
                        or not re.fullmatch(r'[A-Z0-9][A-Z0-9./_-]{0,63}',code)
                        or not 1 <= len(group) <= 240 or not re.fullmatch('[1-9][0-9]{0,9}',rev)
                        or int(rev) >= 2**31):
                    raise Invalid(f'Строка {n}. Проверьте бренд, группу, артикул, ключ GS и версию.')
                if code in seen or uid in seen:
                    raise Invalid(f'Строка {n}. Повтор артикула или ключа GS.')
                seen.update((code,uid))
                # Те же ограничения, что в карточке. Неразрывные пробелы из 1С сохраняем.
                if (name and not name.strip()) or len(name.strip()) > 240 or any(ord(c)<32 for c in name):
                    raise Invalid(f'Строка {n}. Название должно содержать до 240 печатных символов и не состоять из пробелов.')
                result.append([n,uid,code,group,int(rev),name.strip()])
            if not result:
                raise Invalid('На листе «Артикулы» нет строк для проверки.')
            return result
    except Invalid:
        raise
    except (zipfile.BadZipFile, xml.ParseError, DefusedXmlException, LookupError, ValueError,
            EOFError, zlib.error, NotImplementedError, OverflowError) as exc:
        raise Invalid('Не удалось прочитать файл. Сохраните книгу заново в формате XLSX.') from exc


def _check(rows, scope, lock):
    sql = """SELECT public_id,code,category,category_code,name,rev,lifecycle FROM catalog.article
             WHERE public_id=ANY(?) AND category_code=ANY(?) AND brand='GS'
               AND lifecycle<>'archived' ORDER BY public_id"""
    records = {r['public_id']:r for r in g.db.execute(sql + (' FOR UPDATE' if lock else ''),
                                                    ([r[1] for r in rows],scope))}
    changes = []
    for n,uid,code,group,rev,name in rows:
        row = records.get(uid)
        if not row or (row['code'],row['category'],row['rev']) != (code,group,rev):
            raise Invalid(f'Строка {n}. Карточка недоступна или изменилась. Получите новую выгрузку.')
        before = row['name'] or ''
        if name != before:
            if row['lifecycle'] != 'draft':
                raise Invalid(f'Строка {n}. Менять название можно только в черновике.')
            if not name:
                raise Invalid(f'Строка {n}. Нельзя очистить существующее название.')
            changes.append(dict(n=n,uid=uid,code=code,rev=rev,before=before,after=name,
                                category=row['category_code']))
    return changes


def register(app,page,require):
    signer = URLSafeTimedSerializer(app.secret_key, salt='gs-catalog-upload-v1')

    @app.post('/data/upload')
    def catalog_upload():
        for permission in REQUIRED:
            require(permission)
        enabled = {r['code'] for r in g.db.execute('SELECT code FROM accounts.permissions WHERE enabled')}
        scope = [k for k in g.categories if 'category.'+k in enabled]
        if not REQUIRED <= enabled or not scope:
            abort(403)
        binding = [g.user['id'],sha256(session['csrf'].encode()).hexdigest()]
        actions = request.form.getlist('action')
        if actions == ['preview']:
            files = request.files.getlist('file')
            if len(files) != 1 or not (files[0].filename or '').lower().endswith('.xlsx'):
                return page('error',message='Выберите одну книгу XLSX из выгрузки GS.'),400
            try:
                rows = parse(files[0].stream.read(MAX_BYTES+1))
            except Invalid as error:
                return page('error',message=str(error)),400
        elif actions == ['apply'] and len(request.form.getlist('preview')) == 1 and not request.files:
            try:
                owner,rows,expected = signer.loads(request.form['preview'],max_age=900)
            except BadData:
                return page('error',message='Подтверждение недействительно или устарело. Загрузите файл заново.'),400
            if owner != binding:
                abort(403)
        else:
            abort(400)
        apply = actions == ['apply']
        try:
            changes = _check(rows,scope,apply)
        except Invalid as error:
            return page('error',message=str(error)),409
        digest = sha256(json.dumps(changes,ensure_ascii=False).encode()).hexdigest()
        if not apply:
            return page('exchange',upload_preview=True,changes=changes,checked=len(rows),
                        preview=signer.dumps([binding,rows,digest]) if changes else None)
        if not changes or digest != expected:
            abort(409)
        # Общая транзакция запроса и штатный триггер record_article фиксируют пакет
        # одним номером операции. Любой ответ с ошибкой откатывает все строки.
        for change in changes:
            result = g.db.execute("""UPDATE catalog.article SET name=?,rev=rev+1
                WHERE public_id=? AND rev=? AND brand='GS' AND code=? AND lifecycle='draft'
                AND category_code=?""",(change['after'],change['uid'],change['rev'],
                                         change['code'],change['category']))
            if result.rowcount != 1:
                abort(409)
        flash(f'Обновлено названий GS — {len(changes)}.')
        return redirect(url_for('exchange'))
