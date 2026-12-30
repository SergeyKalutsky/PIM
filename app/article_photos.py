"""Справочное фото из каталога поставщика для внутренней карточки GS."""
import base64
import csv
from contextlib import closing
from functools import lru_cache
from hashlib import sha256
from io import BytesIO
from pathlib import Path
import sqlite3

from PIL import Image, ImageChops, ImageOps


ROOT = Path(__file__).resolve().parents[1]
PHOTO_DB = ROOT.parent/'suspention_parts_data/data/catalog.sqlite3'


def _index():
    # Только просмотренные пары артикул–файл. Новый снимок не наследует разрешение.
    try:
        with (ROOT/'data/reference_photos.csv').open(encoding='utf-8', newline='') as source:
            return {r['code']: r['sha256'] for r in csv.DictReader(source)}
    except (OSError, KeyError, csv.Error, UnicodeError):
        return {}


# Запрос к PostgreSQL не открывает даже файл перечня пилота.
REFERENCE = {}
_pilot_index = lru_cache(maxsize=1)(_index)


def _postgres_preview(src, item):
    row = src.execute("""
        SELECT p.thumbnail, p.thumbnail_sha256 FROM catalog.reference_photo p
        JOIN catalog.article a ON a.public_id=p.public_id AND a.brand='GS'
          AND a.code=p.code AND a.category_code=p.category_code
        WHERE p.public_id=? AND p.code=? AND p.category_code=? AND p.approved
    """, (item['public_id'],item['code'],item['category_code'])).fetchone()
    if not row:
        return None
    content = bytes(row['thumbnail'])
    if (content[:4]!=b'RIFF' or content[8:12]!=b'WEBP'
            or sha256(content).hexdigest()!=row['thumbnail_sha256']):
        return None
    return 'data:image/webp;base64,'+base64.b64encode(content).decode('ascii')


def preview(src, article_id, item, path=PHOTO_DB):
    """После проверки доступа к карточке сверить две базы и вернуть только миниатюру."""
    if getattr(src,'postgres',False):
        return _postgres_preview(src,item)
    digest = (REFERENCE or _pilot_index()).get(item['code'])
    if not digest:
        return None
    try:
        row = src.execute("""
            SELECT t.source_id,t.locator,r.media_type
            FROM attachment t JOIN revision r ON r.id=t.revision_id
            JOIN document d ON d.id=r.document_id
            JOIN article a ON a.id=t.article_id JOIN article_identity i ON i.article_id=a.id
            WHERE t.article_id=? AND i.public_id=? AND a.code=? AND a.brand='GS'
              AND a.category_code=? AND d.kind='photo' AND t.scope='Supplier catalog'
              AND r.status IN ('draft','released') AND r.sha256=? AND d.document_number=r.sha256
              AND r.uri='catalog.sqlite3#photo/'||r.sha256
        """, (article_id,item['public_id'],item['code'],item['category_code'],digest)).fetchone()
        if not row:
            return None
        with closing(sqlite3.connect(path.as_uri()+'?mode=ro', uri=True, timeout=1)) as images:
            picture = images.execute("""
                SELECT p.content FROM article_photo ap JOIN photo p ON p.id=ap.photo_id
                WHERE ap.gs_code=? AND ap.photo_id=? AND ap.scope='Supplier catalog'
                  AND ap.source_id=? AND ap.locator=? AND p.content_type=?
                  AND length(p.content) BETWEEN 1 AND 4194304
            """, (item['code'],digest,row['source_id'],row['locator'],row['media_type'])).fetchone()
        if not picture or sha256(picture[0]).hexdigest()!=digest:
            return None
        with Image.open(BytesIO(picture[0]), formats=('JPEG','PNG')) as image:
            if image.width*image.height > 16_000_000 or getattr(image,'is_animated',False):
                return None
            image.thumbnail((900,700))
            output = BytesIO()
            clean = ImageOps.exif_transpose(image).convert('RGBA')
            # На белом поле предмет может занимать лишь треть кадра. Подгоняем
            # рамку миниатюры по внешнему контуру с отступом, оригинал не меняем.
            white = Image.new('RGBA', clean.size, 'white')
            flat = Image.alpha_composite(white,clean).convert('RGB')
            diff = ImageChops.difference(flat,white.convert('RGB')).convert('L')
            bounds = diff.point(lambda p: 255 if p>14 else 0).getbbox()
            if bounds:
                left,top,right,bottom=bounds
                gap=max(4,round(max(right-left,bottom-top)*0.04))
                clean=clean.crop((max(0,left-gap),max(0,top-gap),
                                  min(clean.width,right+gap),min(clean.height,bottom+gap)))
            clean.info.clear()
            clean.save(output,format='WEBP',quality=90)
            return 'data:image/webp;base64,'+base64.b64encode(output.getvalue()).decode('ascii')
    except (sqlite3.Error, OSError, ValueError, Image.DecompressionBombError):
        return None
