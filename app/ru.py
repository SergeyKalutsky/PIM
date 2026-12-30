"""Русские подписи для интерфейса и справочников. Ключи БД и исходные тексты не меняются."""
import argparse


class ArgumentParser(argparse.ArgumentParser):
    def __init__(self, **kwargs):
        super().__init__(add_help=False, **kwargs)
        self._positionals.title = 'Позиционные аргументы'
        self._optionals.title = 'Параметры'
        self.add_argument('-h', '--help', action='help', help='Показать справку и выйти')

    def format_help(self):
        return super().format_help().replace('usage: ', 'Запуск: ', 1)

    def format_usage(self):
        return super().format_usage().replace('usage: ', 'Запуск: ', 1)

    def error(self, message):
        for before, after in (
            ('the following arguments are required:', 'Обязательные аргументы:'),
            ('unrecognized arguments:', 'Неизвестные аргументы:'),
            ('expected one argument', 'ожидается одно значение'),
            ('argument ', 'параметр '),
        ):
            message = message.replace(before, after)
        self.exit(2, self.format_usage() + f'{self.prog} — ошибка: {message}\n')


PROFILES={
 '7V1':('Утопленное опорное кольцо','Кольцо расположено под уступом. Между торцом сальника и кольцом видна ступенька.'),
 '1PM':('Пылезащитная кромка и пружина','Пылезащитная кромка выступает над корпусом. Пружина поджимает рабочую кромку. Сравните высоту корпуса h₁ с полной высотой H.'),
 '7V2':('Кольцо заподлицо','Опорное кольцо находится на уровне торца сальника. Сравните с уступом у 7V1.'),
 '0M':('Кромка с пружиной','Пружина расположена за рабочей кромкой. На базовой схеме нет выступающей пылезащитной кромки, как у 1PM.'),
 '12':('Наружная проточка','На наружной поверхности есть кольцевая проточка. Внутренняя поверхность сужается к короткому контактному пояску. Проверьте обе поверхности.'),
 '7V1PM':('Кольцо, пылезащита и пружина','Профиль сочетает утопленное опорное кольцо, пылезащитную кромку и одну пружину. Их расположение показано условно.'),
 '1PMA':('Наружный стальной каркас','Сравните с 1PM. Буква A указывает на сталь снаружи. Уточните по чертежу, какие поверхности каркаса открыты.'),
 '6V2':('Фланец и кольцо заподлицо','Нижний фланец выступает за стенку корпуса. Проверьте диаметр корпуса d₂ и диаметр фланца D.'),
 '0M2':('Две пружины','Маркировка M2 указывает на две пружины. Их положение нужно уточнить по чертежу артикула, поэтому на схеме они не показаны.'),
 '7V3':('Наружное опорное кольцо','Кольцо выступает над корпусом. Сравните высоту корпуса h₁ с полной высотой H.'),
 '0':('Базовый профиль 0','Код указывает только на семейство. Уточните наличие пружины и конструкцию каркаса.'),
 '2':('Наклонная рабочая кромка','Кромка направлена под углом к валу. Сверьте направление кромки с положением сальника в узле.'),
 '3':('Короткая внутренняя кромка','Контактная кромка расположена у верхнего торца. Каркас выступает ниже неё.'),
 '1P':('Выступающая пылезащитная кромка','Буква P указывает на пылезащитную кромку. Количество пружин в обозначении не указано.'),
 '0MA':('Стальной каркас и пружина','M означает одну пружину, A — наружный стальной каркас. Сравните наружную стенку с профилем 0M.')
}
TERMS={'Primary lip':'Рабочая кромка','Raised lip':'Выступающая кромка','Angled lip':'Наклонная кромка',
'Shallow lip':'Короткая кромка','Stepped outside wall':'Ступенчатая стенка','Backed lip':'Кромка с опорным кольцом',
'Waisted body':'Корпус с проточкой','Flanged':'С фланцем','Relieved':'С проточкой','Straight OD':'Цилиндрическая поверхность',
'Recessed ring':'Утопленное кольцо','Flush ring':'Кольцо заподлицо','External ring':'Наружное кольцо',
'Dust lip':'Пылезащита','2 springs (locations TBD)':'2 пружины (положение не уточнено)','1 spring':'1 пружина',
'External steel':'Стальной каркас','Identification sketch only. Internal proportions schematic.':'Справочная схема. Пропорции внутренних элементов условны.',
'Identification only · ORPAV 61 · schematic':'Справочная схема · ORPAV 61','GS PIM / R':'GS PIM / Ред. ',
'Check axis order':'Проверьте порядок диаметров','Zero ID in source':'В источнике внутренний диаметр равен нулю',
'Check suffix':'Проверьте суффикс','Shore unspecified':'По Шору, шкала не указана','Shore A':'По Шору A','Shore D':'По Шору D'}
def translate(text):
    for source,target in TERMS.items():
        text=text.replace(source,target)
    return text

MATERIALS={
'BAOF radial shaft seal':'Радиальный сальник вала BAOF',
'Lip temperature. Cold limit depends on shaft runout. Use the medium-specific ceiling.':'Температура рабочей кромки. Нижний предел зависит от биения вала. Верхний предел уточняйте для выбранной среды.',
'Material test specimen':'Образец материала',
'Material service range. Finished seal performance requires separate validation.':'Приведён рабочий диапазон материала. Свойства готового сальника нужно проверить отдельно.',
'Hydraulic sealing material':'Материал гидравлических уплотнений',
'Continuous range. Intermittent temperatures are separate.':'Указан диапазон для длительной работы. Кратковременные пределы приведены отдельно.',
'XXL molded seals':'Формованные уплотнения XXL',
'General compound range for the cited product line.':'Общий диапазон смеси для указанной серии изделий.',
'BAOF only. Confirm the exact lubricant and duty.':'Только для BAOF. Уточните марку смазочного материала и режим работы.',
'Manufacturer reports no resistance for this BAOF combination.':'По данным производителя, материал BAOF нестоек в этой среде.',
'No numerical limit used. Check the lubricant by test.':'Числовой предел не задан. Проведите испытание с конкретным смазочным материалом.',
'Review additional lubrication and service conditions.':'Уточните условия работы и необходимость дополнительной смазки.',
'General mineral hydraulic oil use. No specific fluid ceiling recorded.':'Применяется с минеральными гидравлическими маслами. Предел для конкретной жидкости не указан.',
'General resistance only. No specific fluid ceiling recorded.':'Указана общая стойкость без температурного предела для конкретной жидкости.',
'Specimen result only. Volume per DIN 53521, hardness per DIN ISO 48-4.':'Результат испытания образца. Изменение объёма по DIN 53521, твёрдости — по DIN ISO 48-4.',
'ASTM Oil No. 1':'Эталонное масло ASTM № 1','ASTM Oil No. 3':'Эталонное масло ASTM № 3',
'Automatic transmission fluid (ATF)':'Жидкость для АКПП (ATF)','DOT 3 / DOT 4 brake fluid':'Тормозная жидкость DOT 3 / DOT 4',
'Engine oil':'Моторное масло','Gear oil':'Трансмиссионное масло','Grease':'Пластичная смазка',
'Hypoid gear oil':'Гипоидное масло','Mineral hydraulic oil':'Минеральное гидравлическое масло',
'Power steering fluid (specific product)':'Жидкость ГУР (конкретная марка)','Water':'Вода',
'Water glycol (general)':'Водно-гликолевая смесь','PAG':'Полиалкиленгликоли (PAG)','PAO':'Полиальфаолефины (PAO)',
'HFC':'Водно-гликолевая жидкость HFC','HLP · DIN 51524-2':'Гидравлическое масло HLP · DIN 51524-2'}
def localize(db):
    for table,column in [('material_grade','scope'),('material_grade','temp_note'),('grade_fluid','note'),('seal_fluid','name')]:
        db.executemany(f'UPDATE {table} SET {column}=? WHERE {column}=?',[(ru,en) for en,ru in MATERIALS.items()])
    for en,ru in TERMS.items():
        db.execute('UPDATE seal_candidate SET review_reason=? WHERE review_reason=?',(ru,en))
    db.execute('UPDATE category SET name=name_ru WHERE name<>name_ru')
    for key,label in ATTRIBUTES.items():
        db.execute("""UPDATE attribute SET name=? WHERE id=(SELECT attribute_id FROM characteristic WHERE code=?)
                      AND name<>?""",(label,key,label))
        db.execute('UPDATE characteristic SET description=? WHERE code=?',(NOTES.get(key,label),key))

ATTRIBUTES=dict(line.split(' ',1) for line in """mass Масса нетто
position Место установки
outer_diameter Наружный диаметр
cup_height Высота стакана пневмобаллона по чертежу
mount_spacing Межосевое расстояние креплений
damper_type Конструктивный тип амортизатора
upper_mount Верхнее крепление
lower_mount Нижнее крепление
extended_length Длина в разжатом состоянии
compressed_length Длина в сжатом состоянии
connector_pins Число контактов разъёма
voltage Номинальное напряжение
configuration Комплектация компрессора
flow Подача воздуха
port_layout Схема пневматических портов
port_count Число пневматических портов
length Габаритная длина
width Осевая ширина
height Высота
height2 Дополнительная высота
bore Внутренний диаметр
section Толщина сечения
shaft Диаметр вала
material Марка материала
profile Профиль сечения
hardness Твёрдость и шкала
thread Обозначение резьбы
pitch Шаг резьбы
teeth Число зубьев
splines Число шлицев
grooves Число ручьёв шкива
belt Профиль ремня
stroke Рабочий ход
assist Тип усилителя
hand Расположение руля
ratio Передаточное число
pressure Номинальное рабочее давление
delivery Подача жидкости
displacement Рабочий объём за оборот
rotation Направление вращения со стороны привода
connection Тип присоединения
current Номинальный выходной ток
power Номинальная мощность
resistance Сопротивление катушки
connector Обозначение разъёма
protocol Протокол управления
refrigerant Марка хладагента
oil Марка масла
charge Объём заправки масла
interface Присоединительные размеры
contents Ссылка на состав комплекта
size_class Ремонтный размер
type_code Обозначение типа у производителя
clearance Класс зазора подшипника
grade Степень точности шарика
hose_end Тип концевого фитинга
filter_type Конструкция фильтра
temp_min Минимальная рабочая температура
temp_max Максимальная рабочая температура
od2 Дополнительный наружный диаметр""".splitlines())
NOTES=dict(zip(ATTRIBUTES,[
'Без упаковки, включая крепёж из комплекта','Ось и сторона установки для конкретного автомобиля',
'Укажите в методике высоту замера и состояние накачки для пневмобаллона','Используйте базы, обозначенные на чертеже',
'Расстояние между центрами креплений по чертежу','Конструкция или способ демпфирования',
'Тип крепления к автомобилю сверху','Тип крепления к автомобилю снизу','Между базовыми точками на чертеже',
'По тем же точкам, что и в разжатом состоянии','Контакты основного разъёма','Номинальное напряжение питания',
'Укажите состав узла и комплект поставки','Укажите напряжение, противодавление и температуру',
'Сгруппируйте порты по диаметру трубок и количеству. Сохраните исходное обозначение.',
'Общее число пневматических подключений']))

