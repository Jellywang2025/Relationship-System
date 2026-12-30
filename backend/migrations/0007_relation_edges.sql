ALTER TABLE tenures ADD COLUMN group_split INTEGER NOT NULL DEFAULT 0 CHECK (group_split IN (0,1));

CREATE TABLE relation_edges (
    official_a_id TEXT NOT NULL REFERENCES officials(id) ON DELETE CASCADE,
    official_b_id TEXT NOT NULL REFERENCES officials(id) ON DELETE CASCADE,
    tier INTEGER NOT NULL CHECK (tier BETWEEN 1 AND 3),
    composite_score REAL NOT NULL CHECK (composite_score BETWEEN 0 AND 100),
    evidence_json TEXT NOT NULL,
    CHECK (official_a_id < official_b_id),
    PRIMARY KEY (official_a_id, official_b_id)
) STRICT;
CREATE INDEX relation_edges_b ON relation_edges(official_b_id);
