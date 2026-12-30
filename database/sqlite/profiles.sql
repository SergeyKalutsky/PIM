-- Only source-label references. Never grant design approval from a title match.
CREATE TABLE profile_reference(
 label TEXT NOT NULL,edition TEXT NOT NULL,rev INTEGER NOT NULL CHECK(rev>0),
 source_url TEXT NOT NULL,printed_page INTEGER NOT NULL,drawing TEXT NOT NULL,
 feature TEXT NOT NULL,description TEXT NOT NULL,example_gs TEXT NOT NULL,
 asset TEXT NOT NULL UNIQUE,sha256 TEXT NOT NULL,PRIMARY KEY(label,edition,rev)
) STRICT;
CREATE VIEW profile_coverage AS
 SELECT profile_label label,count(*) total,sum(brand='GS') gs,
 sum(brand='GS' AND review_reason IS NOT NULL) gs_flagged,
 sum(brand='GS' AND od2_um IS NOT NULL) gs_split_diameter,
 sum(brand='GS' AND h2_um IS NOT NULL) gs_split_height
 FROM seal_catalogue GROUP BY profile_label;
CREATE VIEW profile_library AS SELECT r.*,c.total,c.gs,c.gs_flagged,c.gs_split_diameter,c.gs_split_height
 FROM profile_reference r JOIN profile_coverage c USING(label);
PRAGMA user_version=6;
