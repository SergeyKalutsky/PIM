"""Проверка точного совпадения кодов GS с объединённой выгрузкой применяемости."""
import csv
import sqlite3
from contextlib import closing
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
CATALOG = ROOT.parent / "suspention_parts_data/data/catalog.sqlite3"
APPLICATIONS = ROOT.parent / "application_matching/releases/combined/article_application.sqlite3"


def snapshot(path):
    db = sqlite3.connect(path.as_uri() + "?mode=ro", uri=True)
    db.execute("BEGIN")
    return db


def main():
    with closing(snapshot(CATALOG)) as catalog, closing(snapshot(APPLICATIONS)) as apps:
        articles = catalog.execute("SELECT code, category FROM article ORDER BY code").fetchall()
        indexes = []
        for table in ("articles", "abcp_application", "autodoc_application"):
            indexes.append({row[0] for row in apps.execute(
                f"SELECT DISTINCT article COLLATE BINARY FROM {table} WHERE part_brand COLLATE BINARY = 'GS'"
            )})
    with (ROOT / "reports/pilot-coverage.csv").open("w", encoding="utf-8-sig", newline="") as output:
        writer = csv.writer(output)
        writer.writerow(['Бренд', 'Артикул', 'Категория', 'В выпуске', 'Есть в ABCP', 'Есть в Autodoc'])
        for code, category in articles:
            writer.writerow(["GS", code, category, *(int(code in index) for index in indexes)])


if __name__ == "__main__":
    main()
