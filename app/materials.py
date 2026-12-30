"""Manufacturer reference data, v8 migration and internal static catalogue."""
from ru import ArgumentParser
import json
import sqlite3
import history
import ru
from pathlib import Path
from contextlib import closing

ROOT=Path(__file__).resolve().parents[1]
BAOF='https://products.fst.com/pim/assets/category/datasheet/productdatasheet_baof_en.pdf#page=3'
FST='https://products.fst.com/medialibrary/materialdatasheets/'
SKF='https://cdn.skfmediahub.skf.com/api/public/'
HALL='https://hallite.com/global/digital_collateral/product_brochures/hallite-hythane-suite-of-materials.pdf#page=2'
PARK='https://www.parker.com/Literature/Praedifa/Brochures/XXL_Sealing_Solutions_PTD3031_EN.pdf#page=7'
FLUIDS={'atf':'Automatic transmission fluid (ATF)','hlp':'HLP · DIN 51524-2','psf':'Power steering fluid (specific product)',
        'engine':'Engine oil','gear':'Gear oil','hypoid':'Hypoid gear oil','grease':'Grease',
        'mineral':'Mineral hydraulic oil','hfc':'HFC','dot':'DOT 3 / DOT 4 brake fluid',
        'water':'Water','pag':'PAG','pao':'PAO','oil1':'ASTM Oil No. 1','oil3':'ASTM Oil No. 3',
        'water_glycol':'Water glycol (general)'}


def seed(db):
    db.executemany('INSERT INTO seal_fluid VALUES(?,?)',FLUIDS.items())
    def grade(key,maker,family,name,scope,low,high,peak,note,url,cold=None):
        db.execute('INSERT INTO material_grade VALUES(?,?,?,?,?,?,?,?,?,?,?)',
                   (key,maker,family,name,scope,low,high,cold,peak,note,url))
    def hardness(key,value,tol,url,method=None,scale='Shore A'):
        db.execute('INSERT INTO grade_hardness VALUES(?,?,?,?,?,?)',(key,scale,value,tol,method,url))
    def fluid(key,medium,rating,url,limit=None,note='',exposure=None):
        db.execute('INSERT INTO grade_fluid VALUES(?,?,?,?,?,?,?,?,?,?)',
                   (key,medium,rating,limit,*(exposure or (None,)*4),note,url))
    for key,name,lang in [('fst902','72 NBR 902','en'),('fst585','75 FKM 585','de'),('fst595','75 FKM 595','en')]:
        nbr=key=='fst902'
        grade(key,'Freudenberg','NBR' if nbr else 'FKM',name,'BAOF radial shaft seal',
              -40 if nbr else -30,100 if nbr else 200,None,
              'Lip temperature. Cold limit depends on shaft runout. Use the medium-specific ceiling.',BAOF)
        hardness(key,75,5,FST+name.replace(' ','%20')+'_'+lang+'.pdf#page=1','DIN ISO 7619-1','Shore unspecified')
        for medium in ['atf','hlp','engine','gear','grease','hypoid']:
            cap=100 if nbr else 150
            if medium=='hypoid':
                cap=80 if nbr else 140
            fluid(key,medium,'limit',BAOF,cap,'BAOF only. Confirm the exact lubricant and duty.')
        for medium in ['hfc','dot']:
            fluid(key,medium,'excluded',BAOF,note='Manufacturer reports no resistance for this BAOF combination.')
        fluid(key,'water','excluded' if nbr else 'conditional',BAOF,note='Review additional lubrication and service conditions.')
        for medium in ['pag','pao']:
            fluid(key,medium,'trial',BAOF,note='No numerical limit used. Check the lubricant by test.')
    skf=[
        ('skf1','NBR','Ecorubber-1','0901d19680187198','12479_3_EN_-_SKF_Ecorubber-1',-30,100,120),
        ('skf2','FKM','Ecorubber-2','0901d1968018719e','0901d1968018719e',-20,200,220),
        ('skfh','HNBR','Ecorubber-H','0901d196801871a0','12482_3_EN_-_SKF_Ecorubber-H',-30,150,160),
        ('skfpu','TPU','H-ECOPUR','0901d19680186fda','12467_3_EN_-_H-ECOPUR',-20,110,125)]
    immersion={'skf1':[('oil1',100,168,-3,1),('oil3',100,168,9.1,-3),('water',70,168,4,-3)],
               'skf2':[('oil3',100,168,0.9,-1)],'skfh':[('oil1',100,70,-8,6),('oil3',100,70,11,-8)]}
    for key,family,name,doc,file,low,high,peak in skf:
        url=SKF+doc+'/pdf_preview_medium/'+file+'_pdf_preview_medium.pdf#page=1'
        grade(key,'SKF',family,name,'Material test specimen',low,high,peak,
              'Material service range. Finished seal performance requires separate validation.',url)
        hardness(key,95 if key=='skfpu' else 85,2 if key=='skfpu' else 5,url,'DIN ISO 48-4')
        if key=='skfpu':
            hardness(key,48,3,url,'DIN ISO 48-4','Shore D')
        for medium,*values in immersion.get(key,[]):
            fluid(key,medium,'immersion',url,note='Specimen result only. Volume per DIN 53521, hardness per DIN ISO 48-4.',exposure=values)
    for key,lo,hi,cold,peak in [('181',-50,90,-55,110),('591',-40,100,-50,130)]:
        grade('hall'+key,'Hallite','TPU','Hythane '+key,'Hydraulic sealing material',lo,hi,peak,
              'Continuous range. Intermittent temperatures are separate.',HALL,cold)
        hardness('hall'+key,93,None,HALL)
    fluid('hall181','mineral','resistant','https://hallite.com/materials/hallite-hythane-tpu/',
          note='General mineral hydraulic oil use. No specific fluid ceiling recorded.')
    grade('par674','Parker','NBR','N0674','XXL molded seals',-35,100,None,'General compound range for the cited product line.',PARK)
    hardness('par674',70,None,PARK)
    for medium in ['mineral','water_glycol']:
        fluid('par674',medium,'resistant',PARK,note='General resistance only. No specific fluid ceiling recorded.')


def install(db):
    if db.execute('PRAGMA user_version').fetchone()[0]!=7:
        raise ValueError('Требуется база версии 7')
    history.prepare(db,'materials.py',(ROOT/'database/sqlite/materials.sql').read_text(encoding='utf-8-sig'))
    for table in ('factory_formula','formula_test','formula_review','quote_formula'):
        for op in ('UPDATE','DELETE'):
            db.execute(f"""CREATE TRIGGER keep_{table}_{op} BEFORE {op} ON {table}
                BEGIN SELECT RAISE(ABORT,'Preserve material history. Append a revision or decision.'); END""")
    seed(db)
    ru.localize(db)
    if db.execute('PRAGMA foreign_key_check').fetchone():
        raise ValueError('Нарушена целостность ссылки')


def export(db,path):
    db.row_factory=sqlite3.Row
    # Deliberately omit factory codes, recipes, reports, staff names and approval notes.
    data={name:[dict(r) for r in db.execute('SELECT * FROM '+name)]
          for name in ('material_grade','grade_hardness','seal_fluid','grade_fluid')}
    data['stats']=[db.execute('SELECT count(*) FROM '+v).fetchone()[0]
                   for v in ('factory_formula','formula_test','qualified_formula')]
    for entry in data['grade_hardness']:
        entry['scale']=ru.translate(entry['scale'])
    html=(ROOT/'app/templates/materials.template.html').read_text(encoding='utf-8-sig')
    path.write_text(html.replace('/*DATA*/',json.dumps(data,ensure_ascii=False).replace('<',r'\u003c')),encoding='utf-8')


def build(db, path):
    version=db.execute('PRAGMA user_version').fetchone()[0]
    if version==7:
        with db:
            install(db)
    elif version!=8:
        raise ValueError('Требуется база версии 7 или 8')
    export(db,path)


if __name__=='__main__':
    p=ArgumentParser(description='Обновление справочника материалов сальников.')
    p.add_argument('database',metavar='БАЗА',help='Путь к базе SQLite',type=Path,nargs='?',default=ROOT/'data/pim.sqlite3')
    p.add_argument('--export',metavar='ФАЙЛ',help='Сохранить справочник в формате HTML',type=Path,default=ROOT/'reports/materials.html')
    a=p.parse_args()
    with closing(sqlite3.connect(a.database.resolve().as_uri()+'?mode=rw',uri=True)) as db:
        db.execute('PRAGMA foreign_keys=ON')
        build(db,a.export)
