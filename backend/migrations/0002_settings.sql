CREATE TABLE settings (
    id INTEGER PRIMARY KEY CHECK (id = 1),
    key_check BLOB NOT NULL,
    llm_base_url TEXT NOT NULL,
    llm_model TEXT NOT NULL,
    llm_timeout_seconds INTEGER NOT NULL CHECK (llm_timeout_seconds BETWEEN 1 AND 120),
    llm_api_key BLOB,
    proxy_enabled INTEGER NOT NULL CHECK (proxy_enabled IN (0, 1)),
    proxy_url TEXT NOT NULL,
    proxy_username BLOB,
    proxy_password BLOB,
    extraction_prompt TEXT NOT NULL,
    rank_reference TEXT NOT NULL
) STRICT;
