"""Характеристики GS из снимка SQLite и редактируемого каталога PostgreSQL."""
from decimal import Decimal
import re

from flask import abort


STATUS = {
    'candidate': 'Требует проверки',
    'needs_review': 'На уточнении',
    'confirmed': 'Подтверждено',
}
UNITS = {
    'kg': 'кг', 'mm': 'мм', 'V': 'В', 'count': 'шт.', 'L/min': 'л/мин',
    'bar': 'бар', 'cm³/rev': 'см³/об', 'A': 'А', 'kW': 'кВт', 'Ω': 'Ом',
    'mL': 'мл', '°C': '°C', 'ratio': '',
}
TEXT = {
    'configuration': {
        'assembly with bracket': 'В сборе с кронштейном',
        'basic compressor': 'Базовый компрессор',
        'basic compressor with drying chamber': 'Базовый компрессор с камерой осушения',
        'basic compressor with relay': 'Базовый компрессор с реле',
        'naked': 'Без навесного оборудования',
        'naked pump': 'Насос без навесного оборудования',
        'with bracket & dustproof rubber cover': 'С кронштейном и резиновым пыльником',
        'with dryer': 'С осушителем',
        'with filter': 'С фильтром',
    },
    'damper_type': {'air suspension': 'Пневматическая подвеска', 'oil': 'Масляный'},
}


def _positions():
    positions = {'front with ads': 'Спереди, с ADS', 'left/right': 'Слева или справа'}
    for axle, name in [('front', 'Спереди'), ('rear', 'Сзади')]:
        positions[axle] = positions[axle+' axle'] = name
        for side, label in [('left', 'слева'), ('right', 'справа')]:
            for key in (f'{axle} {side}', f'{side} {axle}', axle+side, side+axle,
                        f'{axle} axle, {side}', f'{axle} {side[0]}'):
                positions[key] = f'{name} {label}'
        for key in (f'{axle} left/right', f'left/right {axle}', f'{axle}left/right',
                    f'{axle}right/left', f'{axle} left、{axle} right', f'{axle} left {axle} right'):
            positions[key] = f'{name} слева или справа'
    return positions


TEXT['position'] = _positions()
POSITIONS = {
    'front_left': 'Спереди слева', 'front_right': 'Спереди справа',
    'rear_left': 'Сзади слева', 'rear_right': 'Сзади справа',
    'front_either': 'Спереди слева или справа', 'rear_either': 'Сзади слева или справа',
    'multiple': 'Несколько мест установки',
}


def _display(code, unit, value):
    if code in TEXT:
        key = ' '.join(value.casefold().split()).replace('/ ', '/')
        return TEXT[code].get(key, value)
    if unit in UNITS:
        number = re.fullmatch(r'([+-]?\d+(?:[.,]\d+)?)\s*(\S*)', value)
        if number:
            magnitude, suffix = number.groups()
            allowed = {'', unit, UNITS[unit]}
            if unit == 'V':
                allowed.add('volt')
            # Не приписываем единицу шаблона, если источник указал другую.
            if suffix in allowed:
                return (magnitude.replace('.', ',')+' '+UNITS[unit]).rstrip()
    return value


def _add_observation(spec, row):
    status = STATUS.get(row['status'])
    raw = (row['raw_value'] or '').strip()
    if status and raw:
        observation = {'value': _display(row['characteristic'], row['unit'], raw), 'status': status}
        if observation not in spec['observations']:
            spec['observations'].append(observation)


def load_specs(db, article_id, category_code, *, confirmed_only=False):
    """Вернуть шаблон категории и действующие наблюдения, включая разные варианты."""
    rows = db.execute("""
        SELECT c.characteristic, c.name, c.unit, c.required, c.status, c.raw_value,
               EXISTS (SELECT 1 FROM evidence e WHERE e.claim_id=c.claim_id AND e.active=1) AS active
        FROM article_characteristic c
        WHERE c.article_id=? AND c.brand='GS' AND c.category_code=?
        ORDER BY c.required DESC, c.name, c.characteristic, c.claim_id
    """, (article_id, category_code))
    specs = {}
    for row in rows:
        # Даже если все наблюдения отклонены, поле шаблона остаётся в карточке.
        code = row['characteristic']
        spec = specs.setdefault(code, {
            'code': code, 'name': row['name'], 'required': bool(row['required']), 'observations': [],
        })
        if row['active'] and (not confirmed_only or row['status']=='confirmed'):
            _add_observation(spec, row)
    return list(specs.values())


def _field(row):
    code = row['characteristic']
    labels = POSITIONS if code == 'position' else {}
    options = {value: labels.get(value, value) for value in row['allowed']}
    unit = UNITS.get(row['unit'], row['unit'] or '')
    raw = row['value'] or ''
    if row['value_type'] == 'number':
        raw = raw.replace('.', ',')
        value = (raw+' '+unit).rstrip() if raw else None
    else:
        value = options.get(raw, raw) or None
    return {
        'name': row['name'], 'required': bool(row['required']), 'observations': [],
        'code': code, 'value': value, 'raw': raw, 'unit': unit, 'options': options,
        'numeric': row['value_type'] == 'number', 'positive': row['positive'],
        'integral': row['integral'],
    }


def load_postgres(db, item, *, confirmed_only=False):
    """Показывать ручное значение вместе со всеми действующими вариантами источников."""
    rows = db.execute("""
        SELECT t.characteristic, t.name, t.unit, t.required, t.value_type, t.integral,
               t.positive, t.allowed, s.value, o.status, o.raw_value
        FROM catalog.spec_template t
        LEFT JOIN catalog.article_spec s
          ON s.category_code=t.category_code AND s.characteristic=t.characteristic AND s.public_id=?
        LEFT JOIN catalog.spec_observation o
          ON o.category_code=t.category_code AND o.characteristic=t.characteristic AND o.public_id=?
        WHERE t.category_code=?
        ORDER BY t.required DESC, t.name, t.characteristic, o.claim_id
    """, (item['public_id'], item['public_id'], item['category_code']))
    specs = {}
    for row in rows:
        code = row['characteristic']
        if code not in specs:
            specs[code] = _field(row)
        if not confirmed_only or row['status']=='confirmed':
            _add_observation(specs[code], row)
    return list(specs.values())


def _validate(field, raw):
    value = raw.strip()
    if not value:
        return None
    if len(value) > 240 or not value.isprintable():
        abort(400)
    if field['options'] and value not in field['options']:
        abort(400)
    if field['numeric']:
        value = value.replace(',', '.')
        if not re.fullmatch(r'-?[0-9]{1,18}(?:\.[0-9]{1,9})?', value):
            abort(400)
        number = Decimal(value)
        if field['positive'] and number <= 0:
            abort(400)
        if field['integral'] and number != number.to_integral_value():
            abort(400)
    return value


def save(db, item, form):
    """Проверить все переданные значения до записи. Транзакцией управляет карточка."""
    fields = {'spec_'+field['code']: field for field in load_postgres(db, item)}
    changes = []
    for name in form:
        if name in ('csrf', 'rev', 'action'):
            continue
        if name not in fields or (hasattr(form, 'getlist') and len(form.getlist(name)) != 1):
            abort(400)
        field = fields[name]
        value = _validate(field, form[name])
        previous = field['raw'].replace(',', '.') if field['numeric'] else field['raw']
        if value != (previous or None):
            changes.append((item['public_id'], item['category_code'], field['code'], value))
    for params in changes:
        db.execute("""
            INSERT INTO catalog.article_spec(public_id, category_code, characteristic, value)
            VALUES(?, ?, ?, ?)
            ON CONFLICT(public_id, category_code, characteristic) DO UPDATE SET value=excluded.value
        """, params)
    return bool(changes)
