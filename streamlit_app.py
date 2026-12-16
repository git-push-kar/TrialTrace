import csv
import io
import json
import os
from html import escape
from pathlib import Path

import streamlit as st

from tracker import hybrid, service, store
from tracker.rules import ROLES
from ui.ontology import show_ontology

st.set_page_config(page_title="Trial Evidence", page_icon="🔎", layout="wide")
st.markdown(f"<style>{(Path(__file__).parent / 'ui/workspace.css').read_text()}</style>",
            unsafe_allow_html=True)

GROUPS = {**ROLES, "review": "Needs review", "excluded": "Excluded"}
STATUS_COLORS = {"Verified": "teal", "Proposed": "", "Needs review": "gold", "Excluded": "neutral"}
DECISIONS = {"verify": "Verify or correct label", "defer": "Defer", "exclude": "Exclude"}
EVIDENCE_LABELS = {
    "identity": "Trial identity", "role": "Classification evidence",
    "result": "Reported result", "registered_outcome": "Registered outcome",
    "analysis_population": "Analysis population", "review_context": "Review context",
    "model_signal": "Model signal", "llm_suggestion": "LLM suggestion evidence",
}
TABLE_LABELS = {
    "trial": "Trials", "study_site": "Study sites", "registered_outcome": "Registered outcomes",
    "publication": "Publications", "trial_publication": "Trial–paper links",
    "evidence": "Evidence passages", "review_event": "Review history", "source_run": "Source runs",
}


def masthead(title, description):
    st.markdown(f'<header class="masthead"><h1>{title}</h1><p>{description}</p></header>',
                unsafe_allow_html=True)


def pill(text, color=""):
    return f'<span class="pill {color}">{escape(text)}</span>'


def reviewed_role(link):
    decision = link["decision"]
    if decision == "verify":
        return link["reviewed_role"], "Verified"
    if decision == "exclude":
        return "excluded", "Excluded"
    if decision == "defer" or not link["proposed_role"]:
        return "review", "Needs review"
    return link["proposed_role"], "Proposed"


def review_form(link):
    link_id = link["link_id"]
    with st.form(f"review-{link_id}"):
        st.markdown("**Record a review**")
        reviewer = st.text_input("Reviewer name", key=f"reviewer-{link_id}")
        decision = st.selectbox("Decision", DECISIONS, format_func=DECISIONS.__getitem__,
                                key=f"decision-{link_id}")
        choices = list(ROLES)
        current_role = link["reviewed_role"] or link["proposed_role"]
        role = st.selectbox("Label", choices, index=choices.index(current_role) if current_role else None,
                            format_func=ROLES.__getitem__, placeholder="Choose a label when verifying",
                            key=f"role-{link_id}")
        reason = st.text_area("Review reason", height=75, key=f"reason-{link_id}")
        submitted = st.form_submit_button("Save review", type="primary")
    if submitted:
        try:
            with store.database() as conn:
                conn.execute("BEGIN IMMEDIATE")
                store.save_review(conn, link_id, decision, role, reviewer, reason, link["review_id"])
        except ValueError as error:
            st.error(str(error))
        else:
            st.session_state["review_saved"] = f"Review saved for PubMed {link['pmid']}."
            st.rerun()


def show_paper(conn, link):
    link_id = link["link_id"]
    _, status = reviewed_role(link)
    title = link["title"] or f"PubMed {link['pmid']}"
    safe_title = escape(title, quote=False).replace("[", r"\[").replace("]", r"\]")
    caption = " · ".join(filter(None, [status, str(link["year"]) if link["year"] else None]))
    with st.expander(f"{safe_title} · {caption}"):
        st.markdown(f'<div class="pill-row">{pill(status, STATUS_COLORS[status])}'
                    f'{pill(link["text_available"], "neutral")}</div>', unsafe_allow_html=True)
        st.markdown(f"[Open PubMed record ↗](https://pubmed.ncbi.nlm.nih.gov/{link['pmid']}/)")
        st.markdown("**Why this classification?**")
        proposal = ROLES.get(link["proposed_role"], "Needs review")
        method = "Hybrid classifier" if link["rule_version"] == hybrid.HYBRID_VERSION else "Rules"
        st.write(f"**Proposed label** · {proposal}")
        st.caption(method)
        st.text(link["reason"])
        if link["decision"] == "verify":
            st.write(f"**Verified label** · {ROLES[link['reviewed_role']]}")
        if link["review_reason"]:
            st.caption("Reviewer note")
            st.text(link["review_reason"])
        evidence = store.rows(conn, """
            SELECT * FROM evidence WHERE link_id=? AND is_current=1 ORDER BY evidence_id
            """, (link_id,))
        st.markdown("**Source passages**")
        if not evidence:
            st.caption("No supporting passage has been saved.")
        for item in evidence:
            kind = EVIDENCE_LABELS.get(item["kind"], item["kind"].replace("_", " ").capitalize())
            st.markdown(f"**{kind}**")
            st.markdown(f'<blockquote class="source-excerpt">{escape(item["excerpt"])}</blockquote>',
                        unsafe_allow_html=True)
            locator = item["locator"].replace("[", r"\[").replace("]", r"\]")
            st.markdown(f"[{locator} ↗]({item['source_url']}) · {item['source_format']}")
            if item["kind"] == "model_signal":
                st.caption("Removing this passage lowered the model’s score for its suggested label.")
        if link["llm_suggestion"] and status == "Needs review":
            suggestion = json.loads(link["llm_suggestion"])
            st.info(f"Optional LLM suggestion · {ROLES[suggestion['role']]} · {suggestion['reason']}")
        history = store.rows(conn, """
            SELECT decision, role, reviewer, reason, created_at FROM review_event
            WHERE link_id=? ORDER BY review_id DESC
            """, (link_id,))
        if history:
            st.markdown("**Review history**")
            st.dataframe(history, hide_index=True)
        review_form(link)


def show_context(conn, nct, trial, cached):
    with st.container(border=True):
        st.subheader("Trial details")
        if trial["sponsor"]:
            st.caption("Sponsor")
            st.text(trial["sponsor"])
        if trial["condition"]:
            st.caption("Condition")
            st.text(trial["condition"])
        if trial["enrollment"] is not None:
            st.caption("Enrollment")
            st.text(f"{trial['enrollment']:,} participants")
        if cached:
            st.caption(f"Saved to SQLite · {cached['retrieved_at']} UTC")
        outcomes = store.rows(conn, """
            SELECT measure, time_frame FROM registered_outcome
            WHERE nct_id=? AND category='primary' ORDER BY outcome_id
            """, (nct,))
        sites = store.rows(conn, """
            SELECT facility, city, state FROM study_site WHERE nct_id=? ORDER BY ordinal
            """, (nct,))
        with st.expander(f"Registered primary outcomes ({len(outcomes)})"):
            if not outcomes:
                st.caption("No primary outcomes saved.")
            for outcome in outcomes:
                st.text(outcome["measure"])
                if outcome["time_frame"]:
                    st.caption(outcome["time_frame"])
        with st.expander(f"Registered sites in India ({len(sites)})"):
            if sites:
                st.dataframe(sites, hide_index=True,
                             column_config={"facility": "Facility", "city": "City", "state": "State"})
            else:
                st.caption("No Indian site records saved for this trial.")
        with st.expander("Source coverage"):
            runs = store.rows(conn, """
                SELECT provider, status, details, retrieved_at FROM source_run
                WHERE nct_id=? ORDER BY run_id DESC LIMIT 20
                """, (nct,))
            if runs:
                st.dataframe(runs, hide_index=True)
            else:
                st.caption("This trial was discovered through a linked paper. Fetch it to load its registry record.")


def show_papers(conn, nct, links):
    st.subheader("Papers")
    if not links:
        st.info("No candidate papers were found in the saved sources.")
        return
    counts = {key: 0 for key in GROUPS}
    for link in links:
        counts[reviewed_role(link)[0]] += 1
    descriptions = {"all": f"All papers ({len(links)})",
                    **{key: f"{name} ({counts[key]})" for key, name in GROUPS.items()}}
    filters = st.columns([1, 1.35])
    role = filters[0].selectbox("Paper classification", descriptions, format_func=descriptions.__getitem__,
                                key=f"paper-role-{nct}")
    query = filters[1].text_input("Find a paper", placeholder="Title or PMID",
                                  key=f"paper-query-{nct}").strip().casefold()
    if not any(reviewed_role(link) == ("primary", "Verified") for link in links):
        st.caption("No primary paper verified in the sources searched")
    matches = [link for link in links if (role == "all" or reviewed_role(link)[0] == role)
               and (not query or query in (link["title"] or "").casefold() or query in link["pmid"])]
    if not matches:
        st.info("No papers match these filters.")
        return
    for key, label in GROUPS.items():
        group = [link for link in matches if reviewed_role(link)[0] == key]
        if group:
            st.markdown(f"### {label} · {len(group)}")
            for link in group:
                show_paper(conn, link)


def show_trial(conn, nct):
    trial = conn.execute("SELECT * FROM trial WHERE nct_id=?", (nct,)).fetchone()
    if not trial:
        st.info("No local record for this trial yet. Fetch it to retrieve its registry record and papers.")
        return
    cached = service.saved_trial(conn, nct)
    badges = pill(nct)
    if trial["status"]:
        badges += pill(trial["status"].replace("_", " ").title(), "teal" if trial["status"] == "COMPLETED" else "neutral")
    heading = trial["acronym"] or trial["title"] or nct
    subtitle = f"<p>{escape(trial['title'])}</p>" if trial["title"] and heading != trial["title"] else ""
    st.markdown(f'<section class="trial-summary"><div class="pill-row">{badges}</div>'
                f'<h2>{escape(heading)}</h2>{subtitle}</section>', unsafe_allow_html=True)
    if trial["source_url"]:
        st.markdown(f"[ClinicalTrials.gov record ↗]({trial['source_url']})")
    links = store.trial_links(conn, nct)
    statuses = [reviewed_role(link)[1] for link in links]
    metrics = (("Papers", len(links), ""), ("Needs review", statuses.count("Needs review"), "gold"),
               ("Verified", statuses.count("Verified"), "teal"), ("Proposed", statuses.count("Proposed"), "coral"))
    cards = "".join(f'<div class="stat {color}"><strong>{count}</strong><span>{label}</span></div>'
                    for label, count, color in metrics)
    st.markdown(f'<div class="stats">{cards}</div>', unsafe_allow_html=True)
    papers, details = st.columns([2.5, 1], gap="large")
    with papers:
        show_papers(conn, nct, links)
    with details:
        show_context(conn, nct, trial, cached)


def show_database(conn):
    masthead("SQLite tables", "Inspect saved trials, publication links and the evidence behind each classification.")
    st.caption(str(store.DB_PATH.resolve()))
    table = st.selectbox("Table", store.TABLES, format_func=TABLE_LABELS.__getitem__)
    total = conn.execute(f"SELECT COUNT(*) FROM {table}").fetchone()[0]
    page_size = 100
    last_page = max(1, (total + page_size - 1) // page_size)
    page = st.number_input("Page", min_value=1, max_value=last_page, step=1, key=f"db-page-{table}")
    rows = store.rows(conn, f"SELECT * FROM {table} ORDER BY rowid LIMIT ? OFFSET ?",
                      (page_size, (page - 1) * page_size))
    st.caption(f"{total:,} rows · Page {page:,} of {last_page:,}")
    if rows:
        st.dataframe(rows, hide_index=True)
        csv_file = io.StringIO()
        writer = csv.DictWriter(csv_file, fieldnames=list(rows[0]))
        writer.writeheader()
        for row in rows:
            writer.writerow({
                key: "'" + value if isinstance(value, str) and value.lstrip().startswith(
                    ("=", "+", "-", "@")) else value
                for key, value in row.items()
            })
        st.download_button("Download this page as CSV", csv_file.getvalue(),
                           file_name=f"{table}-page-{page}.csv", mime="text/csv")
    else:
        st.info("This table has no rows.")
    with st.expander("Columns and relationships"):
        st.dataframe(store.rows(conn, f"PRAGMA table_info({table})"), hide_index=True)
        relations = store.rows(conn, f"PRAGMA foreign_key_list({table})")
        if relations:
            st.markdown("**Foreign keys**")
            st.dataframe(relations, hide_index=True)


def fetch_trial(selected, assistant_spec):
    assistant = None
    if assistant_spec:
        try:
            assistant = service.load_assistant(assistant_spec)
        except (ValueError, ImportError, AttributeError) as error:
            st.warning(f"Could not enable the optional LLM adapter. Continuing without it. {error}")
    try:
        with st.spinner(f"Fetching and classifying papers for {selected}…"):
            runs = service.refresh_trial(selected, assistant=assistant)
    except service.TrialFetchError as error:
        st.error(str(error))
    else:
        for provider, status, details in runs:
            if provider == "Hybrid classifier" and status == "unavailable":
                st.warning(details)
        if any(status in ("failed", "partial") for _, status, _ in runs):
            st.warning("Some source requests failed. Available records are shown below. See Source coverage for details.")
        else:
            st.success(f"Finished fetching and classifying {selected}.")


def show_lookup():
    masthead("Clinical-trial evidence tracker", "Find the papers behind a trial and inspect the evidence for each proposed label.")
    selected = st.session_state.get("selected_trial", service.PILOT)
    if "trial_id_input" not in st.session_state:
        st.session_state["trial_id_input"] = selected
    assistant_spec = os.environ.get("EVIDENCE_LLM_ADAPTER")
    with st.form("lookup"):
        field, first, second = st.columns([2, 1, 1], vertical_alignment="bottom")
        entered = field.text_input("Trial ID", key="trial_id_input", placeholder="NCT02278120")
        submitted = first.form_submit_button("Fetch and classify", type="primary", use_container_width=True)
        refresh = second.form_submit_button("Refresh from sources", use_container_width=True)
        if assistant_spec:
            use_assistant = st.checkbox("Request optional LLM suggestions for ambiguous papers")
        else:
            use_assistant = False
        st.caption("Saved trials open from SQLite. Refresh from sources to check for updates.")
    if submitted or refresh:
        try:
            selected = service.normalize_nct(entered)
        except ValueError as error:
            st.warning(str(error))
        else:
            st.session_state["selected_trial"] = selected
            with store.database() as conn:
                cached = service.saved_trial(conn, selected)
            if cached and not refresh and not use_assistant:
                st.success(f"Opened saved results for {selected}.")
            else:
                fetch_trial(selected, assistant_spec if use_assistant else None)
    if message := st.session_state.pop("review_saved", None):
        st.success(message)
    with store.database() as conn:
        show_trial(conn, selected)


def open_saved_trial():
    if nct := st.session_state["saved_trial_picker"]:
        st.session_state["selected_trial"] = nct
        st.session_state["trial_id_input"] = nct


with store.database() as conn:
    store.initialize(conn)
    service.seed_pilot(conn)
with st.sidebar, store.database() as conn:
    st.markdown('<div class="brand"><span class="brand-mark" aria-hidden="true">✚</span>Trial Evidence</div>',
                unsafe_allow_html=True)
    page = st.radio("Workspace", ["Trial evidence", "SQLite tables", "Ontology"])
    saved = {row["nct_id"]: row["acronym"] or row["title"] for row in store.rows(conn, """
        SELECT nct_id, acronym, title FROM trial WHERE title IS NOT NULL ORDER BY nct_id
        """)}
    if page == "Trial evidence":
        st.selectbox("Open a saved trial", saved, index=None, placeholder="Search by ID or title",
                     format_func=lambda nct: f"{nct} · {saved[nct]}",
                     key="saved_trial_picker", on_change=open_saved_trial)
    st.divider()
    st.markdown("**Local collection**")
    for label, table in (("Trial records", "trial"), ("Papers", "publication"), ("Trial–paper links", "trial_publication")):
        count = conn.execute(f"SELECT COUNT(*) FROM {table}").fetchone()[0]
        st.markdown(f'<div class="side-stat"><span>{label}</span><strong>{count:,}</strong></div>',
                    unsafe_allow_html=True)

if page == "SQLite tables":
    with store.database() as conn:
        show_database(conn)
elif page == "Ontology":
    masthead("Evidence ontology", "See how trials, papers, evidence and reviews connect in SQLite.")
    with store.database() as conn:
        show_ontology(conn, fetch_trial)
else:
    show_lookup()
