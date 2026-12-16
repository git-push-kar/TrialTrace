"""Export reviewed roles with source text and separate unresolved pairs."""

import argparse
import csv
from pathlib import Path

from tracker.build_dataset import batches, pubmed, write_csv
from tracker.rules import ROLES
from tracker.sources import parse_pubmed
from tracker.text_features import evidence_text


def read_rows(path):
    with path.open(encoding="utf-8-sig", newline="") as file:
        return list(csv.DictReader(file))


def fetch_abstracts(snapshot, input_xml):
    pmids = sorted({row["pmid"] for row in read_rows(snapshot / "trial_papers.csv")}, key=int)
    input_xml.mkdir(parents=True, exist_ok=True)
    for index, group in enumerate(batches(pmids, 100)):
        path = input_xml / f"pubmed-{index:02}.xml"
        if path.exists():
            cached = {paper["pmid"] for paper, _ in parse_pubmed(path.read_bytes())}
            if cached == set(group):
                continue
        payload = pubmed("efetch", id=",".join(group), retmode="xml")
        found = {paper["pmid"] for paper, _ in parse_pubmed(payload)}
        if found != set(group):
            raise ValueError(f"PubMed batch {index} did not contain all requested article records.")
        path.write_bytes(payload)


def export(snapshot, input_xml, output):
    trials = {r["nct_id"]: r for r in read_rows(snapshot / "trials.csv")}
    pairs = read_rows(snapshot / "trial_papers.csv")
    reviews = {(r["nct_id"], r["pmid"]): r for r in read_rows(snapshot / "source_reviews.csv")}
    known_pairs = {(r["nct_id"], r["pmid"]) for r in pairs}
    if reviews.keys() - known_pairs:
        raise ValueError("A source review does not match the current trial–paper snapshot.")
    articles = {}
    for path in sorted(input_xml.glob("pubmed-*.xml")):
        articles.update((paper["pmid"], passages) for paper, passages in parse_pubmed(path.read_bytes()))
    if not articles:
        raise ValueError("No PubMed XML records found.")
    training, index, unclear, outside, unchecked = [], [], [], [], []
    for pair in pairs:
        nct, pmid = pair["nct_id"], pair["pmid"]
        review = reviews.get((nct, pmid))
        identifiers = {"nct_id": nct, "pmid": pmid, "pubmed_url": pair["pubmed_url"]}
        if not review:
            unchecked.append(identifiers)
            continue
        role = review["verdict"]
        if role != pair["reviewer_label"]:
            raise ValueError(f"Review mismatch for {nct} / {pmid}.")
        text = evidence_text(trials[nct], articles.get(pmid, []))
        if role in ROLES and text:
            training.append({"X": text, "Y": role})
            index.append({"row_number": len(training), **identifiers})
        else:
            target = outside if role == "outside_taxonomy" else unclear
            target.append({
                **identifiers, "verdict": role,
                "reason": ("No extracted PubMed abstract for this resolved label."
                           if role in ROLES else review["evidence"]),
                "evidence_locator": review["evidence_locator"],
            })
    output.mkdir(parents=True, exist_ok=True)
    identifier_fields = ["nct_id", "pmid", "pubmed_url"]
    disposition_fields = identifier_fields + ["verdict", "reason", "evidence_locator"]
    write_csv(output / "training.csv", ["X", "Y"], training)
    write_csv(output / "training_index.csv", ["row_number", *identifier_fields], index)
    write_csv(output / "unclear.csv", disposition_fields, unclear)
    write_csv(output / "outside_taxonomy.csv", disposition_fields, outside)
    write_csv(output / "unchecked.csv", identifier_fields, unchecked)
    print(f"{len(training)} training rows, {len(unclear)} unclear or missing text, "
          f"{len(outside)} outside taxonomy, {len(unchecked)} unchecked.")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--snapshot", type=Path, default=Path("dataset/approval"))
    parser.add_argument("--pubmed-xml", type=Path, default=Path("data/annotation"))
    parser.add_argument("--output", type=Path, default=Path("data/training"))
    parser.add_argument("--fetch", action="store_true", help="Fetch missing PubMed XML batches")
    args = parser.parse_args()
    if args.fetch:
        fetch_abstracts(args.snapshot, args.pubmed_xml)
    export(args.snapshot, args.pubmed_xml, args.output)
