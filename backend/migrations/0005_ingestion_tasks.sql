CREATE TABLE ingestion_tasks (
    id TEXT PRIMARY KEY,
    batch_id TEXT,
    input_name TEXT,
    display_name TEXT,
    input_hint TEXT,
    input_url TEXT,
    target_official_id TEXT REFERENCES officials(id) ON DELETE SET NULL,
    source_doc_id TEXT REFERENCES source_documents(id) ON DELETE RESTRICT,
    status TEXT NOT NULL CHECK (status IN (
        'queued','fetching','disambiguation_required','extracting','pending_review',
        'manual_paste_required','failed','committed','skipped'
    )),
    candidates_json TEXT NOT NULL DEFAULT '[]',
    draft_json TEXT,
    paste_url TEXT,
    error_message TEXT,
    official_id TEXT REFERENCES officials(id) ON DELETE SET NULL,
    commit_signature TEXT,
    revision INTEGER NOT NULL DEFAULT 0,
    created_at TEXT NOT NULL,
    updated_at TEXT NOT NULL
) STRICT;
CREATE INDEX ingestion_ready ON ingestion_tasks(created_at) WHERE status IN ('queued','fetching','extracting');
CREATE INDEX ingestion_batch ON ingestion_tasks(batch_id, created_at);
