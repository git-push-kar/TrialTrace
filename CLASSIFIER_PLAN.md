# Live trial lookup and classifier evaluation

Enter an NCT ID in Streamlit to fetch the current trial record, find its papers, extract evidence, and show a proposed role for each trial–paper pair. The page shows the passages behind each proposal and puts unresolved cases in **Needs review**. Python handles the workflow and SQLite holds the evidence and decisions.

## What the current pilot showed

The current refresh is hard-coded to MONALEESA-7. The Streamlit **Find trial** form looks up SQLite, so entering a new NCT ID cannot import another trial. The current classifier also relies heavily on wording patterns. A biomarker paper initially inherited a primary-results label because it discussed the trial’s primary endpoint. An explicit pooled analysis was missed when the sentence named its contributing trials between “data from” and “were pooled.” These failures point to two changes. Make live lookup work for any valid NCT ID and classify from evidence about the **analysis the paper actually performed**. Keep MONALEESA-7 as a regression case.

## 1. Make the trial ID drive the full workflow

1. **Submit and validate.** Replace the pilot-only refresh with `refresh_trial(nct_id)`. Streamlit **Fetch and classify** and CLI `refresh NCT...` call that service. Normalize the ID and distinguish invalid IDs, registry records that do not exist, and temporary source failures.
2. **Fetch the registry.** Read the trial’s status, design, conditions, treatments and groups, enrollment, sites, registered outcomes and references. Record the eligibility of each trial for the India oncology evaluation cohort. Direct lookup can display other registered trials and explain their eligibility.
3. **Find and deduplicate papers.** Search PubMed by exact NCT ID in indexing and title/abstract. Union these hits with registry PMIDs and deduplicate by PMID while keeping discovery paths. For unresolved registry citations, try exact DOI or a unique title match. If the exact-ID and registry searches are sparse, look up the registry’s study acronym or protocol identifier as a secondary search, verifying possible collisions before classifying.
4. **Fetch the text.** Batch-fetch PubMed records, keeping structured abstract headings. Use a PMCID from PubMed or resolve it by PMID, then try Europe PMC full-text XML where available. Record abstract-only, full-text, unavailable and failed status per paper. Process partial results when any source is unavailable and preserve the last successful records on refresh errors.
5. **Extract, classify and save.** Run one shared document parser and classifier interface. Save the classifier version, proposed role, reason, evidence locations and source run. Preserve reviewer decisions across refreshes. Show a changed proposal alongside any earlier decision so the reviewer can reassess it.
6. **Present the results.** Streamlit shows trial details and a grouped paper list with a source-coverage summary. Each card shows the proposed and reviewed status, an explanation, and linked passages. An incomplete search still shows successful results and an option to refresh. A missing verified primary shows **“No primary paper verified in the sources searched.”**

Use request timeouts, bounded retries for transient errors, and provider rate limits. Reuse downloaded publication text across trials when its source version is unchanged. Keep network calls outside SQLite write transactions. Search completion means the configured sources have returned or a failure has been recorded. Some papers may still be undiscoverable from those sources.

## 2. Give each classifier the same evidence

Extract candidate passages with their original section, paragraph or table position, and source URL. Use Methods to determine who supplied the data and how it was analyzed, and Results to determine what the paper actually reports. Use the title and stated objective to distinguish the paper’s purpose from background discussion. Compare those observations with the registered primary and secondary outcomes, design and treatment groups.

| Question | What the extractor looks for |
| --- | --- |
| Which trial contributed data? | Exact NCT ID or a reliably mapped trial alias, plus a statement identifying participants, groups, samples or results from that trial. An indexed ID or reference locates a candidate. |
| Which analysis did the paper perform? | The main randomized comparison, a later cutoff or explicit update, a pool of named contributing trials, or another analysis such as a substudy. |
| What endpoint and population does it report? | The measurement, treatment groups, and whether the results describe the whole intended cohort, a subgroup, or a pooled population. An endpoint named in Background is weaker evidence than a result tied to it. |
| Where can the reviewer verify it? | Save separate passages for identity, analytical role and reported result when available. For uncertain cases, save the most relevant available passage and the fact that is missing. |

Rules can find exact IDs, aliases, normalized headings, dates and common endpoint terms. Add a single lexical passage ranker to surface relevant paragraphs when phrases vary, using the trial name, outcome wording or terms about pooling and follow-up as queries. Keep references separate from article body text. Apply evidence to the individual trial–paper link, since one paper can use one trial’s data and cite a different trial as background.

## 3. Compare three classifiers

All classifiers receive the same trial facts and extracted passages. They return a proposed role or abstention, a reason, supporting passage IDs, and a version. Record outputs side by side during evaluation.

| Approach | How it works | What to test |
| --- | --- | --- |
| **A. Evidence rules** | Require trial participation evidence, then apply explicit checks to scope, endpoint, analysis and timing. For example, pooling requires multiple contributing cohorts, and primary results require the main analysis and a registered primary endpoint. | Transparent baseline. Test paraphrases, citations mistaken for participation, subgroup papers that reuse a primary endpoint, and eligibility across different trials. |
| **B. Supervised text classifier** | Train a small logistic-regression model on word and character features from the objective, Methods and Results and structured signals such as endpoint match or cohort count. Run as an experiment when enough reviewed examples exist for the classes. | Does training handle wording variation better than rules? Evaluate on held-out trials. Obtain explanations from the extracted passages and abstain where those passages cannot support a prediction. |
| **C. Evidence-grounded LLM classifier** | For an ambiguous case, pass a compact trial record and a small set of numbered passages. Ask for trial participation, analysis type, role or abstention, and supporting passage IDs. Validate the response and cited passage IDs in Python before showing a suggestion. | Does it resolve clues spread across sections without confusing prior results, populations or endpoints? Measure cost, time, error rate and reviewer workload on the same ambiguous cases. Keep it optional. |

Use A for clear cases in the first general-purpose version. Compare B against A when the training data can support a credible test. Compare **A + optional C** with **A alone** on the same held-out cases. A model score or a valid passage ID is insufficient to verify a claim. Keep low-confidence cases, disagreements and missing evidence in **Needs review**. A reviewer verifies a proposed link by inspecting its supporting passages.

See [the supervised data examples and registry-linked corpus count](SUPERVISED_DATA.md) for the annotation format and initial training size.

### Rules that define the labels

| Label | Required evidence |
| --- | --- |
| **Primary results** | The target trial contributed the analysis cohort, the paper reports its main analysis, and the result matches a registered primary endpoint and its assessment and population. |
| **Follow-up** | The same trial supplied the data, and the authors explicitly describe an update, longer observation or a later data cutoff in the reported analysis. |
| **Pooled results** | The reported analysis combines data from multiple trials and establishes the target trial as a contributor. |
| **Mentions trial** | The text establishes that the paper discusses or cites the trial in background or review material. |
| **Needs review** | The identity, contributing cohort, endpoint or role is missing or conflicting, or the paper performs an analysis outside the current label set. |

Track **secondary or subgroup analysis** explicitly as a reason for review. For example, the planned MONALEESA-7 overall-survival paper reports a registered secondary endpoint. Evaluate a **Reports secondary analysis** label as a separately versioned taxonomy once enough examples have been reviewed. Score competing classifiers against the same label definitions.

## 4. Evaluate on different trials before choosing a default

1. Use MONALEESA-7 for development. Select 20 additional completed interventional oncology trials with registered Indian sites across cancer types and completion dates. Include trials with and without registry-linked papers and with varying full-text access.
2. Build a reference set by manually reviewing candidate papers plus an independent literature search. Record each NCT–PMID role, outcome or population where relevant, and the exact evidence. Mark unresolved items explicitly and adjudicate disagreements before scoring.
3. Score retrieval separately from classification. Retrieve with exact-ID PubMed as the baseline, then measure the combined search. Classify against the same document inputs across A, B and C. Freeze the held-out trials before tuning. Keep trials that share pooled papers or trial families together when splitting training and evaluation, so the same paper cannot teach and test the model.
4. Report primary-paper retrieval within the first five results, primary-label precision, per-role precision and recall, coverage of resolved pairs, **Needs review** rate, evidence correctness, reviewer time, and the LLM’s cost and latency when enabled. Break errors down by abstract-only access, multiple trial mentions, and secondary or subgroup analyses. Count false primary labels explicitly.
5. Choose the simplest configuration that improves on the current rules and produces evidence a reviewer can verify. Establish minimum acceptable primary precision and review workload before scoring. If the 20-trial sample has too few examples for a credible supervised comparison, keep B experimental and expand the labeled set before choosing it.

## 5. Implementation order and acceptance

| Work package | Acceptance check |
| --- | --- |
| Generalize live acquisition and connect **Fetch and classify** | Enter MONALEESA-7 and at least two additional valid NCT IDs with empty local records. Each retrieves provider data and renders candidate cards. Source failure yields a partial-result state. |
| Build the shared extractor and structured rules | Exercise a main trial report, follow-up, pool, citation, planned secondary report and subgroup report. The selected passages are clickable, and the rules reproduce the intended distinctions. |
| Build the evaluation runner and alternative classifiers | Replay the same inputs, compare proposals from different approaches before human corrections, and produce per-trial and overall results. Run the full workflow with the LLM disabled. |
| Present versioned proposals and review reasons | A refreshed trial shows new information and preserved review history. Unresolved cases show specific missing evidence, and the same pooled paper keeps separate links for each trial. |

Keep the existing SQLite tables for trials, publications, links, evidence, reviews and source runs. Add a small classification-run record when comparing multiple classifiers so their predictions can be replayed alongside the reviewer’s decision. Streamlit reads these structured records directly. No model call is required to open a trial page.
