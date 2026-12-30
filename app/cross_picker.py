"""Временные рабочие списки для подбора кроссов в локальной панели."""
from collections import Counter, OrderedDict, defaultdict
from reference_reader import open_source
import secrets
import sqlite3
from threading import Lock

from flask import abort, g, redirect, request, session, url_for

from cross_files import MAX_BYTES, MAX_CODES, parse_codes


class Worklists:
    """Храним только ключи карточек. Сеанс, права и состояние проверяем при каждом чтении."""
    def __init__(self):
        self.items = OrderedDict()
        self.lock = Lock()

    def get(self):
        with self.lock:
            return self.items.get(session['nonce'], ('', ()))

    def replace(self, ids):
        if len(ids) > MAX_CODES:
            abort(400)
        with self.lock:
            nonce = session['nonce']
            revision = self.items.get(nonce, ('', ()))[0]
            if request.form.get('selection_rev', '') != revision:
                abort(409)
            self.items.pop(nonce, None)
            if ids:
                self.items[nonce] = (secrets.token_urlsafe(12), tuple(ids))
            # Локальный процесс. Старые сеансы не должны накапливаться после выхода.
            while len(self.items) > 128:
                self.items.popitem(last=False)


def orders(path, articles, store=None):
    """Только связи поставщиков из заказов. Вольтаж в поле заказа сам по себе не поставщик."""
    result = defaultdict(dict)
    with open_source(path,store) as db:
        rows = db.execute("""
            SELECT DISTINCT i.public_id, a.code, o.name, si.order_code
            FROM sourcing s JOIN article a ON a.id=s.article_id AND a.brand='GS'
            JOIN article_identity i ON i.article_id=a.id
            JOIN supplier_item si ON si.id=s.item_id
            JOIN organization o ON o.id=si.supplier_id
            JOIN current_claim c ON c.id=s.identifier_claim AND c.article_id=a.id
            WHERE s.status IN ('unverified','qualified') AND c.kind='identifier'
              AND c.audit_only=0 AND c.status IN ('candidate','needs_review','confirmed')
              AND c.label=o.name AND c.value=si.order_code
              AND EXISTS (SELECT 1 FROM evidence e JOIN source src ON src.id=e.source_id
                          WHERE e.claim_id=c.id AND e.active=1 AND src.origin='Factory order')
            ORDER BY o.name,si.order_code""")
        for row in rows:
            uid,code,name,raw=(row[k] for k in ('public_id','code','name','order_code'))
            if uid in articles and articles[uid]['code'] == code:
                codes = result[name].setdefault(uid, [])
                for line in raw.splitlines():
                    value = line.strip().strip('()（）').strip()
                    if value and value not in codes:
                        codes.append(value)
    return dict(result)


def file_matches(codes, articles):
    # Точное совпадение, без удаления суффиксов, дефисов или ведущих нулей.
    index = {row['code']: row for row in articles.values()}
    unique = {}
    for value in codes:
        unique.setdefault(value.upper(), value)
    rows = [index[k] for k in unique if k in index]
    missing = [v for k, v in unique.items() if k not in index]
    return rows, dict(total=len(codes), duplicates=len(codes)-len(unique), missing=missing)


def drafts():
    return {row['public_id']: row for row in g.db.execute("""
        SELECT public_id,brand,code,name,category,category_code,rev,lifecycle,order_row FROM catalog.article
        WHERE brand='GS' AND category_code=ANY(?) AND lifecycle='draft' ORDER BY code""",
        (g.categories,))}


def choose(lists, queue, articles, params):
    mode = request.form.get('mode')
    if mode == 'clear':
        lists.replace([])
        return redirect(url_for('cross_workflow', **params))
    ids = list(dict.fromkeys(request.form.getlist('pick_id')))
    if mode not in ('start', 'append') or not ids or len(ids) > MAX_CODES:
        abort(400)
    if any(uid not in articles for uid in ids):
        abort(409)
    if mode == 'append':
        ids = list(dict.fromkeys([a['public_id'] for a in queue]+ids))
    lists.replace(ids)
    return redirect(url_for('cross_workflow', code=articles[ids[0]]['code'], **params))


def picker(page, categories, pilot_path, articles, queue, revision, params):
    group = request.args.get('group', '')
    supplier = request.args.get('supplier', '')
    if group and group not in g.categories:
        abort(403)
    can_see_orders = 'procurement.suppliers' in g.allowed
    if supplier and not can_see_orders:
        abort(403)
    unavailable = False
    suppliers = {}
    if can_see_orders:
        try:
            suppliers = orders(pilot_path, articles, g.db)
        except sqlite3.Error:
            unavailable = True
    if supplier and not unavailable and supplier not in suppliers:
        abort(400)

    counts = Counter(a['category_code'] for a in articles.values())
    groups = {k: (categories[k], counts[k]) for k in g.categories}
    mode = request.args.get('pick', '')
    if mode not in ('', 'current', 'catalog'):
        abort(400)
    report = error = rows = None
    status = 200
    if request.endpoint == 'cross_file':
        mode = 'file'
        try:
            upload = request.files.get('file')
            if not upload:
                raise ValueError('Выберите файл со списком артикулов.')
            codes = parse_codes(upload.filename, upload.stream.read(MAX_BYTES+1))
            rows, report = file_matches(codes, articles)
        except ValueError as exc:
            error, status = str(exc), 400
    elif mode == 'current':
        rows = queue
    elif mode == 'catalog' or group or supplier:
        rows = [row for uid, row in articles.items()
                if (not group or row['category_code'] == group)
                and (not supplier or uid in suppliers.get(supplier, {}))]
    if rows:
        stats = {r['public_id']: r for r in g.db.execute("""
            SELECT public_id, count(*) AS total,
                   count(*) FILTER (WHERE status='confirmed') AS confirmed
            FROM catalog.article_number WHERE kind='aftermarket' AND status<>'rejected'
                AND public_id=ANY(?) GROUP BY public_id""", ([r['public_id'] for r in rows],))}
        for row in rows:
            uid = row['public_id']
            row['stats'] = stats.get(uid, dict(total=0, confirmed=0))
            row['orders'] = {name: codes[uid] for name, codes in suppliers.items()
                             if uid in codes and (not supplier or supplier == name)}
    return page('crosses', selected=None, rows=rows, mode=mode, report=report, message=error,
                group=group, product_groups=groups, supplier=supplier, unavailable=unavailable,
                suppliers={k: len(v) for k,v in suppliers.items()}, queue=queue, selection_rev=revision,
                catalog_query=params), status
