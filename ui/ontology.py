"""Display the trial evidence ontology from the active SQLite schema."""

import streamlit as st

from tracker import service, sources, store
from tracker.rules import ROLES
from ui.ontology_graph import GRAPH, NODES, ROUTES, diagram
from ui.ontology_records import display_rows, records_for, show_link_evidence
from ui.trial_graph import show_trial_graph

TABLE_DESCRIPTIONS = {
    "trial": "One ClinicalTrials.gov registry record per NCT ID.",
    "study_site": "Registered study locations in India.",
    "registered_outcome": "Primary and secondary outcomes registered for a trial.",
    "publication": "One bibliographic record per PubMed ID, shared across trials.",
    "trial_publication": "One link per trial and paper pair, with its proposed role and rationale.",
    "evidence": "Source excerpts and locators for a trial–paper link, including older excerpts.",
    "review_event": "Reviewer decisions and the evidence IDs present when each decision was recorded.",
    "source_run": "Source requests and their status for a trial.",
}
LINK_ROLES = {
    "primary": "The paper reports the original trial’s primary outcome results.",
    "follow_up": "The paper reports a later analysis of the same trial.",
    "pooled": "The paper analyzes this trial together with other trials.",
    "mentions": "The paper refers to this trial without reporting its results in one of the above roles.",
}
SOURCE_FLOWS = {
    "ClinicalTrials.gov": (sources.REGISTRY, (
        ("trial", "NCT registry record", "NCT ID, trial title, sponsor, condition, status, enrollment and dates"),
        ("study_site", "Indian locations", "Facilities, cities and states listed in India"),
        ("registered_outcome", "Registered outcomes", "Primary and secondary measures and their time frames"),
        ("trial_publication", "Registry references", "Referenced PubMed IDs used to discover candidate links"),
    )),
    "PubMed": (sources.PUBMED, (
        ("publication", "Paper metadata", "PMID, title, publication year, DOI and PMCID when available"),
        ("trial_publication", "NCT search matches", "Candidate trial–paper links found by searching for the trial ID"),
        ("evidence", "Title and abstract", "Selected Methods, Results or other passages used to explain a proposal"),
    )),
    "Europe PMC": ("https://europepmc.org", (
        ("evidence", "Full-text excerpts", "Selected passages from available article XML, retrieved using the PMCID"),
    )),
}
RELATIONSHIP_CONTEXT = {
    "study_site.nct_id": "The trial lists this study site.",
    "registered_outcome.nct_id": "The trial registers this outcome.",
    "trial_publication.nct_id": "The trial is the subject of this paper link.",
    "trial_publication.pmid": "The paper has a role for this trial.",
    "evidence.link_id": "The excerpt supports or explains this trial–paper link.",
    "review_event.link_id": "The reviewer records a decision about this link.",
    "source_run.nct_id": "The retrieval attempt was made for this trial.",
}


def schema(conn):
    tables = store.rows(conn, """
        SELECT name, sql FROM sqlite_schema
        WHERE type='table' AND name NOT LIKE 'sqlite_%' ORDER BY rowid
        """)
    for table in tables:
        name = table["name"]
        table["columns"] = store.rows(conn, "SELECT * FROM pragma_table_info(?)", (name,))
        table["foreign_keys"] = store.rows(conn, "SELECT * FROM pragma_foreign_key_list(?)", (name,))
        # Quote identifiers read from SQLite before using them in an aggregate.
        identifier = '"' + name.replace('"', '""') + '"'
        table["rows"] = conn.execute(f"SELECT COUNT(*) FROM {identifier}").fetchone()[0]
    return tables


def graph_items(tables, include_sources):
    items = {}
    # Draw the table nodes after the routes so edge targets cannot cover the nodes.
    if include_sources:
        for provider, (_, flows) in SOURCE_FLOWS.items():
            for table, name, _ in flows:
                items[f"flow:{provider}:{table}"] = {
                    "label": f"{provider} → {table} · {name}", "kind": "source",
                    "from": provider, "provider": provider, "table": table, "edge_label": name,
                }
    for table in tables:
        name = table["name"]
        for key in table["foreign_keys"]:
            parent = key["table"]
            if (parent, name) in ROUTES:
                items[f"fk:{name}:{key['from']}"] = {
                    "label": f"{parent}.{key['to']} → {name}.{key['from']}",
                    "kind": "fk", "from": parent, "table": name,
                    "description": RELATIONSHIP_CONTEXT.get(f"{name}.{key['from']}", ""),
                }
    if include_sources:
        items["context:outcome"] = {
            "label": "Registered primary outcomes → paper classification", "kind": "context",
            "context": "outcome", "from": "registered_outcome", "table": "trial_publication",
            "edge_label": "Outcome context",
            "description": "These are the registered primary outcomes available to the classifier. "
                           "A particular outcome is cited as evidence when the paper analysis supports that link.",
        }
    items["context:review"] = {
        "label": "Review → evidence saved at review time", "kind": "context",
        "context": "review", "from": "review_event", "table": "evidence", "edge_label": "Review snapshot",
        "description": "The review stores the IDs of the evidence available when the decision was made.",
    }
    for table in tables:
        name = table["name"]
        if name in NODES:
            items[f"table:{name}"] = {"label": name, "kind": "fk", "table": name,
                                      "description": TABLE_DESCRIPTIONS.get(name, "")}
    if include_sources:
        for provider in SOURCE_FLOWS:
            items[f"site:{provider}"] = {"label": provider, "kind": "source", "provider": provider}
    return items


def choose_trial(conn, fetch):
    focus_pmid = None
    if navigation := st.session_state.pop("ontology_navigation", None):
        nct, focus_pmid = navigation
        previous = st.session_state.get("selected_trial", service.PILOT)
        st.session_state["ontology_comparison"] = (nct, focus_pmid, previous)
        st.session_state["selected_trial"] = nct
        st.session_state["ontology_trial_id"] = nct
    nct = st.session_state.get("selected_trial", service.PILOT)
    if "ontology_trial_id" not in st.session_state:
        st.session_state["ontology_trial_id"] = nct
    with st.form("ontology_lookup"):
        field, button = st.columns([3, 1], vertical_alignment="bottom")
        entered = field.text_input("Trial ID", key="ontology_trial_id")
        submitted = button.form_submit_button("Open trial", type="primary", use_container_width=True)
    if submitted:
        try:
            nct = service.normalize_nct(entered)
        except ValueError as error:
            st.warning(str(error))
        else:
            st.session_state["selected_trial"] = nct
            st.session_state.pop("ontology_comparison", None)
            trial = conn.execute("SELECT title FROM trial WHERE nct_id=?", (nct,)).fetchone()
            if not trial or not trial["title"]:
                fetch(nct, None)
    return nct, focus_pmid


def show_selection(conn, nct, trial, selected, item):
    st.subheader("Linked records")
    st.markdown(f"**{item['label']}**")
    if item.get("description"):
        st.caption(item["description"])
    provider = item.get("provider")
    table = item.get("table")
    context = item.get("context")
    if provider:
        url, flows = SOURCE_FLOWS[provider]
        st.link_button(f"Open {provider} ↗", url)
        if table is None:
            source_tables = {target: name for target, name, _ in flows}
            table = st.selectbox("Source records", source_tables, format_func=source_tables.__getitem__,
                                 key=f"ontology-source:{nct}:{provider}")
    if not trial:
        st.info(f"No local records for {nct}. Open a saved trial or fetch this ID to explore its records.")
        return
    if context == "outcome":
        table = "registered_outcome"
    records = records_for(conn, nct, table, provider=provider, context=context)
    if not records:
        st.info(f"No matching saved records for {nct}.")
        return
    st.caption(f"{nct} · {len(records):,} matching rows")
    display_rows(records, table, nct, trial["source_url"])
    links = store.trial_links(conn, nct)
    show_link_evidence(conn, links, records, nct, selected, table, context)


def show_ontology(conn, fetch):
    tables = schema(conn)
    nct, focus_pmid = choose_trial(conn, fetch)
    trial = conn.execute("SELECT * FROM trial WHERE nct_id=?", (nct,)).fetchone()
    view = st.radio("Diagram view", ["Trial records", "Sources and context", "SQLite tables"], horizontal=True)
    if view == "Trial records":
        if trial and trial["title"]:
            st.caption(f"{nct} · {trial['title']}")
        show_trial_graph(conn, nct, trial, focus_pmid)
        return
    st.subheader("Sources and relationships")
    st.caption(f"{nct} · {trial['title']}" if trial and trial["title"] else nct)
    with_sources = view == "Sources and context"
    st.caption("Click a table, website or arrow. Teal arrows trace sources, violet arrows show foreign keys, "
               "and dashed amber arrows show how information is used across tables." if with_sources else
               "Click a table or arrow. Solid arrows show foreign keys. The dashed arrow shows a review’s saved evidence.")
    items = graph_items(tables, with_sources)
    key = f"ontology-selection:{nct}:{with_sources}"
    selected = st.session_state.get(key, "table:trial")
    result = GRAPH(data={"svg": diagram(items), "selected": selected, "layout": view},
                   key="ontology-graph", on_clicked_change=lambda: None)
    if isinstance(result.clicked, str) and result.clicked in items:
        st.session_state[key] = result.clicked
    options = sorted(items, key=lambda token: not token.startswith("table:"))
    selected = st.selectbox("Inspect a table or connection", options, index=options.index("table:trial"),
                            format_func=lambda value: items[value]["label"], key=key)
    show_selection(conn, nct, trial, selected, items[selected])

    st.markdown(
        "**Trials and papers have a many-to-many relationship.** "
        "`trial_publication` joins them. One paper can have a different role for each linked trial, "
        "and each link has its own supporting evidence and review history."
    )

    st.subheader("What each website provides")
    for name, (url, flows) in SOURCE_FLOWS.items():
        with st.expander(name):
            st.markdown(f"[Open {name} ↗]({url})")
            st.dataframe([{"Table": target, "What is stored or used": detail}
                          for target, _, detail in flows], hide_index=True)
    st.caption("Retrieval attempts and their status are recorded in `source_run`. "
               "CTRI cross-references are planned for a later phase.")

    st.subheader("How the classification gets its context")
    st.markdown(
        "For each trial–paper pair, the classifier uses the **NCT ID** and the **registered primary outcomes** "
        "from ClinicalTrials.gov alongside the paper’s extracted text. The PubMed abstract feeds the text model. "
        "Rules can also use Europe PMC full text when available. The proposed label and reason are saved on "
        "`trial_publication`. The `evidence` rows preserve the passage, its section and its source link. "
        "Reviewer decisions are recorded separately in `review_event`."
    )

    st.subheader("Connections by field")
    connections = [
        {"From": f"{key['table']}.{key['to']}",
         "To": f"{table['name']}.{key['from']}",
         "Meaning": RELATIONSHIP_CONTEXT.get(f"{table['name']}.{key['from']}", "Foreign-key reference")}
        for table in tables for key in table["foreign_keys"]
    ]
    st.dataframe(connections, hide_index=True)
    st.caption("`review_event.evidence_ids` stores the evidence IDs captured at review time as JSON. "
               "SQLite enforces the review’s link to the trial–paper pair.")

    st.subheader("Trial–paper roles")
    st.dataframe([{"Role": label, "Meaning": LINK_ROLES[key]} for key, label in ROLES.items()],
                 hide_index=True)
    st.caption("Needs review is a workflow status. It appears when a proposal has no assigned role "
               "or a reviewer defers the decision.")

    st.subheader(f"All {len(tables)} tables")
    for table in tables:
        name = table["name"]
        with st.expander(f"{name} · {len(table['columns'])} columns · {table['rows']:,} rows"):
            if name in TABLE_DESCRIPTIONS:
                st.write(TABLE_DESCRIPTIONS[name])
            foreign_keys = {key["from"]: f"{key['table']}.{key['to']}"
                            for key in table["foreign_keys"]}
            st.dataframe([
                {"Column": column["name"], "Type": column["type"],
                 "Key": "Primary key" if column["pk"] else "Foreign key" if column["name"] in foreign_keys else "",
                 "References": foreign_keys.get(column["name"], ""),
                 "Required": "Yes" if column["pk"] or column["notnull"] else "No",
                 "Default": column["dflt_value"] or ""}
                for column in table["columns"]
            ], hide_index=True)
            st.code(table["sql"], language="sql")
