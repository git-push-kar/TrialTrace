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

In Streamlit, enter any valid NCT ID and click **Fetch and classify**. The page shows the live trial record, paper proposals and evidence. Source failures appear under **Source coverage**, and available records remain usable.

The CLI uses the same workflow. For example:

```powershell
.\.venv\Scripts\python.exe -m tracker refresh NCT02142738
```

The refresh searches ClinicalTrials.gov and PubMed, then attempts Europe PMC XML for proposed follow-ups and unresolved candidates with a PubMed-linked PMCID. `--abstract-only` skips XML requests. Refresh adds candidates and updates rules proposals while keeping review decisions. Newly discovered papers can appear under **Needs review**.

## Optional LLM

The app and default CLI need no model or API key. To test an existing model adapter, pass `--assistant your_module:your_function` to `refresh`. The callable receives a dictionary containing the relevant trial fields, ambiguity reason, allowed roles and selected passages with numeric indices. It may return `None` to abstain or a dictionary with `role`, `reason` and `passage_indices`. Valid suggestions are saved for human review. Streamlit renders the stored records with Python.

This pilot uses targeted rules and evidence excerpts. The 20-trial evaluation and broad extraction of numerical results are later milestones.
