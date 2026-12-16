"""Show the actual registry, publication and evidence records as connected nodes."""

from collections import defaultdict
from hashlib import sha256
from textwrap import shorten

import streamlit as st

from tracker import store
from tracker.rules import ROLES
from ui.ontology_graph import GRAPH, diagram
from ui.ontology_records import display_rows, other_trial_links, records_for, reviewed_role, show_paper_detail
from ui.paper_comparison import show_paper_comparison


LABELS = {**ROLES, "review": "Needs review", "excluded": "Excluded"}
PAGE_SIZE = 5


def paper_group(link):
    role, status = reviewed_role(link)
    return f"{LABELS[role]} · {status}" if role in ROLES else LABELS[role]


def shared_paper(papers, active_pmid):
    if active_pmid in papers:
        return active_pmid
    return next(iter(papers)) if len(papers) == 1 else None


def open_linked_trial(nct, pmid):
    st.session_state["ontology_navigation"] = (nct, pmid)
    st.rerun()


def record_items(trial, links, evidence_by_link, others_by_paper):
    """Lay out five paper branches at a time, reusing a node for each connected NCT ID."""
    edges, nodes = {}, {}
    nct = trial["nct_id"]
    registry_label = trial["acronym"] or trial["title"] or "ClinicalTrials.gov trial"
    nodes["trial"] = {"label": f"Trial {nct} · {registry_label}", "kind": "hub", "box": (125, 46, 200),
                      "title": nct, "subtitle": shorten(registry_label, width=31)}
    start = 110
    for link in links:
        link_id = link["link_id"]
        pmid = link["pmid"]
        evidence = evidence_by_link.get(link_id, ())
        cohorts = others_by_paper.get(pmid, ())
        rows = max(1, len(evidence), len(cohorts))
        paper_y = start + (rows - 1) * 29
        role, status = reviewed_role(link)
        label = LABELS[role]
        kind = role if role in ("pooled", "review", "excluded") else "fk"
        path = f"M225 46 H245 V{paper_y - 12} H360"
        edges[f"label:{link_id}"] = {"label": f"{nct} → PMID {pmid} · {paper_group(link)}",
                                    "edge_label": label, "kind": kind, "link": link,
                                    "route": (path, 303, paper_y - 25)}
        nodes[f"paper:{link_id}"] = {
            "label": f"PMID {pmid} · {link['title']}", "kind": "paper",
            "link": link, "box": (510, paper_y, 300), "title": f"PMID {pmid}",
            "subtitle": shorten(link["title"] or status, width=49),
        }
        for index, passage in enumerate(evidence):
            eid = passage["evidence_id"]
            y = start + index * 58
            title = f"{passage['kind'].replace('_', ' ').title()} · {passage['section']}"
            edges[f"supports:{eid}"] = {
                "label": f"PMID {pmid} → Evidence {eid} · {title}", "kind": "passage",
                "link": link, "evidence": passage,
                "route": (f"M660 {paper_y} C694 {paper_y} 698 {y} 730 {y}", 0, 0),
            }
            nodes[f"evidence:{eid}"] = {
                "label": f"Evidence {eid} · {title} · {passage['source_format']}", "kind": "passage",
                "link": link, "evidence": passage, "box": (869, y, 278),
                "title": shorten(title, width=32), "subtitle": f"{passage['source_format']} · #{eid}",
            }
        for index, other in enumerate(cohorts):
            other_nct, other_id = other["nct_id"], other["link_id"]
            node_id = f"trial:{other_nct}"
            if node_id not in nodes:
                name = other["acronym"] or other["trial_title"] or "Linked trial"
                nodes[node_id] = {"label": f"Linked trial {other_nct} · {name}", "kind": "cohort",
                                  "nct": other_nct, "box": (125, start + index * 58, 200),
                                  "title": other_nct, "subtitle": shorten(name, width=31), "papers": {}}
            nodes[node_id]["papers"][pmid] = link["title"]
            origin_y = nodes[node_id]["box"][1]
            label = LABELS[reviewed_role(other)[0]]
            path = f"M225 {origin_y} C285 {origin_y} 299 {paper_y + 11} 360 {paper_y + 11}"
            edges[f"cohort:{other_id}"] = {
                "label": f"{other_nct} → PMID {pmid} · {paper_group(other)}", "kind": "cohort",
                "edge_label": label, "link": other, "route": (path, 292, (origin_y + paper_y) / 2 + 28),
            }
        start += rows * 58 + 30
    return {**edges, **nodes}, start - 23


def show_trial_graph(conn, nct, trial, focus_pmid=None):
    st.subheader("Trial, papers and evidence")
    if not trial:
        st.info(f"No records are saved for {nct}. Open a trial to see its graph.")
        return
    links = store.trial_links(conn, nct)
    focus_index = next((i for i, link in enumerate(links) if link["pmid"] == focus_pmid), None)
    st.caption("Click a paper, evidence node or labeled arrow to inspect its record. "
               "Click a teal trial node to open its graph with the shared paper selected.")
    if focus_pmid and focus_index is None:
        st.warning(f"PMID {focus_pmid} is no longer linked to {nct}.")
    counts = {"all": len(links), **{key: 0 for key in LABELS}}
    for link in links:
        counts[reviewed_role(link)[0]] += 1
    roles = ["all", *(role for role in LABELS if counts[role])]
    filter_col, search_col, page_col = st.columns([1, 1.55, 0.7])
    if focus_index is not None:
        st.session_state[f"trial-graph-role:{nct}"] = "all"
        st.session_state[f"trial-graph-query:{nct}"] = ""
    role = filter_col.selectbox("Paper relationships", roles,
                                format_func=lambda value: f"{LABELS.get(value, 'All papers')} ({counts[value]})",
                                key=f"trial-graph-role:{nct}")
    query = search_col.text_input("Find a paper", placeholder="Title or PMID", key=f"trial-graph-query:{nct}").strip().casefold()
    filtered = [
        link for link in links
        if (role == "all" or reviewed_role(link)[0] == role)
        and (not query or query in (link["title"] or "").casefold() or query in link["pmid"])
    ]
    view_key = f"{nct}:{role}:{sha256(query.encode()).hexdigest()[:10]}"
    if focus_index is not None:
        focus_page = focus_index // PAGE_SIZE + 1
        st.session_state[f"trial-graph-page:{view_key}"] = focus_page
        st.session_state[f"trial-graph-selection:{view_key}:{focus_page}"] = f"paper:{links[focus_index]['link_id']}"
    max_page = max(1, (len(filtered) + PAGE_SIZE - 1) // PAGE_SIZE)
    page = page_col.number_input("Paper page", min_value=1, max_value=max_page, step=1,
                                 key=f"trial-graph-page:{view_key}") if max_page > 1 else 1
    visible = filtered[(page - 1) * PAGE_SIZE:page * PAGE_SIZE]
    if visible:
        st.caption(f"Showing papers {(page - 1) * PAGE_SIZE + 1}–{(page - 1) * PAGE_SIZE + len(visible)} "
                   f"of {len(filtered)}.")
    else:
        st.info("No papers match these filters." if links else f"No papers are saved for {nct}.")
    evidence_by_link = defaultdict(list)
    link_ids = {link["link_id"] for link in visible}
    for passage in records_for(conn, nct, "evidence"):
        if passage["link_id"] in link_ids:
            evidence_by_link[passage["link_id"]].append(passage)
    pooled_pmids = [link["pmid"] for link in visible if reviewed_role(link)[0] == "pooled"]
    others_by_paper = defaultdict(list)
    for other in other_trial_links(conn, nct, pooled_pmids):
        others_by_paper[other["pmid"]].append(other)

    items, height = record_items(trial, visible, evidence_by_link, others_by_paper)
    svg = diagram(items, height=height, name="Trial records graph")
    key = f"trial-graph-selection:{view_key}:{page}"
    selected = st.session_state.get(key, "trial")
    if selected not in items:
        selected = st.session_state[key] = "trial"
    result = GRAPH(data={"svg": svg, "selected": selected,
                         "layout": sha256(svg.encode()).hexdigest()},
                   key=f"trial-record-graph:{nct}", on_clicked_change=lambda: None)
    if isinstance(result.clicked, str) and result.clicked in items:
        st.session_state[key] = result.clicked
    options = sorted(items, key=lambda token: "box" not in items[token])
    selected = st.selectbox("Inspect a graph record or relationship", options,
                            format_func=lambda token: items[token]["label"], key=key)
    item = items[selected]
    active_key = f"trial-graph-active-paper:{view_key}:{page}"
    if "papers" in item:
        papers = item["papers"]
        if pmid := shared_paper(papers, st.session_state.get(active_key)):
            open_linked_trial(item["nct"], pmid)
        pmid = st.selectbox(f"Choose a shared paper for {item['nct']}", papers, index=None,
                            format_func=lambda value: f"PMID {value} · {papers[value]}",
                            key=f"trial-graph-shared-paper:{view_key}:{page}:{item['nct']}")
        if pmid:
            open_linked_trial(item["nct"], pmid)
        return
    if "link" not in item:
        st.subheader(f"Trial {nct}")
        display_rows([dict(trial)], "trial", nct, trial["source_url"])
        return

    link = item["link"]
    st.session_state[active_key] = link["pmid"]
    st.subheader("Paper label and evidence")
    comparison = st.session_state.get("ontology_comparison")
    if comparison and (nct, link["pmid"]) == comparison[:2]:
        previous = comparison[2]
        if st.button(f"Back to {previous} · PMID {link['pmid']}", key=f"trial-graph-back:{nct}"):
            open_linked_trial(previous, link["pmid"])
    pmid = link["pmid"]
    related = others_by_paper[pmid] if pmid in pooled_pmids else other_trial_links(conn, nct, [pmid])
    if related:
        base = next(candidate for candidate in visible if candidate["pmid"] == pmid)
        same_paper = [base, *related]
        if any(reviewed_role(candidate)[0] == "pooled" for candidate in same_paper):
            mode = st.radio("Paper view", ["Details", "Compare linked trials"], horizontal=True,
                            key=f"trial-paper-view:{nct}:{pmid}")
            if mode == "Compare linked trials":
                preferred = link["nct_id"]
                if preferred == nct and comparison and (nct, pmid) == comparison[:2]:
                    preferred = comparison[2]
                show_paper_comparison(conn, pmid, same_paper, nct, preferred)
                return
    st.text(link["title"])
    if link["pmid"] in pooled_pmids:
        linked_ids = sorted({other["nct_id"] for other in related} | {nct})
        linked_ids.remove(link["nct_id"])
        st.caption(f"Other saved NCT links · {', '.join(linked_ids)}" if linked_ids else
                   "No other NCT links for this pooled paper are saved in SQLite.")
    passage = item.get("evidence")
    show_paper_detail(conn, link, key, evidence=[passage] if passage else None,
                      expand_evidence=bool(passage))
