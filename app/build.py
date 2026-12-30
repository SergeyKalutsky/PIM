"""Сборка новой пилотной базы без перезаписи существующего файла PIM."""
from ru import ArgumentParser
from datetime import datetime
from pathlib import Path
import sqlite3
import history
from contextlib import closing

from baseline import APPLICATIONS, CATALOG, ROOT


def month_key(raw):
    if raw:
        try:
            return datetime.strptime(raw.replace('/', '-'), '%Y-%m').strftime('%Y-%m')
        except ValueError:
            pass
    return None


def build(path):
    path.touch(exist_ok=False)
    try:
        with closing(sqlite3.connect(path.as_uri(), uri=True)) as db:
            db.create_function('month_key', 1, month_key, deterministic=True)
            db.execute('ATTACH ? AS cat', (CATALOG.as_uri() + '?mode=ro',))
            db.execute('ATTACH ? AS app', (APPLICATIONS.as_uri() + '?mode=ro',))
            db.executescript((ROOT / 'database/sqlite/schema.sql').read_text(encoding='utf-8-sig'))
            history.prepare(db,'build.py','\n'.join(
                (ROOT / "database/sqlite" / name).read_text(encoding='utf-8-sig')
                for name in ('pilot.sql', 'categories.sql', 'suspension.sql')
            ))
            for target, source in [('article','cat.article'), ('claim','cat.claim'),
                                   ('evidence','cat.evidence'), ('review','cat.review'),
                                   ('attachment','cat.article_photo'), ('fitment','links')]:
                count, expected = db.execute(
                    f'SELECT (SELECT count(*) FROM {target}), (SELECT count(*) FROM {source})'
                ).fetchone()
                if count != expected:
                    raise ValueError((target, count, expected))
                print(target, count)
            if db.execute('PRAGMA main.foreign_key_check').fetchone():
                raise ValueError('Нарушена целостность ссылок')
            db.commit()
    except BaseException:
        path.unlink()
        raise


if __name__ == '__main__':
    parser = ArgumentParser(description=__doc__)
    parser.add_argument('output', metavar='ФАЙЛ', help='Путь к новой базе', nargs='?', type=Path, default=ROOT / 'data/pim.sqlite3')
    build(parser.parse_args().output.resolve())
