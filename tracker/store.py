import json
import os
import shutil
import sqlite3
from contextlib import contextmanager
from pathlib import Path
from tempfile import TemporaryDirectory

from tracker.rules import ROLES

TABLES = ("trial", "study_site", "registered_outcome", "publication",
          "trial_publication", "evidence", "review_event", "source_run")
ROOT = Path(__file__).resolve().parents[1]
LOCAL_DB_PATH = ROOT / "data" / "evidence.sqlite3"
PRELOADED_DB_PATH = ROOT / "data" / "preloaded.sqlite3"
DB_PATH = Path(os.environ.get("EVIDENCE_DB", LOCAL_DB_PATH))


def install_snapshot(path):
    """Publish a complete writable copy without replacing a database created by another session."""
    with TemporaryDirectory(dir=path.parent) as directory:
        copy = Path(directory) / path.name
        shutil.copyfile(PRELOADED_DB_PATH, copy)
        try:
            # Linking the completed copy publishes it atomically. Removing the temporary
            # name leaves the writable database separate from the bundled snapshot.
            os.link(copy, path)
        except FileExistsError:
            pass


@contextmanager
def database(path=None):
    path = Path(DB_PATH if path is None else path)
    path.parent.mkdir(parents=True, exist_ok=True)
    if path == LOCAL_DB_PATH and not path.exists() and PRELOADED_DB_PATH.is_file():
        install_snapshot(path)
    conn = sqlite3.connect(path, timeout=10)
    conn.row_factory = sqlite3.Row
    try:
        conn.execute("PRAGMA foreign_keys = ON")
        with conn:
            yield conn
    finally:
        conn.close()


def initialize(conn):
    conn.executescript(Path(__file__).with_name("schema.sql").read_text(encoding="utf-8"))
    if not any(column["name"] == "is_current" for column in conn.execute("PRAGMA table_info(evidence)")):
        conn.execute("ALTER TABLE evidence ADD COLUMN is_current INTEGER NOT NULL DEFAULT 1")


def rows(conn, sql, params=()):
    return [dict(row) for row in conn.execute(sql, params)]


def store_trial(conn, trial, sites, outcomes):
    fields = ("nct_id", "acronym", "title", "sponsor", "status", "study_type",
              "condition", "enrollment", "completion_date", "source_url")
    conn.execute(f"""
        INSERT INTO trial ({", ".join(fields)}) VALUES ({", ".join("?" for _ in fields)})
        ON CONFLICT(nct_id) DO UPDATE SET
        {", ".join(f"{name} = excluded.{name}" for name in fields[1:])}
        """, tuple(trial.get(key) for key in fields))
    nct = trial["nct_id"]
    conn.execute("DELETE FROM study_site WHERE nct_id = ?", (nct,))
    conn.executemany("""
        INSERT INTO study_site(nct_id, ordinal, facility, city, state, country)
        VALUES (?, ?, ?, ?, ?, ?)
        """, [(nct, i, s.get("facility"), s.get("city"), s.get("state"), s["country"])
              for i, s in enumerate(sites, 1)])
    conn.execute("DELETE FROM registered_outcome WHERE nct_id = ?", (nct,))
    conn.executemany("""
        INSERT OR IGNORE INTO registered_outcome(nct_id, category, measure, time_frame)
        VALUES (?, ?, ?, ?)
        """, [(nct, o["category"], o["measure"], o.get("time_frame") or "") for o in outcomes])


def store_link(conn, nct, paper, origins, proposal, passages, assistant=None):
    pmid = paper["pmid"]
    conn.execute("""
        INSERT INTO publication(pmid, title, year, doi, pmcid) VALUES (?, ?, ?, ?, ?)
        ON CONFLICT(pmid) DO UPDATE SET title = excluded.title, year = excluded.year,
        doi = COALESCE(excluded.doi, publication.doi),
        pmcid = COALESCE(excluded.pmcid, publication.pmcid)
        """, (pmid, paper["title"], paper.get("year"), paper.get("doi"), paper.get("pmcid")))
    old = conn.execute("""
        SELECT discovery_sources FROM trial_publication WHERE nct_id = ? AND pmid = ?
        """, (nct, pmid)).fetchone()
    origins = set(origins) | (set(json.loads(old[0])) if old else set())
    conn.execute("""
        INSERT INTO trial_publication(nct_id, pmid, discovery_sources, proposed_role,
            reason, rule_version, llm_suggestion, text_available)
        VALUES (?, ?, ?, ?, ?, ?, ?, ?)
        ON CONFLICT(nct_id, pmid) DO UPDATE SET discovery_sources = excluded.discovery_sources,
            proposed_role = excluded.proposed_role, reason = excluded.reason,
            rule_version = excluded.rule_version,
            llm_suggestion = excluded.llm_suggestion,
            text_available = excluded.text_available
        """, (nct, pmid, json.dumps(sorted(origins)), proposal.role, proposal.reason,
              proposal.version, json.dumps(assistant) if assistant else None, passages))
    link_id = conn.execute("SELECT link_id FROM trial_publication WHERE nct_id=? AND pmid=?",
                           (nct, pmid)).fetchone()[0]
    conn.execute("UPDATE evidence SET is_current = 0 WHERE link_id = ?", (link_id,))
    conn.executemany("""
        INSERT INTO evidence(link_id, kind, source_url, section, locator, excerpt, source_format)
        VALUES (?, ?, ?, ?, ?, ?, ?)
        ON CONFLICT(link_id, kind, source_url, section, locator, excerpt)
        DO UPDATE SET is_current = 1
        """, [(link_id, kind, p.url, p.section, p.locator, p.text, p.source_format)
              for kind, p in proposal.evidence])
    return link_id


def save_review(conn, link_id, decision, role, reviewer, reason, expected_id=None):
    if not reviewer.strip() or not reason.strip() or (decision == "verify" and role not in ROLES):
        raise ValueError("Enter a reviewer name and reason, and select a role to verify.")
    current = conn.execute("SELECT MAX(review_id) FROM review_event WHERE link_id=?",
                           (link_id,)).fetchone()[0]
    if current != expected_id:
        raise ValueError("Another review was saved. Reload this paper before reviewing it.")
    evidence_ids = [r["evidence_id"] for r in rows(
        conn, "SELECT evidence_id FROM evidence WHERE link_id=? AND is_current=1 ORDER BY evidence_id",
        (link_id,))]
    conn.execute("""
        INSERT INTO review_event(link_id, decision, role, reviewer, reason, evidence_ids)
        VALUES (?, ?, ?, ?, ?, ?)
        """, (link_id, decision, role if decision == "verify" else None,
              reviewer.strip(), reason.strip(), json.dumps(evidence_ids)))


def trial_links(conn, nct):
    return rows(conn, """
        SELECT l.*, p.title, p.year, p.pmcid, r.review_id, r.decision,
               r.role AS reviewed_role, r.reason AS review_reason
        FROM trial_publication l JOIN publication p USING (pmid)
        LEFT JOIN review_event r ON r.review_id = (
            SELECT MAX(review_id) FROM review_event WHERE link_id = l.link_id
        )
        WHERE l.nct_id = ? ORDER BY p.year, p.pmid
        """, (nct,))


def browse_table(conn, name):
    if name not in TABLES:
        raise ValueError("Unknown table")
    return rows(conn, f"SELECT * FROM {name} ORDER BY rowid LIMIT 500")
