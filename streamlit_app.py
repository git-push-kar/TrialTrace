import json
import os

import streamlit as st

from tracker import hybrid, service, store
from tracker.rules import ROLES

st.set_page_config(page_title="Clinical-trial evidence tracker", page_icon="🔎", layout="wide")


def reviewed_role(link):
    decision = link["decision"]
    if decision == "verify":
        return link["reviewed_role"], "Verified"
    if decision == "exclude":
        return "excluded", "Excluded"
    if decision == "defer" or not link["proposed_role"]:
        return "review", "Needs review"
    return link["proposed_role"], "Proposed"


def show_paper(conn, link):
    link_id = link["link_id"]
    _, status = reviewed_role(link)
    with st.expander(f"{link['title']} · {status}"):
        st.markdown(f"[PubMed {link['pmid']}](https://pubmed.ncbi.nlm.nih.gov/{link['pmid']}/)")
        st.caption(link["text_available"])
        st.markdown("**Why this classification?**")
        proposal = ROLES.get(link["proposed_role"], "Needs review")
        method = "Hybrid classifier" if link["rule_version"] == hybrid.HYBRID_VERSION else "Rules"
        st.write(f"**Proposed label** · {proposal}")
        st.caption(method)
        st.write(link["reason"])
        if link["decision"] == "verify":
            st.write(f"**Verified label** · {ROLES[link['reviewed_role']]}")
        if link["review_reason"]:
            st.write(f"**Reviewer note** · {link['review_reason']}")
        evidence = store.rows(conn, """
            SELECT * FROM evidence WHERE link_id=? AND is_current=1 ORDER BY evidence_id
            """, (link_id,))
        if not evidence:
            st.write("No supporting passage has been saved.")
        for item in evidence:
            st.markdown(f"**{item['kind'].replace('_', ' ').capitalize()}** · "
                        f"[{item['locator']}]({item['source_url']})")
            st.write(item["excerpt"])
            st.caption(item["source_format"])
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
        with st.form(f"review-{link_id}"):
            reviewer = st.text_input("Reviewer name", key=f"reviewer-{link_id}")
            decision = st.selectbox("Decision", ["verify", "defer", "exclude"],
                                    format_func=lambda value: {
                                        "verify": "Verify or correct label", "defer": "Defer",
                                        "exclude": "Exclude"}[value], key=f"decision-{link_id}")
            choices = list(ROLES)
            default = link["reviewed_role"] or link["proposed_role"]
            role = st.selectbox("Label", choices, index=choices.index(default) if default else 0,
                                format_func=ROLES.__getitem__, key=f"role-{link_id}")
            reason = st.text_input("Review reason", key=f"reason-{link_id}")
            submitted = st.form_submit_button("Save review")
        if submitted:
            try:
                with store.database() as write_conn:
                    write_conn.execute("BEGIN IMMEDIATE")
                    store.save_review(write_conn, link_id, decision, role, reviewer, reason,
                                      link["review_id"])
            except ValueError as error:
                st.error(str(error))
            else:
                st.rerun()


def show_trial(conn, nct):
    found = store.rows(conn, "SELECT * FROM trial WHERE nct_id=?", (nct,))
    if not found:
        st.info("No local record for this trial yet.")
        return
    trial = found[0]
    st.header(trial["acronym"] or trial["nct_id"])
    if trial["title"]:
        st.write(trial["title"])
    st.markdown(f"[ClinicalTrials.gov record]({trial['source_url']})")
    details = [trial["sponsor"], trial["status"], trial["study_type"]]
    if trial["enrollment"] is not None:
        details.append(f"{trial['enrollment']} participants")
    st.write(" · ".join(value for value in details if value))
    st.subheader("Registered sites in India")
    sites = store.rows(conn, """
        SELECT facility, city, state, country FROM study_site WHERE nct_id=? ORDER BY ordinal
        """, (nct,))
    if sites:
        st.dataframe(sites, hide_index=True)
    else:
        st.caption("No Indian site records loaded for this trial.")
    outcomes = store.rows(conn, """
        SELECT measure FROM registered_outcome WHERE nct_id=? AND category='primary'
        """, (nct,))
    for outcome in outcomes:
        st.write("**Registered primary outcome** · " + outcome["measure"])
    links = store.trial_links(conn, nct)
    counts = [reviewed_role(link)[1] for link in links]
    st.caption(f"{len(links)} papers · {counts.count('Verified')} verified · "
               f"{counts.count('Proposed')} proposed · {counts.count('Needs review')} need review")
    if all(reviewed_role(link) != ("primary", "Verified") for link in links):
        st.info("No primary paper verified in the sources searched")
    for key, title in {**ROLES, "review": "Needs review", "excluded": "Excluded"}.items():
        group = [link for link in links if reviewed_role(link)[0] == key]
        if group:
            st.subheader(title)
            for link in group:
                show_paper(conn, link)
    with st.expander("Source coverage"):
        runs = store.rows(conn, """
            SELECT provider, status, details, retrieved_at FROM source_run
            WHERE nct_id=? ORDER BY run_id DESC LIMIT 20
            """, (nct,))
        if runs:
            st.dataframe(runs, hide_index=True)
        else:
            st.write("This trial is linked by a pooled paper. Its registry record has not been imported.")


st.title("Clinical-trial evidence tracker")
page = st.sidebar.radio("View", ["Trial evidence", "SQLite tables"])
with store.database() as conn:
    store.initialize(conn)
    service.seed_pilot(conn)

with store.database() as conn:
    if page == "SQLite tables":
        st.header("SQLite tables")
        st.caption(str(store.DB_PATH.resolve()))
        table = st.selectbox("Table", store.TABLES)
        schema = store.rows(conn, f"PRAGMA table_info({table})")
        relations = store.rows(conn, f"PRAGMA foreign_key_list({table})")
        st.subheader("Rows")
        st.dataframe(store.browse_table(conn, table), hide_index=True)
        with st.expander("Columns and relationships", expanded=True):
            st.dataframe(schema, hide_index=True)
            if relations:
                st.dataframe(relations, hide_index=True)

if page == "Trial evidence":
    selected = st.session_state.get("selected_trial", service.PILOT)
    assistant_spec = os.environ.get("EVIDENCE_LLM_ADAPTER")
    with st.form("lookup"):
        entered = st.text_input("Trial ID", value=selected)
        use_assistant = bool(assistant_spec) and st.checkbox("Request optional LLM suggestions for ambiguous papers")
        submitted = st.form_submit_button("Fetch and classify")
    if submitted:
        try:
            selected = service.normalize_nct(entered)
        except ValueError as error:
            st.warning(str(error))
        else:
            st.session_state["selected_trial"] = selected
            assistant = None
            if use_assistant:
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
                    st.warning("Some source requests failed. Available records are shown below. "
                               "See Source coverage for details.")
                else:
                    st.success(f"Finished fetching and classifying {selected}.")
    st.caption("The local text model was trained on oncology papers. Proposals can be reviewed and corrected.")
    with store.database() as conn:
        show_trial(conn, selected)
