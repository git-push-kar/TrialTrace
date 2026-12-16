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
| Pairs source-reviewed by the assistant, pending human approval | 827 |
| Human-approved labels | 0 |

The rules proposed 48 primary, 3 follow-up, 11 pooled and 3 mention links. Another 762 pairs need review. These counts describe the rules' current output. They are not a reference label distribution. The inventory and paper file passed uniqueness and join checks, and two direct per-ID PubMed searches matched their batched-search results.

## Scope to approve

The snapshot includes completed interventional oncology candidates registered in ClinicalTrials.gov with at least one site in India. It combines the indexed *Neoplasms* condition with a search for cancer terms in the registered condition field. The second route recovers MONALEESA-7, which the indexed search alone missed. The cohort includes multinational studies with Indian sites. Confirm oncology eligibility in the trial inventory before drawing the training and evaluation samples. [ClinicalTrials.gov download guide](https://clinicaltrials.gov/data-api/how-download-study-records)

For each NCT ID, the candidate list combines registry-listed PMIDs and an exact-NCT search in PubMed's indexed IDs and title/abstract search fields. Deduplication uses `(nct_id, pmid)`. The query can miss papers with no searchable ID or registry reference. It excludes CTRI-only trials. [PubMed guide](https://pubmed.ncbi.nlm.nih.gov/help/)

## Files

- [trials.csv](trials.csv) has one row per NCT ID, including registered primary outcomes and counts of linked papers.
- [trial_papers.csv](trial_papers.csv) has one row per candidate pair, its sources, the current rules proposal and evidence locations. All 827 rows now have an assistant-reviewed verdict or disposition pending human approval.
- [review_sample.csv](review_sample.csv) contains 20 source-reviewed links across 16 trial IDs. It includes the four MONALEESA-7 roles, the planned secondary outcome and two links to the same paper.
- [source_reviews.csv](source_reviews.csv) records all 827 source checks with evidence locations, links and verdicts for approval.
- [evidence_verdict_examples.csv](evidence_verdict_examples.csv) contains 18 review examples in two columns. `evidence` is a short source-grounded summary. `verdict` is the provisional role. Six resolved out-of-scope cases and five unresolved cases remain in the audit file.
- [manifest.json](manifest.json) records the search scope, timestamp, counts and classifier version.

## Decisions for discussion

1. **Scope.** Keep all candidate trials in the inventory and screen eligibility before sampling. Decide whether India-site trials are sufficient for the first release or whether CTRI-only studies belong in a separate later cohort.
2. **Labels.** Choose whether a planned secondary endpoint or subgroup analysis gets its own label. Keep clear secondary reports distinct from papers whose evidence remains unresolved. Use the sample to agree on where that line belongs.
3. **Training size.** Start with a small shared annotation round, then draw about 200–400 reviewed pairs from roughly 40–60 trials if the label definitions hold up. Reserve the 20 evaluation trials before selecting training pairs. Keep different trials that share a pooled paper together when assigning sets.

The rules proposal is available for comparison. Review the actual evidence and record the human label independently before training. The approval export uses PubMed abstract evidence locations and links to the sources. Full-text retrieval and annotation can be targeted to the selected rows.

The two-column file demonstrates how compact model input can be. Use it as a review example. For a live classifier, the actual model input should come from the same passage extractor in training and prediction, with brief registry context in the evidence text when useful. The reviewer-selected rationale is available for checking evidence quality or training a passage selector. Keep IDs and URLs in the audit file for provenance and held-out trial splits.

## Extracted training snapshot

Generate the local files from the source-reviewed verdicts and PubMed XML:

```powershell
.\.venv\Scripts\python.exe -m tracker.export_training --fetch
```

`data/training/training.csv` has exactly `X` and `Y`. X contains extracted PubMed abstract passages with section names, the target trial ID and its registered primary outcomes. Y is an assistant-reviewed role pending human approval.

| Output | Pairs |
| --- | ---: |
| Training rows with source text and a resolved role | 308 |
| Unclear verdicts or missing extracted abstract text | 82 |
| Outside the four-role training taxonomy | 437 |
| Unchecked | 0 |

The unclear file includes 81 unresolved verdicts and one resolved link without a PubMed abstract. Use `training_index.csv` to group by NCT ID and shared PMID when preparing a held-out split. The training export has used PubMed abstracts consistently. Full-text passages used in selected reviews are documented in the source review log.

## Supervised comparison

The evaluation uses five held-out folds grouped by trial and shared PMID across the full candidate snapshot. Each prediction comes from a model fit on other trial components. It compares a TF-IDF logistic regression baseline with the Python rules and reports per-role metrics, confusion counts and individual errors. The all-data model is refit after the comparison.

```powershell
.\.venv\Scripts\python.exe -m pip install scikit-learn==1.7.2
.\.venv\Scripts\python.exe -m tracker.train_classifier
```

Outputs are under `data/training/evaluation`. For predictions with the saved model, apply `tracker.train_classifier.mask_identifiers` to each X string before calling `predict`. The grouped comparison uses provisional verdicts from the four resolved roles.

## Rules and text model hybrid

Run the hybrid after generating the supervised benchmark.

```powershell
.\.venv\Scripts\python.exe -m tracker.evaluate_hybrid
```

The evaluation checks that the pairs, fold assignments, and standalone predictions match the saved benchmark. The files in `data/training/hybrid_evaluation` include the three confusion matrices, individual errors, and the passage and source link for each hybrid decision supported by a source cue.

## Rebuild

From the repository:

```powershell
.\.venv\Scripts\python.exe -m tracker.build_dataset --output dataset/approval
```

The builder refreshes the candidate inventory, paper file and manifest. Save any completed reviewer annotations separately before generating a new snapshot.
