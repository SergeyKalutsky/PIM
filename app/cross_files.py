"""Чтение столбца артикулов GS из загруженного файла без временных файлов."""
import csv
from io import BytesIO, StringIO
import re
import zipfile
import zlib

from defusedxml import ElementTree as xml
from defusedxml.common import DefusedXmlException


MAX_BYTES = 2 * 1024 * 1024
MAX_CODES = 10_000
MAX_UNPACKED = 16 * 1024 * 1024
HEADERS = (
    {'артикулgs', 'gsартикул', 'кодgs', 'gsкод', 'gsarticle', 'articlegs', 'gscode', 'codegs', 'gssku'},
    {'артикул', 'article', 'sku', 'partnumber'},
    {'gs'},
    {'кодтовара', 'код', 'code'},
)
HEADER_HINTS = {'марка', 'бренд', 'наименование', 'название', 'цена', 'номер', 'brand', 'name', 'price'} | HEADERS[-1]


def _column(row):
    names = [re.sub(r'[\s._/()-]+', '', (value or '').casefold()) for value in row]
    for group in HEADERS:
        indices = [index for index, name in enumerate(names) if name in group]
        if len(indices) > 1:
            raise ValueError('Несколько столбцов с артикулами. Обозначьте один как «Артикул GS».')
        if indices:
            # В строках данных «001;GS» второе значение — марка, а не заголовок.
            if 'gs' in group and len(row) > 1 and not HEADER_HINTS.intersection(names):
                return None
            return indices[0]
    return None


def _text(data):
    if b'\x00' in data:
        raise ValueError('Нужен текстовый файл в кодировке UTF-8 или Windows-1251.')
    try:
        text = data.decode('utf-8-sig')
    except UnicodeDecodeError:
        try:
            text = data.decode('cp1251')
        except UnicodeDecodeError:
            raise ValueError('Сохраните файл в UTF-8 или Windows-1251.') from None
    text = re.sub(r'\A(?:[ \t]*[\r\n])+', '', text).lstrip(' ')
    first = text[:4096].splitlines()
    line = first[0] if first else ''
    if re.fullmatch(r'sep=[;,\t]', line, re.I):
        delimiter = line[-1]
        text = text[len(line):]
    else:
        # Учитываем кавычки при выборе разделителя в первой строке.
        delimiter = max(';\t,', key=lambda d: len(next(csv.reader([line], delimiter=d))))
    try:
        for row in csv.reader(StringIO(text, newline=''), delimiter=delimiter, strict=True):
            if len(row) > 256:
                raise ValueError('Оставьте не более 256 столбцов в файле.')
            yield row
    except csv.Error:
        raise ValueError('Проверьте разделители, кавычки и длину полей в файле.') from None


def _strings(element):
    # Обычный текст и фрагменты с разным форматированием, без фонетических пометок.
    return ''.join(t.text or '' for t in element.findall('{*}t') + element.findall('{*}r/{*}t'))


def _sheet_rows(sheet, shared):
    for record in sheet.findall('{*}sheetData/{*}row'):
        values = []
        for cell in record.findall('{*}c'):
            ref = cell.get('r')
            if ref:
                m = re.fullmatch(r'([A-Z]{1,3})[1-9][0-9]{0,6}', ref)
                if not m:
                    raise ValueError('Некорректный адрес ячейки Excel.')
                column = 0
                for letter in m[1]:
                    column = 26 * column + ord(letter) - 64
                if not len(values) < column <= 256:
                    raise ValueError('Оставьте до 256 столбцов в обычном порядке.')
                values.extend([''] * (column - len(values) - 1))
            kind = cell.get('t', 'n')
            value = cell.findtext('{*}v', '')
            if kind == 'inlineStr':
                inline = cell.find('{*}is')
                value = _strings(inline) if inline is not None else ''
            elif kind == 's':
                if not re.fullmatch('[0-9]{1,7}', value) or int(value) >= len(shared):
                    raise ValueError('Неверный индекс текста в книге Excel.')
                value = shared[int(value)]
            elif kind == 'e':
                raise ValueError('Исправьте ошибки в ячейках Excel.')
            if len(values) >= 256 or len(value) > 32767:
                raise ValueError('Превышено допустимое число столбцов или длина ячейки Excel.')
            # Не превращаем логические значения в артикулы «0» и «1».
            values.append(None if kind == 'b' else value)
        yield values


def _xlsx(data):
    with zipfile.ZipFile(BytesIO(data)) as book:
        parts = book.infolist()
        names = {p.filename for p in parts}
        if (len(parts) > 256 or len(parts) != len(names)
                or sum(p.file_size for p in parts) > MAX_UNPACKED
                or any(p.flag_bits & 1 or p.compress_type not in (0, 8) for p in parts)):
            raise ValueError('Книга слишком велика, зашифрована или использует неподдерживаемое сжатие.')
        if any(name.lower().startswith('xl/externallinks/') for name in names):
            raise ValueError('Уберите внешние ссылки из книги Excel.')
        nodes = 0

        def read(name):
            nonlocal nodes
            depth = 0
            with book.open(name) as part:
                events = xml.iterparse(part, events=('start', 'end'), forbid_dtd=True)
                for event, elem in events:
                    if event == 'end':
                        depth -= 1
                        continue
                    nodes += 1
                    depth += 1
                    if nodes > 200_000 or depth > 48:
                        raise ValueError('Слишком сложная книга Excel. Оставьте только список артикулов.')
                    tag = elem.tag.rsplit('}', 1)[-1]
                    if tag in ('f', 'formula', 'calculatedColumnFormula'):
                        raise ValueError('Формулы не допускаются. Вставьте в книгу только значения.')
                    if tag == 'externalReference' or elem.get('TargetMode', '').lower() == 'external':
                        raise ValueError('Уберите внешние ссылки из книги Excel.')
                return events.root

        workbook = read('xl/workbook.xml')
        first = workbook.find('{*}sheets/{*}sheet')
        if first is None:
            raise ValueError('В книге Excel нет листов.')
        ids = [v.strip() for k, v in first.attrib.items() if k.endswith('}id')]
        if len(ids) != 1 or not ids[0]:
            raise ValueError('Неверный идентификатор первого листа Excel.')
        relationships = 'xl/_rels/workbook.xml.rels'
        links = [r for r in read(relationships) if r.get('Id') == ids[0]]
        if len(links) != 1 or not links[0].get('Type', '').endswith('/worksheet'):
            raise ValueError('Не удалось однозначно определить первый лист Excel.')
        target = links[0].get('Target', '').strip()
        if not target:
            raise ValueError('Не указан путь к первому листу Excel.')
        name = target[1:] if target.startswith('/') else 'xl/' + target
        if not name.startswith('xl/worksheets/') or '..' in name or name not in names:
            raise ValueError('Первый лист книги Excel не найден.')
        shared = []
        if 'xl/sharedStrings.xml' in names:
            shared = [_strings(si) for si in read('xl/sharedStrings.xml').findall('{*}si')]
        for entry in names - {name, relationships, 'xl/workbook.xml', 'xl/sharedStrings.xml'}:
            if entry.lower().endswith(('.rels', '.xml')):
                read(entry)
        yield from _sheet_rows(read(name), shared)


def parse_codes(filename: str, data: bytes) -> list[str]:
    if len(data) > MAX_BYTES:
        raise ValueError('Размер файла не должен превышать 2 МБ.')
    ext = filename.rpartition('.')[2].lower()
    if ext not in ('xlsx', 'csv', 'txt') or '.' not in filename:
        raise ValueError('Выберите файл XLSX, CSV или TXT.')
    rows = _xlsx(data) if ext == 'xlsx' else _text(data)
    codes = []
    column = None
    try:
        for row in rows:
            if column is None:
                if not any(cell is None or cell.strip() for cell in row):
                    continue
                column = _column(row)
                if column is not None:
                    continue
                column = 0
            if column < len(row) and row[column] is None:
                raise ValueError('В столбце артикулов Excel есть логическое значение. Укажите текстовый код.')
            value = row[column].strip() if column < len(row) else ''
            if not value:
                continue
            if len(value) > 64:
                raise ValueError('Длина артикула не должна превышать 64 символа.')
            if value.startswith(('=', '+', '-', '@')) or not value.isprintable():
                raise ValueError('Уберите формулы и управляющие символы из артикулов.')
            codes.append(value)
            if len(codes) > MAX_CODES:
                raise ValueError('Загрузите не более 10 000 артикулов за один раз.')
    except (zipfile.BadZipFile, xml.ParseError, DefusedXmlException, LookupError,
            UnicodeError, EOFError, zlib.error, NotImplementedError) as exc:
        raise ValueError('Не удалось прочитать книгу Excel. Сохраните её заново в формате XLSX.') from exc
    if not codes:
        raise ValueError('В файле не найдены артикулы GS.')
    return codes
