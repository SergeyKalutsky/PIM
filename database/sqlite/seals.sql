-- v5. Source notation is searchable independently of released engineering requirements.
CREATE TABLE seal_candidate(
 title_id INTEGER PRIMARY KEY REFERENCES range_title,
 application TEXT NOT NULL, profile_label TEXT, suffix TEXT,
 id_um INTEGER NOT NULL CHECK(id_um>=0), od_um INTEGER NOT NULL CHECK(od_um>0),
 od2_um INTEGER CHECK(od2_um>0), h_um INTEGER NOT NULL CHECK(h_um>0), h2_um INTEGER CHECK(h2_um>0),
 unit_basis TEXT NOT NULL CHECK(unit_basis IN ('explicit','assumed')),
 review_reason TEXT, CHECK(id_um>0 OR review_reason IS NOT NULL)
) STRICT;
CREATE INDEX seal_size ON seal_candidate(id_um,od_um,h_um);
CREATE INDEX seal_od ON seal_candidate(od_um,h_um);
CREATE INDEX seal_profile_search ON seal_candidate(profile_label,id_um);
CREATE VIEW seal_catalogue AS
 SELECT i.brand,i.code,s.*,t.title,t.file,t.sheet,t.row_no
 FROM seal_candidate s JOIN range_title t ON t.id=s.title_id JOIN range_item i ON i.id=t.item_id;

INSERT INTO attribute(name,unit,value_type) VALUES('Engineering · Secondary outside diameter','mm','number');
INSERT INTO characteristic VALUES('od2',last_insert_rowid(),'Secondary outside diameter',0,1);
INSERT INTO category_rule VALUES('seal','od2',0);
INSERT INTO category_rule VALUES('seal','material',1);
UPDATE category_rule SET required=1 WHERE category_code='seal'
 AND characteristic IN ('profile','bore','outer_diameter','height');

-- Controlled engineering codes are independent of supplier profile labels.
CREATE TABLE seal_profile(
 code TEXT PRIMARY KEY NOT NULL, description TEXT NOT NULL,
 lip_count INTEGER CHECK(lip_count>0),dust_lip INTEGER CHECK(dust_lip IN (0,1)),
 spring_loaded INTEGER CHECK(spring_loaded IN (0,1)),case_construction TEXT,rotation TEXT
) STRICT;
CREATE TABLE seal_compound(
 code TEXT PRIMARY KEY NOT NULL, family TEXT NOT NULL,grade TEXT NOT NULL,
 hardness REAL,scale TEXT,datasheet_revision INTEGER REFERENCES revision,
 CHECK((hardness IS NULL)=(scale IS NULL))
) STRICT;
CREATE TABLE seal_spec(
 design_id INTEGER PRIMARY KEY REFERENCES design,profile_code TEXT NOT NULL REFERENCES seal_profile,
 lip_compound TEXT NOT NULL REFERENCES seal_compound,case_material TEXT,spring_material TEXT,
 fluid TEXT,pressure_condition TEXT,speed_condition TEXT
) STRICT;
CREATE TABLE seal_callout(
 design_id INTEGER NOT NULL,attribute_id INTEGER NOT NULL,revision_id INTEGER NOT NULL,
 sheet TEXT NOT NULL CHECK(trim(sheet)<>''),mark TEXT NOT NULL CHECK(trim(mark)<>''),
 PRIMARY KEY(design_id,attribute_id),UNIQUE(design_id,revision_id,sheet,mark),
 FOREIGN KEY(design_id,attribute_id) REFERENCES requirement(design_id,attribute_id),
 FOREIGN KEY(design_id,revision_id) REFERENCES design_file(design_id,revision_id)
) STRICT;
CREATE VIEW seal_limits AS
 SELECT d.id design_id,c.code axis,r.target nominal_mm,r.minimum min_mm,r.maximum max_mm,
 round(r.target-r.minimum,6) minus_mm,round(r.maximum-r.target,6) plus_mm,r.method,
 f.revision_id,f.sheet,f.mark,doc.document_number,v.version,v.uri,v.status drawing_status,doc.kind
 FROM design d JOIN requirement r ON r.design_id=d.id JOIN characteristic c ON c.attribute_id=r.attribute_id
 LEFT JOIN seal_callout f ON f.design_id=r.design_id AND f.attribute_id=r.attribute_id
 LEFT JOIN revision v ON v.id=f.revision_id LEFT JOIN document doc ON doc.id=v.document_id
 WHERE d.category_code='seal' AND c.code IN ('bore','outer_diameter','od2','height','height2');
CREATE VIEW seal_issues AS
 SELECT d.id design_id,'Missing seal specification or inconsistent profile/material' issue
 FROM design d LEFT JOIN seal_spec s ON s.design_id=d.id WHERE d.category_code='seal' AND
 (s.design_id IS NULL OR NOT EXISTS(
 SELECT 1 FROM requirement r JOIN characteristic c USING(attribute_id)
 WHERE r.design_id=d.id AND c.code='profile' AND r.text_value=s.profile_code)
 OR NOT EXISTS(SELECT 1 FROM requirement r JOIN characteristic c USING(attribute_id)
 WHERE r.design_id=d.id AND c.code='material' AND r.text_value=s.lip_compound))
 UNION ALL SELECT design_id,axis||' needs limits, method and released drawing callout'
 FROM seal_limits WHERE min_mm IS NULL OR min_mm<=0 OR max_mm IS NULL
 OR trim(coalesce(method,''))='' OR revision_id IS NULL OR kind<>'drawing' OR drawing_status<>'released'
 UNION ALL SELECT a.design_id,'Check ID and OD limits' FROM seal_limits a JOIN seal_limits b USING(design_id)
 WHERE a.axis='bore' AND b.axis='outer_diameter' AND a.max_mm>=b.min_mm;
CREATE TRIGGER validate_seal BEFORE INSERT ON design_release
 WHEN EXISTS(SELECT 1 FROM seal_issues WHERE design_id=NEW.design_id)
 BEGIN SELECT RAISE(ABORT,'Resolve seal_issues before release'); END;
CREATE TRIGGER freeze_seal_profile BEFORE UPDATE ON seal_profile WHEN EXISTS(
 SELECT 1 FROM seal_spec JOIN design_release USING(design_id) WHERE profile_code=OLD.code)
 BEGIN SELECT RAISE(ABORT,'Released profile'); END;
CREATE TRIGGER freeze_compound BEFORE UPDATE ON seal_compound WHEN EXISTS(
 SELECT 1 FROM seal_spec JOIN design_release USING(design_id) WHERE lip_compound=OLD.code)
 BEGIN SELECT RAISE(ABORT,'Released compound'); END;
CREATE TRIGGER freeze_seal_drawing BEFORE UPDATE OF document_id,version,uri,sha256 ON revision
 WHEN EXISTS(SELECT 1 FROM seal_callout JOIN design_release USING(design_id) WHERE revision_id=OLD.id)
 BEGIN SELECT RAISE(ABORT,'Released seal drawing'); END;
PRAGMA user_version=5;

