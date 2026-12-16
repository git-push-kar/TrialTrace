"""Build an approval snapshot of India-oncology trial–paper candidates."""

import argparse
import csv
import json
import time
from collections import Counter, defaultdict
from datetime import datetime, timezone
from pathlib import Path
from urllib.error import HTTPError, URLError

from defusedxml import ElementTree as XML

from tracker import sources
from tracker.rules import RULE_VERSION, classify, trial_ids

TERM = ("AREA[StudyType]INTERVENTIONAL AND AREA[LocationCountry]India AND "
        "(AREA[ConditionMeshTerm]Neoplasms OR AREA[Condition](cancer OR carcinoma OR melanoma OR "
        "lymphoma OR leukemia OR leukaemia OR sarcoma OR myeloma OR glioma OR glioblastoma OR "
        "mesothelioma OR neoplasm OR tumor OR tumour))")
FIELDS = ("NCTId,BriefTitle,Acronym,Condition,StudyType,OverallStatus,CompletionDate,"
          "LocationCountry,PrimaryOutcomeMeasure,SecondaryOutcomeMeasure,ReferencePMID,ReferenceType")


def request(call, *args, **params):
    for attempt in range(3):
        try:
            return call(*args, **params)
        except HTTPError as error:
            if error.code not in (429, 500, 502, 503, 504) or attempt == 2:
                raise
        except (URLError, TimeoutError):
            if attempt == 2:
                raise
        time.sleep(1 + attempt)


def pubmed(operation, **params):
    time.sleep(0.36)
    return request(sources.eutils, operation, **params)


def batches(items, size):
    for start in range(0, len(items), size):
        yield items[start:start + size]


def registry_trials():
    records = []
    params = {"query.term": TERM, "filter.overallStatus": "COMPLETED",
              "pageSize": 1000, "fields": FIELDS, "countTotal": "true"}
    while True:
        body = json.loads(request(sources.fetch, f"{sources.REGISTRY}/api/v2/studies", **params))
        records.extend(body["studies"])
        token = body.get("nextPageToken")
        if not token:
            return records, body.get("totalCount")
        params["pageToken"] = token


def search_group(ids):
    term = " OR ".join(f'("{nct}"[si] OR "{nct}"[tiab])' for nct in ids)
    pmids = []
    while True:
        result = json.loads(pubmed("esearch", term=term, retmode="json",
                                   retmax=500, retstart=len(pmids)))["esearchresult"]
        if "errorlist" in result:
            raise ValueError(result["errorlist"])
        found = result["idlist"]
        pmids.extend(found)
        if len(pmids) >= int(result["count"]):
            return pmids
        if not found:
            raise ValueError("PubMed search ended before returning its reported count.")


def article_identifiers(record):
    locations = (
        "MedlineCitation/Article/ArticleTitle",
        "MedlineCitation/Article/Abstract/AbstractText",
        "MedlineCitation/OtherAbstract/AbstractText",
        "MedlineCitation/KeywordList/Keyword",
        "MedlineCitation/Article/DataBankList/DataBank/AccessionNumberList/AccessionNumber",
    )
    return {nct for location in locations for node in record.findall(location)
            for nct in trial_ids(sources.xml_text(node))}


def write_csv(path, fields, rows):
    with path.open("w", newline="", encoding="utf-8-sig") as file:
        writer = csv.DictWriter(file, fieldnames=fields)
        writer.writeheader()
        writer.writerows(rows)


def build(output):
    snapshot_at = datetime.now(timezone.utc).isoformat(timespec="seconds")
    records, registry_total = registry_trials()
    eligible = {}
    registry_refs = defaultdict(set)
    for record in records:
        trial, sites, outcomes, references = sources.registry_record(record)
        if not sites or trial["study_type"] != "INTERVENTIONAL" or trial["status"] != "COMPLETED":
            continue
        nct = trial["nct_id"]
        eligible[nct] = (trial, len(sites), outcomes)
        for ref in references:
            if ref.get("pmid"):
                registry_refs[nct, ref["pmid"]].add(ref.get("type") or "unspecified")

    print(f"{len(eligible)} trial records checked. Searching PubMed in batches.", flush=True)
    search_scopes = defaultdict(set)
    for group in batches(sorted(eligible), 20):
        for pmid in search_group(group):
            search_scopes[pmid].update(group)

    pmids = set(search_scopes) | {pmid for _, pmid in registry_refs}
    print(f"Fetching PubMed records for {len(pmids)} unique candidate IDs.", flush=True)
    papers, id_matches = {}, {}
    for group in batches(sorted(pmids, key=int), 100):
        payload = pubmed("efetch", id=",".join(group), retmode="xml")
        papers.update((paper["pmid"], (paper, passages))
                      for paper, passages in sources.parse_pubmed(payload))
        for record in XML.fromstring(payload).findall("PubmedArticle"):
            pmid = record.findtext("MedlineCitation/PMID")
            id_matches[pmid] = article_identifiers(record) & search_scopes.get(pmid, set())

    # A batched hit is assigned only when the article identifies the trial.
    # Resolve the rare remainder with exact, individual NCT searches.
    unresolved = set(search_scopes) - {pmid for pmid, matches in id_matches.items() if matches}
    unresolved_trials = {nct for pmid in unresolved for nct in search_scopes[pmid]}
    for nct in sorted(unresolved_trials):
        for pmid in unresolved.intersection(search_group([nct])):
            id_matches.setdefault(pmid, set()).add(nct)

    pairs = set(registry_refs)
    pairs.update((nct, pmid) for pmid, matches in id_matches.items() for nct in matches)
    trial_counts = Counter(nct for nct, _ in pairs)
    refs_count = Counter(nct for nct, _ in registry_refs)
    paper_rows = []
    for nct, pmid in sorted(pairs, key=lambda pair: (pair[0], int(pair[1]))):
        trial, _, outcomes = eligible[nct]
        paper, passages = papers.get(pmid, ({}, []))
        proposal = classify(trial, outcomes, passages)
        evidence = list(dict.fromkeys(p.locator for _, p in proposal.evidence))
        ref_types = registry_refs.get((nct, pmid), set())
        found_in_pubmed = nct in id_matches.get(pmid, set())
        paper_rows.append({
            "nct_id": nct, "pmid": pmid, "paper_title": paper.get("title"),
            "publication_year": paper.get("year"), "pmcid": paper.get("pmcid"),
            "abstract_sections": "; ".join(dict.fromkeys(p.section for p in passages
                                                         if p.source_format == "PubMed abstract")),
            "registry_reference_types": "; ".join(sorted(ref_types)),
            "pubmed_exact_id_hit": "yes" if found_in_pubmed else "no",
            "text_available": "abstract" if len(passages) > 1 else ("title only" if passages else "unavailable"),
            "rules_proposal": proposal.role or "needs_review",
            "rules_reason": proposal.reason, "evidence_locators": "; ".join(evidence),
            "pubmed_url": f"{sources.PUBMED}/{pmid}/", "registry_url": trial["source_url"],
            "reviewer_label": "", "reviewer_evidence": "", "reviewer_note": "",
        })

    trial_rows = [{
        "nct_id": nct, "trial_title": trial["title"], "condition": trial["condition"],
        "completion_date": trial["completion_date"], "india_sites_listed": sites,
        "registered_primary_outcomes": "; ".join(o["measure"] for o in outcomes if o["category"] == "primary"),
        "registry_reference_count": refs_count[nct], "candidate_paper_count": trial_counts[nct],
        "registry_url": trial["source_url"],
    } for nct, (trial, sites, outcomes) in sorted(eligible.items())]

    manifest = {
        "snapshot_utc": snapshot_at, "registry_query": TERM, "registry_status": "COMPLETED",
        "registry_total": registry_total, "trial_count": len(trial_rows),
        "trials_with_candidates": len(trial_counts),
        "trials_without_candidates": len(trial_rows) - len(trial_counts),
        "registry_pairs": len(registry_refs), "registry_pmids": len({p for _, p in registry_refs}),
        "candidate_pairs": len(pairs), "candidate_pmids": len({p for _, p in pairs}),
        "pubmed_only_pairs": len(pairs - registry_refs.keys()),
        "pairs_with_abstract": sum(row["text_available"] == "abstract" for row in paper_rows),
        "pmids_missing_pubmed_record": sorted(pmids - papers.keys(), key=int),
        "search_hits_without_confirmed_pair": sorted({p for p in unresolved if not id_matches.get(p)}, key=int),
        "rule_version": RULE_VERSION,
        "proposal_counts": dict(Counter(row["rules_proposal"] for row in paper_rows)),
        "human_labels": 0,
    }
    output.mkdir(parents=True, exist_ok=True)
    write_csv(output / "trials.csv", list(trial_rows[0]), trial_rows)
    write_csv(output / "trial_papers.csv", list(paper_rows[0]), paper_rows)
    (output / "manifest.json").write_text(json.dumps(manifest, indent=2) + "\n", encoding="utf-8")
    return manifest


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--output", type=Path, required=True)
    args = parser.parse_args()
    print(json.dumps(build(args.output), indent=2))
