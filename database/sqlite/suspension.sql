INSERT INTO category VALUES
 ('suspension',NULL,'Suspension','Подвеска'),
 ('spring_damping','suspension','Springs and dampers','Упругие элементы и амортизаторы'),
 ('air_supply','suspension','Air supply and control','Подача и распределение воздуха'),
 ('air_spring','spring_damping','Air springs','Баллоны'),
 ('strut','spring_damping','Struts and shock absorbers','Стойки'),
 ('compressor','air_supply','Compressors','Компрессоры'),
 ('valve_block','air_supply','Valve blocks','Блоки клапанов');
UPDATE article SET category_code=(SELECT code FROM category WHERE name_ru=article.category)
 WHERE brand='GS' AND category_code IS NULL;

CREATE TEMP TABLE fields(code TEXT,name TEXT,unit TEXT,description TEXT);
INSERT INTO fields VALUES
 ('mass','Net mass','kg','Unpacked part including supplied hardware'),
 ('position','Installation position',NULL,'Axle and side for the specified application'),
 ('outer_diameter','Outer diameter','mm','Specify measurement height and inflation state in method'),
 ('cup_height','Air spring cup height','mm','Use reference faces from drawing'),
 ('mount_spacing','Mount centre distance','mm','Between mounting centres identified on drawing'),
 ('damper_type','Damper type',NULL,'Record construction or damping technology'),
 ('upper_mount','Upper mounting type',NULL,'Upper interface on vehicle'),
 ('lower_mount','Lower mounting type',NULL,'Lower interface on vehicle'),
 ('extended_length','Fully extended length','mm','Between drawing reference points'),
 ('compressed_length','Fully compressed length','mm','Between same reference points as extended length'),
 ('connector_pins','Connector pin count','count','Electrical contacts in main connector'),
 ('voltage','Nominal supply voltage','V','Rated electrical supply'),
 ('configuration','Compressor assembly contents',NULL,'Describe supplied assembly and included components'),
 ('flow','Air delivery','L/min','Document supply voltage, back pressure and temperature'),
 ('port_layout','Pneumatic port layout',NULL,'Group ports by tube diameter and quantity, retain original notation'),
 ('port_count','Pneumatic port count','count','Total pneumatic connections');
INSERT INTO attribute(name,unit,value_type)
 SELECT name,unit,CASE WHEN unit IS NULL THEN 'text' ELSE 'number' END FROM fields;
INSERT INTO characteristic SELECT f.code,a.id,f.description,f.unit IS 'count',f.unit IS NOT NULL
 FROM fields f JOIN attribute a ON a.name=f.name;
DROP TABLE fields;
INSERT INTO category_rule VALUES
 ('suspension','mass',0),
 ('spring_damping','position',1),
 ('air_spring','outer_diameter',1),('air_spring','cup_height',0),('air_spring','mount_spacing',0),
 ('strut','damper_type',0),('strut','upper_mount',1),('strut','lower_mount',1),
 ('strut','extended_length',0),('strut','compressed_length',0),
 ('air_supply','connector_pins',0),
 ('compressor','voltage',1),('compressor','configuration',1),('compressor','flow',0),
 ('valve_block','port_layout',1),('valve_block','port_count',1);
INSERT INTO allowed_value VALUES
 ('position','front_left'),('position','front_right'),('position','front_either'),
 ('position','rear_left'),('position','rear_right'),('position','rear_either'),('position','multiple');
INSERT INTO observation_mapping VALUES
 ('Net weight (kg)','mass'),('Fitting position','position'),
 ('Диаметр внешний','outer_diameter'),('Высота стакана пневмобаллона','cup_height'),
 ('Расcтояние между крепежами','mount_spacing'),('Тип амортизатора','damper_type'),
 ('Напряжение','voltage'),('Compressor configuration','configuration'),('Pipe ports','port_layout');

