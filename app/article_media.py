"""Справочные материалы карточки после проверки прав на артикул и категорию."""
import article_photos


# В пилоте утверждение документа не даёт разрешения на показ в каталоге.
# Перечень проверенных записей (public_id, код GS, SHA-256, номер, редакция).
CATALOG_DRAWINGS = frozenset()


def _drawings(src, article_id, item):
    rows = src.execute("""
        WITH linked AS (
            SELECT revision_id FROM attachment WHERE article_id=?
            UNION
            SELECT f.revision_id
            FROM product_link l JOIN design d ON d.product_id=l.product_id
            JOIN design_release dr ON dr.design_id=d.id
            JOIN design_file f ON f.design_id=d.id
            WHERE l.article_id=? AND l.status='confirmed' AND d.category_code=?
        )
        SELECT d.document_number, r.version, r.sha256
        FROM linked JOIN revision r ON r.id=linked.revision_id
        JOIN document d ON d.id=r.document_id
        WHERE d.kind='drawing' AND r.status='released'
          AND trim(r.approved_by)<>'' AND trim(r.approved_at)<>''
          AND length(r.sha256)=64
        ORDER BY d.document_number, r.version
    """, (article_id, article_id, item['category_code']))
    return [
        {'number': row['document_number'], 'version': row['version']}
        for row in rows
        if (item['public_id'], item['code'], row['sha256'], row['document_number'], row['version']) in CATALOG_DRAWINGS
    ]


def load(src, article_id, item, tab):
    """Вкладки не выдают оригиналы и не устанавливают завод по поставщику."""
    data = {'photo': None, 'drawings': []}
    if tab == 'photos':
        data['photo'] = article_photos.preview(src, article_id, item)
    elif tab == 'drawings' and src.execute("""
        SELECT 1 FROM article a JOIN article_identity i ON i.article_id=a.id
        WHERE a.id=? AND i.public_id=? AND a.brand='GS' AND a.code=? AND a.category_code=?
    """, (article_id, item['public_id'], item['code'], item['category_code'])).fetchone():
        data['drawings'] = _drawings(src, article_id, item)
    return data
