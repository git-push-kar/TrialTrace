"""Classify all known trials and papers into the local SQLite cache."""

import argparse
import json
from collections import Counter, defaultdict
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

from tracker import hybrid, service, sources, store
from tracker.build_dataset import FIELDS, TERM, batches, pubmed, request
from tracker.export_training import read_rows
from tracker.rules import Passage, classify

REGISTRY_FIELDS = (
    FIELDS + ",LocationFacility,LocationCity,LocationState,LeadSponsorName,EnrollmentCount,"
    "PrimaryOutcomeTimeFrame,SecondaryOutcomeTimeFrame"
)


def registry_records(path, refresh):
    if path.exists() and not refresh:
        return json.loads(path.read_text(encoding="utf-8"))
    records = []
    params = {"query.term": TERM, "filter.overallStatus": "COMPLETED",
              "pageSize": 200, "fields": REGISTRY_FIELDS}
    while True:
        page = json.loads(request(sources.fetch, f"{sources.REGISTRY}/api/v2/studies", **params))
        records.extend(page["studies"])
        if not page.get("nextPageToken"):
            break
        params["pageToken"] = page["nextPageToken"]
    path.write_text(json.dumps(records), encoding="utf-8")
    return records


def load_papers(cache, pmids):
    papers = {}
    for path in sorted(cache.glob("*pubmed-*.xml")):
        papers.update((paper["pmid"], (paper, passages))
                      for paper, passages in sources.parse_pubmed(path.read_bytes()))
    for group in batches(sorted(pmids - papers.keys(), key=int), 100):
        payload = pubmed("efetch", id=",".join(group), retmode="xml")
        papers.update((paper["pmid"], (paper, passages))
                      for paper, passages in sources.parse_pubmed(payload))
        (cache / f"preload-pubmed-{group[0]}.xml").write_bytes(payload)
    missing = pmids - papers.keys()
    if missing:
        raise ValueError(f"PubMed returned no record for {', '.join(sorted(missing))}.")
    return papers


def preload(snapshot, cache, refresh_registry=False):
    snapshot_trials = {row["nct_id"] for row in read_rows(snapshot / "trials.csv")}
    origins = defaultdict(dict)
    for row in read_rows(snapshot / "trial_papers.csv"):
        nct, pmid = row["nct_id"], row["pmid"]
        found = {f"ClinicalTrials.gov {kind.lower()} reference"
                 for kind in row["registry_reference_types"].split("; ") if kind}
        if row["pubmed_exact_id_hit"] == "yes":
            found.add("PubMed NCT search")
        origins[nct][pmid] = found

    with store.database() as conn:
        store.initialize(conn)
        local_trials = {row["nct_id"] for row in store.rows(conn, "SELECT nct_id FROM trial")}
        for row in store.rows(conn, "SELECT nct_id, pmid, discovery_sources FROM trial_publication"):
            origins[row["nct_id"]].setdefault(row["pmid"], set()).update(
                json.loads(row["discovery_sources"]))
        cached_full_text = defaultdict(list)
        for row in store.rows(conn, """
            SELECT DISTINCT l.pmid, e.section, e.locator, e.excerpt, e.source_url, e.source_format
            FROM evidence e JOIN trial_publication l USING(link_id)
            WHERE e.is_current=1 AND e.source_format='Europe PMC XML'
            ORDER BY e.evidence_id
        """):
            cached_full_text[row["pmid"]].append(Passage(
                row["section"], row["locator"], row["excerpt"], row["source_url"], row["source_format"]))

    cache.mkdir(parents=True, exist_ok=True)
    trials = {}
    scope = snapshot_trials | local_trials
    for record in registry_records(cache / "registry-cache.json", refresh_registry):
        trial, sites, outcomes, refs = sources.registry_record(record)
        if trial["nct_id"] in scope:
            trials[trial["nct_id"]] = trial, sites, outcomes, refs
    missing = sorted(scope - trials.keys())
    with ThreadPoolExecutor(max_workers=3) as executor:
        for nct, fetched in zip(missing, executor.map(service.registry_trial, missing), strict=True):
            trials[nct] = fetched
    print(f"Registry records ready for {len(trials)} trials.", flush=True)
    for nct, (_, _, _, refs) in trials.items():
        for pmid, ref_origins in service.registry_origins(refs).items():
            origins[nct].setdefault(pmid, set()).update(ref_origins)

    pmids = {pmid for pairs in origins.values() for pmid in pairs}
    papers = load_papers(cache, pmids)
    model = hybrid.load_model()
    print(f"Classifying {sum(map(len, origins.values()))} links across {len(pmids)} distinct papers.",
          flush=True)
    proposals = {}
    counts = Counter()
    for nct, (trial, _, outcomes, _) in sorted(trials.items()):
        links = []
        for pmid, found in sorted(origins[nct].items()):
            paper, passages = papers[pmid]
            full = cached_full_text[pmid]
            rule_proposal = classify(trial, outcomes, passages)
            proposal, access = service.classify_paper(trial, outcomes, passages, full, rule_proposal, model)
            if full:
                access = "Abstract and saved full-text excerpts" if len(passages) > 1 else (
                    "Title and saved full-text excerpts")
            counts[proposal.role or hybrid.ABSTAIN] += 1
            # Each known link is classified under its own trial context.
            links.append((trial, paper, found, proposal, access, None))
        proposals[nct] = links

    with store.database() as conn:
        conn.execute("BEGIN IMMEDIATE")
        for nct, links in proposals.items():
            trial, sites, outcomes, _ = trials[nct]
            store.store_trial(conn, trial, sites, outcomes)
            service.write_links(conn, links, refreshed_nct=nct)
            conn.execute("""
                INSERT INTO source_run(nct_id, provider, status, details) VALUES (?, ?, ?, ?)
                """, (nct, "Local snapshot", "ok", f"{len(links)} candidate pairs classified "
                      f"with {hybrid.HYBRID_VERSION}. Registry and PubMed records saved locally."))
    return {"trials": len(trials), "papers": len(pmids), "pairs": sum(counts.values()),
            "proposals": dict(counts)}


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--snapshot", type=Path, default=Path("dataset/approval"))
    parser.add_argument("--cache", type=Path, default=Path("data/annotation"))
    parser.add_argument("--refresh-registry", action="store_true")
    args = parser.parse_args()
    print(json.dumps(preload(args.snapshot, args.cache, args.refresh_registry), indent=2))
