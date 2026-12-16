# TrialTrace

TrialTrace connects clinical trials to the papers that report their results and shows the evidence behind each proposed classification.

The offline pilot opens on `NCT02278120` with four curated papers and four Indian sites. Expand a paper to see its label, reason, clickable source passages and review history. Excerpts and summaries are marked separately. The local fixture runs through the Python classifier and checks each result against the curated role.

## Workspace design

| Where | What it shows | Why it sits there |
| --- | --- | --- |
| Sidebar | Trial evidence, SQLite tables, and a searchable saved-trial picker | Move between research and data inspection, or open a saved trial directly. |
| Top of the trial view | NCT lookup, source refresh, trial identity, and paper counts | Make the two retrieval actions easy to find and show how much of the evidence needs review. |
| Main results | Paper search, classification filters, excerpts, and the review form inside each paper | Keep the proposed label, supporting sources, and review decision together. |
| Trial details | Sponsor, condition, enrollment, registered outcomes, sites, and source coverage | Keep registry context available alongside the papers, with details expandable on demand. |
| SQLite tables | Paginated rows, CSV download, and schema and foreign-key inspection | Make the underlying records inspectable even when a table contains hundreds of rows. |
| Ontology | Source websites, how their data flows into SQLite, trial–paper roles, and table schemas | Trace a proposed classification from its registry context and paper evidence to the saved link and review. |

In **Ontology**, enter an NCT ID and choose **Open trial**. Saved trials open locally, and a new ID uses the live fetch and classification workflow. Click a node or arrow, or use **Inspect a table or connection** to see the same records. For a paper-related selection, pick a PMID to see the reason and source-linked passages for that trial–paper pair. The **Review snapshot** arrow shows the evidence IDs recorded when reviewers made their decisions.

The default **Trial records** view draws the selected NCT ID, each PMID and its saved evidence as nodes. Paper arrows show the reviewed label when available or the current proposal. **Paper relationships** filters the graph and **Paper page** shows the next set of papers. Click a teal NCT node for a pooled paper to open that trial’s graph at the same PMID and compare its label and evidence. If the node shares several visible papers and none is selected, choose which PMID to carry over. The **Sources and context** and **SQLite tables** views show schema-level connections and provenance.

Select a pooled paper and switch **Paper view** to **Compare linked trials** to see two saved trial–paper links side by side. The comparison highlights different labels, review statuses, reasons and evidence. Expand any passage to read it and open its source.

The visual design uses violet for navigation and primary actions, teal for verified results, and amber for items requiring review. Every status also has a text label. On narrow screens the summary tiles use two columns and the trial details stack after the papers.

## Run on Windows

```powershell
python -m venv .venv
.\.venv\Scripts\python.exe -m pip install -r requirements.txt
.\.venv\Scripts\python.exe -m tracker seed
.\.venv\Scripts\python.exe -m streamlit run streamlit_app.py
```

Open [TrialTrace locally](http://localhost:8501). Select **SQLite tables** in the sidebar, then choose a table. Expand **Columns and relationships** to inspect primary and foreign keys. The database file is `data/evidence.sqlite3`. You can also print table counts and the absolute database path.

```powershell
.\.venv\Scripts\python.exe -m tracker tables
```

`trial_publication` is the join between `trial` and `publication`. Use `link_id` to find a pair’s rows in `evidence` and `review_event`. The pooled publication appears once in `publication` and once per contributing trial in `trial_publication`.

## Fetch and classify a trial

In TrialTrace, enter any valid NCT ID and click **Fetch and classify**. The app opens saved results when available and fetches an uncached trial from its sources. Use **Refresh from sources** to update a saved trial. Expand a paper to see its proposed label, clickable evidence and the reason for any **Needs review** decision. Source failures appear under **Source coverage**.

The CLI uses the same workflow. For example:

```powershell
.\.venv\Scripts\python.exe -m tracker refresh NCT02142738
```

The refresh searches ClinicalTrials.gov and PubMed, then attempts Europe PMC XML for rule-proposed follow-ups and unresolved candidates with a PubMed-linked PMCID. `--abstract-only` skips XML requests. The hybrid combines the registry-aware rules with a local text classifier that uses the PubMed abstract and registered primary outcomes. Model signals show a passage whose removal lowered the model's score. Review decisions remain in the review history across refreshes.

TrialTrace ships with the trained model at `data/training/evaluation/text_classifier.joblib`. A fresh clone can use the hybrid classifier after installing the dependencies in `requirements.txt`. If the model file is missing, refresh shows a warning and uses the rules. The model was trained on oncology papers and evaluated on the four resolved roles from the review dataset. [Training and evaluation instructions](dataset/approval/REVIEW.md#supervised-comparison)

To populate the SQLite cache in bulk, run the following command. It covers all IDs in the approval snapshot plus trials already in SQLite, combines the known paper links with registry references, and uses cached PubMed records when available. It fetches missing records and saves the proposed labels and evidence. Add `--refresh-registry` to fetch a fresh set of registry records before importing. For a fresh PubMed search and any available Europe PMC full text for a particular trial, use **Refresh from sources**.

```powershell
.\.venv\Scripts\python.exe -m tracker.preload
```

## Optional LLM

The default workflow needs no LLM or API key. To use an existing LLM adapter in Streamlit, set `EVIDENCE_LLM_ADAPTER` to `your_module:your_function` before starting the app and select the optional checkbox when fetching. In the CLI, pass `--assistant your_module:your_function` to `refresh`. The callable receives the trial fields, ambiguity reason, allowed roles and selected passages with numeric indices. It may return `None` to abstain or a dictionary with `role`, `reason` and `passage_indices`. Valid suggestions are shown separately for human review.
