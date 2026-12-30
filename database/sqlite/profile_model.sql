-- v7. Parameters describe reference figures, never a manufacturing specification.
CREATE TABLE profile_model(
 label TEXT NOT NULL,edition TEXT NOT NULL,rev INTEGER NOT NULL,
 base TEXT NOT NULL CHECK(base IN ('0','1','2','3','6','7','12')),
 backing TEXT CHECK(backing IN ('V1','V2','V3')),
 dust INTEGER CHECK(dust IN (0,1)),
 springs INTEGER CHECK(springs BETWEEN 0 AND 2),
 external_steel INTEGER CHECK(external_steel IN (0,1)),
 catalogue_page INTEGER NOT NULL,lip_form TEXT NOT NULL,section_kind TEXT NOT NULL,
 PRIMARY KEY(label,edition,rev),
 FOREIGN KEY(label,edition,rev) REFERENCES profile_reference(label,edition,rev),
 CHECK((base IN ('6','7'))=(backing IS NOT NULL)),
 CHECK(label=base||coalesce(backing,'')||CASE WHEN dust THEN 'P' ELSE '' END||
 CASE springs WHEN 1 THEN 'M' WHEN 2 THEN 'M2' ELSE '' END||
 CASE WHEN external_steel THEN 'A' ELSE '' END)
) STRICT;
CREATE VIEW active_profile AS
 SELECT l.*,m.base,m.backing,m.dust,m.springs,m.external_steel,m.catalogue_page,m.lip_form,m.section_kind
 FROM profile_library l JOIN profile_model m USING(label,edition,rev)
 WHERE m.rev=(SELECT max(x.rev) FROM profile_model x WHERE x.label=m.label AND x.edition=m.edition);
CREATE VIEW profile_backlog AS
 SELECT c.* FROM profile_coverage c WHERE NOT EXISTS(
 SELECT 1 FROM profile_model m WHERE m.label=c.label);
-- An explicit review is required before connecting any design to a reference.
CREATE TABLE seal_model_review(
 design_id INTEGER NOT NULL REFERENCES seal_spec(design_id),
 label TEXT NOT NULL,edition TEXT NOT NULL,rev INTEGER NOT NULL,
 reviewer TEXT NOT NULL CHECK(trim(reviewer)<>''),
 evidence TEXT NOT NULL CHECK(trim(evidence)<>''),
 reviewed_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,
 PRIMARY KEY(design_id,label,edition,rev),
 FOREIGN KEY(label,edition,rev) REFERENCES profile_model(label,edition,rev)
) STRICT;
CREATE VIEW reviewed_profile_materials AS
 SELECT r.label,r.edition,r.rev,r.design_id,s.profile_code,s.lip_compound,s.case_material,
 s.spring_material,r.reviewer,r.evidence FROM seal_model_review r
 JOIN seal_spec s USING(design_id) JOIN design_release USING(design_id);
PRAGMA user_version=7;
