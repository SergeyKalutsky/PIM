"""Build original schematic axial sections from the profile features in ORPAV 61."""
from pathlib import Path
import hashlib
import json
import sqlite3
import history
from contextlib import closing
from ru import ArgumentParser
from profile_model import DETAILS, FORMS, PRESETS, MODELS, draw_model
import ru

ROOT=Path(__file__).resolve().parents[1]
URL='https://www.seauto.es/wp-content/uploads/2022/09/emmetec-cat_steering_61_preview_2021_EMMETEC-Recambios-direccion.pdf'
EDITION='Emmetec / ORPAV 61'
# Printed page, base drawing, distinguishing feature, explanation, catalogue example.
REFS={
 '7V1':(57,'7 + V1','Recessed backing ring','The backing ring sits under a shoulder. Look for a step between the seal face and the ring.','SL-00024X'),
 '1PM':(56,'1 + P + M','Dust lip and spring','The dust lip projects beyond the case. The spring loads the primary lip. Compare the body height h₁ with the overall height H.','SL-00009'),
 '7V2':(57,'7 + V2','Flush backing ring','The backing ring reaches the seal face. Compare the top edge of the ring with the shoulder on 7V1.','SL-00012'),
 '0M':(56,'0 + M','Spring-loaded lip','The spring sits behind the sealing lip. The base section has no projecting dust lip of the kind shown on 1PM.','SL-00019'),
 '12':(57,'12','Waisted section','The outside wall has a central relief. The inside face tapers toward a short contact land. Verify both faces before assigning a variant.','SL-00049')
}


LEGACY={**dict.fromkeys(REFS,1),'12':2}
for model,_ in PRESETS:
    if model.label in DETAILS:
        REFS[model.label]=(57 if model.base in ('6','7','12') else 56,model.label,*DETAILS[model.label])

def draw(code,rev=1):
    if rev>LEGACY.get(code,0):
        svg=draw_model(MODELS[code],rev)
        return ru.translate(svg) if rev>LEGACY.get(code,0)+1 else svg
    page,base,title,_,_=REFS[code]
    # One radial section to the right of the axis, mirrored for the annular part.
    top=54 if code=='1PM' else 78
    body='M330 141 L343 116 V78 H440 L444 82 V183 L440 187 H414 V120 H373 V130 Q349 145 371 161 L365 168 H346 Z'
    accent=''
    if code.startswith('7'):
        y=90 if code=='7V1' else 78
        body=('M330 141 L341 117 L348 90 H331 V78 H440' if code=='7V1' else
              'M330 141 L341 117 L348 78 H440')+' L444 82 V183 L440 187 H414 V120 H373 V130 Q349 145 371 161 L365 168 H346 Z'
        accent=f'<path fill="#f3b242" d="M325 {y} H348 L341 117 H325 Z"/>'
        call=(334,y+7,'Backing ring')
    elif code=='1PM':
        body='M330 141 L343 116 V88 L330 62 L341 54 L361 78 H440 L444 82 V183 L440 187 H414 V120 H373 V130 Q349 145 371 161 L365 168 H346 Z'
        call=(341,65,'Dust lip')
    elif code=='12':
        body='M330 128 L348 78 H376 L394 111 L418 92 H444 V119 L422 140 L444 159 V187 H339 L330 167 Z'
        call=(423,140,'Outer relief')
    else:
        call=(371,145,'Spring')
    detail='' if code=='12' else '''
    <path d="M357 95 H429 V176 H418 V108 H357 Z" fill="#b9c9d6"/>
    <circle cx="371" cy="145" r="13" fill="#fdfcf8"/>
    <circle cx="371" cy="145" r="8" fill="none" stroke="#996024" stroke-width="4" stroke-dasharray="2 2"/>'''
    x,y,caption=call
    height2='' if code!='1PM' else '''
    <path d="M96 78H52 M96 187H52 M59 78V187"/>
    <path d="M56 85L59 78L62 85 M56 180L59 187L62 180"/>
    <text x="43" y="139">h₁</text>'''
    if code=='12' and rev==2:
        height2='''<path d="M96 92H52 M96 187H52 M59 92V187 M56 99L59 92L62 99 M56 180L59 187L62 180"/>
        <text x="43" y="146" stroke="none" fill="#173d45">h₁</text>'''
    shift=75 if code=='12' and rev==2 else 0
    return f'''<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 540 310" width="810" height="465" role="img">
    <title>{code} · {title} · schematic axial section</title>
    <desc>Original identification guide based on {EDITION}, printed page {page}, drawing {base}. Not to scale or for manufacture.</desc>
    <defs><pattern id="body" width="8" height="8" patternUnits="userSpaceOnUse">
    <rect width="8" height="8" fill="#b9e3dc"/><path d="M0 8L8 0" stroke="#6bb2a6" stroke-width="1"/></pattern>
    <g id="half" stroke="#173d45" stroke-width="2.2" stroke-linejoin="round"><path fill="url(#body)" d="{body}"/>{detail}{accent}</g></defs>
    <rect width="540" height="310" fill="#f8faf9"/>
    <g font-family="Segoe UI,Arial,sans-serif" fill="#173d45" font-size="15">
    <text x="20" y="29" font-size="21" font-weight="700">{code}</text>
    <text x="520" y="28" text-anchor="end" fill="#53696e" font-size="12">AXIAL SECTION  /  NTS</text>
    <path d="M270 41V200" stroke="#8ba1a6" stroke-dasharray="12 4 2 4"/>
    <use href="#half"/><use href="#half" transform="translate(540 0) scale(-1 1)"/>
    <g stroke="#3b6974" fill="none" stroke-width="1.15">
    <path d="M96 191V263 M444 191V263 M96 255H444 M104 252L96 255L104 258 M436 252L444 255L436 258"/>
    <path d="M210 142V224 M330 142V224 M210 216H330 M218 213L210 216L218 219 M322 213L330 216L322 219"/>
    <path d="M{341 if code=='1PM' else 376 if shift else 447} {top}H488 M447 187H488 M481 {top}V187 M478 {top+7}L481 {top}L484 {top+7} M478 180L481 187L484 180"/>
    {height2}
    <path d="M{x} {y} L{x-28-shift} 43 H{x-89-shift}" stroke="#995716" stroke-width="1.6"/>
    </g>
    <circle cx="{x}" cy="{y}" r="3" fill="#995716"/>
    <g text-anchor="middle" font-weight="600"><text x="270" y="209">d₁</text><text x="270" y="248">D</text>
    <text x="498" y="{(top+187)//2+5}">H</text></g>
    <text x="{x-57-shift}" y="35" text-anchor="middle" fill="#804714" font-size="14" font-weight="600">{caption}</text>
    <text x="20" y="293" font-size="12" fill="#50666d">Reference only · ORPAV 61 p. {page} · {base}</text>
    <text x="520" y="293" text-anchor="end" font-size="12" fill="#50666d">GS PIM / R{rev}</text>
    </g></svg>'''


def build(db,root):
    version=db.execute('pragma user_version').fetchone()[0]
    if version not in (5,6,7,8):
        raise ValueError('Требуется база версии от 5 до 8')
    scripts={5:['profiles.sql','profile_model.sql'],6:['profile_model.sql'],7:[],8:[]}
    history.prepare(db,'profiles.py','\n'.join((ROOT/'database/sqlite'/s).read_text(encoding='utf-8-sig') for s in scripts[version]))
    (root/'profiles').mkdir(exist_ok=True)
    for code,rev in [(k,v) for k in REFS for v in range(1,LEGACY.get(k,0)+3)]:
        page,base,title,desc,example=REFS[code]
        if rev>LEGACY.get(code,0)+1:
            title,desc=ru.PROFILES[code]
        data=draw(code,rev).encode()
        key=f'profiles/{code}-r{rev}.svg'
        sha=hashlib.sha256(data).hexdigest()
        existing=db.execute('SELECT sha256,feature,description FROM profile_reference WHERE asset=?',(key,)).fetchone()
        if existing and tuple(existing)!=(sha,title,desc):
            raise ValueError(f'Создайте новую редакцию профиля {code}')
        if not db.execute("SELECT 1 FROM seal_catalogue WHERE brand='GS' AND code=? AND profile_label=?",(example,code)).fetchone():
            raise ValueError(example)
        if not existing:
            db.execute('INSERT INTO profile_reference VALUES(?,?,?,?,?,?,?,?,?,?,?)',
                       (code,EDITION,rev,URL+'#page='+str(page-3),page,base,title,desc,example,key,sha))
        (root/key).write_bytes(data)
    for m,pdf_page in PRESETS:
        db.execute("""INSERT INTO profile_model VALUES(?,?,?,?,?,?,?,?,?,?,?)
            ON CONFLICT(label,edition,rev) DO NOTHING""",
            (m.label,EDITION,LEGACY.get(m.label,0)+2,m.base,m.backing,m.dust,m.springs,
             m.external_steel,pdf_page,ru.TERMS[FORMS[m.base]],ru.TERMS[m.kind]))
    db.row_factory=sqlite3.Row
    cards=[dict(row) for row in db.execute("""SELECT l.*,s.title FROM active_profile l
       JOIN seal_catalogue s ON s.brand='GS' AND s.code=l.example_gs WHERE l.edition=?
       AND l.rev=(SELECT max(rev) FROM profile_reference WHERE label=l.label AND edition=l.edition)
       ORDER BY l.gs DESC""",(EDITION,))]
    total=db.execute("select count(*) from seal_catalogue where brand='GS'").fetchone()[0]
    for card in cards:
        card['svg']=(root/card['asset']).read_text(encoding='utf-8')
    content=(ROOT/'app/templates/profiles.template.html').read_text(encoding='utf-8-sig')
    special=db.execute("select gs from profile_coverage where label='Special'").fetchone()[0]
    (root/'profiles.html').write_text(content.replace('/*DATA*/',json.dumps(cards,ensure_ascii=False).replace('<',r'\u003c')).replace('/*TOTAL*/',str(total)).replace('/*SPECIAL*/',str(special)),encoding='utf-8')


if __name__=='__main__':
    parser=ArgumentParser(description='Обновление справочника профилей сальников.')
    parser.add_argument('database',metavar='БАЗА',help='Путь к базе SQLite',type=Path,nargs='?',default=ROOT/'data/pim.sqlite3')
    args=parser.parse_args()
    with closing(sqlite3.connect(args.database.resolve().as_uri()+'?mode=rw',uri=True)) as db:
        db.execute('PRAGMA foreign_keys=ON')
        with db:
            build(db,ROOT/'reports')
