# MONALEESA-7 evidence tracker

The offline pilot opens on `NCT02278120` with four curated papers and four Indian sites. Expand a paper to see its label, reason, clickable source passages and review history. Excerpts and summaries are marked separately. The local fixture runs through the Python classifier and checks each result against the curated role.

## Run on Windows

```powershell
python -m venv .venv
.\.venv\Scripts\python.exe -m pip install -r requirements.txt
.\.venv\Scripts\python.exe -m tracker seed
.\.venv\Scripts\python.exe -m streamlit run streamlit_app.py
```

Open [the local Streamlit page](http://localhost:8501). Select **SQLite tables** in the sidebar, then choose a table. Expand **Columns and relationships** to inspect primary and foreign keys. The database file is `data/evidence.sqlite3`. You can also print table counts and the absolute database path.

```powershell
.\.venv\Scripts\python.exe -m tracker tables
```

`trial_publication` is the join between `trial` and `publication`. Use `link_id` to find a pair’s rows in `evidence` and `review_event`. The pooled publication appears once in `publication` and once per contributing trial in `trial_publication`.

## Fetch and classify a trial

In Streamlit, enter any valid NCT ID and click **Fetch and classify**. Expand a paper to see its proposed label, clickable evidence and the reason for any **Needs review** decision. Source failures appear under **Source coverage**.

The CLI uses the same workflow. For example:

```powershell
.\.venv\Scripts\python.exe -m tracker refresh NCT02142738
```

The refresh searches ClinicalTrials.gov and PubMed, then attempts Europe PMC XML for rule-proposed follow-ups and unresolved candidates with a PubMed-linked PMCID. `--abstract-only` skips XML requests. The hybrid combines the registry-aware rules with a local text classifier that uses the PubMed abstract and registered primary outcomes. Model signals show a passage whose removal lowered the model's score. Review decisions remain in the review history across refreshes.

The app loads the trusted local model from `data/training/evaluation/text_classifier.joblib`. If that file is missing, refresh shows a warning and uses the rules. See the [training instructions](dataset/approval/REVIEW.md#supervised-comparison) to recreate the artifact from the reviewed data. The model was trained on oncology papers, and evaluation used the four resolved roles from the review dataset.

## Optional LLM

The default workflow needs no LLM or API key. To use an existing LLM adapter in Streamlit, set `EVIDENCE_LLM_ADAPTER` to `your_module:your_function` before starting the app and select the optional checkbox when fetching. In the CLI, pass `--assistant your_module:your_function` to `refresh`. The callable receives the trial fields, ambiguity reason, allowed roles and selected passages with numeric indices. It may return `None` to abstain or a dictionary with `role`, `reason` and `passage_indices`. Valid suggestions are shown separately for human review.
