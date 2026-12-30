"""Применяемость по источникам. Идентификаторы ABCP и AutoDoc независимы."""
from vehicle_search import MAKE_SQL

PROVIDERS=('ABCP','AutoDoc')
DRIVES={
    'привод на все колеса':'полный', 'awd':'полный',
    'привод на задние колеса':'задний', 'rwd':'задний',
    'привод на передние колеса':'передний', 'fwd':'передний',
}
BODIES={
    'sedan':'седан', 'wagon':'универсал', 'coupe':'купе', 'van':'фургон',
    'chassis_cab':'шасси с кабиной', 'hatchback':'хетчбек', 'bus':'автобус',
    'convertible':'кабриолет',
}
FUELS={'petrol':'бензин', 'diesel':'дизель', 'electric':'электричество', 'hybrid':'гибрид'}


def load(db,article_id):
    tables={provider:[] for provider in PROVIDERS}
    rows=db.execute(f"""
        SELECT DISTINCT {MAKE_SQL} AS brand,trim(v.model) AS model,trim(v.variant) AS variant,
               v.engine_codes,v.hp,v.provider,v.external_id,v.drive,v.body,v.fuel,
               CASE WHEN d.vehicle_id IS NULL THEN v.start_month END AS start_month,
               CASE WHEN d.vehicle_id IS NULL THEN v.end_month END AS end_month,f.restrictions
        FROM fitment f JOIN vehicle v ON v.id=f.vehicle_id
        LEFT JOIN vehicle_date_issue d ON d.vehicle_id=v.id WHERE f.article_id=?
        ORDER BY brand,model,start_month,variant,v.external_id""",(article_id,))
    for row in rows:
        record=dict(row)
        for key,labels in (('drive',DRIVES),('body',BODIES),('fuel',FUELS)):
            value=(row[key] or '').strip()
            record[key]=labels.get(value.casefold(),value)
        tables.setdefault(row['provider'],[]).append(record)
    return tables


def overview(tables):
    # Не склеиваем похожие кузова или моторы из разных справочников.
    # Показываем первый заполненный источник целиком, без сложения их счётчиков.
    for provider,versions in tables.items():
        if versions:
            models={}
            for row in versions:
                models.setdefault((row['brand'],row['model']),[]).append(row)
            return provider,models
    return None,{}
