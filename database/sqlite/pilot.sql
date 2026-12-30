INSERT INTO article(brand,code,category,order_row)
 SELECT 'GS',code,category,order_row FROM cat.article ORDER BY code;
INSERT INTO source SELECT id,origin,location,revision FROM cat.source;
INSERT INTO claim SELECT c.id,a.id,c.kind,c.relationship,c.qualifiers,c.label,c.value,c.search_key,0
 FROM cat.catalog_claim c JOIN article a ON a.code=c.gs_code AND a.brand='GS';
INSERT INTO claim SELECT c.id,a.id,c.kind,c.relationship,c.qualifiers,k.brand,k.number,k.search_key,1
 FROM cat.claim c JOIN article a ON a.code=c.gs_code JOIN cat.kit_oe_archive k ON k.claim_id=c.id
 WHERE NOT EXISTS(SELECT 1 FROM claim WHERE id=c.id) GROUP BY c.id;
INSERT INTO kit_archive SELECT claim_id,source_id,locator,raw,brand,number,search_key FROM cat.kit_oe_archive;
INSERT INTO evidence(claim_id,source_id,locator,raw) SELECT claim_id,source_id,locator,raw FROM cat.evidence;
INSERT INTO review SELECT id,claim_id,status,reviewer,note,reviewed_at FROM cat.review;
INSERT INTO match_basis SELECT claim_id,search_key,number,source_id,basis,active FROM cat.aftermarket_oe;
INSERT INTO assembly_pair SELECT p.id,c.id,x.facts,x.active FROM cat.assembly_pair x
 JOIN article p ON p.code=x.parent JOIN article c ON c.code=x.child;
INSERT INTO assembly_review SELECT x.id,p.id,c.id,x.status,x.numbers,x.reviewer,x.note,x.reviewed_at
 FROM cat.assembly_review x JOIN article p ON p.code=x.parent JOIN article c ON c.code=x.child;
INSERT INTO organization(name) VALUES ('YOUKEY'),('Linyi Tianyi');
INSERT INTO supplier_item(supplier_id,order_code)
 SELECT DISTINCT o.id,c.value FROM claim c JOIN organization o ON o.name=c.label WHERE c.kind='identifier';
INSERT INTO sourcing(article_id,item_id,identifier_claim)
 SELECT c.article_id,i.id,c.id FROM claim c JOIN organization o ON o.name=c.label
 JOIN supplier_item i ON i.supplier_id=o.id AND i.order_code=c.value WHERE c.kind='identifier';
INSERT INTO document(kind,document_number) SELECT 'photo',id FROM cat.photo;
INSERT INTO revision(document_id,version,uri,media_type,sha256)
 SELECT d.id,'1','catalog.sqlite3#photo/'||p.id,p.content_type,p.id
 FROM document d JOIN cat.photo p ON p.id=d.document_number;
INSERT INTO attachment(revision_id,article_id,source_id,locator,scope)
 SELECT r.id,a.id,p.source_id,p.locator,p.scope FROM cat.article_photo p
 JOIN article a ON a.code=p.gs_code JOIN revision r ON r.sha256=p.photo_id;
INSERT INTO attribute(name,value_type) SELECT DISTINCT label,'text' FROM claim WHERE kind='technical';
INSERT INTO specification(article_id,attribute_id,text_value,claim_id)
 SELECT c.article_id,t.id,c.value,c.id FROM claim c JOIN attribute t ON t.name=c.label WHERE c.kind='technical';
INSERT INTO source(origin,location,revision)
 SELECT source,'releases/combined/article_application.sqlite3',release FROM app.application_coverage;
CREATE TEMP TABLE links AS
 SELECT a.id article_id,'ABCP' provider,m.abcp_modification_id external_id
 FROM article a JOIN app.articles b ON b.part_brand=a.brand AND b.article=a.code
 JOIN app.article_modifications m ON m.article_id=b.article_id
 UNION ALL
 SELECT a.id,'AutoDoc',m.autodoc_modification_id FROM article a
 JOIN app.articles b ON b.part_brand=a.brand AND b.article=a.code
 JOIN app.article_autodoc_modifications m ON m.article_id=b.article_id;
CREATE TEMP TABLE variants AS
 SELECT 'ABCP' provider,id external_id,manufacturer make,model,modification variant,
 yearFrom raw_start,yearTo raw_end,motorCodes engine_codes,constructionType body,impulsionType drive,
 NULL gearbox,fuelType fuel,powerHP hp,round(cylinderCapacity*1000) cc FROM app.abcp_vehicles
 WHERE id IN (SELECT external_id FROM links WHERE provider='ABCP')
 UNION ALL
 SELECT 'AutoDoc',id,manufacturer,model,modification,production_from,production_to,
 engine_codes,body,drive,gearbox,fuel,hp,displacement_cc FROM app.autodoc_vehicles
 WHERE id IN (SELECT external_id FROM links WHERE provider='AutoDoc');
INSERT INTO vehicle(provider,external_id,make,model,variant,start_month,end_month,engine_codes,body,drive,gearbox,fuel,hp,cc)
 SELECT provider,external_id,make,model,variant,month_key(raw_start),
 CASE WHEN month_key(raw_end)<month_key(raw_start) THEN NULL ELSE month_key(raw_end) END,
 engine_codes,body,drive,gearbox,fuel,hp,cc FROM variants;
INSERT INTO vehicle_date_issue SELECT v.id,x.raw_start,x.raw_end FROM variants x
 JOIN vehicle v USING(provider,external_id) WHERE v.start_month IS NULL OR
 (nullif(x.raw_end,'') IS NOT NULL AND v.end_month IS NULL);
INSERT INTO fitment(article_id,vehicle_id,source_id)
 SELECT l.article_id,v.id,s.id FROM links l JOIN vehicle v USING(provider,external_id)
 JOIN source s ON s.origin=l.provider AND s.location='releases/combined/article_application.sqlite3';
INSERT INTO managed_brand VALUES('GS');
