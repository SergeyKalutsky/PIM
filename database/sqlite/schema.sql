PRAGMA foreign_keys=ON;
PRAGMA user_version=1;

CREATE TABLE article(
 id INTEGER PRIMARY KEY, brand TEXT NOT NULL, code TEXT NOT NULL,
 category TEXT NOT NULL, name TEXT, lifecycle TEXT NOT NULL DEFAULT 'draft',
 order_row INTEGER, UNIQUE(brand,code)
);
CREATE TABLE source(id INTEGER PRIMARY KEY, origin TEXT NOT NULL, location TEXT, revision TEXT);
-- A claim is an observation. Approval and source activity are separate.
CREATE TABLE claim(
 id INTEGER PRIMARY KEY, article_id INTEGER NOT NULL REFERENCES article,
 kind TEXT NOT NULL CHECK(kind IN ('oe','oe_text','aftermarket','application','technical','identifier')),
 relationship TEXT, qualifiers TEXT, label TEXT, value TEXT NOT NULL, search_key TEXT,
 audit_only INTEGER NOT NULL DEFAULT 0 CHECK(audit_only IN (0,1))
);
CREATE INDEX claim_number ON claim(search_key,kind,label);
CREATE INDEX claim_article ON claim(article_id,kind);
CREATE TABLE evidence(
 claim_id INTEGER NOT NULL REFERENCES claim, source_id INTEGER NOT NULL REFERENCES source,
 locator TEXT, raw TEXT, active INTEGER NOT NULL DEFAULT 1 CHECK(active IN (0,1))
);
CREATE INDEX evidence_claim ON evidence(claim_id);
CREATE TABLE review(
 id INTEGER PRIMARY KEY, claim_id INTEGER NOT NULL REFERENCES claim,
 status TEXT NOT NULL CHECK(status IN ('candidate','needs_review','confirmed','rejected')),
 reviewer TEXT NOT NULL, note TEXT, reviewed_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP
);
CREATE INDEX review_claim ON review(claim_id,id);
CREATE VIEW current_claim AS SELECT c.*,coalesce(r.status,'candidate') status,
 r.reviewer,r.note,r.reviewed_at FROM claim c LEFT JOIN review r
 ON r.id=(SELECT max(id) FROM review WHERE claim_id=c.id);
CREATE VIEW cross_reference AS SELECT a.brand,a.code,c.* FROM current_claim c
 JOIN article a ON a.id=c.article_id WHERE kind IN ('oe','aftermarket') AND audit_only=0;
CREATE TABLE kit_archive(
 claim_id INTEGER REFERENCES claim,source_id INTEGER REFERENCES source,
 locator TEXT,raw TEXT,brand TEXT,number TEXT,search_key TEXT
);
CREATE TABLE match_basis(
 claim_id INTEGER REFERENCES claim,search_key TEXT,number TEXT,source_id INTEGER REFERENCES source,
 basis TEXT,active INTEGER CHECK(active IN (0,1)), PRIMARY KEY(claim_id,search_key,source_id,basis)
);
CREATE TABLE assembly_pair(
 parent INTEGER REFERENCES article,child INTEGER REFERENCES article,facts TEXT,active INTEGER,
 PRIMARY KEY(parent,child),CHECK(parent<>child)
);
CREATE TABLE assembly_review(
 id INTEGER PRIMARY KEY,parent INTEGER,child INTEGER,status TEXT,linked_numbers TEXT,
 reviewer TEXT,note TEXT,reviewed_at TEXT,FOREIGN KEY(parent,child) REFERENCES assembly_pair
);

CREATE TABLE vehicle(
 id INTEGER PRIMARY KEY,provider TEXT NOT NULL,external_id TEXT NOT NULL,
 make TEXT NOT NULL,model TEXT NOT NULL,variant TEXT,start_month TEXT,end_month TEXT,
 engine_codes TEXT,body TEXT,drive TEXT,gearbox TEXT,fuel TEXT,hp INTEGER,cc INTEGER,
 UNIQUE(provider,external_id),CHECK(start_month IS NULL OR end_month IS NULL OR start_month<=end_month)
);
CREATE INDEX vehicle_lookup ON vehicle(make COLLATE NOCASE,model COLLATE NOCASE,start_month,end_month);
CREATE TABLE fitment(
 article_id INTEGER REFERENCES article,vehicle_id INTEGER REFERENCES vehicle,
 source_id INTEGER NOT NULL REFERENCES source,restrictions TEXT,
 PRIMARY KEY(article_id,vehicle_id,source_id)
);
CREATE INDEX by_car ON fitment(vehicle_id,article_id);
CREATE VIEW car_search AS SELECT v.*,a.brand,a.code,a.category,f.restrictions,f.source_id
 FROM vehicle v JOIN fitment f ON f.vehicle_id=v.id JOIN article a ON a.id=f.article_id;

-- A trading company may supply several plants' products.
CREATE TABLE organization(id INTEGER PRIMARY KEY,name TEXT NOT NULL UNIQUE,legal_name TEXT,country TEXT);
CREATE TABLE factory(
 id INTEGER PRIMARY KEY,operator_id INTEGER NOT NULL REFERENCES organization,
 site TEXT NOT NULL,address TEXT,country TEXT,quality_notes TEXT,UNIQUE(operator_id,site)
);
CREATE TABLE supplier_item(
 id INTEGER PRIMARY KEY,supplier_id INTEGER NOT NULL REFERENCES organization,
 order_code TEXT NOT NULL,description TEXT,UNIQUE(supplier_id,order_code)
);
CREATE TABLE sourcing(
 id INTEGER PRIMARY KEY,article_id INTEGER NOT NULL REFERENCES article,
 item_id INTEGER NOT NULL REFERENCES supplier_item,factory_id INTEGER REFERENCES factory,
 identifier_claim INTEGER REFERENCES claim,manufacturer_code TEXT,
 status TEXT NOT NULL DEFAULT 'unverified' CHECK(status IN ('unverified','qualified','blocked')),
 UNIQUE(article_id,item_id,factory_id),UNIQUE(id,article_id)
);
CREATE UNIQUE INDEX unknown_plant ON sourcing(article_id,item_id) WHERE factory_id IS NULL;
CREATE TABLE document(
 id INTEGER PRIMARY KEY,kind TEXT NOT NULL,document_number TEXT NOT NULL,
 title TEXT,owner_id INTEGER REFERENCES organization,UNIQUE(owner_id,document_number)
);
CREATE TABLE revision(
 id INTEGER PRIMARY KEY,document_id INTEGER NOT NULL REFERENCES document,
 version TEXT NOT NULL,uri TEXT NOT NULL,media_type TEXT,sha256 TEXT,source_id INTEGER REFERENCES source,
 status TEXT NOT NULL DEFAULT 'draft' CHECK(status IN ('draft','released','obsolete')),
 approved_by TEXT,approved_at TEXT,UNIQUE(document_id,version),
 CHECK(status<>'released' OR (approved_by IS NOT NULL AND approved_at IS NOT NULL))
);
CREATE TABLE attachment(
 id INTEGER PRIMARY KEY,revision_id INTEGER NOT NULL REFERENCES revision,
 article_id INTEGER REFERENCES article,sourcing_id INTEGER REFERENCES sourcing,
 factory_id INTEGER REFERENCES factory,source_id INTEGER REFERENCES source,locator TEXT,scope TEXT,
 CHECK((article_id IS NOT NULL)+(sourcing_id IS NOT NULL)+(factory_id IS NOT NULL)=1)
);
CREATE INDEX article_files ON attachment(article_id);
CREATE TABLE attribute(
 id INTEGER PRIMARY KEY,name TEXT NOT NULL UNIQUE,unit TEXT,
 value_type TEXT NOT NULL CHECK(value_type IN ('text','number'))
);
CREATE TABLE specification(
 id INTEGER PRIMARY KEY,article_id INTEGER NOT NULL REFERENCES article,
 sourcing_id INTEGER REFERENCES sourcing,attribute_id INTEGER NOT NULL REFERENCES attribute,
 text_value TEXT,numeric_value REAL,lower_limit REAL,upper_limit REAL,
 revision_id INTEGER REFERENCES revision,claim_id INTEGER REFERENCES claim,
 FOREIGN KEY(sourcing_id,article_id) REFERENCES sourcing(id,article_id),
 CHECK((text_value IS NULL)<>(numeric_value IS NULL)),
 CHECK(lower_limit IS NULL OR lower_limit<=numeric_value),
 CHECK(upper_limit IS NULL OR numeric_value<=upper_limit)
);
CREATE TABLE quotation(
 id INTEGER PRIMARY KEY,sourcing_id INTEGER NOT NULL REFERENCES sourcing,
 reference TEXT NOT NULL,quoted_on TEXT NOT NULL,valid_until TEXT,
 currency TEXT NOT NULL CHECK(length(currency)=3),order_unit TEXT NOT NULL,
 min_qty INTEGER NOT NULL CHECK(min_qty>0),pack_multiple INTEGER NOT NULL CHECK(pack_multiple>0),
 lead_days INTEGER CHECK(lead_days>=0),incoterm TEXT,named_place TEXT,payment_terms TEXT,
 drawing_revision_id INTEGER REFERENCES revision,quote_file_id INTEGER REFERENCES revision,
 CHECK(valid_until IS NULL OR valid_until>=quoted_on)
);
CREATE TABLE price_break(
 quote_id INTEGER REFERENCES quotation,from_qty INTEGER NOT NULL CHECK(from_qty>0),
 unit_price_micros INTEGER NOT NULL CHECK(unit_price_micros>=0),PRIMARY KEY(quote_id,from_qty)
) STRICT;
CREATE TABLE vehicle_date_issue(
 vehicle_id INTEGER PRIMARY KEY REFERENCES vehicle,raw_start TEXT,raw_end TEXT
);
CREATE VIEW dated_fitment AS SELECT * FROM car_search c WHERE start_month IS NOT NULL
 AND NOT EXISTS(SELECT 1 FROM vehicle_date_issue d WHERE d.vehicle_id=c.id);

-- Version 2. Additive migration from the pilot.
CREATE TABLE managed_brand(brand TEXT PRIMARY KEY NOT NULL);
CREATE TABLE article_identity(
 article_id INTEGER PRIMARY KEY REFERENCES article,
 public_id TEXT NOT NULL UNIQUE DEFAULT (lower(hex(randomblob(16))))
);
INSERT INTO article_identity(article_id) SELECT id FROM article;
CREATE TRIGGER new_identity AFTER INSERT ON article BEGIN
 INSERT INTO article_identity(article_id) VALUES(NEW.id);
END;
CREATE TRIGGER stable_identity BEFORE UPDATE ON article_identity BEGIN
 SELECT RAISE(ABORT,'Article identity is permanent');
END;
CREATE TRIGGER keep_identity BEFORE DELETE ON article_identity BEGIN
 SELECT RAISE(ABORT,'Retire the article instead');
END;

-- Each system can create its own record independently of canonical registration.
CREATE TABLE source_article(
 id INTEGER PRIMARY KEY, system_name TEXT NOT NULL, external_id TEXT NOT NULL,
 reported_brand TEXT NOT NULL, reported_code TEXT NOT NULL, source_version TEXT,
 article_id INTEGER REFERENCES article, UNIQUE(system_name,external_id)
);
CREATE INDEX source_lookup ON source_article(reported_brand,reported_code);
CREATE INDEX source_links ON source_article(article_id);
CREATE TABLE identity_review(
 id INTEGER PRIMARY KEY,record_id INTEGER NOT NULL REFERENCES source_article,
 candidate_id INTEGER NOT NULL REFERENCES article,decision TEXT NOT NULL
 CHECK(decision IN ('link','reject','unlink')),reviewer TEXT NOT NULL,reason TEXT NOT NULL,
 decided_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP
);
CREATE TRIGGER apply_identity_review AFTER INSERT ON identity_review BEGIN
 SELECT CASE WHEN NEW.decision='link' AND EXISTS(
 SELECT 1 FROM source_article WHERE id=NEW.record_id AND article_id IS NOT NULL
 AND article_id<>NEW.candidate_id) THEN RAISE(ABORT,'Unlink previous mapping first') END;
 SELECT CASE WHEN NEW.decision='unlink' AND NOT EXISTS(
 SELECT 1 FROM source_article WHERE id=NEW.record_id AND article_id=NEW.candidate_id)
 THEN RAISE(ABORT,'Mapping does not exist') END;
 UPDATE source_article SET article_id=CASE WHEN NEW.decision='link' THEN NEW.candidate_id END
 WHERE id=NEW.record_id AND NEW.decision IN ('link','unlink');
END;
CREATE VIEW identity_queue AS
 SELECT s.id record_id,s.system_name,s.external_id,s.reported_brand,s.reported_code,a.id candidate_id
 FROM source_article s LEFT JOIN article a ON a.brand=s.reported_brand AND a.code=s.reported_code
 WHERE s.article_id IS NULL;

CREATE TABLE product(id INTEGER PRIMARY KEY,engineering_code TEXT NOT NULL UNIQUE,name TEXT NOT NULL);
CREATE TABLE product_link(
 article_id INTEGER NOT NULL REFERENCES article,product_id INTEGER NOT NULL REFERENCES product,
 status TEXT NOT NULL CHECK(status IN ('candidate','confirmed','rejected','former')),
 reviewer TEXT,reason TEXT,PRIMARY KEY(article_id,product_id),
 CHECK(status='candidate' OR (reviewer IS NOT NULL AND reason IS NOT NULL))
);
CREATE UNIQUE INDEX one_confirmed_product ON product_link(article_id) WHERE status='confirmed';
CREATE TABLE design(
 id INTEGER PRIMARY KEY,product_id INTEGER NOT NULL REFERENCES product,
 version TEXT NOT NULL,author TEXT NOT NULL,notes TEXT,UNIQUE(product_id,version)
);
CREATE TABLE requirement(
 design_id INTEGER NOT NULL REFERENCES design,attribute_id INTEGER NOT NULL REFERENCES attribute,
 text_value TEXT,target REAL,minimum REAL,maximum REAL,unit TEXT,method TEXT,
 PRIMARY KEY(design_id,attribute_id),
 CHECK((text_value IS NOT NULL AND target IS NULL AND minimum IS NULL AND maximum IS NULL AND unit IS NULL)
 OR (text_value IS NULL AND target IS NOT NULL AND unit IS NOT NULL)),
 CHECK(minimum<=target),CHECK(target<=maximum)
) STRICT;
CREATE TABLE design_file(
 design_id INTEGER NOT NULL REFERENCES design,revision_id INTEGER NOT NULL REFERENCES revision,
 PRIMARY KEY(design_id,revision_id)
);
CREATE TABLE design_release(
 design_id INTEGER PRIMARY KEY REFERENCES design,approved_by TEXT NOT NULL,
 approved_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP
);
CREATE TRIGGER validate_design BEFORE INSERT ON design_release BEGIN
 SELECT CASE WHEN EXISTS(SELECT 1 FROM design_file f JOIN revision r ON r.id=f.revision_id
 WHERE f.design_id=NEW.design_id AND r.status<>'released')
 THEN RAISE(ABORT,'Release the attached files first') END;
END;
CREATE TRIGGER no_release_edit BEFORE UPDATE ON design_release BEGIN SELECT RAISE(ABORT,'Released'); END;
CREATE TRIGGER no_release_delete BEFORE DELETE ON design_release BEGIN SELECT RAISE(ABORT,'Released'); END;
CREATE TRIGGER no_design_edit BEFORE UPDATE ON design WHEN OLD.id IN (SELECT design_id FROM design_release)
 BEGIN SELECT RAISE(ABORT,'Create a new design version'); END;
CREATE TRIGGER no_requirement_add BEFORE INSERT ON requirement WHEN NEW.design_id IN (SELECT design_id FROM design_release)
 BEGIN SELECT RAISE(ABORT,'Released'); END;
CREATE TRIGGER no_requirement_edit BEFORE UPDATE ON requirement WHEN EXISTS(
 SELECT 1 FROM design_release WHERE design_id IN (NEW.design_id,OLD.design_id))
 BEGIN SELECT RAISE(ABORT,'Released'); END;
CREATE TRIGGER no_requirement_delete BEFORE DELETE ON requirement WHEN OLD.design_id IN (SELECT design_id FROM design_release)
 BEGIN SELECT RAISE(ABORT,'Released'); END;
CREATE TRIGGER no_file_add BEFORE INSERT ON design_file WHEN NEW.design_id IN (SELECT design_id FROM design_release)
 BEGIN SELECT RAISE(ABORT,'Released'); END;
CREATE TRIGGER no_file_edit BEFORE UPDATE ON design_file WHEN EXISTS(
 SELECT 1 FROM design_release WHERE design_id IN (NEW.design_id,OLD.design_id))
 BEGIN SELECT RAISE(ABORT,'Released'); END;
CREATE TRIGGER no_file_delete BEFORE DELETE ON design_file WHEN OLD.design_id IN (SELECT design_id FROM design_release)
 BEGIN SELECT RAISE(ABORT,'Released'); END;
ALTER TABLE quotation ADD COLUMN design_id INTEGER REFERENCES design_release(design_id);
PRAGMA user_version=2;
