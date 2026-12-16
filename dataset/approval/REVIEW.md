# Trial–paper dataset for approval

One row means “this PMID is a candidate for this NCT ID.” A paper associated with two study IDs gets two rows because its role can differ by study. A trial with no candidates stays in the trial inventory and contributes zero paper rows.

## Snapshot for Dec 16, 2026

| Metric | Count |
| --- | ---: |
| Candidate trial IDs | 400 |
| Trials with at least one candidate paper | 235 |
| Trials with no candidate found by these searches | 165 |
| Unique PubMed papers | 797 |
| Trial–paper pairs | 827 |
| Pairs discovered through PubMed beyond the registry references | 75 |
| Pairs with an abstract | 806 |
| Human-approved labels | 0 |

The rules proposed 48 primary, 3 follow-up, 11 pooled and 3 mention links. Another 762 pairs need review. These counts describe the rules' current output. They are not a reference label distribution. The inventory and paper file passed uniqueness and join checks, and two direct per-ID PubMed searches matched their batched-search results.

## Scope to approve

The snapshot includes completed interventional oncology candidates registered in ClinicalTrials.gov with at least one site in India. It combines the indexed *Neoplasms* condition with a search for cancer terms in the registered condition field. The second route recovers MONALEESA-7, which the indexed search alone missed. The cohort includes multinational studies with Indian sites. Confirm oncology eligibility in the trial inventory before drawing the training and evaluation samples. [ClinicalTrials.gov download guide](https://clinicaltrials.gov/data-api/how-download-study-records)

For each NCT ID, the candidate list combines registry-listed PMIDs and an exact-NCT search in PubMed's indexed IDs and title/abstract search fields. Deduplication uses `(nct_id, pmid)`. The query can miss papers with no searchable ID or registry reference. It excludes CTRI-only trials. [PubMed guide](https://pubmed.ncbi.nlm.nih.gov/help/)

## Files

- [trials.csv](trials.csv) has one row per NCT ID, including registered primary outcomes and counts of linked papers.
- [trial_papers.csv](trial_papers.csv) has one row per candidate pair, its sources, the current rules proposal, evidence locations and blank reviewer fields. It records which abstract sections are available and links to the underlying text.
- [review_sample.csv](review_sample.csv) contains 20 example links across 16 trial IDs with the same editable reviewer columns. It includes the four familiar MONALEESA-7 roles, the planned secondary outcome, and two separate trial links to the same paper.
- [manifest.json](manifest.json) records the search scope, timestamp, counts and classifier version.

## Decisions for discussion

1. **Scope.** Keep all candidate trials in the inventory and screen eligibility before sampling. Decide whether India-site trials are sufficient for the first release or whether CTRI-only studies belong in a separate later cohort.
2. **Labels.** Choose whether a planned secondary endpoint or subgroup analysis gets its own label. Keep clear secondary reports distinct from papers whose evidence remains unresolved. Use the sample to agree on where that line belongs.
3. **Training size.** Start with a small shared annotation round, then draw about 200–400 reviewed pairs from roughly 40–60 trials if the label definitions hold up. Reserve the 20 evaluation trials before selecting training pairs. Keep different trials that share a pooled paper together when assigning sets.

The rules proposal is available for comparison. Review the actual evidence and record the human label independently before training. The approval export uses PubMed abstract evidence locations and links to the sources. Full-text retrieval and annotation can be targeted to the selected rows.

## Rebuild

From the repository:

```powershell
.\.venv\Scripts\python.exe -m tracker.build_dataset --output dataset/approval
```

The builder refreshes the candidate inventory, paper file and manifest. Save any completed reviewer annotations separately before generating a new snapshot.
