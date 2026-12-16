"""Compare the saved classifications of one paper across two trials."""

import streamlit as st

from tracker import sources
from tracker.rules import ROLES
from ui.ontology_records import current_evidence, reviewed_role, show_evidence_passage


def comparison_fields(link):
    role, status = reviewed_role(link)
    return {
        "Paper label": ROLES.get(role, status),
        "Review status": status,
        "Proposed label": ROLES.get(link["proposed_role"], "Needs review"),
        "Classification reason": link["reason"],
        "Reviewer note": link["review_reason"] or "",
    }


def passage_key(row):
    """Ignore the database ID and normalize spacing across saved copies."""
    return (row["kind"], row["section"], row["source_format"], row["source_url"],
            row["locator"], " ".join(row["excerpt"].split()))


def comparison_differences(left_fields, right_fields, left_passages, right_passages):
    changed = {field for field, value in left_fields.items() if value != right_fields[field]}
    left_keys = {passage_key(row) for row in left_passages}
    right_keys = {passage_key(row) for row in right_passages}
    return changed, left_keys & right_keys, left_keys - right_keys, right_keys - left_keys


def show_paper_comparison(conn, pmid, links, current_nct, preferred_nct):
    by_nct = {link["nct_id"]: link for link in links}
    key = f"pooled-comparison:{current_nct}:{pmid}"
    current_options = list(by_nct)
    left_col, right_col = st.columns(2)
    left_id = left_col.selectbox("First trial", current_options, index=current_options.index(current_nct),
                                 key=f"{key}:left")
    right_options = [nct for nct in current_options if nct != left_id]
    # Key by the left choice so a change can never leave the same trial on both sides.
    right_index = right_options.index(preferred_nct) if preferred_nct in right_options else 0
    right_id = right_col.selectbox("Second trial", right_options, index=right_index,
                                   key=f"{key}:right:{left_id}")

    left, right = by_nct[left_id], by_nct[right_id]
    st.markdown(f"[Shared paper · PubMed {pmid} ↗]({sources.PUBMED}/{pmid}/)")
    st.text(left["title"])
    left_fields, right_fields = comparison_fields(left), comparison_fields(right)
    left_passages = current_evidence(conn, left["link_id"])
    right_passages = current_evidence(conn, right["link_id"])
    changed, shared, left_only, right_only = comparison_differences(
        left_fields, right_fields, left_passages, right_passages,
    )
    differences = [field.lower() for field in left_fields if field in changed]
    if left_only or right_only:
        differences.append("saved evidence")
    if differences:
        st.warning(f"Differs between trials · {', '.join(differences)}")
    else:
        st.success("The saved labels, reasons and evidence match.")
    st.caption("Shared passages match on excerpt, evidence type and source location.")

    left_panel, right_panel = st.columns(2)
    for column, link, fields, passages, only in (
        (left_panel, left, left_fields, left_passages, left_only),
        (right_panel, right, right_fields, right_passages, right_only),
    ):
        with column, st.container(border=True):
            nct = link["nct_id"]
            st.subheader(nct)
            st.markdown(f"[Trial registry record ↗]({sources.REGISTRY}/study/{nct})")
            for field, value in fields.items():
                if field == "Reviewer note" and not value and field not in changed:
                    continue
                badge = " · :orange[Different]" if field in changed else ""
                st.markdown(f"**{field}**{badge}")
                st.text(value or "No note recorded.")
            st.markdown("**Saved evidence**")
            st.caption(f"{len(shared)} shared · {len(only)} only for this trial")
            if not passages:
                st.info("No current evidence saved for this trial–paper link.")
            ordered = sorted(passages, key=lambda row: passage_key(row) in shared)
            for index, row in enumerate(ordered):
                unique = passage_key(row) in only
                show_evidence_passage(row, f"{key}:{nct}", badge="Only for this trial" if unique else "Shared",
                                      expanded=index == 0)
