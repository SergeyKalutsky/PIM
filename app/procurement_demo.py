"""Экран закупщика для локальной разработки с имитацией 1С OData."""
from datetime import timedelta

from flask import abort, g, request

import procurement_odata as source
import procurement_plan


SCENARIOS = {'base':'По графику', 'delay':'Задержка на 12 дней', 'received':'Досрочная приёмка'}


def register(app,page,require):
    @app.get('/procurement/demo')
    def procurement_demo():
        require('catalog.read')
        require('procurement.suppliers')
        if not g.categories:
            abort(403)
        scenario = request.args.get('scenario','base')
        if scenario not in SCENARIOS:
            abort(400)
        try:
            data = source.snapshot(scenario)
        except ValueError:
            return page('error',message='Не удалось проверить данные учебного склада. Расчёт остановлен.'),502
        start = source.AS_OF
        rows = procurement_plan.plan(data,start)
        rows.sort(key=lambda r:(r['gap'] is None, r['gap'], r['code']))
        for row in rows:
            row['before_eta'] = sum(d['missing'] for d in row['daily']
                                    if row['eta'] and d['day']<row['eta'])
        return page('procurement_demo',rows=rows,start=start,
                    end=start+timedelta(days=procurement_plan.DAYS-1),
                    scenarios=SCENARIOS,scenario=scenario,
                    risks=sum(row['gap'] is not None for row in rows))
