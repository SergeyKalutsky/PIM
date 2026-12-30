"""Проверенные связи узлов GS с компонентами из снимка каталога."""


# В пилоте проверяются только эти два направления сборки.
ASSEMBLIES = {('compressor', 'valve_block'), ('strut', 'air_spring')}


def related(src, article_id, db, categories):
    """Вернуть соседние карточки после сверки обеих сторон с текущим каталогом."""
    allowed = set(categories)
    if not allowed:
        return []
    pairs = src.execute("""
        SELECT p.parent, p.child FROM assembly_pair p
        JOIN assembly_review r ON r.id=(
            SELECT max(id) FROM assembly_review WHERE parent=p.parent AND child=p.child
        )
        WHERE p.active=1 AND r.status='confirmed' AND (p.parent=? OR p.child=?)
    """, (article_id, article_id)).fetchall()
    if not pairs:
        return []
    ids = {key for pair in pairs for key in (pair['parent'], pair['child'])}
    rows = src.execute("""
        SELECT a.id, i.public_id, a.code, a.name, a.category, a.category_code
        FROM article a JOIN article_identity i ON i.article_id=a.id
        WHERE a.brand='GS' AND a.lifecycle<>'archived' AND a.id IN (
    """ + ','.join('?' for _ in ids) + ')', tuple(ids))
    articles = {row['id']: row for row in rows if row['category_code'] in allowed}
    if article_id not in articles or len(articles) < 2:
        return []

    if db is not None:
        # После переноса в PostgreSQL артикул мог сменить категорию или уйти в архив.
        keys = [row['public_id'] for row in articles.values()]
        rows = db.execute("""
            SELECT public_id, code, name, category, category_code FROM catalog.article
            WHERE brand='GS' AND lifecycle<>'archived' AND public_id IN (
        """ + ','.join('?' for _ in keys) + ')', keys)
        current = {(row['public_id'], row['code'], row['category_code']): row for row in rows}
        articles = {key: current.get((row['public_id'], row['code'], row['category_code']))
                    for key, row in articles.items()}

    result = []
    for pair in pairs:
        parent = articles.get(pair['parent'])
        child = articles.get(pair['child'])
        if not parent or not child or (parent['category_code'], child['category_code']) not in ASSEMBLIES:
            continue
        if article_id == pair['parent']:
            other, relation = child, 'Компонент'
        else:
            other, relation = parent, 'Входит в узел'
        result.append(dict(public_id=other['public_id'], code=other['code'], name=other['name'],
                           category=other['category'], relation=relation))
    return sorted(result, key=lambda row: row['code'])
