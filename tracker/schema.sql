CREATE TABLE IF NOT EXISTS trial (
    nct_id TEXT PRIMARY KEY,
    acronym TEXT, title TEXT, sponsor TEXT, status TEXT,
    study_type TEXT, condition TEXT, enrollment INTEGER,
    completion_date TEXT, source_url TEXT
);
CREATE TABLE IF NOT EXISTS study_site (
    site_id INTEGER PRIMARY KEY,
    nct_id TEXT NOT NULL REFERENCES trial(nct_id),
    ordinal INTEGER NOT NULL,
    facility TEXT, city TEXT, state TEXT, country TEXT NOT NULL,
    UNIQUE(nct_id, ordinal)
);
CREATE TABLE IF NOT EXISTS registered_outcome (
    outcome_id INTEGER PRIMARY KEY,
    nct_id TEXT NOT NULL REFERENCES trial(nct_id),
    category TEXT NOT NULL, measure TEXT NOT NULL, time_frame TEXT,
    UNIQUE(nct_id, category, measure, time_frame)
);
CREATE TABLE IF NOT EXISTS publication (
    pmid TEXT PRIMARY KEY,
    title TEXT NOT NULL, year INTEGER, doi TEXT, pmcid TEXT
);
CREATE TABLE IF NOT EXISTS trial_publication (
    link_id INTEGER PRIMARY KEY,
    nct_id TEXT NOT NULL REFERENCES trial(nct_id),
    pmid TEXT NOT NULL REFERENCES publication(pmid),
    discovery_sources TEXT NOT NULL,
    proposed_role TEXT, reason TEXT NOT NULL, rule_version TEXT NOT NULL,
    llm_suggestion TEXT, text_available TEXT NOT NULL,
    UNIQUE(nct_id, pmid)
);
CREATE TABLE IF NOT EXISTS evidence (
    evidence_id INTEGER PRIMARY KEY,
    link_id INTEGER NOT NULL REFERENCES trial_publication(link_id),
    kind TEXT NOT NULL, source_url TEXT NOT NULL, section TEXT NOT NULL,
    locator TEXT NOT NULL, excerpt TEXT NOT NULL,
    source_format TEXT NOT NULL,
    is_current INTEGER NOT NULL DEFAULT 1,
    retrieved_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,
    UNIQUE(link_id, kind, source_url, section, locator, excerpt)
);
CREATE TABLE IF NOT EXISTS review_event (
    review_id INTEGER PRIMARY KEY,
    link_id INTEGER NOT NULL REFERENCES trial_publication(link_id),
    decision TEXT NOT NULL CHECK(decision IN ('verify','defer','exclude')),
    role TEXT, reviewer TEXT NOT NULL, reason TEXT NOT NULL,
    evidence_ids TEXT NOT NULL, created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP
);
CREATE INDEX IF NOT EXISTS review_event_link ON review_event(link_id, review_id);
CREATE TABLE IF NOT EXISTS source_run (
    run_id INTEGER PRIMARY KEY,
    nct_id TEXT NOT NULL REFERENCES trial(nct_id),
    provider TEXT NOT NULL, status TEXT NOT NULL, details TEXT NOT NULL,
    retrieved_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP
);
