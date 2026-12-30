CREATE TABLE official_research (
    official_id TEXT PRIMARY KEY REFERENCES officials(id) ON DELETE CASCADE,
    family_notes TEXT,
    business_notes TEXT,
    tags_json TEXT NOT NULL DEFAULT '[]',
    topics_json TEXT NOT NULL DEFAULT '[]'
) STRICT;

CREATE TABLE research_notes (
    id TEXT PRIMARY KEY,
    official_id TEXT NOT NULL REFERENCES officials(id) ON DELETE CASCADE,
    content_md TEXT NOT NULL,
    created_at TEXT NOT NULL,
    updated_at TEXT NOT NULL
) STRICT;
CREATE INDEX note_official ON research_notes(official_id, created_at DESC);

CREATE TABLE manual_relations (
    id TEXT PRIMARY KEY,
    official_a_id TEXT NOT NULL REFERENCES officials(id) ON DELETE CASCADE,
    official_b_id TEXT NOT NULL REFERENCES officials(id) ON DELETE CASCADE,
    relation_type TEXT NOT NULL,
    direction TEXT NOT NULL CHECK (direction IN ('a_to_b','b_to_a','undirected')),
    status TEXT NOT NULL CHECK (status IN ('confirmed','high_suspect','to_verify','excluded')),
    note TEXT,
    updated_at TEXT NOT NULL,
    CHECK (official_a_id < official_b_id),
    UNIQUE (official_a_id, official_b_id, relation_type)
) STRICT;
CREATE INDEX manual_relation_b ON manual_relations(official_b_id);
