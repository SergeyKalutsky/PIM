"""Выдача справочных материалов без оригиналов и закрытых реквизитов."""
from contextlib import closing
from pathlib import Path
import sqlite3
import unittest
from unittest.mock import patch

from flask import Flask, render_template

import article_media
import article_photos


ROOT = Path(__file__).resolve().parents[1]


def render(tab, item, data):
    app = Flask(__name__, template_folder=str(ROOT/'app/templates'))
    with app.app_context():
        return render_template('article_media.html', tab=tab, item=item, **data)


class Media(unittest.TestCase):
    def test_supplier_and_empty_views(self):
        item = {'code': 'A<1>'}
        with patch.object(article_photos, 'preview', return_value='data:image/webp;base64,AAAA') as preview:
            data = article_media.load(None, 1, item, 'photos')
            preview.assert_called_once_with(None, 1, item)
        html = render('photos', item, data)
        self.assertIn('Фото поставщика', html)
        self.assertIn('data-no-factory-photo', html)
        self.assertIn('A&lt;1&gt;', html)
        self.assertEqual(html.count('<img'), 1)
        data['photo'] = None
        self.assertNotIn('<img', render('photos', item, data))
        self.assertIn('data-no-drawings', render('drawings', item, data))

    @unittest.skipUnless(article_photos.PHOTO_DB.is_file(), 'Нет локальной базы фотографий')
    def test_pilot(self):
        uri = (ROOT/'data/pim.sqlite3').as_uri()+'?mode=ro'
        with closing(sqlite3.connect(uri, uri=True)) as src:
            src.row_factory = sqlite3.Row
            row = src.execute("""SELECT a.id,a.code,i.public_id,a.category_code FROM article a
                JOIN article_identity i ON i.article_id=a.id WHERE a.brand='GS' AND a.code='ASC0004'""").fetchone()
            data = article_media.load(src, row['id'], row, 'photos')
            self.assertTrue(data['photo'].startswith('data:image/webp;base64,'))
            html = render('photos', row, data)
            for value in ('catalog.sqlite3', 'Linyi Tianyi', 'K1022', 'Catelogue', 'data:image/jpeg'):
                self.assertNotIn(value, html)
            self.assertIsNone(article_media.load(src, row['id'], dict(row, code='ASC0001'), 'photos')['photo'])
            self.assertEqual(article_media.load(src, row['id'], row, 'drawings'), {'photo': None, 'drawings': []})


class Drawing(unittest.TestCase):
    def setUp(self):
        self.db = sqlite3.connect(':memory:')
        self.addCleanup(self.db.close)
        self.db.row_factory = sqlite3.Row
        self.db.execute('PRAGMA foreign_keys=ON')
        for file in ('schema.sql', 'categories.sql'):
            self.db.executescript((ROOT/'database/sqlite'/file).read_text(encoding='utf-8-sig'))
        self.db.executescript("""
            INSERT INTO category VALUES ('part',NULL,'Деталь','Деталь');
            INSERT INTO article(id,brand,code,category,category_code) VALUES (1,'GS','A','Деталь','part');
            INSERT INTO document(id,kind,document_number,title) VALUES (1,'drawing','D-1','Скрыто');
            INSERT INTO revision(id,document_id,version,uri,sha256,status,approved_by,approved_at)
                VALUES(1,1,'Б','private/file',lower(hex(zeroblob(32))),'released','Сотрудник','2026-01-01');
        """)
        self.item = dict(self.db.execute("""SELECT public_id,code,category_code FROM article
            JOIN article_identity ON article_id=article.id""").fetchone())
        self.approved = {(self.item['public_id'], 'A', '0'*64, 'D-1', 'Б')}

    def drawings(self, **changes):
        return article_media.load(self.db, 1, self.item | changes, 'drawings')['drawings']

    def test_access_and_exact_revision(self):
        self.db.execute('INSERT INTO attachment(article_id,revision_id) VALUES(1,1)')
        self.assertEqual(self.drawings(), [])
        with patch.object(article_media, 'CATALOG_DRAWINGS', self.approved):
            self.assertEqual(self.drawings(), [{'number': 'D-1', 'version': 'Б'}])
            for wrong in [dict(code='B'), dict(public_id='B'), dict(category_code='B')]:
                self.assertEqual(self.drawings(**wrong), [])
            self.db.execute("UPDATE revision SET version='В'")
            self.assertEqual(self.drawings(), [])
            self.db.execute("UPDATE revision SET version='Б',status='obsolete'")
            self.assertEqual(self.drawings(), [])

    def test_product_requires_confirmation_and_release(self):
        self.db.executescript("""
            INSERT INTO product VALUES(1,'P','Деталь');
            INSERT INTO product_link VALUES(1,1,'candidate',NULL,NULL);
            INSERT INTO design(id,product_id,version,author,category_code) VALUES(1,1,'1','Автор','part');
            INSERT INTO design_file VALUES(1,1);
        """)
        with patch.object(article_media, 'CATALOG_DRAWINGS', self.approved):
            self.assertEqual(self.drawings(), [])
            self.db.execute("INSERT INTO design_release(design_id,approved_by) VALUES(1,'Автор')")
            self.assertEqual(self.drawings(), [])
            self.db.execute("UPDATE product_link SET status='confirmed',reviewer='Автор',reason='Проверено'")
            self.assertEqual(self.drawings(), [{'number': 'D-1', 'version': 'Б'}])
