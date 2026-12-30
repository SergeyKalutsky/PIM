"""Discrete seal parameters and dimensioned, non-production reference sections."""
from dataclasses import dataclass
from math import isfinite
from html import escape

FORMS={'0':'Primary lip','1':'Raised lip','2':'Angled lip','3':'Shallow lip',
       '6':'Stepped outside wall','7':'Backed lip','12':'Waisted body'}
BACK={'V1':'Recessed','V2':'Flush','V3':'External'}

@dataclass(frozen=True)
class Model:
    base: str
    backing: str | None = None
    dust: bool | None = None
    springs: int | None = None
    external_steel: bool | None = None

    def __post_init__(self):
        if self.base not in FORMS or self.backing not in (None,*BACK):
            raise ValueError('Неизвестная основа или опорное кольцо')
        if (self.base in ('6','7')) != bool(self.backing):
            raise ValueError('Для основы 6 или 7 укажите вариант опорного кольца')
        if self.springs not in (None,0,1,2) or self.dust not in (None,True,False) or self.external_steel not in (None,True,False):
            raise ValueError('Недопустимое значение признака')

    @property
    def label(self):
        return ''.join([self.base,self.backing or '', 'P' if self.dust else '',
                        {1:'M',2:'M2'}.get(self.springs,''),'A' if self.external_steel else ''])

    @property
    def kind(self):
        return 'Flanged' if self.base=='6' else 'Relieved' if self.base=='12' else 'Straight OD'

# Unmarked features remain unknown. Page numbers here are physical PDF pages with matching labels.
PRESETS=[
 (Model('7','V1'),217),(Model('1',dust=True,springs=1),193),(Model('7','V2'),213),
 (Model('0',springs=1),188),(Model('12'),239),
 (Model('7','V1',True,1),222),(Model('1',dust=True,springs=1,external_steel=True),203),
 (Model('6','V2'),212),(Model('0',springs=2),187),(Model('7','V3'),226),
 (Model('0'),192),(Model('2'),208),(Model('3'),208),(Model('1',dust=True),202),
 (Model('0',springs=1,external_steel=True),191)]
MODELS={m.label:m for m,_ in PRESETS}
DETAILS={
 '7V1PM':('Backed dust lip','A recessed ring combines with a dust lip and one spring. The sketch separates these features for identification.','SL-00102'),
 '1PMA':('External steel case','Compare with 1PM. The A suffix specifies steel on the outside. Confirm the exposed surfaces on the actual part.','SL-00099'),
 '6V2':('Flange and flush ring','The lower flange extends beyond the body. Verify d₂ at the body and D at the flange before using a split diameter.','SL-00015'),
 '0M2':('Two springs','M2 identifies two springs. Their locations require an article drawing. The count is shown separately from the section.','SL-00148'),
 '7V3':('External backing ring','The backing projects above the body. Compare the body height h₁ with the overall height H.','SL-00120'),
 '0':('Base 0','The code specifies the base family only. Confirm spring provision and case construction separately.','SL-00032'),
 '2':('Inclined sealing lip','The lip extends diagonally toward the shaft. Check the direction of the contact edge against the assembly.','SL-00010'),
 '3':('Shallow inner lip','A short contact edge lies close to the top face. The case extends below it.','SL-00013'),
 '1P':('Projecting dust lip','P specifies a dust lip. The label does not specify a spring count.','SL-00354'),
 '0MA':('Steel case and spring','The M and A suffixes specify a spring and external steel. Compare the outside wall with 0M.','SL-00122')
}

def draw_model(m,rev,*,bore=28,outer=52,height=10):
    """Scale the envelope uniformly. Default dimensions are layout ratios only."""
    if MODELS.get(m.label)!=m:
        raise ValueError('Комбинация ещё не проверена')
    if not all(isfinite(x) for x in (bore,outer,height)) or not 0<bore<outer or height<=0:
        raise ValueError('Недопустимые габариты')
    # Right-hand radial section in a 100 × 100 local coordinate system.
    top=20 if m.dust or m.backing=='V3' else 0
    side=82 if m.base=='6' else 100
    wall=f'H{side} V100 H74 V38 H37 V55 Q19 68 35 83 L21 88 L0 68 Z'
    if m.base=='6':
        wall='H82 V70 H100 V100 H60 V39 H36 V51 Q18 64 30 78 L15 81 L0 66 Z'
    first=f'M0 68 L14 40 V{top} '
    if m.dust:
        first='M0 68 L14 40 V26 L1 5 L9 0 L29 20 '
    inset=8 if m.backing=='V1' else 0
    face=top+inset
    backed=''
    if m.backing:
        first=f'M0 68 L14 {top+28} L22 {face} '
        if m.dust:
            first+='H9 L1 5 L9 0 L31 20 '
        elif m.backing=='V1':
            first+='H7 V0 '
        if m.backing=='V3':
            backed='<path fill="#f3b242" d="M3 0H99V20H22L14 48H3Z"/>'
        else:
            backed=f'<path fill="#f3b242" d="M3 {face}H22L14 {top+28}H3Z"/>'
    shape=first+wall
    if m.base=='2':
        shape='M0 90 L22 42 V0 H100 V100 H72 V38 H42 L12 100 Z'
    if m.base=='3':
        shape='M0 0 H100 V100 H84 V30 H42 V40 H30 L0 13 Z'
    if m.base=='12':
        shape='M0 57 L17 0 H42 L57 30 L77 14 H100 V37 L79 56 L100 78 V100 H9 L0 80 Z'
    metal=''
    if m.base!='12':
        x=side if m.external_steel else side-5
        a=top if m.external_steel else top+7
        metal=f'<path fill="#b9c9d6" d="M32 {a}H{x}V94H{x-9}V{a+10}H32Z"/>'
    # The base 6/7 figure shows a spring. The label alone does not confirm count.
    spring=''
    if m.springs==1 or m.backing:
        sx,sy=(35,64) if m.base=='6' else (36,68)
        spring=f'<circle cx="{sx}" cy="{sy}" r="11" fill="white"/><circle cx="{sx}" cy="{sy}" r="7" stroke="#996024" stroke-width="4" stroke-dasharray="2 2" fill="none"/>'
    radius=168
    inner=radius*bore/outer
    dx=(radius-inner)/100
    dy=height*2*radius/outer/100
    scale=min(1,1.30/dy)
    radius*=scale
    inner*=scale
    dx*=scale
    dy*=scale
    y=128-50*dy
    bottom=y+100*dy
    variant=BACK.get(m.backing,'')
    caption=' · '.join(filter(None,[variant+' ring' if variant else '', 'Dust lip' if m.dust else '',
                       '2 springs (locations TBD)' if m.springs==2 else '1 spring' if m.springs else '',
                       'External steel' if m.external_steel else ''])) or FORMS[m.base]
    def width(r,yy,start,name):
        return f'<path d="M{270-r} {start}V{yy}H{270+r}V{start}"/><text x="270" y="{yy-5}">{name}</text>'
    def vertical(x,t,b,edge,label):
        return f'<path d="M{edge} {t}H{x}V{b}H{edge}"/><text x="{x+(15 if x>270 else -15)}" y="{(t+b)/2+4}">{label}</text>'
    dims=width(radius,256,bottom+3,'D')+width(inner,221,y+dy*(13 if m.base=='3' else 90 if m.base=='2' else 68),'d₁')
    dims+=vertical(477,y,bottom,270+radius+2,'H')
    if top or m.base=='12':
        dims+=vertical(63,y+(top or 14)*dy,bottom,270-radius-2,'h₁')
    if m.base=='6':
        dims+=width(inner+82*dx,y-15,y-2,'d₂')+vertical(63,y+70*dy,bottom,270-radius-2,'h₁')
    return f'''<svg xmlns="http://www.w3.org/2000/svg" width="810" height="465" viewBox="0 0 540 310" role="img">
<title>{escape(m.label)} · {escape(caption)}</title><desc>Identification sketch only. Internal proportions schematic.</desc>
<defs><pattern id="body" patternUnits="userSpaceOnUse" width="8" height="8"><rect width="8" height="8" fill="#b9e3dc"/><path d="M0 8L8 0" stroke="#6bb2a6"/></pattern>
<g id="half" stroke="#173d45" stroke-width="1.65" stroke-linejoin="round"><path fill="url(#body)" d="{shape}"/>{metal}{backed}{spring}</g></defs>
<rect width="540" height="310" fill="#f8faf9"/>
<g font-family="Segoe UI,Arial,sans-serif" fill="#173d45" font-size="15">
<text x="19" y="29" font-size="20" font-weight="700">{m.label}</text><text x="520" y="28" text-anchor="end" fill="#804714">{escape(caption)}</text>
<path d="M270 54V200" stroke="#8ba1a6" stroke-dasharray="10 4 2 4"/>
<use href="#half" transform="translate({270+inner} {y}) scale({dx} {dy})"/>
<use href="#half" transform="translate({270-inner} {y}) scale({-dx} {dy})"/>
<g stroke="#3b6974" fill="none" text-anchor="middle"><style>text{{stroke:none;fill:#173d45}}</style>{dims}</g>
    <text x="20" y="292" font-size="12">Identification only · ORPAV 61 · schematic</text>
<text x="520" y="292" text-anchor="end" font-size="12">GS PIM / R{rev}</text></g></svg>'''
