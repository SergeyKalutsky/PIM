"""Справочники внутри транзакции панели. SQLite используется только в отдельном пилоте."""
from contextlib import closing,contextmanager
import sqlite3


class Reference:
    postgres=True

    def __init__(self,db):
        self.execute=db.execute


@contextmanager
def open_source(path,db=None):
    if db is not None:
        # Имена снимка (например, article) изолированы от редактируемых таблиц.
        # После выхода из блока всё приложение опять работает в исходных схемах.
        previous=db.execute("SELECT current_setting('search_path') AS path").fetchone()['path']
        with db.raw.transaction():
            db.execute("SET LOCAL search_path=pg_catalog,reference")
            yield Reference(db)
            db.execute("SELECT set_config('search_path',?,true)",(previous,))
    else:
        with closing(sqlite3.connect(path.resolve().as_uri()+'?mode=ro',uri=True)) as src:
            src.row_factory=sqlite3.Row
            src.execute('BEGIN')
            yield src
