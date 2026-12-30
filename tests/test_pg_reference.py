"""Проверки справочных схем в отдельном кластере с откатом транзакций."""
import os
import unittest
from unittest.mock import Mock

import pg_reference


@unittest.skipUnless(os.environ.get('PIM_PG_TEST')=='1','Нужен тестовый запуск PostgreSQL')
class ReferenceAccess(unittest.TestCase):
    def test_application_projection(self):
        from pg_store import connection
        from psycopg.errors import InsufficientPrivilege

        with connection() as db,db.transaction(force_rollback=True):
            if not db.execute("SELECT to_regclass('reference.article') AS ready").fetchone()['ready']:
                self.skipTest('Справочники ещё не установлены')
            self.assertEqual(db.execute("SELECT count(*) AS n FROM reference.article WHERE brand='GS'").fetchone()['n'],344)
            self.assertTrue(db.execute("""SELECT i.public_id,c.value,e.locator FROM reference.current_claim c
                JOIN reference.evidence e ON e.claim_id=c.id AND e.active=1
                JOIN reference.article_identity i ON i.article_id=c.article_id
                WHERE c.kind='identifier' LIMIT 1""").fetchone())
            self.assertIsNone(db.execute("""SELECT 1 FROM reference.current_claim
                WHERE status='rejected' OR audit_only<>0 LIMIT 1""").fetchone())
            for query in (
                'SELECT raw FROM reference.evidence LIMIT 0',
                'SELECT note FROM reference.review LIMIT 0',
                'SELECT quality_notes FROM reference.factory LIMIT 0',
                'SELECT * FROM reference.quotation LIMIT 0',
                'SELECT * FROM reference.factory_formula LIMIT 0',
                'SELECT * FROM assortment.description LIMIT 0',
                'SELECT * FROM staging.reference_manifest LIMIT 0',
                'UPDATE reference.article SET code=code WHERE false',
            ):
                with self.subTest(query=query), self.assertRaises(InsufficientPrivilege), db.transaction():
                    db.execute(query)


@unittest.skipUnless(os.environ.get('PIM_MIGRATION_TEST')=='1','Нужен тестовый запуск миграций')
class ReferenceMigration(unittest.TestCase):
    def setUp(self):
        from pg_store import connection
        self.db=self.enterContext(connection('postgres'))
        self.enterContext(self.db.transaction(force_rollback=True))
        self.db.execute('SELECT pg_advisory_xact_lock(706702)')
        if not self.db.execute("SELECT to_regclass('staging.reference_manifest') AS ready").fetchone()['ready']:
            self.skipTest('Сначала установите справочники')

    def test_repeat_verifies_source_without_replacing_work(self):
        db=self.db
        key=db.execute("""UPDATE catalog.article SET name='Проверка сохранности ручной правки'
            WHERE brand='GS' AND code='ASC0009' RETURNING public_id""").fetchone()['public_id']
        before=db.execute('SELECT count(*) AS n FROM audit.change_log').fetchone()
        counts=pg_reference.install(db)
        self.assertEqual(counts['reference']['article'],344)
        self.assertEqual(counts['assortment']['occurrence'],521923)
        self.assertEqual(db.execute('SELECT count(*) AS n FROM audit.change_log').fetchone(),before)
        self.assertEqual(db.execute('SELECT name FROM catalog.article WHERE public_id=%s',(key,)).fetchone()['name'],
                         'Проверка сохранности ручной правки')
        summary=db.execute("""SELECT schema_name,source_version,count(*) AS tables,sum(row_count) AS rows
            FROM staging.reference_manifest WHERE sha256 ~ '^[0-9a-f]{64}$'
            GROUP BY schema_name,source_version ORDER BY schema_name""").fetchall()
        self.assertEqual(summary,[
            dict(schema_name='assortment',source_version=0,tables=4,rows=749311),
            dict(schema_name='reference',source_version=8,tables=59,rows=508532),
        ])

    def test_checksum_rejects_changed_value_with_same_count(self):
        source=Mock()
        source.execute.return_value=[('Изменённый бренд',)]
        with self.assertRaisesRegex(ValueError,'контрольная сумма'):
            pg_reference._transfer(self.db,source,'reference','managed_brand',
                                   pg_reference.TABLES['reference']['managed_brand'],False)

    def test_schema_and_permissions_drift(self):
        for ddl in (
            'ALTER TABLE reference.vehicle ADD COLUMN unexpected text',
            'REVOKE SELECT (code) ON reference.article FROM gs_pim_app',
            'ALTER TABLE assortment.inventory DISABLE TRIGGER keep_reference',
        ):
            with self.subTest(ddl=ddl), self.db.transaction(force_rollback=True):
                self.db.execute(ddl)
                with self.assertRaises(ValueError):
                    pg_reference._verify(self.db)
        pg_reference._verify(self.db)

    def test_snapshot_blocks_writes_even_for_installer(self):
        from psycopg.errors import RaiseException
        for query in (
            'UPDATE reference.article SET code=code WHERE false',
            'DELETE FROM assortment.occurrence WHERE false',
            'DELETE FROM staging.reference_manifest WHERE false',
        ):
            with self.subTest(query=query), self.assertRaises(RaiseException), self.db.transaction():
                self.db.execute(query)
