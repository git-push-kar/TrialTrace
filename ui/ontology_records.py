"""Load the saved rows and evidence behind a trial-scoped graph selection."""

import json
import re
from urllib.parse import urlencode

import streamlit as st

from tracker import sources, store
from tracker.rules import ROLES


TRIAL_ROWS = {
    "trial": "SELECT * FROM trial WHERE nct_id=?",
    "study_site": "SELECT * FROM study_site WHERE nct_id=? ORDER BY ordinal",
    "registered_outcome": "SELECT * FROM registered_outcome WHERE nct_id=? ORDER BY category, outcome_id",
    "source_run": "SELECT * FROM source_run WHERE nct_id=? ORDER BY run_id DESC",
    "publication": """SELECT p.*, l.link_id FROM publication p JOIN trial_publication l USING(pmid)
                      WHERE l.nct_id=? ORDER BY p.year DESC, p.pmid""",
    "trial_publication": """SELECT l.*, p.title FROM trial_publication l JOIN publication p USING(pmid)
                            WHERE l.nct_id=? ORDER BY p.year DESC, p.pmid""",
    "evidence": """SELECT e.*, l.pmid FROM evidence e JOIN trial_publication l USING(link_id)
                  WHERE l.nct_id=? AND e.is_current=1 ORDER BY e.link_id, e.evidence_id""",
    "review_event": """SELECT r.*, l.pmid FROM review_event r JOIN trial_publication l USING(link_id)
                      WHERE l.nct_id=? ORDER BY r.review_id DESC""",
}
REVIEW_EVIDENCE = """
    SELECT r.review_id, r.decision, r.created_at AS reviewed_at, l.pmid, e.*
    FROM review_event r JOIN trial_publication l USING(link_id)
    JOIN json_each(r.evidence_ids) ids
    JOIN evidence e ON e.evidence_id=ids.value AND e.link_id=l.link_id
    WHERE l.nct_id=? ORDER BY r.review_id DESC, e.evidence_id
"""


def records_for(conn, nct, table, *, provider=None, context=None):
    """Resolve the edge against saved provenance, or against the appropriate join."""
    if context == "review":
        return store.rows(conn, REVIEW_EVIDENCE, (nct,))
    records = store.rows(conn, TRIAL_ROWS[table], (nct,))
    if context == "outcome":
        return [row for row in records if row["category"] == "primary"]
    if provider and table == "trial_publication":
        return [row for row in records if any(value.startswith(provider + " ")
                                             for value in json.loads(row["discovery_sources"]))]
    if provider and table == "evidence":
        source_format = "Europe PMC XML" if provider == "Europe PMC" else "PubMed"
        return [row for row in records if row["source_format"].startswith(source_format)]
    return records


def display_rows(records, table, nct, trial_url):
    pubmed_search = f"{sources.PUBMED}/?{urlencode({'term': nct})}"
    display = []
    for row in records:
        result = dict(row)
        if table in ("study_site", "registered_outcome"):
            result["source_url"] = trial_url
        if table in ("trial_publication", "publication"):
            result["pubmed_url"] = f"{sources.PUBMED}/{row['pmid']}/"
        if table == "trial_publication":
            result["proposed_role"] = ROLES.get(row["proposed_role"], "Needs review")
            result["discovery_sources"] = " · ".join(json.loads(row["discovery_sources"]))
        if table == "source_run":
            provider = row["provider"]
            pmcid = re.match(r"PMC\d+", row["details"])
            if provider == "ClinicalTrials.gov":
                result["source_url"] = trial_url
            elif provider.startswith("PubMed"):
                result["source_url"] = pubmed_search
            elif provider == "Europe PMC" and pmcid:
                result["source_url"] = f"https://europepmc.org/articles/{pmcid[0]}"
            else:
                result["source_url"] = None
        display.append(result)
    st.dataframe(display, hide_index=True, column_config={
        "source_url": st.column_config.LinkColumn("Source link", display_text="Open source ↗"),
        "pubmed_url": st.column_config.LinkColumn("PubMed", display_text="Open record ↗"),
    })


def reviewed_role(link):
    if link["decision"] == "verify":
        return link["reviewed_role"], "Verified"
    if link["decision"] == "exclude":
        return "excluded", "Excluded"
    if link["decision"] == "defer" or not link["proposed_role"]:
        return "review", "Needs review"
    return link["proposed_role"], "Proposed"


def other_trial_links(conn, nct, pmids):
    """Return other saved trial links for these PMIDs, with their own reviews."""
    if not pmids:
        return []
    placeholders = ", ".join("?" for _ in pmids)
    return store.rows(conn, f"""
        SELECT l.*, t.acronym, t.title AS trial_title, t.source_url, p.title,
               r.decision, r.role AS reviewed_role, r.reason AS review_reason
        FROM trial_publication l JOIN trial t USING(nct_id) JOIN publication p USING(pmid)
        LEFT JOIN review_event r ON r.review_id = (
            SELECT MAX(review_id) FROM review_event WHERE link_id=l.link_id
        )
        WHERE l.nct_id<>? AND l.pmid IN ({placeholders}) ORDER BY l.nct_id, l.pmid
        """, (nct, *pmids))


def current_evidence(conn, link_id):
    return store.rows(conn, """
        SELECT * FROM evidence WHERE link_id=? AND is_current=1 ORDER BY evidence_id
        """, (link_id,))


def show_evidence_passage(row, selection, *, badge="", expanded=False):
    kind = row["kind"].replace("_", " ").capitalize()
    heading = f"{kind} · {row['section']} · {row['source_format']}"
    with st.expander(f"{badge} · {heading}" if badge else heading, expanded=expanded):
        st.text(row["excerpt"])
        if row["kind"] == "model_signal":
            st.caption("Removing this passage lowered the model’s score for its suggested label.")
        st.link_button(f"Open source · {row['locator']}", row["source_url"],
                       key=f"ontology-excerpt:{selection}:{row.get('review_id')}:{row['evidence_id']}")


def show_link_evidence(conn, links, records, nct, selection, table, context):
    if table not in ("publication", "trial_publication", "evidence", "review_event") and context != "outcome":
        return
    link_ids = {row["link_id"] for row in records if "link_id" in row}
    if context == "outcome" and records:
        link_ids = {link["link_id"] for link in links}
    options = {link["link_id"]: link for link in links if link["link_id"] in link_ids}
    if not options:
        return
    st.subheader("Paper label and evidence")
    link_id = st.selectbox(
        "Paper", options,
        format_func=lambda value: f"PMID {options[value]['pmid']} · {options[value]['title']}",
        key=f"ontology-paper:{nct}:{selection}",
    )
    evidence = [row for row in records if row["link_id"] == link_id] if context == "review" else None
    show_paper_detail(conn, options[link_id], selection, evidence=evidence, context=context)


def show_paper_detail(conn, link, selection, *, evidence=None, context=None, expand_evidence=False):
    """Show the proposal and excerpts for one specific trial–paper pair."""
    origin = " · ".join(json.loads(link["discovery_sources"]))
    st.markdown(f"[PubMed {link['pmid']} ↗]({sources.PUBMED}/{link['pmid']}/)")
    st.caption(f"Discovery sources · {origin or 'No discovery source recorded'}")
    st.markdown(f"**{link['nct_id']} · Proposed label** · {ROLES.get(link['proposed_role'], 'Needs review')}")
    st.text(link["reason"])
    if link["decision"] == "verify":
        st.markdown(f"**Verified label** · {ROLES[link['reviewed_role']]}")
    elif link["decision"] == "defer":
        st.caption("Reviewer decision · Needs review")
    elif link["decision"] == "exclude":
        st.caption("Reviewer decision · Excluded")
    if link["review_reason"]:
        st.text(link["review_reason"])

    if context == "review":
        st.caption("Saved review snapshots can include passages superseded during a later refresh.")
    elif evidence is None:
        st.caption("Current saved passages for this link, across all sources.")
        evidence = current_evidence(conn, link["link_id"])
    if not evidence:
        st.info("No saved passages are available for this link.")
    for row in evidence:
        snapshot = f"Review {row['review_id']}" if context == "review" else ""
        show_evidence_passage(row, selection, badge=snapshot, expanded=expand_evidence)
