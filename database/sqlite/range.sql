-- v4 catalogue candidates have no effect on operational article identities.
CREATE TABLE range_item(
 id INTEGER PRIMARY KEY,brand TEXT NOT NULL,code TEXT NOT NULL,UNIQUE(brand,code)
);
CREATE TABLE range_title(
 id INTEGER PRIMARY KEY,item_id INTEGER NOT NULL REFERENCES range_item,
 title TEXT NOT NULL,category_code TEXT REFERENCES category,
 file TEXT NOT NULL,sheet TEXT NOT NULL,row_no INTEGER NOT NULL,UNIQUE(item_id,title)
);
CREATE INDEX range_titles ON range_title(item_id,category_code);
CREATE TABLE dimension_candidate(
 title_id INTEGER REFERENCES range_title,axis INTEGER CHECK(axis>0),
 component INTEGER CHECK(component>0),raw_token TEXT NOT NULL,
 magnitude REAL NOT NULL CHECK(magnitude>0),unit TEXT,characteristic TEXT REFERENCES characteristic,
 PRIMARY KEY(title_id,axis,component)
) STRICT, WITHOUT ROWID;
CREATE VIEW range_review AS
 SELECT i.id,i.brand,i.code,count(t.id) titles,
 CASE WHEN count(t.id)=0 THEN 'no description'
 WHEN count(DISTINCT t.category_code)>1 THEN 'conflict'
 WHEN count(t.category_code)<count(t.id) THEN 'unclassified'
 ELSE 'candidate' END status,
 CASE WHEN count(DISTINCT t.category_code)=1 AND count(t.category_code)=count(t.id)
 THEN min(t.category_code) END proposed_category
 FROM range_item i LEFT JOIN range_title t ON t.item_id=i.id GROUP BY i.id;
CREATE VIEW range_coverage AS SELECT status,proposed_category,count(*) total,
 sum(brand='GS') gs FROM range_review GROUP BY status,proposed_category;
-- Proposed templates remain unavailable for release until engineering has reviewed the rules.
CREATE TABLE template_review(category_code TEXT PRIMARY KEY NOT NULL REFERENCES category,
 approved_by TEXT,approved_at TEXT,CHECK((approved_by IS NULL)=(approved_at IS NULL)));
CREATE TRIGGER review_template BEFORE INSERT ON design_release
 WHEN EXISTS(SELECT 1 FROM design d JOIN template_review t USING(category_code)
 WHERE d.id=NEW.design_id AND t.approved_by IS NULL)
 BEGIN SELECT RAISE(ABORT,'Engineering must approve the template first'); END;
PRAGMA user_version=4;
