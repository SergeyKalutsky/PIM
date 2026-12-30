-- v3. Apply after schema.sql. The pilot assignments are in suspension.sql.
CREATE TABLE category(
 code TEXT PRIMARY KEY NOT NULL, parent TEXT REFERENCES category(code),
 name TEXT NOT NULL, name_ru TEXT NOT NULL, CHECK(code<>parent)
);
CREATE VIEW category_path AS
 WITH RECURSIVE paths(category_code,ancestor,depth) AS (
   SELECT code,code,0 FROM category UNION ALL
   SELECT p.category_code,c.parent,p.depth+1 FROM paths p JOIN category c ON c.code=p.ancestor
   WHERE c.parent IS NOT NULL
 ) SELECT * FROM paths;
CREATE TRIGGER category_cycle BEFORE UPDATE OF parent ON category
 WHEN EXISTS(SELECT 1 FROM category_path WHERE category_code=NEW.parent AND ancestor=OLD.code)
 BEGIN SELECT RAISE(ABORT,'Category cycle'); END;
CREATE TRIGGER category_code_fixed BEFORE UPDATE OF code ON category
 BEGIN SELECT RAISE(ABORT,'Category codes are permanent'); END;
CREATE TRIGGER category_insert_cycle AFTER INSERT ON category WHEN NEW.parent IS NOT NULL
 BEGIN
 SELECT RAISE(ABORT,'Category cycle') WHERE NEW.code IN (
 WITH RECURSIVE tree(code) AS (SELECT NEW.parent UNION
 SELECT c.parent FROM category c JOIN tree t ON t.code=c.code WHERE c.parent IS NOT NULL)
 SELECT code FROM tree);
 END;
ALTER TABLE article ADD COLUMN category_code TEXT REFERENCES category;
CREATE INDEX article_category ON article(category_code);
ALTER TABLE design ADD COLUMN category_code TEXT REFERENCES category;

-- Curated attributes have stable codes. Existing supplier labels remain separate.
CREATE TABLE characteristic(
 code TEXT PRIMARY KEY NOT NULL, attribute_id INTEGER NOT NULL UNIQUE REFERENCES attribute,
 description TEXT NOT NULL, integral INTEGER NOT NULL DEFAULT 0 CHECK(integral IN (0,1)),
 positive INTEGER NOT NULL DEFAULT 0 CHECK(positive IN (0,1))
);
CREATE TABLE allowed_value(
 characteristic TEXT REFERENCES characteristic, value TEXT,
 PRIMARY KEY(characteristic,value)
) WITHOUT ROWID;
CREATE TABLE category_rule(
 category_code TEXT REFERENCES category,characteristic TEXT REFERENCES characteristic,
 required INTEGER NOT NULL CHECK(required IN (0,1)), PRIMARY KEY(category_code,characteristic)
) WITHOUT ROWID;
CREATE VIEW category_template AS
 WITH ranked AS (
 SELECT p.category_code,r.characteristic,r.required,r.category_code inherited_from,
 row_number() OVER(PARTITION BY p.category_code,r.characteristic ORDER BY p.depth) AS priority
 FROM category_path p JOIN category_rule r ON r.category_code=p.ancestor)
 SELECT r.category_code,r.characteristic,r.required,r.inherited_from,a.id attribute_id,
 a.name,a.value_type,a.unit,c.description,c.integral,c.positive FROM ranked r
 JOIN characteristic c ON c.code=r.characteristic JOIN attribute a ON a.id=c.attribute_id
 WHERE priority=1;

CREATE TABLE observation_mapping(
 label TEXT NOT NULL,characteristic TEXT REFERENCES characteristic,
 PRIMARY KEY(label,characteristic)
) WITHOUT ROWID;
CREATE VIEW article_characteristic AS
 SELECT a.id article_id,a.brand,a.code,a.category_code,t.characteristic,t.name,t.unit,t.required,
 t.inherited_from,c.id claim_id,c.label,c.value raw_value,c.qualifiers,c.status
 FROM article a JOIN category_template t USING(category_code)
 LEFT JOIN (SELECT m.characteristic,x.* FROM observation_mapping m JOIN current_claim x
 ON x.label=m.label WHERE x.kind='technical' AND x.audit_only=0) c
 ON c.article_id=a.id AND c.characteristic=t.characteristic;
CREATE VIEW characteristic_coverage AS
 SELECT category_code,characteristic,required,count(DISTINCT article_id) articles,
 count(DISTINCT CASE WHEN claim_id IS NOT NULL THEN article_id END) observed
 FROM article_characteristic GROUP BY category_code,characteristic,required;

-- Validate actual requirements against the selected template at release.
CREATE VIEW design_issues AS
 SELECT id design_id,NULL characteristic,'missing category' issue FROM design WHERE category_code IS NULL
 UNION ALL
 SELECT d.id,t.characteristic,'missing required field' FROM design d JOIN category_template t USING(category_code)
 WHERE t.required=1 AND NOT EXISTS(SELECT 1 FROM requirement r WHERE r.design_id=d.id AND r.attribute_id=t.attribute_id)
 UNION ALL
 SELECT r.design_id,t.characteristic,'invalid field, value or unit'
 FROM requirement r JOIN design d ON d.id=r.design_id LEFT JOIN category_template t
 ON t.category_code=d.category_code AND t.attribute_id=r.attribute_id
 WHERE t.attribute_id IS NULL OR (t.value_type='number' AND
 (r.target IS NULL OR r.unit IS NOT t.unit OR (t.integral AND r.target<>cast(r.target AS INTEGER))
 OR (t.positive AND r.target<=0))) OR (t.value_type='text' AND
 (r.text_value IS NULL OR trim(r.text_value)='' OR
 (EXISTS(SELECT 1 FROM allowed_value v WHERE v.characteristic=t.characteristic)
 AND NOT EXISTS(SELECT 1 FROM allowed_value v WHERE v.characteristic=t.characteristic AND v.value=r.text_value))));
CREATE TRIGGER check_template BEFORE INSERT ON design_release
 WHEN EXISTS(SELECT 1 FROM design_issues WHERE design_id=NEW.design_id)
 BEGIN SELECT RAISE(ABORT,'Resolve design_issues before release'); END;
PRAGMA user_version=3;
