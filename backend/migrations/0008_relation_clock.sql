CREATE TABLE relation_clock (
    id INTEGER PRIMARY KEY CHECK (id=1),
    evaluation_month INTEGER NOT NULL,
    policy_digest TEXT NOT NULL
) STRICT;
