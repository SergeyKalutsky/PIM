"""Загрузка закрытой заводской рецептуры и результатов испытаний без автоматического утверждения."""
from materials import ROOT
from pathlib import Path
from ru import ArgumentParser
from contextlib import closing
import json
import sqlite3
import history

TEMPLATE=json.loads((ROOT/'app/templates/factory-intake.template.json').read_text(encoding='utf-8-sig'))


def insert(db,table,values,fields):
    if set(values)!=set(fields):
        raise ValueError(f'Сверьте поля таблицы {table} с шаблоном')
    sql=f"INSERT INTO {table} ({','.join(fields)}) VALUES ({','.join('?' for _ in fields)})"
    return db.execute(sql,[values[f] for f in fields]).lastrowid


def intake(db,packet):
    if set(packet)!=set(TEMPLATE) or not isinstance(packet['tests'],list):
        raise ValueError('Нужны поля operator, site, formula и список tests')
    name,site=[packet[k].strip() for k in ('operator','site')]
    if not name or not site:
        raise ValueError('Укажите предприятие и производственную площадку')
    db.execute('INSERT INTO organization(name) VALUES(?) ON CONFLICT(name) DO NOTHING',(name,))
    operator=db.execute('SELECT id FROM organization WHERE name=?',(name,)).fetchone()[0]
    db.execute('INSERT INTO factory(operator_id,site) VALUES(?,?) ON CONFLICT(operator_id,site) DO NOTHING',(operator,site))
    factory=db.execute('SELECT id FROM factory WHERE operator_id=? AND site=?',(operator,site)).fetchone()[0]
    formula=packet['formula']
    if formula['reference_grade'] and not db.execute(
            'SELECT 1 FROM material_grade WHERE id=? AND family=?',
            (formula['reference_grade'],formula['family'])).fetchone():
        raise ValueError('Справочная марка не соответствует семейству полимера')
    key=(factory,formula['local_code'],formula['version'])
    row=db.execute('SELECT * FROM factory_formula WHERE factory_id=? AND local_code=? AND version=?',key).fetchone()
    if row:
        if set(formula)!=set(TEMPLATE['formula']) or any(row[k]!=v for k,v in formula.items()):
            raise ValueError('Состав отличается от сохранённой рецептуры. Создайте новую версию.')
        fid=row['id']
    else:
        fid=insert(db,'factory_formula',dict(formula,factory_id=factory),[*TEMPLATE['formula'],'factory_id'])
    for test in packet['tests']:
        if set(test)!=set(TEMPLATE['tests'][0]):
            raise ValueError('Сверьте поля испытания с шаблоном')
        prior=db.execute("""SELECT * FROM formula_test WHERE formula_id=? AND lot=? AND fluid_id=?
            AND exact_fluid=? AND test_method=? AND exposure_c=? AND hours=? AND report_id=?""",
            (fid,*(test[k] for k in ('lot','fluid_id','exact_fluid','test_method','exposure_c','hours','report_id')))).fetchone()
        if prior:
            if any(prior[k]!=v for k,v in test.items()):
                raise ValueError('Результат испытания отличается от сохранённого. Укажите новую версию протокола.')
            continue
        insert(db,'formula_test',dict(test,formula_id=fid),[*TEMPLATE['tests'][0],'formula_id'])
    return fid


if __name__=='__main__':
    p=ArgumentParser(description=__doc__)
    p.add_argument('packet',type=Path,metavar='ФАЙЛ',help='Файл декларации в формате JSON')
    p.add_argument('--database',type=Path,metavar='БАЗА',help='Путь к базе SQLite',default=ROOT/'data/pim.sqlite3')
    p.add_argument('--commit',action='store_true',help='Записать данные после проверки')
    a=p.parse_args()
    with closing(sqlite3.connect(a.database.resolve().as_uri()+'?mode=rw',uri=True)) as db:
        db.row_factory=sqlite3.Row
        db.execute('PRAGMA foreign_keys=ON')
        with db:
            history.prepare(db,'factory_intake.py')
            key=intake(db,json.loads(a.packet.read_text(encoding='utf-8-sig')))
            if not a.commit:
                db.rollback()
                print('Проверка пройдена. Изменения не записаны.')
            else:
                print('Номер рецептуры',key)

