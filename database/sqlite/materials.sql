-- v8. Published reference grades remain distinct from GS seal_compound specifications.
CREATE TABLE material_grade(
 id TEXT PRIMARY KEY NOT NULL, maker TEXT NOT NULL, family TEXT NOT NULL, grade TEXT NOT NULL,
 scope TEXT NOT NULL, temp_min REAL NOT NULL, temp_max REAL NOT NULL,
 transient_min REAL, transient_max REAL, temp_note TEXT NOT NULL, source_url TEXT NOT NULL,
 UNIQUE(maker,grade,scope), CHECK(temp_min<temp_max),
 CHECK(transient_min<=temp_min),CHECK(transient_max>=temp_max)
) STRICT;
CREATE TABLE grade_hardness(
 grade_id TEXT REFERENCES material_grade,scale TEXT CHECK(scale IN ('Shore A','Shore D','Shore unspecified','IRHD')),
 nominal REAL NOT NULL CHECK(nominal BETWEEN 0 AND 100), tolerance REAL CHECK(tolerance>=0),
 method TEXT,source_url TEXT NOT NULL,PRIMARY KEY(grade_id,scale),
 CHECK(nominal-tolerance>=0 AND nominal+tolerance<=100)
) STRICT, WITHOUT ROWID;
CREATE TABLE seal_fluid(id TEXT PRIMARY KEY NOT NULL,name TEXT NOT NULL UNIQUE) STRICT;
CREATE TABLE grade_fluid(
 grade_id TEXT REFERENCES material_grade,fluid_id TEXT REFERENCES seal_fluid,
 rating TEXT NOT NULL CHECK(rating IN ('limit','resistant','conditional','excluded','trial','immersion')),
 max_c REAL,exposure_c REAL,hours REAL CHECK(hours>0),volume_change_pct REAL,
 hardness_delta_a REAL,note TEXT NOT NULL,source_url TEXT NOT NULL,
 PRIMARY KEY(grade_id,fluid_id),
 CHECK((rating='limit')=(max_c IS NOT NULL)),
 CHECK((rating='immersion')=(hours IS NOT NULL)),
 CHECK((hours IS NULL)=(exposure_c IS NULL)),
 CHECK(hours IS NOT NULL OR (volume_change_pct IS NULL AND hardness_delta_a IS NULL))
) STRICT, WITHOUT ROWID;
CREATE VIEW material_screen AS
 SELECT m.id grade_id,m.grade,m.family,m.maker,m.scope,f.id fluid_id,f.name fluid,
 coalesce(e.rating,'unknown') rating,m.temp_min,m.temp_max,e.max_c fluid_max,
 CASE WHEN e.rating='limit' THEN min(m.temp_max,e.max_c) END screen_max,
 e.exposure_c,e.hours,e.volume_change_pct,e.hardness_delta_a,e.note,e.source_url
 FROM material_grade m CROSS JOIN seal_fluid f LEFT JOIN grade_fluid e
 ON e.grade_id=m.id AND e.fluid_id=f.id;

-- A factory declaration never modifies a GS requirement or a published reference.
CREATE TABLE factory_formula(
 id INTEGER PRIMARY KEY, factory_id INTEGER NOT NULL REFERENCES factory,
 local_code TEXT NOT NULL CHECK(trim(local_code)<>''), version TEXT NOT NULL CHECK(trim(version)<>''),
 family TEXT NOT NULL CHECK(trim(family)<>''), grade TEXT NOT NULL CHECK(trim(grade)<>''),
 reference_grade TEXT REFERENCES material_grade,
 hardness REAL NOT NULL,scale TEXT NOT NULL CHECK(scale IN ('Shore A','Shore D','IRHD')),
 lower_limit REAL NOT NULL,upper_limit REAL NOT NULL,method TEXT NOT NULL CHECK(trim(method)<>''),
 temp_min REAL NOT NULL,temp_max REAL NOT NULL, transient_max REAL,
 cure_system TEXT, disclosure TEXT NOT NULL CHECK(disclosure IN ('proprietary','documented')),
 declaration_id INTEGER NOT NULL REFERENCES revision,recipe_revision INTEGER REFERENCES revision,
 UNIQUE(factory_id,local_code,version),
 CHECK(lower_limit>=0 AND hardness BETWEEN lower_limit AND upper_limit AND upper_limit<=100),
 CHECK(temp_min<temp_max AND (transient_max IS NULL OR transient_max>=temp_max)),
 CHECK((disclosure='documented')=(recipe_revision IS NOT NULL))
) STRICT;
CREATE TABLE formula_test(
 id INTEGER PRIMARY KEY,formula_id INTEGER NOT NULL REFERENCES factory_formula,
 lot TEXT NOT NULL CHECK(trim(lot)<>''),fluid_id TEXT NOT NULL REFERENCES seal_fluid,
 exact_fluid TEXT NOT NULL CHECK(trim(exact_fluid)<>''),test_method TEXT NOT NULL CHECK(trim(test_method)<>''),
 exposure_c REAL NOT NULL,hours REAL NOT NULL CHECK(hours>0),
 initial_hardness REAL NOT NULL CHECK(initial_hardness BETWEEN 0 AND 100),
 final_hardness REAL NOT NULL CHECK(final_hardness BETWEEN 0 AND 100),
 volume_change_pct REAL NOT NULL CHECK(volume_change_pct>=-100),
 report_id INTEGER NOT NULL REFERENCES revision
) STRICT;
CREATE TABLE formula_review(
 id INTEGER PRIMARY KEY,test_id INTEGER NOT NULL REFERENCES formula_test,
 design_id INTEGER NOT NULL REFERENCES design_release,sourcing_id INTEGER NOT NULL REFERENCES sourcing,
 min_c REAL NOT NULL,max_c REAL NOT NULL CHECK(max_c>=min_c),
 decision TEXT NOT NULL CHECK(decision IN ('approve','reject','withdraw')),
 reviewer TEXT NOT NULL CHECK(trim(reviewer)<>''),basis TEXT NOT NULL CHECK(trim(basis)<>''),
 reviewed_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP
) STRICT;
CREATE VIEW formula_assessment AS
 SELECT t.id test_id,f.id formula_id,f.factory_id,s.id sourcing_id,d.id design_id,
 t.exact_fluid,t.lot,t.final_hardness-t.initial_hardness hardness_change,t.volume_change_pct,
 f.temp_min,f.temp_max,sp.lip_compound,
 (s.status='qualified' AND pl.status='confirmed' AND decl.status='released' AND rep.status='released'
 AND (f.recipe_revision IS NULL OR recipe.status='released')
 AND c.family=f.family AND t.initial_hardness BETWEEN f.lower_limit AND f.upper_limit
 AND trim(t.exact_fluid)=trim(sp.fluid)
 AND (c.scale IS NULL OR (c.scale=f.scale AND c.hardness BETWEEN f.lower_limit AND f.upper_limit))
 AND NOT EXISTS(SELECT 1 FROM seal_issues i WHERE i.design_id=d.id)) eligible
 FROM formula_test t JOIN factory_formula f ON f.id=t.formula_id
 JOIN revision decl ON decl.id=f.declaration_id JOIN revision rep ON rep.id=t.report_id
 LEFT JOIN revision recipe ON recipe.id=f.recipe_revision
 JOIN sourcing s ON s.factory_id=f.factory_id JOIN product_link pl ON pl.article_id=s.article_id
 JOIN design d ON d.product_id=pl.product_id JOIN design_release dr ON dr.design_id=d.id
 JOIN seal_spec sp ON sp.design_id=d.id JOIN seal_compound c ON c.code=sp.lip_compound;
CREATE TRIGGER check_formula_review BEFORE INSERT ON formula_review WHEN NEW.decision='approve'
 AND NOT EXISTS(SELECT 1 FROM formula_assessment a WHERE a.test_id=NEW.test_id
 AND a.sourcing_id=NEW.sourcing_id AND a.design_id=NEW.design_id AND a.eligible=1
 AND NEW.min_c>=a.temp_min AND NEW.max_c<=a.temp_max)
 BEGIN SELECT RAISE(ABORT,'Check site, design, released evidence, hardness and temperature'); END;
CREATE VIEW qualified_formula AS
 SELECT r.*,a.formula_id,a.exact_fluid,a.lot,a.lip_compound FROM formula_review r
 JOIN formula_assessment a USING(test_id,design_id,sourcing_id)
 WHERE r.decision='approve' AND a.eligible=1 AND r.id=(SELECT max(x.id) FROM formula_review x
 WHERE x.test_id=r.test_id AND x.design_id=r.design_id AND x.sourcing_id=r.sourcing_id);
CREATE TABLE quote_formula(
 quote_id INTEGER PRIMARY KEY REFERENCES quotation,review_id INTEGER NOT NULL REFERENCES formula_review
) STRICT;
CREATE TRIGGER check_quote_formula BEFORE INSERT ON quote_formula
 WHEN NOT EXISTS(SELECT 1 FROM quotation q JOIN qualified_formula r USING(sourcing_id,design_id)
 WHERE q.id=NEW.quote_id AND r.id=NEW.review_id)
 BEGIN SELECT RAISE(ABORT,'No matching current formulation approval'); END;
CREATE VIEW quote_formula_status AS SELECT qf.*,r.id IS NOT NULL AS current_approval
 FROM quote_formula qf JOIN quotation q ON q.id=qf.quote_id LEFT JOIN qualified_formula r
 ON r.id=qf.review_id AND r.sourcing_id=q.sourcing_id AND r.design_id=q.design_id;
CREATE TRIGGER freeze_formula_evidence BEFORE UPDATE OF uri,sha256,version,document_id ON revision
 WHEN EXISTS(SELECT 1 FROM factory_formula WHERE declaration_id=OLD.id OR recipe_revision=OLD.id)
 OR EXISTS(SELECT 1 FROM formula_test WHERE report_id=OLD.id)
 BEGIN SELECT RAISE(ABORT,'Create a new evidence revision'); END;
CREATE TRIGGER freeze_review_source BEFORE UPDATE OF article_id,item_id,factory_id ON sourcing
 WHEN EXISTS(SELECT 1 FROM formula_review WHERE sourcing_id=OLD.id)
 BEGIN SELECT RAISE(ABORT,'Preserve the reviewed sourcing option'); END;
PRAGMA user_version=8;
