"""Фотографии из столбцов позиций заводских каталогов. Только для импорта."""
from io import BytesIO
from pathlib import Path
import posixpath
import struct
from zipfile import ZipFile

from defusedxml.ElementTree import fromstring
from PIL import Image, ImageOps


# Индексы столбцов в якорях Excel начинаются с нуля.
_PHOTOS = {
    'struts': ('Table 1', 5),
    'compressors-old': ('Sheet1', 5),
    'springs': ('Sheet1', 5),
    'valves-old': ('Table 1', 5),
    'compressors-new': ('Sheet1', 3),
    'suspension': ('Sheet1', 3),
    'valves-new': ('valve block', 2),
    'parts': ('Catelogue', 10),
}


def _xml(archive, member):
    if archive.getinfo(member).file_size > 32_000_000:
        raise ValueError('Слишком большой файл разметки каталога')
    return fromstring(archive.read(member))


def _links(archive, member):
    directory, name = posixpath.split(member)
    rels = posixpath.join(directory, '_rels', name + '.rels')
    seen = set()
    links = {}
    for rel in _xml(archive, rels):
        key, target = rel.get('Id'), rel.get('Target')
        if not key or key in seen or not target or not target.strip():
            raise ValueError('Неоднозначная или неполная связь в каталоге XLSX')
        seen.add(key)
        if rel.get('TargetMode', 'Internal') == 'Internal':
            links[key] = posixpath.normpath(posixpath.join(directory, target)).lstrip('/')
    return links


def _resolve(links, node, key='id'):
    ref = node.get('{http://schemas.openxmlformats.org/officeDocument/2006/relationships}' + key)
    if not ref or ref not in links:
        raise ValueError('Не найдена внутренняя связь в каталоге XLSX')
    return links[ref]


def _xlsx(path, sheet, column):
    with ZipFile(path) as archive:
        book = 'xl/workbook.xml'
        sheets = _xml(archive, book).findall('.//{*}sheet')
        target = next((s for s in sheets if s.get('name') == sheet), None)
        if target is None:
            raise ValueError('В книге отсутствует лист каталога')
        page = _resolve(_links(archive, book), target)
        for drawing in _xml(archive, page).findall('{*}drawing'):
            member = _resolve(_links(archive, page), drawing)
            images = _links(archive, member)
            for anchor in _xml(archive, member):
                start = anchor.find('{*}from')
                end = anchor.find('{*}to')
                blip = anchor.find('{*}pic/{*}blipFill/{*}blip')
                if start is None or end is None or blip is None:
                    continue
                row = int(start.findtext('{*}row'))
                if int(start.findtext('{*}col')) != column or int(end.findtext('{*}row')) != row:
                    continue
                image = _resolve(images, blip, 'embed')
                if image.startswith('xl/media/') and archive.getinfo(image).file_size <= 16_000_000:
                    clip = anchor.find('{*}pic/{*}blipFill/{*}srcRect')
                    transform = anchor.find('{*}pic/{*}spPr/{*}xfrm')
                    yield (row + 1, archive.read(image),
                           clip.attrib if clip is not None else {},
                           transform.attrib if transform is not None else {})


def _records(data, depth=0):
    """Записи OfficeArt. Внутренние контейнеры читаем без копирования снимков."""
    offset = 0
    while offset + 8 <= len(data):
        flags, tag, length = struct.unpack_from('<HHI', data, offset)
        offset += 8
        if offset + length > len(data) or depth > 16:
            raise ValueError('Повреждён рисунок в каталоге XLS')
        raw = data[offset:offset+length]
        yield flags, tag, raw
        if flags & 15 == 15:
            yield from _records(raw, depth + 1)
        offset += length


def _xls(path, sheet, column):
    # В обеих старых книгах YOUKEY единственный заполненный лист.
    import xlrd
    with xlrd.open_workbook(str(path), on_demand=True, formatting_info=True) as book:
        if [s.name for s in book.sheets() if s.nrows] != [sheet]:
            raise ValueError('Изменился состав листов каталога XLS')
        # MSODRAWINGGROUP и MSODRAWING с продолжениями CONTINUE.
        chunks = {235: bytearray(), 236: bytearray()}
        offset, kind = book.base, None
        while offset + 4 <= book.base + book.stream_len:
            tag, size = struct.unpack_from('<HH', book.mem, offset)
            offset += 4
            if tag != 60:
                kind = tag
            if kind in chunks:
                chunks[kind].extend(book.mem[offset:offset+size])
            offset += size
    images = [raw for _, tag, raw in _records(memoryview(chunks[235])) if tag == 0xF007]
    for _, tag, shape in _records(memoryview(chunks[236])):
        if tag != 0xF004:
            continue
        anchor = index = None
        for flags, prop, raw in _records(shape):
            if prop == 0xF010 and len(raw) == 18:
                anchor = struct.unpack('<9H', raw)
            elif prop == 0xF00B:
                for i in range(flags >> 4):
                    key, val = struct.unpack_from('<HI', raw, i*6)
                    if key == 0x4104:
                        index = val
        if (anchor and anchor[1] == anchor[5] == column and anchor[3] == anchor[7]
                and index and 1 <= index <= len(images)):
            # В этих книгах перед данными изображения идут BSE, заголовок BLIP, UID и тег.
            yield anchor[3] + 1, images[index-1][61:], {}, {}


def _thumbnail(data, clip, transform):
    if len(data) > 16_000_000:
        return None
    with Image.open(BytesIO(data), formats=('JPEG', 'PNG')) as image:
        if image.width * image.height > 32_000_000 or getattr(image, 'is_animated', False):
            return None
        # Excel сохраняет и невидимые поля снимка. Показываем только область из книги.
        if clip:
            w, h = image.size
            left, top, right, bottom = (max(0, int(clip.get(k, 0))) for k in 'ltrb')
            box = (round(left*w/100000), round(top*h/100000),
                   w-round(right*w/100000), h-round(bottom*h/100000))
            if box[0] >= box[2] or box[1] >= box[3]:
                return None
            image = image.crop(box)
        image.thumbnail((720, 720))
        picture = ImageOps.exif_transpose(image).convert('RGBA')
        if transform.get('flipH') in ('true', '1'):
            picture = ImageOps.mirror(picture)
        if transform.get('flipV') in ('true', '1'):
            picture = ImageOps.flip(picture)
        if transform.get('rot'):
            picture = picture.rotate(-int(transform['rot'])/60000, Image.Resampling.BICUBIC,
                                     expand=True)
            picture.thumbnail((720, 720))
        clean = Image.new('RGB', picture.size, 'white')
        clean.paste(picture, mask=picture.getchannel('A'))
        out = BytesIO()
        clean.save(out, format='WEBP', quality=82, method=2)
        return out.getvalue() if out.tell() <= 500_000 else None


def extract(path):
    """Ключ — имя листа и номер строки с единицы. Значение — WebP или список WebP."""
    from factories import BOOKS
    path = Path(path)
    slug = next((key for books in BOOKS.values() for key, (name, *_) in books.items()
                 if Path(name).name == path.name), None)
    if slug not in _PHOTOS:
        raise ValueError('Неизвестный каталог фотографий')
    sheet, column = _PHOTOS[slug]
    read = _xls if path.suffix == '.xls' else _xlsx
    rows = {}
    for row, data, clip, transform in read(path, sheet, column):
        try:
            photo = _thumbnail(data, clip, transform)
        except (OSError, SyntaxError, Image.DecompressionBombError):
            continue
        if photo and photo not in rows.setdefault((sheet, row), []):
            rows[sheet, row].append(photo)
    return {key: items[0] if len(items) == 1 else items for key, items in rows.items()}
