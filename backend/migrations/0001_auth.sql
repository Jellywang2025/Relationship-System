CREATE TABLE admin (
    id INTEGER PRIMARY KEY CHECK (id = 1),
    username TEXT NOT NULL CHECK (length(username) BETWEEN 1 AND 128),
    password_hash TEXT NOT NULL,
    login_failures INTEGER NOT NULL DEFAULT 0 CHECK (login_failures BETWEEN 0 AND 5),
    locked_until REAL NOT NULL DEFAULT 0
) STRICT;

CREATE TABLE sessions (
    token_hash TEXT PRIMARY KEY,
    admin_id INTEGER NOT NULL REFERENCES admin(id) ON DELETE CASCADE,
    expires_at REAL NOT NULL
) STRICT;

CREATE INDEX sessions_expires_at ON sessions(expires_at);
