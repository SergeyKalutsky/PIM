"""Справочное фото доступно только по сверенным ключам обеих баз."""
from contextlib import closing
import base64
from hashlib import sha256
from io import BytesIO
import secrets
import sqlite3
import unittest
from unittest.mock import patch

from PIL import Image

import article_photos


class Photo(unittest.TestCase):
    def setUp(self):
        self.src=sqlite3.connect(':memory:')
        self.addCleanup(self.src.close)
        self.src.row_factory=sqlite3.Row
        self.path=article_photos.ROOT/('test-photos-'+secrets.token_hex(12)+'.sqlite3')
        self.path.touch(exist_ok=False)
        self.addCleanup(self.path.unlink)
        self.item={'code':'A','public_id':'public','category_code':'compressor'}
        stream=BytesIO()
        Image.new('RGB',(90,40),'navy').save(stream,'PNG')
        digest=sha256(stream.getvalue()).hexdigest()
        self.src.executescript("""
            PRAGMA foreign_keys=ON;
            CREATE TABLE article(id,code,brand,category_code);
            CREATE TABLE article_identity(article_id,public_id);
            CREATE TABLE attachment(article_id,revision_id,scope,source_id,locator);
            CREATE TABLE document(id,kind,document_number);
            CREATE TABLE revision(id,document_id,status,sha256,uri,media_type);
            INSERT INTO article VALUES(1,'A','GS','compressor');
            INSERT INTO article_identity VALUES(1,'public');
            INSERT INTO attachment VALUES(1,1,'Supplier catalog',1,'A1');
        """)
        self.src.execute("INSERT INTO document VALUES(1,'photo',?)",(digest,))
        self.src.execute("INSERT INTO revision VALUES(1,1,'draft',?,?,'image/png')",
                         (digest,'catalog.sqlite3#photo/'+digest))
        with closing(sqlite3.connect(self.path)) as db,db:
            db.executescript("""
                PRAGMA foreign_keys=ON;
                CREATE TABLE photo(id,content,content_type);
                CREATE TABLE article_photo(gs_code,photo_id,source_id,locator,scope);
            """)
            db.execute("INSERT INTO photo VALUES(?,?,'image/png')",(digest,stream.getvalue()))
            db.execute("INSERT INTO article_photo VALUES('A',?,1,'A1','Supplier catalog')",(digest,))
        index=patch.dict(article_photos.REFERENCE,{'A':digest})
        index.start()
        self.addCleanup(index.stop)

    def picture(self,**changes):
        return article_photos.preview(self.src,1,self.item|changes,self.path)

    def test_reference_and_scope(self):
        uri=self.picture()
        self.assertTrue(uri.startswith('data:image/webp;base64,'))
        with Image.open(BytesIO(base64.b64decode(uri.split(',')[1]))) as img:
            self.assertEqual(img.size,(90,40))
            self.assertFalse(img.getexif())
        for fields in [dict(code='B'),dict(public_id='wrong'),dict(category_code='strut')]:
            self.assertIsNone(self.picture(**fields))
        self.src.execute("UPDATE attachment SET scope='Repair kit quotation'")
        self.assertIsNone(self.picture())
        self.src.execute("UPDATE attachment SET scope='Supplier catalog',locator='B1'")
        self.assertIsNone(self.picture())

    def test_missing_or_changed_file(self):
        self.assertIsNone(article_photos.preview(self.src,1,self.item,self.path.with_suffix('.absent')))
        with closing(sqlite3.connect(self.path)) as db,db:
            db.execute('PRAGMA foreign_keys=ON')
            db.execute("UPDATE photo SET content=x'0001'")
        self.assertIsNone(self.picture())
