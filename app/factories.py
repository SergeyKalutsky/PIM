"""Просмотр организаций, площадок и доступных связей GS из снимка пилота."""
from reference_reader import open_source
import sqlite3

from flask import abort, g, request, url_for


# До появления реестра выпусков показываем только известные каталоги.
# Одной книге могут соответствовать несколько записей источника.
BOOKS = {
    'YOUKEY': {
        'struts': ('YOUKEY product catalogue-Air 1StrutNEW.xlsx', 'Стойки', ('strut',)),
        'compressors-old': ('YOUKEY product catalogue-Air Compressor1.xls', 'Компрессоры · ранняя книга', ('compressor',)),
        'springs': ('YOUKEY product catalogue-Air Spring1.xls', 'Баллоны', ('air_spring',)),
        'valves-old': ('YOUKEY product catalogue-Valve Block1.xlsx', 'Блоки клапанов · ранняя книга', ('valve_block',)),
        'compressors-new': ('new/Air Comprerssor Catalogue-Youkey.xlsx', 'Компрессоры · новая книга', ('compressor',)),
        'suspension': ('new/Air Suspension Catalogue-Youkey.xlsx', 'Пневмоподвеска', ('strut','air_spring')),
        'valves-new': ('new/Air Valve Block Catalogue-Youkey.xlsx', 'Блоки клапанов · новая книга', ('valve_block',)),
    },
    'Linyi Tianyi': {
        'parts': ('(已瘦身)Linyi Tianyi shock absorber  2026.3.2-1.xlsx',
                  'Пневмоподвеска и комплектующие', ('strut','air_spring','compressor','valve_block')),
    },
}


def _directory(src, scope):
    companies = {}
    for row in src.execute("""
        SELECT o.id,o.name,o.legal_name,o.country,
               EXISTS(SELECT 1 FROM supplier_item i WHERE i.supplier_id=o.id) AS supplier
        FROM organization o ORDER BY o.name"""):
        companies[row['id']] = dict(row, sites=[], books={}, links=[])
    for site in src.execute('SELECT operator_id,site,country FROM factory ORDER BY site'):
        companies[site['operator_id']]['sites'].append(site)
    sources = {(r['origin'],r['location']) for r in src.execute(
        'SELECT DISTINCT origin,location FROM source WHERE location IS NOT NULL')}
    for company in companies.values():
        name = company['name']
        for key,(filename,label,groups) in BOOKS.get(name,{}).items():
            if (name,'data/source/'+filename) in sources and not scope.isdisjoint(groups):
                company['books'][key] = label
    return companies


def _links(src, companies, scope, review, live):
    # Не используем характер поставки как доказательство производства.
    # Заводской код принадлежит конкретной площадке оператора.
    rows = src.execute("""
        SELECT i.public_id,a.code,a.category_code,si.supplier_id,si.order_code,
               f.site,f.operator_id,s.manufacturer_code,
               (s.status='qualified' AND c.status='confirmed') AS confirmed
        FROM sourcing s JOIN supplier_item si ON si.id=s.item_id
        JOIN organization o ON o.id=si.supplier_id
        LEFT JOIN factory f ON f.id=s.factory_id
        JOIN article a ON a.id=s.article_id AND a.brand='GS'
        JOIN article_identity i ON i.article_id=a.id
        JOIN current_claim c ON c.id=s.identifier_claim AND c.article_id=a.id
        WHERE a.lifecycle<>'archived' AND c.kind='identifier' AND c.audit_only=0
          AND c.label=o.name AND c.value=si.order_code
          AND s.status IN ('unverified','qualified')
          AND c.status IN ('candidate','needs_review','confirmed')
          AND (? OR (s.status='qualified' AND c.status='confirmed'))
          AND EXISTS(SELECT 1 FROM evidence e WHERE e.claim_id=c.id AND e.active=1)
        ORDER BY a.code,si.order_code,s.id""", (review,))
    for row in rows:
        uid, code, category = row['public_id'],row['code'],row['category_code']
        if category not in scope or live is not None and live.get(uid) != (code,category):
            continue
        codes = [v.strip().strip('()（）').strip() for v in row['order_code'].splitlines()]
        link = dict(public_id=uid, code=code, category=category, confirmed=row['confirmed'],
                    order_codes=[v for v in codes if v], site=row['site'],
                    factory_code=row['manufacturer_code'] if row['site'] else None)
        companies[row['supplier_id']]['links'].append(link)
        if row['operator_id'] is not None and row['operator_id'] != row['supplier_id']:
            # В карточке оператора отдельно показываем заводские номера.
            companies[row['operator_id']]['links'].append(dict(link,order_codes=[]))


def _book_filter(src,company,book,review):
    if not company or book not in company['books']:
        abort(404)
    filename,_,groups = BOOKS[company['name']][book]
    matches = {r['public_id'] for r in src.execute("""
        SELECT DISTINCT i.public_id FROM source s JOIN evidence e ON e.source_id=s.id
        JOIN current_claim c ON c.id=e.claim_id JOIN article_identity i ON i.article_id=c.article_id
        WHERE s.origin=? AND s.location=? AND e.active=1 AND c.audit_only=0
          AND (c.status='confirmed' OR (? AND c.status IN ('candidate','needs_review')))""",
        (company['name'],'data/source/'+filename,review))}
    company['links'] = [r for r in company['links']
                        if r['public_id'] in matches and r['category'] in groups]
    return groups


def _filter(company,term):
    if not term:
        return True
    fields = [company['name'],company['legal_name'],company['country'],*company['books'].values()]
    fields.extend(site['site'] for site in company['sites'])
    if any(term in (v or '').casefold() for v in fields):
        return True
    company['links'] = [link for link in company['links'] if any(
        term in (v or '').casefold() for v in (link['code'],link['factory_code'],*link['order_codes']))]
    return bool(company['links'])


def register(app,page,require,categories,pilot_path,*,use_pg=False):
    import factory_catalog
    if use_pg:
        factory_catalog.register(app,require,categories)

    @app.get('/factories')
    @app.get('/factories/<int:org_id>')
    def factories(org_id=None):
        require('catalog.read')
        require('procurement.suppliers')
        choices = {k:v for k,v in categories.items() if k in g.categories}
        category = request.args.get('category','')
        editions=bool(use_pg and request.args.get('book'))
        if not choices or (category and not editions and category not in choices):
            abort(403)
        term = request.args.get('term','').strip()
        book = request.args.get('book','')
        role = request.args.get('role','')
        mode = request.args.get('review','')
        if len(term)>100 or role not in ('','operator','supplier') or mode not in ('','1'):
            abort(400)
        review = mode=='1'
        if review:
            require('cross.propose')
        scope = {category} if category else set(choices)
        live = None
        book_sizes=factory_catalog.sizes(categories) if use_pg else {}
        if editions:
            require('cross.read')
            if not book_sizes:
                return page('error',message='Заводские каталоги ещё не загружены.'),503
            with open_source(pilot_path,g.db) as src:
                companies=_directory(src,set(choices))
            return factory_catalog.listing(page,companies,org_id,book,categories,category,term)
        if use_pg:
            live = {r['public_id']:(r['code'],r['category_code']) for r in g.db.execute("""
                SELECT public_id,code,category_code FROM catalog.article WHERE brand='GS'
                AND lifecycle<>'archived' AND category_code=ANY(?)""",(sorted(scope),))}
        try:
            with open_source(pilot_path,g.db if use_pg else None) as src:
                companies = _directory(src,scope)
                _links(src,companies,scope,review,live)
                company = companies.get(org_id)
                if book:
                    groups = _book_filter(src,company,book,review)
                    choices = {k:v for k,v in choices.items() if k in groups}
        except sqlite3.Error:
            return page('error',message='Справочник поставщиков временно недоступен.'),503

        if org_id is not None and not company:
            abort(404)
        if company:
            _filter(company,term.casefold())
            results = company['links']
        else:
            results = [c for c in companies.values()
                       if (not role or (c['sites'] if role=='operator' else c['supplier']))
                       and (not category or c['books'] or c['links']) and _filter(c,term.casefold())]
            for entry in results:
                entry['articles'] = len({link['public_id'] for link in entry['links']})
        pages = max(1,(len(results)+24)//25)
        current = min(pages,max(1,request.args.get('page',1,type=int)))
        params = dict(term=term, role=role, category=category, review=mode)
        params = {k:v for k,v in params.items() if v}
        selection = dict(params,book=book) if book else params
        toggle = dict(selection)
        if review:
            toggle.pop('review')
        else:
            toggle['review']='1'
        return page('factories',company=company,choices=choices,category=category,book=book,selection=selection,book_sizes=book_sizes,
                    term=term,role=role,review=review,can_review='cross.propose' in g.allowed,
                    toggle=url_for('factories',org_id=org_id,**toggle),params=params,
                    rows=results[(current-1)*25:current*25],total=len(results),current=current,pages_count=pages)
