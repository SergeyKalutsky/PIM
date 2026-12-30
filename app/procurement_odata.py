"""Учебный снимок закупок 1С. Источник по умолчанию работает только в памяти."""
from datetime import date, timedelta
from operator import itemgetter
import re


AS_OF = date(2026, 12, 30)
DAYS = 30
MAX_PAGES = 100
MAX_ROWS = 100_000
SCENARIOS = ('base', 'delay', 'received')

# Условные имена коллекций и полей, не метаданные рабочей конфигурации 1С.
# В снимок попадают только перечисленные поля.
RESOURCES = {
    'items': ('Catalog_Номенклатура', {
        'sku':'Ref_Key', 'code':'Артикул', 'name':'Description'}),
    'stock': ('AccumulationRegister_ОстаткиНаСкладе', {
        'sku':'Номенклатура_Key', 'on_hand':'ВНаличии', 'reserved':'ВРезерве'}),
    'sales': ('AccumulationRegister_ПродажиПоДням', {
        'sku':'Номенклатура_Key', 'day':'Period', 'qty':'Количество'}),
    'orders': ('Document_ЗаказыПоставщикуСтроки', {
        'id':'КлючСтроки', 'sku':'Номенклатура_Key', 'qty':'Количество',
        'cancelled':'Отменено', 'eta':'ДатаПоставки'}),
    'receipts': ('Document_ПриемкиСтроки', {
        'id':'КлючСтроки', 'order_id':'КлючСтрокиЗаказа', 'qty':'Количество', 'day':'Date'}),
}


def demo_get(scenario='base'):
    """Вернуть локальную функцию GET. Все количества в штуках, склад один."""
    if scenario not in SCENARIOS:
        raise ValueError('Неизвестный сценарий закупок.')
    names = ('Передняя пневмостойка', 'Компрессор пневмоподвески',
             'Задний пневмобаллон', 'Блок клапанов пневмоподвески')
    skus = [f'00000000-0000-4000-8000-{i:012d}' for i in range(1,5)]
    received = scenario=='received'

    def day(offset):
        return (AS_OF+timedelta(days=offset)).isoformat()+'T00:00:00'

    rows = {
        'items': [(sku,f'DEMO-{i:03d}',name) for i,(sku,name) in enumerate(zip(skus,names),1)],
        'stock': [(skus[0],66 if received else 42,7), (skus[1],0,0), (skus[2],45,5), (skus[3],9,0)],
        'sales': [(sku,day(offset),qty) for sku,qty in zip(skus,(4,2,1,0)) for offset in range(-DAYS,0)],
        'orders': [('O1',skus[0],60,0,day(18 if scenario=='delay' else 6)), ('O2',skus[2],12,12,day(4))],
        'receipts': [('R1','O1',36,day(-3))],
    }
    if received:
        rows['receipts'].append(('R2','O1',24,day(0)))

    pages = {}
    size = 40
    for kind,(resource,fields) in RESOURCES.items():
        records = [dict(zip(fields.values(),row,strict=True)) for row in rows[kind]]
        url = resource
        for start in range(0,len(records),size):
            page = pages[url] = {'value':records[start:start+size]}
            if start+size<len(records):
                url = f'{resource}?$skip={start+size}'
                page['odata.nextLink' if start==0 else '@odata.nextLink'] = url

    def get(relative_url):
        if relative_url not in pages:
            raise ValueError('Страница отсутствует в учебном источнике 1С.')
        return pages[relative_url]
    return get


def _value(field, value):
    if field in ('qty','cancelled','on_hand','reserved'):
        if type(value) is not int or value<0:
            raise ValueError('Количество должно быть целым неотрицательным числом.')
    elif field in ('day','eta'):
        # Отчёт по датам без часовых поясов. Не отбрасываем ненулевое время.
        if isinstance(value,str) and re.fullmatch(r'[0-9]{4}-[0-9]{2}-[0-9]{2}(?:T00:00:00)?',value):
            try:
                return date.fromisoformat(value[:10])
            except ValueError:
                pass
        raise ValueError('Неверная дата в данных 1С.')
    elif not isinstance(value,str) or not value or value.strip()!=value or not value.isprintable():
        raise ValueError('Отсутствует или повреждено обязательное текстовое поле 1С.')
    return value


def _read(get, resource, fields):
    url = resource
    seen = set()
    rows = []
    while True:
        if url in seen or len(seen)>=MAX_PAGES:
            raise ValueError('Цикл или превышение числа страниц 1С.')
        seen.add(url)
        page = get(url)
        if not isinstance(page,dict) or not isinstance(page.get('value'),list):
            raise ValueError('На странице 1С ожидается массив value.')
        if len(rows)+len(page['value'])>MAX_ROWS:
            raise ValueError('Превышено число строк коллекции 1С.')
        for raw in page['value']:
            if not isinstance(raw,dict):
                raise ValueError('Ожидается запись 1С с именованными полями.')
            rows.append({field:_value(field,raw.get(source)) for field,source in fields.items()})
        links = [page[k] for k in ('odata.nextLink','@odata.nextLink') if k in page]
        if not links:
            return rows
        if len(links)!=1 or not isinstance(links[0],str):
            raise ValueError('Неоднозначная ссылка на следующую страницу 1С.')
        url = links[0]
        if (len(url)>2048 or not url.startswith(resource+'?') or url.endswith('?')
                or not url.isprintable() or re.search(r'[\s#\\]',url)):
            raise ValueError('Ожидается относительная ссылка на ту же коллекцию 1С.')


def _keys(rows, *fields):
    keys = set(map(itemgetter(*fields),rows))
    if len(keys)!=len(rows):
        raise ValueError('Повтор ключа в коллекции 1С.')
    return keys


def snapshot(scenario='base', *, get=None):
    """Прочитать все страницы и вернуть проверенный снимок целиком."""
    if scenario not in SCENARIOS:
        raise ValueError('Неизвестный сценарий закупок.')
    if get is None:
        get = demo_get(scenario)
    data = {kind:_read(get,*spec) for kind,spec in RESOURCES.items()}
    items = _keys(data['items'],'sku')
    _keys(data['items'],'code')
    stock = _keys(data['stock'],'sku')
    if not items or stock!=items:
        raise ValueError('Нужен один остаток на каждый артикул 1С.')
    if any(row['reserved']>row['on_hand'] for row in data['stock']):
        raise ValueError('Резерв превышает фактический остаток.')
    sales = _keys(data['sales'],'sku','day')
    start = AS_OF-timedelta(days=DAYS)
    for sku,day in sales:
        if sku not in items or not start<=day<AS_OF:
            raise ValueError('Неизвестный артикул или дата вне периода продаж.')
    if len(sales)!=len(items)*DAYS:
        raise ValueError('Нужны продажи за 30 полных дней, включая дни без продаж.')
    _keys(data['orders'],'id')
    remaining = {}
    for row in data['orders']:
        if row['sku'] not in items or not row['qty'] or row['cancelled']>row['qty']:
            raise ValueError('Проверьте артикул, количество и отмену в заказе.')
        remaining[row['id']] = row['qty']-row['cancelled']
    _keys(data['receipts'],'id')
    for receipt in data['receipts']:
        number = receipt['order_id']
        if number not in remaining or receipt['day']>AS_OF or not receipt['qty']:
            raise ValueError('Проверьте ссылку на заказ, дату и количество приёмки.')
        remaining[number] -= receipt['qty']
        if remaining[number]<0:
            raise ValueError('Суммарная приёмка превышает заказ с учётом отмены.')
    if any(remaining[row['id']]>0 and row['eta']<AS_OF for row in data['orders']):
        raise ValueError('Уточните дату поставки просроченного открытого заказа.')
    return data
