# TrialTrace

TrialTrace connects clinical trials to the papers that report their results. Enter an NCT ID to find primary reports, follow-up analyses, pooled papers and mentions. Every proposed label comes with a reason and, where available, source excerpts you can inspect.

The bundled snapshot contains **408 trials, 866 papers and 923 trial–paper links**. The snapshot starts with completed interventional oncology trials with sites in India and includes additional saved linked trials. The live workflow accepts any valid ClinicalTrials.gov NCT ID.

## Quick start

Use Python 3.11. From the repository root, create a virtual environment and install the dependencies. Once installed, you can browse the bundled records and run the local classifier without retraining.

**Windows PowerShell**

```powershell
python -m venv .venv
.\.venv\Scripts\python.exe -m pip install -r requirements.txt
.\.venv\Scripts\python.exe -m streamlit run streamlit_app.py
```

**macOS and Linux**

```bash
python3 -m venv .venv
.venv/bin/python -m pip install -r requirements.txt
.venv/bin/python -m streamlit run streamlit_app.py
```

Open [TrialTrace locally](http://localhost:8501). Start with **MONALEESA-7** (`NCT02278120`), which opens by default, or choose **Open a saved trial** in the sidebar. Saved trials open from SQLite. Following a source link in your browser requires internet access.

## Explore the evidence

| View | What you can do |
| --- | --- |
| **Trial evidence** | Search by NCT ID, filter papers by role or PMID, and expand a paper to read its classification reason and source excerpts. Reviewers can verify, correct, defer or exclude a link. |
| **Ontology → Trial records** | Click trial, paper and evidence nodes. For a pooled paper, click a linked NCT node to open that trial while keeping the same PMID selected. |
| **Pooled paper comparison** | In **Ontology**, select a pooled paper and switch its **Paper view** to **Compare linked trials**. Compare two NCT IDs and see differences in labels, reasons, review status and evidence. |
| **Ontology → Sources and context** | Follow data from each provider into the SQLite tables and see how registry outcomes and paper passages inform a proposed label. |
| **SQLite tables** | Browse and export rows or inspect table schemas and foreign keys. |

To try the comparison, open `NCT02278120` in **Ontology**, search for `39826197` under **Find a paper**, and select the paper node. The graph shows its links to `NCT01958021` and `NCT02422615`.

## Where the data comes from

| Source | What TrialTrace uses |
| --- | --- |
| [ClinicalTrials.gov](https://clinicaltrials.gov/) | Trial metadata, Indian study sites, registered outcomes and publication references |
| [PubMed](https://pubmed.ncbi.nlm.nih.gov/) | Papers found by NCT ID, bibliographic records and abstract passages |
| [Europe PMC](https://europepmc.org/) | Full-text XML passages when available |

The NCT ID identifies a trial and the PMID identifies a paper. The `trial_publication` table joins them. A pooled paper can have several trial links, with a separate role, supporting passages and review history for each. **Needs review** is a workflow status for unresolved or deferred links. A proposed label becomes verified when a reviewer records that decision.

## Offline snapshot and local changes

On first run, TrialTrace copies [the bundled snapshot](data/preloaded.sqlite3) to `data/evidence.sqlite3`, its writable database. Later runs reuse the writable copy. Fetches and reviews update that copy, so an update to the repository preserves an existing local database. Set `EVIDENCE_DB` to use a different SQLite file.

The snapshot contains the saved records and excerpts available at the time it was built. Some records have abstract evidence only, and some trials have no saved candidate papers.

## Fetch and classify

In **Trial evidence**, **Fetch and classify** opens a saved trial or retrieves a new one. Use **Refresh from sources** to run a fresh search for a saved trial. The **Source coverage** panel records source failures and availability.

The hybrid combines registry-aware rules with a local text model trained on oncology papers. The model uses the PubMed abstract and registered primary outcomes. Rules may also use available Europe PMC full text. If the model file is unavailable, TrialTrace uses the rules and displays a warning. [Bundled model](data/training/evaluation/text_classifier.joblib) · [Training and evaluation instructions](dataset/approval/REVIEW.md#supervised-comparison)

Run the same refresh from the command line, or inspect the local database.

```powershell
.\.venv\Scripts\python.exe -m tracker refresh NCT02142738
.\.venv\Scripts\python.exe -m tracker tables
```

Add `--abstract-only` to skip Europe PMC full-text requests. To rebuild the bulk cache from known trial IDs and paper links, use `python -m tracker.preload` in the project environment. Add `--refresh-registry` to fetch fresh registry records.

### Optional LLM

The default workflow needs no LLM or API key. To use an existing adapter, set `EVIDENCE_LLM_ADAPTER` to `your_module:your_function` before launching the app and select the optional checkbox when fetching. For the CLI, pass `--assistant your_module:your_function` to `refresh`. The adapter receives trial fields, the ambiguity reason, allowed roles and indexed passages. It can abstain or return `role`, `reason` and `passage_indices`. Valid suggestions appear separately for human review.
