"""Проверки границ миграции 007 без подключения к рабочему кластеру."""
import unittest
from unittest.mock import Mock

from pg_cross_tasks import SCHEMA, install


def _view(filename):
    sql = (SCHEMA/filename).read_text(encoding='utf-8-sig')
    return sql.split('CREATE OR REPLACE VIEW audit.entries AS', 1)[1].strip()


class TaskMigration(unittest.TestCase):
    def test_existing_history_is_unchanged(self):
        old = _view('005_article_details.sql')
        new = _view('007_cross_tasks.sql')
        without_task = new.replace(",'cross_task')", ")")
        without_task = '\n'.join(line for line in without_task.splitlines() if "'task_id'" not in line)
        self.assertEqual(without_task, old)

    def test_transaction_required(self):
        db = Mock(autocommit=True)
        with self.assertRaisesRegex(ValueError, 'транзакц'):
            install(db)
        db.execute.assert_not_called()

    def test_missing_or_changed_schema_stops_before_writes(self):
        for state in (None, {'installed': False, 'prosrc': 'изменённый журнал'}):
            with self.subTest(state=state):
                db = Mock(autocommit=False)
                db.execute.return_value.fetchone.return_value = state
                with self.assertRaisesRegex(ValueError, '006'):
                    install(db)
                self.assertTrue(all(call.args[0].strip().startswith('SELECT') for call in db.execute.call_args_list))
