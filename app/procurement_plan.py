"""Прогноз наличия на одном складе по проверенному снимку 1С."""
from collections import Counter, defaultdict
from datetime import timedelta


DAYS = 30


def plan(data, as_of):
    """Вернуть по каждому SKU прогноз с утра as_of в порядке справочника."""
    stock = {row['sku']: row for row in data['stock']}
    sales = Counter()
    start = as_of - timedelta(days=DAYS)
    for row in data['sales']:
        if start <= row['day'] < as_of:
            sales[row['sku']] += row['qty']

    received = Counter()
    for row in data['receipts']:
        if row['day'] <= as_of:
            received[row['order_id']] += row['qty']

    orders = defaultdict(list)
    arrivals = defaultdict(Counter)
    for row in data['orders']:
        sku, order_id = row['sku'], row['id']
        remaining = row['qty'] - row['cancelled'] - received[order_id]
        orders[sku].append(dict(id=order_id, qty=row['qty'], eta=row['eta'],
                                cancelled=row['cancelled'], received=received[order_id], open=remaining))
        if remaining > 0:
            arrivals[sku][row['eta']] += remaining

    days = [as_of + timedelta(days=n) for n in range(DAYS)]
    result = []
    for item in data['items']:
        sku = item['sku']
        on_hand, reserved = stock[sku]['on_hand'], stock[sku]['reserved']
        free = on_hand - reserved
        due = arrivals[sku]
        eta = min(due, default=None)
        # Считаем в тридцатых долях штуки. Тогда даже при спросе 1/30
        # за 30 дней спишется ровно одна штука без ложного дня дефицита.
        balance = free * DAYS
        demand = sales[sku]
        gap = None
        lost_days = lost = 0
        daily = []
        for day in days:
            balance += due[day] * DAYS
            balance -= demand
            daily.append(dict(day=day, arrival=due[day], closing=max(0,balance)/DAYS,
                              missing=max(0,-balance)/DAYS))
            if balance < 0:
                gap = gap or day
                lost_days += 1
                lost -= balance
                # Неудовлетворённый спрос теряется и не расходует будущие приходы.
                balance = 0
        result.append(dict(code=item['code'], name=item['name'], on_hand=on_hand,
                           reserved=reserved, free=free, rate=demand / DAYS,
                           eta=eta, incoming=due[eta], gap=gap, lost_days=lost_days,
                           shortage=(lost + DAYS - 1) // DAYS, balance=balance / DAYS,
                           orders=orders[sku], daily=daily))
    return result
