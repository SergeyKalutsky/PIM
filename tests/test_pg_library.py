"""Проверка выдачи страниц и правил установки без обращения к рабочему кластеру."""
from hashlib import sha256
import unittest
from unittest.mock import Mock, patch

from werkzeug.exceptions import Forbidden, NotFound, ServiceUnavailable

import admin
import pg_library as library


class Library(unittest.TestCase):
    def test_existing_reports(self):
        self.assertEqual(set(library.DIGESTS), set(admin.PAGES))
        pages = library._reports(required=False)
        if not pages:
            self.skipTest('Исходные страницы не установлены')
        for name,html,digest in pages:
            db = Mock()
            db.execute.return_value.fetchone.return_value = dict(html=html,sha256=digest)
            with patch('pathlib.Path.read_bytes',side_effect=AssertionError):
                self.assertEqual(library.load(db,name,{'page.'+name}),html)
            db.execute.assert_called_once_with(
                'SELECT html,sha256 FROM catalog.library_page WHERE name=?', (name,))

    def test_access_before_reading(self):
        db = Mock()
        with self.assertRaises(NotFound):
            library.load(db,'../profiles',{'page.profiles'})
        with self.assertRaises(Forbidden):
            library.load(db,'materials',{'page.profiles','catalog.read'})
        db.execute.assert_not_called()

    def test_modified_html_is_not_served(self):
        db = Mock()
        for row in (None, dict(html='изменено',sha256=library.DIGESTS['materials']),
                    dict(html='изменено',sha256=sha256('изменено'.encode()).hexdigest())):
            db.execute.return_value.fetchone.return_value = row
            with self.assertRaises(ServiceUnavailable):
                library.load(db,'materials',{'page.materials'})

    def _db(self, installed=True):
        db = Mock(autocommit=False)
        db.execute.return_value.fetchone.side_effect = [
            dict(installed=installed,ready=True,actor='Тест'),
            dict(readable=True,unsafe=False,protected=True,imports=1),
        ]
        db.execute.return_value.fetchall.return_value = [
            dict(name=name,sha256=value,actual=value) for name,value in library.DIGESTS.items()]
        return db

    def test_repeat_without_files_reads_only(self):
        db = self._db()
        with patch('pathlib.Path.read_bytes',side_effect=FileNotFoundError):
            self.assertEqual(library.install(db),3)
        self.assertTrue(all(call.args[0].strip().startswith('SELECT') for call in db.execute.call_args_list))

    def test_invalid_input_and_damaged_snapshot(self):
        with patch('pathlib.Path.read_bytes',side_effect=FileNotFoundError):
            with self.assertRaisesRegex(ValueError,'первой загрузки'):
                library.install(self._db(installed=False))
            db = self._db()
            db.execute.return_value.fetchall.return_value[0]['actual'] = '0'*64
            with self.assertRaisesRegex(ValueError,'контрольные суммы'):
                library.install(db)
        with patch('pathlib.Path.read_bytes',return_value=b'changed'):
            for installed in (False,True):
                with self.assertRaisesRegex(ValueError,'изменился'):
                    library.install(self._db(installed))

    def test_first_install(self):
        content = b'<!doctype html>\r\n'
        expected = dict.fromkeys(admin.PAGES,sha256(content).hexdigest())
        with patch.object(library,'DIGESTS',expected), patch('pathlib.Path.read_bytes',return_value=content):
            db = self._db(installed=False)
            self.assertEqual(library.install(db),3)
        inserts = [c.args[1] for c in db.execute.call_args_list
                   if c.args[0].startswith('INSERT INTO catalog.library_page')]
        self.assertEqual(inserts,[(key,content.decode(),digest) for key,digest in expected.items()])
