"""Проверка отображения наблюдений и отбора действующих источников."""
from contextlib import closing
from pathlib import Path
import json
import sqlite3
import unittest

from flask import Flask, render_template
from werkzeug.datastructures import MultiDict
from werkzeug.exceptions import BadRequest

from article_specs import load_postgres, load_specs, save


ROOT = Path(__file__).resolve().parents[1]


class ArticleSpecs(unittest.TestCase):
    def test_pilot(self):
        uri = (ROOT/'data/pim.sqlite3').as_uri()+'?mode=ro'
        with closing(sqlite3.connect(uri, uri=True)) as db:
            db.row_factory = sqlite3.Row

            def values(code):
                row = db.execute("SELECT id,category_code FROM article WHERE brand='GS' AND code=?",
                                 (code,)).fetchone()
                return {s['name']: [o['value'] for o in s['observations']]
                        for s in load_specs(db, row['id'], row['category_code'])}

            compressor = values('ASC0001')
            self.assertEqual(compressor['Масса нетто'], ['4,52 кг'])
            self.assertEqual(compressor['Номинальное напряжение'], ['12 В'])
            self.assertEqual(len(compressor['Комплектация компрессора']), 2)
            spring = values('SHA2099')
            self.assertEqual(spring['Место установки'], ['Сзади справа'])
            self.assertCountEqual(spring['Наружный диаметр'], ['115 мм', '125 мм'])

    def test_evidence_and_decisions(self):
        with closing(sqlite3.connect(':memory:')) as db:
            db.row_factory = sqlite3.Row
            db.execute('PRAGMA foreign_keys=ON')
            for name in ('schema.sql', 'categories.sql', 'suspension.sql'):
                db.executescript((ROOT/'database/sqlite'/name).read_text(encoding='utf-8-sig'))
            db.executescript("""
                INSERT INTO article(id,brand,code,category,category_code) VALUES
                    (1,'GS','A','Баллоны','air_spring'), (2,'OTHER','A','Баллоны','air_spring');
                INSERT INTO source(id,origin) VALUES(1,'тест');
                INSERT INTO claim(id,article_id,kind,label,value,audit_only,qualifiers) VALUES
                    (1,1,'technical','Диаметр внешний','125 mm',0,'закрыто'),
                    (2,1,'technical','Диаметр внешний','125',0,NULL),
                    (3,1,'technical','Диаметр внешний','14 cm',0,NULL),
                    (4,1,'technical','Диаметр внешний','126',1,NULL),
                    (5,1,'technical','Диаметр внешний','127',0,NULL),
                    (6,1,'technical','Диаметр внешний','128',0,NULL),
                    (7,1,'technical','Диаметр внешний','129',0,NULL),
                    (8,1,'technical','Диаметр внешний','  ',0,NULL),
                    (9,1,'technical','Fitting position','Front',0,NULL);
                INSERT INTO evidence(claim_id,source_id,active) VALUES
                    (1,1,1),(1,1,0),(2,1,1),(3,1,1),(4,1,1),(5,1,0),(6,1,1),(8,1,1),(9,1,0);
                INSERT INTO review(claim_id,status,reviewer) VALUES
                    (3,'needs_review','тест'),(6,'confirmed','тест'),(6,'rejected','тест');
            """)
            self.assertEqual(load_specs(db, 1, 'compressor'), [])
            self.assertEqual(load_specs(db, 2, 'air_spring'), [])
            self.assertEqual(load_specs(db, 0, 'air_spring'), [])
            result = {s['name']: s for s in load_specs(db, 1, 'air_spring')}
            self.assertEqual(result['Installation position']['observations'], [])
            self.assertEqual(result['Outer diameter'], {
                'code': 'outer_diameter', 'name': 'Outer diameter', 'required': True,
                'observations': [{'value': '125 мм', 'status': 'Требует проверки'},
                                 {'value': '14 cm', 'status': 'На уточнении'}],
            })


class SpecEditor(unittest.TestCase):
    """Модель таблиц каталога в памяти с выдачей строк в формате Store."""
    def setUp(self):
        self.item = {'public_id': 'A', 'category_code': 'compressor', 'rev': 1}
        self.db = sqlite3.connect(':memory:')
        self.addCleanup(self.db.close)
        self.db.execute('PRAGMA foreign_keys=ON')
        self.db.executescript("""
            ATTACH ':memory:' AS catalog;
            CREATE TABLE catalog.spec_template(
                category_code, characteristic, name, unit, required, value_type, integral, positive, allowed);
            CREATE TABLE catalog.spec_observation(
                public_id, category_code, characteristic, claim_id, raw_value, status);
            CREATE TABLE catalog.article_spec(
                public_id, category_code, characteristic, value, PRIMARY KEY(public_id,category_code,characteristic));
            INSERT INTO catalog.spec_template VALUES
                ('compressor','mass','Масса','kg',0,'number',0,1,'[]'),
                ('compressor','connector_pins','Число контактов','count',0,'number',1,1,'[]'),
                ('compressor','configuration','Комплектация',NULL,1,'text',0,0,'[]'),
                ('air_spring','position','Место установки',NULL,1,'text',0,0,'["front_left","rear_right"]');
            INSERT INTO catalog.spec_observation VALUES
                ('A','compressor','mass',1,'4.52','candidate'),
                ('A','compressor','mass',2,'3','rejected'),
                ('B','compressor','mass',3,'9','candidate'),
                ('A','air_spring','mass',4,'6','candidate'),
                ('A','compressor','configuration',5,'<данные>','needs_review');
            INSERT INTO catalog.article_spec VALUES
                ('A','air_spring','position','rear_right'), ('B','compressor','mass','12');
        """)

        def as_dict(cursor, row):
            result = dict(zip((col[0] for col in cursor.description), row))
            if 'allowed' in result:
                result['allowed'] = json.loads(result['allowed'])
            return result
        self.db.row_factory = as_dict

    def fields(self):
        return {field['code']: field for field in load_postgres(self.db, self.item)}

    def test_edit_clear_and_repeat(self):
        observations = [{'value': '4,52 кг', 'status': 'Требует проверки'}]
        self.assertIsNone(self.fields()['mass']['value'])
        self.assertTrue(save(self.db, self.item, MultiDict({
            'action': 'save_specs', 'csrf': 'x', 'rev': '1',
            'spec_mass': ' 4,80 ', 'spec_connector_pins': '3', 'spec_configuration': 'С реле',
        })))
        mass = self.fields()['mass']
        self.assertEqual((mass['value'], mass['raw']), ('4,80 кг', '4,80'))
        self.assertEqual(mass['observations'], observations)
        count = self.db.total_changes
        self.assertFalse(save(self.db, self.item, {'spec_mass': '4.80'}))
        self.assertEqual(self.db.total_changes, count)
        self.assertTrue(save(self.db, self.item, {'spec_mass': ''}))
        self.assertFalse(save(self.db, self.item, {'spec_mass': '  '}))
        fields = self.fields()
        self.assertIsNone(fields['mass']['value'])
        self.assertEqual(fields['mass']['observations'], observations)
        self.assertEqual(fields['connector_pins']['value'], '3 шт.')
        self.assertEqual(fields['configuration']['value'], 'С реле')
        self.item['public_id'] = 'B'
        self.assertEqual(self.fields()['mass']['value'], '12 кг')

    def test_invalid_form_never_partially_writes(self):
        count = self.db.total_changes
        for form in [
            {'spec_mass': '1', 'spec_connector_pins': '1.2'},
            {'spec_mass': '1', 'category_code': 'air_spring'},
            {'spec_position': 'rear_right'}, {'spec_configuration': 'я'*241},
            {'spec_configuration': 'abc\x00def'},
            MultiDict([('spec_mass', '4'), ('spec_mass', '5')]),
            *({'spec_mass': value} for value in ('0', '-0.1', 'NaN', '1e80000000', '2 кг',
                                                '1,2.3', '9'*19, '1.0000000001')),
        ]:
            with self.subTest(form=form), self.assertRaises(BadRequest):
                save(self.db, self.item, form)
        self.assertEqual(self.db.total_changes, count)

    def test_allowed_values(self):
        self.item['category_code'] = 'air_spring'
        self.assertEqual(list(self.fields()), ['position'])
        self.assertEqual(self.fields()['position']['value'], 'Сзади справа')
        with self.assertRaises(BadRequest):
            save(self.db, self.item, {'spec_position': 'front_right'})
        self.assertTrue(save(self.db, self.item, {'spec_position': 'front_left'}))
        self.assertEqual(self.fields()['position']['value'], 'Спереди слева')
        self.assertTrue(save(self.db, self.item, {'spec_position': ''}))
        self.assertIsNone(self.fields()['position']['value'])

    def test_form(self):
        app = Flask(__name__, template_folder=str(ROOT/'app/templates'))
        save(self.db, self.item, {'spec_configuration': '"<текст>"'})
        with app.app_context():
            def render():
                return render_template('spec_editor.html', item=self.item, specs=load_postgres(self.db, self.item),
                                       token=lambda rev: f'редакция {rev}', urls={'overview': '/catalog/A'})
            html = render()
            self.assertIn('редакция 1', html)
            self.assertIn('name="action" value="save_specs"', html)
            self.assertIn('name="spec_mass"', html)
            self.assertIn('&lt;данные&gt;', html)
            self.assertIn('&lt;текст&gt;', html)
            self.item['category_code'] = 'air_spring'
            self.assertIn('value="rear_right" selected>Сзади справа', render())
