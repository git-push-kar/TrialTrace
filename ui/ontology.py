"""Display the trial evidence ontology from the active SQLite schema."""

import json

import streamlit as st

from tracker import service, sources, store
from tracker.rules import ROLES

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


def relationship_graph(tables, include_sources=True):
    lines = [
        "digraph ontology {",
        'graph [rankdir=TB, bgcolor="transparent", pad=".16", nodesep=".28", ranksep=".52"]',
        'node [shape=box, style="rounded,filled", fontname="Arial", fontsize=13, '
        'fontcolor="#251943", color="#bba8ef", fillcolor="#f0eaff", margin=".16,.10"]',
        'edge [color="#6e54b3", arrowsize=.7]',
    ]
    for table in tables:
        name = table["name"]
        label = json.dumps(name, ensure_ascii=False)
        attrs = ', fillcolor="#6539e8", color="#6539e8", fontcolor="white"' if name == "trial_publication" else ""
        lines.append(f"{label} [label={label}{attrs}]")
        for key in table["foreign_keys"]:
            lines.append(f'{json.dumps(key["table"])} -> {label}')
    names = {table["name"] for table in tables}
    if include_sources:
        lines.append('edge [fontname="Arial", fontsize=10, fontcolor="#086257"]')
        for name, (_, flows) in SOURCE_FLOWS.items():
            provider = json.dumps(name)
            lines.append(f'{provider} [fillcolor="#caf7ec", color="#54bda8", fontcolor="#08594c"]')
            for target, label, _ in flows:
                if target in names:
                    lines.append(f'{provider} -> "{target}" [label="{label}", color="#128875"]')
        source_names = "; ".join(json.dumps(name) for name in SOURCE_FLOWS)
        lines.append(f"{{rank=source; {source_names}}}")
        if {"registered_outcome", "trial_publication"} <= names:
            lines.append('registered_outcome -> trial_publication '
                         '[label="Outcome context", style=dashed, color="#a15a15", '
                         'fontcolor="#825017", constraint=false]')
    if {"review_event", "evidence"} <= names:
        lines += [
            "{rank=same; evidence; review_event}",
            'review_event -> evidence [style=dashed, color="#a15a15", constraint=false]',
        ]
    return "\n".join([*lines, "}"])


def show_example(conn):
    row = conn.execute("""
        SELECT link_id, proposed_role, reason FROM trial_publication
        WHERE nct_id=? AND pmid='29804902'
        """, (service.PILOT,)).fetchone()
    if not row:
        return
    with st.expander("Worked example · MONALEESA-7 primary paper"):
        st.markdown(f'`{service.PILOT}` → `trial_publication` → `PMID 29804902`')
        for item in store.rows(conn, """
            SELECT kind, excerpt, source_url, source_format
            FROM evidence WHERE link_id=? AND is_current=1
              AND kind IN ('registered_outcome', 'result')
            ORDER BY CASE kind WHEN 'registered_outcome' THEN 0 ELSE 1 END, evidence_id
            """, (row["link_id"],)):
            title = "Registered outcome" if item["kind"] == "registered_outcome" else "Reported result"
            provider = "ClinicalTrials.gov" if item["source_format"] == "registry" else item["source_format"]
            st.markdown(f"**{title}** · [{provider} ↗]({item['source_url']})")
            st.text(item["excerpt"])
        st.markdown(f"**Proposed label** · {ROLES.get(row['proposed_role'], 'Needs review')}")
        st.text(row["reason"])


def show_ontology(conn):
    tables = schema(conn)
    st.subheader("Sources and relationships")
    view = st.radio("Diagram view", ["Sources and context", "SQLite tables"], horizontal=True)
    with_sources = view == "Sources and context"
    st.caption("Teal arrows show where data comes from. Violet arrows show foreign keys, from parent to child. "
               "Dashed amber arrows show how information is used across tables." if with_sources else
               "Solid arrows connect a parent row to its related rows. The dashed arrow shows which evidence a review recorded.")
    st.graphviz_chart(relationship_graph(tables, with_sources), use_container_width=True)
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
    show_example(conn)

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
