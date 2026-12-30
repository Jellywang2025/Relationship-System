ALTER TABLE source_documents ADD COLUMN content_sha256 TEXT;

CREATE TABLE ingestion_limits (
    id INTEGER PRIMARY KEY CHECK (id = 1),
    wiki_not_before REAL NOT NULL DEFAULT 0
) STRICT;
INSERT INTO ingestion_limits (id) VALUES (1);
