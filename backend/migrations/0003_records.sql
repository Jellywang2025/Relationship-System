CREATE TABLE org_nodes (
    id TEXT PRIMARY KEY,
    parent_id TEXT REFERENCES org_nodes(id) ON DELETE RESTRICT,
    name TEXT NOT NULL,
    node_type TEXT NOT NULL CHECK (node_type IN ('region','org','leadership_body','school','soe_or_other')),
    region_id TEXT REFERENCES org_nodes(id) ON DELETE RESTRICT,
    region_level TEXT CHECK (region_level IN ('country','province','city','county')),
    admin_level INTEGER NOT NULL CHECK (admin_level BETWEEN 0 AND 11),
    org_category TEXT NOT NULL,
    lineage_group_id TEXT
) STRICT;
CREATE INDEX org_parent ON org_nodes(parent_id);
CREATE INDEX org_region ON org_nodes(region_id);
CREATE INDEX org_lineage ON org_nodes(lineage_group_id);

CREATE TABLE org_aliases (
    id TEXT PRIMARY KEY,
    alias_name TEXT NOT NULL UNIQUE,
    org_node_id TEXT NOT NULL REFERENCES org_nodes(id) ON DELETE CASCADE,
    created_by TEXT NOT NULL CHECK (created_by IN ('system','user_confirmed'))
) STRICT;
CREATE INDEX org_alias_node ON org_aliases(org_node_id);

CREATE TABLE officials (
    id TEXT PRIMARY KEY,
    name TEXT NOT NULL,
    name_pinyin TEXT NOT NULL DEFAULT '',
    aliases_json TEXT NOT NULL DEFAULT '[]',
    gender TEXT,
    birth_ym INTEGER,
    birth_precision TEXT NOT NULL,
    ethnicity TEXT,
    hometown_region_id TEXT REFERENCES org_nodes(id) ON DELETE RESTRICT,
    education_json TEXT NOT NULL DEFAULT '[]',
    current_status TEXT NOT NULL,
    highest_rank_level INTEGER NOT NULL DEFAULT 0 CHECK (highest_rank_level BETWEEN 0 AND 11),
    current_title TEXT,
    created_at TEXT NOT NULL,
    updated_at TEXT NOT NULL
) STRICT;
CREATE INDEX official_hometown ON officials(hometown_region_id);

CREATE TABLE source_documents (
    id TEXT PRIMARY KEY,
    official_id TEXT REFERENCES officials(id) ON DELETE SET NULL,
    source_type TEXT NOT NULL CHECK (source_type IN ('wikipedia','baidu_baike','manual_paste','file_upload')),
    source_url TEXT,
    external_id TEXT,
    raw_text TEXT NOT NULL,
    source_note TEXT,
    fetched_at TEXT NOT NULL
) STRICT;
CREATE INDEX source_official ON source_documents(official_id, fetched_at DESC);

CREATE TABLE tenure_groups (
    id TEXT PRIMARY KEY,
    official_id TEXT NOT NULL REFERENCES officials(id) ON DELETE CASCADE,
    label TEXT,
    is_manual INTEGER NOT NULL DEFAULT 0 CHECK (is_manual IN (0,1)),
    rank_override INTEGER CHECK (rank_override BETWEEN 0 AND 11),
    start_ym INTEGER,
    end_ym INTEGER,
    is_current INTEGER NOT NULL DEFAULT 0 CHECK (is_current IN (0,1)),
    max_rank_level INTEGER NOT NULL DEFAULT 0 CHECK (max_rank_level BETWEEN 0 AND 11),
    primary_region_id TEXT REFERENCES org_nodes(id) ON DELETE RESTRICT
) STRICT;
CREATE INDEX group_official ON tenure_groups(official_id);

CREATE TABLE tenures (
    id TEXT PRIMARY KEY,
    official_id TEXT NOT NULL REFERENCES officials(id) ON DELETE CASCADE,
    tenure_group_id TEXT REFERENCES tenure_groups(id) ON DELETE SET NULL,
    record_kind TEXT NOT NULL CHECK (record_kind IN ('employment','education','training')),
    start_ym INTEGER,
    end_ym INTEGER,
    raw_start_ym INTEGER,
    raw_end_ym INTEGER,
    date_precision TEXT NOT NULL,
    start_precision TEXT NOT NULL,
    end_precision TEXT NOT NULL,
    is_current INTEGER NOT NULL CHECK (is_current IN (0,1)),
    raw_date_text TEXT,
    raw_org_name TEXT,
    org_node_id TEXT REFERENCES org_nodes(id) ON DELETE RESTRICT,
    title TEXT NOT NULL,
    rank_level INTEGER NOT NULL CHECK (rank_level BETWEEN 0 AND 11),
    role_type TEXT NOT NULL,
    explicit_principal_name TEXT,
    is_concurrent INTEGER NOT NULL CHECK (is_concurrent IN (0,1)),
    is_acting INTEGER NOT NULL CHECK (is_acting IN (0,1)),
    source_quote TEXT,
    source_doc_id TEXT REFERENCES source_documents(id) ON DELETE RESTRICT,
    is_manually_edited INTEGER NOT NULL DEFAULT 0 CHECK (is_manually_edited IN (0,1))
) STRICT;
CREATE INDEX tenure_official ON tenures(official_id, start_ym DESC);
CREATE INDEX tenure_org_time ON tenures(org_node_id, record_kind, start_ym, end_ym);
CREATE INDEX tenure_group ON tenures(tenure_group_id);
