"""Display the trial evidence ontology from the active SQLite schema."""

import json

import streamlit as st

from tracker import store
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


def relationship_graph(tables):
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
    if {"review_event", "evidence"} <= names:
        lines += [
            "{rank=same; evidence; review_event}",
            'review_event -> evidence [style=dashed, color="#a15a15", constraint=false]',
        ]
    return "\n".join([*lines, "}"])


def show_ontology(conn):
    tables = schema(conn)
    st.subheader("Relationships")
    st.caption("Solid arrows connect a parent row to its related rows. The dashed arrow shows which evidence a review recorded.")
    st.graphviz_chart(relationship_graph(tables), use_container_width=True)
    st.markdown(
        "**Trials and papers have a many-to-many relationship.** "
        "`trial_publication` joins them. One paper can have a different role for each linked trial, "
        "and each link has its own supporting evidence and review history."
    )

    connections = [
        {"From": f"{key['table']}.{key['to']}",
         "To": f"{table['name']}.{key['from']}", "Connection": "SQLite foreign key"}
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
