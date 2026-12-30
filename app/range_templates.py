"""Proposed engineering templates. Russian patterns match the beginning of a title."""
FIELDS = {
    'length':('Overall length','mm'), 'width':('Axial width','mm'),
    'height':('Height','mm'), 'height2':('Secondary height','mm'),
    'bore':('Inside diameter','mm'), 'section':('Section thickness','mm'),
    'shaft':('Shaft diameter','mm'), 'material':('Material grade',None),
    'profile':('Cross-section profile',None), 'hardness':('Hardness with scale',None),
    'thread':('Thread designation',None), 'pitch':('Thread pitch','mm'),
    'teeth':('Tooth count','count'), 'splines':('Spline count','count'),
    'grooves':('Pulley groove count','count'), 'belt':('Belt profile',None),
    'stroke':('Working stroke','mm'), 'assist':('Steering assist type',None),
    'hand':('Steering wheel side',None), 'ratio':('Reduction ratio','ratio'),
    'pressure':('Rated working pressure','bar'), 'delivery':('Liquid delivery','L/min'),
    'displacement':('Swept volume per revolution','cm³/rev'),
    'rotation':('Rotation viewed from drive end',None), 'connection':('Port connection type',None),
    'current':('Rated output current','A'), 'power':('Rated power','kW'),
    'resistance':('Coil resistance','Ω'), 'connector':('Connector designation',None),
    'protocol':('Control protocol',None), 'refrigerant':('Refrigerant designation',None),
    'oil':('Lubricant grade',None), 'charge':('Oil fill volume','mL'),
    'interface':('Mating interface',None), 'contents':('Kit contents reference',None),
    'size_class':('Repair size designation',None), 'type_code':('Manufacturer type designation',None),
    'clearance':('Bearing clearance class',None), 'grade':('Ball precision grade',None),
    'hose_end':('End fitting specification',None), 'filter_type':('Filter construction',None),
    'temp_min':('Minimum operating temperature','°C'), 'temp_max':('Maximum operating temperature','°C'),
}
# code, parent, English, Russian, additional attributes, anchored description pattern
GROUPS = [
 ('steering',None,'Steering','Рулевое управление','mass',''),
 ('electric',None,'Starting and charging','Стартеры и генераторы','mass voltage',''),
 ('hvac',None,'Air conditioning','Кондиционирование','mass',''),
 ('sealing',None,'Seals and protective parts','Уплотнения и защита','material temp_min temp_max',''),
 ('mechanical',None,'Mechanical components','Механические комплектующие','material',''),
 ('service',None,'Service and repair','Ремонт и обслуживание','mass',''),
]
LEAVES = r"""
steering|rack|Steering racks|Рулевые рейки|assist hand stroke length splines thread mount_spacing|рулевая рейка
steering|column|Steering columns|Рулевые колонки|assist hand length splines connector|рулевая колонка
steering|gear|Steering boxes|Рулевые редукторы|ratio splines hand pressure|рулевой редуктор
steering|pump|Steering pumps|Насосы рулевого управления|pressure delivery displacement rotation connection shaft voltage|насос (?:гур|эгур|эур|гидроусилителя)
steering|rod|Tie rods|Рулевые тяги|length thread pitch shaft|тяга рулевая
steering|rack_bar|Rack bars|Штоки рулевых реек|length shaft teeth thread|шток рулевой
steering|joint|Steering shafts|Рулевые карданы|length splines interface|кардан рулевой
steering|hose|Hoses and pipes|Шланги и трубки|length bore pressure hose_end|(?:(?:напорный|обратный) )?шланг|трубк[аи]|комплект шлангов
steering|reservoir|Steering reservoirs|Бачки ГУР|connection filter_type|бачок (?:гур|насоса [э]?гур)
steering|guide|Rack guides|Поджимки|shaft outer_diameter height material|поджимка
steering|spool|Steering distributors|Распределители|splines shaft length|распределитель
steering|drive_belt|Steering drive belts|Ремни привода|belt width teeth pitch|ремень (?:привода рейки|приводной .*рейки)
steering|shaft_set|Shaft sets|Комплекты валов|contents shaft length|комплект валов
electric|alternator|Alternators|Генераторы|current rotation grooves connector protocol mount_spacing|генератор
electric|starter|Starters|Стартеры|power rotation teeth mount_spacing|стартер
electric|regulator|Voltage regulators|Регуляторы напряжения|protocol connector connector_pins|регулятор напряжения генератора
electric|solenoid|Starter solenoids|Втягивающие реле|resistance stroke connector|втягивающее реле
electric|pinion|Starter drives|Бендиксы|teeth splines rotation bore|бендикс
electric|rectifier|Rectifiers|Диодные мосты|current connector|диодный мост
electric|brush_holder|Brush holders|Щеткодержатели|interface height|щ[её]ткодержатель
hvac|ac_compressor|AC compressors|Компрессоры кондиционера|type_code refrigerant displacement oil charge voltage grooves outer_diameter|компрессор (?:новый )?кондиционера
hvac|drier|Receiver driers|Осушители|connection length outer_diameter refrigerant|осушитель
hvac|expansion|Expansion valves|Расширительные клапаны|connection refrigerant|расширительный клапан|клапан расширительный
hvac|control_valve|Compressor control valves|Клапаны компрессора|type_code voltage resistance length|клапан (?:электромагнитный|механический) компрессора кондиционера
hvac|coil|Clutch coils|Катушки муфты|voltage resistance outer_diameter bore height type_code|катушка (?:магнитная|муфты)
hvac|clutch|AC clutches|Муфты кондиционера|voltage grooves outer_diameter type_code|муфта компрессора
hvac|plate|Clutch plates|Пластины муфты|outer_diameter splines type_code|пластина (?:прижимная|срывная)
sealing|seal|Oil seals|Сальники|bore outer_diameter height height2 profile hardness|сальник
sealing|rubber_ring|Rubber rings|Резиновые кольца|bore outer_diameter section profile hardness|резиновое кольцо
sealing|ptfe_ring|PTFE rings|Тефлоновые кольца|bore outer_diameter width profile|тефлоновое кольцо
sealing|boot|Dust boots|Пыльники|bore outer_diameter length profile|пыльник
sealing|gasket|Gaskets|Прокладки|section profile|прокладка
mechanical|ball|Steel balls|Стальные шары|outer_diameter grade hardness|стальной шар
mechanical|bearing|Bearings|Подшипники|bore outer_diameter width clearance|подшипник
mechanical|bush|Bushings|Втулки|bore outer_diameter length shaft|(?:уплотнительная )?втулка|сайлентблок
mechanical|pulley|Pulleys|Шкивы|outer_diameter bore grooves belt width|шкив
mechanical|clamp|Clamps|Хомуты|outer_diameter width|(?:металлический )?хомут
mechanical|plug_housing|Connector housings|Корпуса разъемов|connector connector_pins interface|корпус разъ[её]ма
service|kit|Repair kits|Ремкомплекты|contents size_class|ремкомплект
service|tool|Service tools|Специнструмент|interface length|ключ для
""".strip()
