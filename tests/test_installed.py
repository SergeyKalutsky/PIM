"""Проверки повторной установки с архивированными источниками."""
import os
from pathlib import Path
import unittest
from unittest.mock import Mock, patch

import pg_article_details as details
import pg_photos as photos


class Installed(unittest.TestCase):
    def test_no_archive_on_first_run(self):
        db=Mock(autocommit=False)
        db.execute.return_value.fetchone.return_value={'actor':'Тест','snapshot':None}
        with patch.object(Path,'exists',return_value=False), self.assertRaisesRegex(ValueError,'первой загрузки'):
            details.migrate(db,Path('pim.sqlite3'))

    def test_missing_source_still_requires_full_archive(self):
        db=Mock(autocommit=False)
        db.execute.side_effect=[Mock(fetchone=lambda:{'actor':'Тест'}),
                                Mock(fetchone=lambda:{'snapshot':'staging.article_details'}),
                                [{'section':'article','n':344}]]
        with patch.object(Path,'exists',return_value=False), self.assertRaisesRegex(ValueError,'Неполный архив'):
            details.migrate(db,Path('pim.sqlite3'))

    @unittest.skipUnless((photos.article_photos.ROOT/'data/reference_photos.csv').is_file(),
                         'Перечень первичного импорта архивирован')
    def test_installed_photos_without_originals(self):
        index=photos._checked_index()
        rows=[dict(code=k,source_sha256=v,approved=True,linked=True,actual='ok',thumbnail_sha256='ok')
              for k,v in index.items() if k not in photos.EXCLUDED]

        def verify():
            db=Mock(autocommit=False)
            db.execute.side_effect=[None,Mock(fetchone=lambda:dict(actor='Тест',ready=True,installed=True)),
                Mock(fetchone=lambda:dict(readable=True,unsafe=False,protected=True,imports=1)),
                Mock(fetchall=lambda:rows)]
            with (patch.object(photos,'_snapshot',side_effect=AssertionError('Повторная обработка оригиналов')),
                    patch.object(Path,'exists',return_value=False)):
                return photos.install(db)

        self.assertEqual(verify(),305)
        for field,value in [('code','Изменён'),('source_sha256','0'*64),('actual','Повреждено'),
                            ('approved',False),('linked',False)]:
            with self.subTest(field=field), patch.dict(rows[0],{field:value}), self.assertRaises(ValueError):
                verify()

    def test_changed_csv(self):
        db=Mock(autocommit=False)
        db.execute.return_value.fetchone.return_value=dict(actor='Тест',ready=True,installed=True)
        with (patch.object(Path,'exists',return_value=True),
                patch.object(photos.article_photos,'_pilot_index',return_value={'Код':'Иной хеш'}),
                self.assertRaisesRegex(ValueError,'перечень')):
            photos.install(db)

    @unittest.skipUnless(os.environ.get('PIM_MIGRATION_TEST')=='1','Нужен тестовый запуск миграций')
    def test_repeat_without_sqlite(self):
        from pg_store import connection
        with connection('postgres') as db,db.transaction(force_rollback=True):
            db.execute('SELECT pg_advisory_xact_lock(706701)')
            db.execute('SELECT pg_advisory_xact_lock(706702)')
            db.execute("SELECT set_config('pim.actor','Проверка без исходных файлов',true)")
            if not db.execute("SELECT to_regclass('catalog.reference_photo') AS ready").fetchone()['ready']:
                self.skipTest('Загрузите справочные фото')
            before=db.execute('SELECT count(*) AS n FROM audit.change_log').fetchone()
            with (patch.object(Path,'exists',return_value=False),
                    patch.object(details.sqlite3,'connect',side_effect=AssertionError('Обращение к файлу SQLite'))):
                counts=details.migrate(db,Path('pim.sqlite3'))
                self.assertEqual(counts['article_number'],8989)
                self.assertEqual(photos.install(db),305)
            self.assertEqual(db.execute('SELECT count(*) AS n FROM audit.change_log').fetchone(),before)
