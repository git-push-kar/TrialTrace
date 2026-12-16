# Clinical-trial evidence tracker for India

See [the live lookup and classifier plan](CLASSIFIER_PLAN.md) for the next implementation phase after the MONALEESA-7 pilot.

Build a local Python, SQLite and Streamlit application that takes an NCT ID and shows the trial’s Indian sites, the papers associated with it, and the evidence for each paper’s role. Continue the earlier chat’s MONALEESA-7 walkthrough first. Once that workflow works, freeze the classifier and evaluate it on 20 additional trials.

**Python extracts the evidence and proposes labels. SQLite stores the links, passages and decisions. Streamlit reads those records and renders the evidence page.** An optional LLM helps interpret a specific paper when the rules find relevant passages but cannot resolve their meaning. The ordinary import, classification and page-view workflows work without an LLM.

## 1. First usable release

Enter `NCT02278120` and see MONALEESA-7, Novartis Pharmaceuticals, completed interventional study status, and the four registered Indian locations in Bangalore, Nashik, Kolkata and Mumbai. Display the city and state as supplied, including a blank state for Mumbai. Show the registered primary outcome, investigator-assessed progression-free survival. All three expected PMIDs appear among the registry’s derived references. [Registry record](https://clinicaltrials.gov/study/NCT02278120) · [Registry API response](https://clinicaltrials.gov/api/v2/studies/NCT02278120)

| Expected relationship | Evidence to capture in the pilot |
| --- | --- |
| Reports primary results · PMID 29804902 | The abstract’s Methods identifies the trial and names investigator-assessed progression-free survival as the primary endpoint. Findings reports it for the randomized groups. Capture both passages and cite the corresponding registry outcome. [PubMed](https://pubmed.ncbi.nlm.nih.gov/29804902/) |
| Reports follow-up · PMID 34965945 | The article describes an exploratory overall-survival update after extended follow-up. Its Endpoints and Statistical analysis sections distinguish the previously reported primary endpoint and earlier overall-survival analysis from this update. [PubMed](https://pubmed.ncbi.nlm.nih.gov/34965945/) · [Full article](https://pmc.ncbi.nlm.nih.gov/articles/PMC9377723/) |
| Pools results · PMID 39826197 | Abstract Methods describes combining data from MONALEESA-2, -3 and -7 for age-group analyses. Abstract Conclusions maps those names to NCT01958021, NCT02422615 and NCT02278120. Capture both passages. [PubMed](https://pubmed.ncbi.nlm.nih.gov/39826197/) |
| Mentions trial · PMID 31305131 | Add this fourth paper as a regression case. Its title and abstract describe a narrative review of the MONALEESA program. PubMed also tags the record as a randomized controlled trial, which makes this a useful check that the paper’s stated purpose governs the label. [PubMed](https://pubmed.ncbi.nlm.nih.gov/31305131/) |

The three requested links are manually verified fixture records. Load them with a recorded reviewer decision and evidence. Exercise the automated proposal path independently on the same source inputs, with the fixtures excluded from classification. The walkthrough must work offline from the prepared fixture and provide an explicit online refresh. Newly discovered links enter as proposals or go to **Needs review**.

## 2. Data ingestion

| Source | Implementation contract |
| --- | --- |
| ClinicalTrials.gov | Retrieve `GET /api/v2/studies/{nctId}`. Read identifiers, title, lead sponsor, overall status, completion date, conditions, study type, locations, primary outcomes and study references. Preserve reference type and citation text. Resolve citation-only references through a DOI or exact-title PubMed lookup and accept a PMID only when the metadata identifies a unique match. Leave unresolved references visible in coverage. For cohort discovery, paginate `/api/v2/studies` and verify eligibility locally against the returned record. [Download and API guidance](https://clinicaltrials.gov/data-api/how-download-study-records) · [OpenAPI](https://clinicaltrials.gov/api/oas/v2) |
| PubMed | Run ESearch for `"<NCT>"[si] OR "<NCT>"[tiab]` and page through all results. Batch EFetch the union of returned PMIDs and resolved registry PMIDs. Extract PMID, title, date, publication types, structured abstract, secondary identifiers, DOI, PMCID and publication notices. Preserve which search fields and registry paths found each candidate. Validate NCT IDs using exact token boundaries when parsing the payload. Use the standard NCBI rate limit of three requests per second without a key, include the configured tool and contact email, and keep credentials out of logs and cache keys. [E-utilities reference](https://www.ncbi.nlm.nih.gov/sites/books/NBK25499/) · [Usage guidelines](https://eutilities.github.io/site/API_Key/usageandkey/) |
| Europe PMC | Start from a PMCID in PubMed metadata or resolve it with an exact PMID search using `EXT_ID:<PMID> AND SRC:MED`. Request `/{PMCID}/fullTextXML` from the lowercase `/europepmc/webservices/rest` API path. Parse JATS body sections, headings and paragraph locators, including nested Methods and Results. Use PubMed metadata and abstract when XML is unavailable. Make a live XML fetch and parser check an ingestion acceptance gate. This planning check timed out against the documented endpoint. The pilot follow-up is independently readable at PMC. [Europe PMC REST documentation](https://dev.europepmc.org/RestfulWebService) · [Follow-up article](https://pmc.ncbi.nlm.nih.gov/articles/PMC9377723/) |

Accept an NCT ID after trimming whitespace, uppercasing and validating the pattern `^NCT[0-9]{8}$`. A trial is eligible when the registry reports `COMPLETED`, `INTERVENTIONAL`, and at least one location whose country is India, and its registered condition is oncologic. For cohort discovery, version the registry query and review candidate conditions against a written eligibility rule. Include malignancy-directed studies and studies of patients with a specified malignancy. Exclude healthy-participant and prevention-only studies without a registered malignancy. Permit display of an ineligible trial’s metadata with the eligibility reason.

Keep results local and cache successful provider responses with retrieval time, source identifier, response digest and parser version. Apply request timeouts and bounded retries with backoff for transient failures. Honor `Retry-After` where present. Record distinct outcomes for success, no matches, unavailable document and failed retrieval. Reuse successful data on a partial refresh and show its age. Write each refresh’s database changes in a short transaction after network calls finish. Compact fixtures may contain structured metadata, citations and brief permitted excerpts. Store full-text license metadata when available and keep downloaded XML out of distributed fixtures unless its terms allow redistribution.

## 3. SQLite tables and relationships

The ontology is the vocabulary for the paper’s relationship to a trial, implemented as a small set of SQLite tables. A paper can link to many trials, and a trial can link to many papers. Each pair has its own label and evidence. For example, PMID `39826197` is one publication with three `pools_results` links, one each for MONALEESA-2, -3 and -7. [Pooled paper](https://pubmed.ncbi.nlm.nih.gov/39826197/)

```mermaid
erDiagram
    trial ||--o{ study_site : has
    trial ||--o{ registered_outcome : defines
    trial ||--o{ trial_publication : links
    publication ||--o{ trial_publication : links
    trial_publication ||--o{ evidence : supported_by
    trial_publication ||--o{ review_event : reviewed_through
    trial ||--o{ source_run : searched_in
```

| Entity or table | Key and fields |
| --- | --- |
| `trial` | **PK** `nct_id`. Title, acronym, sponsor, status, type, condition, completion date and eligibility. A minimal row can represent a pooled trial pending registry retrieval. |
| `study_site` | **PK** `site_id`, **FK** `nct_id → trial`. Facility, city, state, country. Preserve display fields as supplied. |
| `registered_outcome` | **PK** `outcome_id`, **FK** `nct_id → trial`. Category (primary or secondary), measure, time frame and registry revision. |
| `publication` | **PK** `pmid`. Optional PMCID and DOI, title, date, publication types and full-text access status. |
| `trial_publication` | **PK** `link_id`, **FKs** `nct_id → trial` and `pmid → publication`. Unique `(nct_id, pmid)`. Discovery sources (a small JSON list), rules proposal and reason code, rule version, optional LLM suggestion, review status and review revision. |
| `evidence` | **PK** `evidence_id`, **FK** `link_id → trial_publication`. Optional **FK** `outcome_id → registered_outcome`. Kind, source URL, section, paragraph or table locator, excerpt, retrieval time and source revision. Evidence kinds identify the trial, support the role, match a registered outcome, or document a conflict. |
| `review_event` | **PK** `review_id`, **FK** `link_id → trial_publication`. Decision, reviewed role if applicable, reviewer, reason, cited evidence IDs and timestamp. |
| `source_run` | **PK** `run_id`, **FK** `nct_id → trial`. Provider, query, retrieval status, timestamp, candidate count, parser version and response revision. |

Use SQLite foreign keys, indexed trial and review-status lookups, migrations, and explicit transactions. The latest accepted review event determines the effective label. Refresh may update proposals and record changed evidence while preserving reviewer decisions and the source revisions they cite. Flag a reviewed link if the evidence it relied on changes or the publication acquires a retraction notice. Use a version check to prevent one review from silently overwriting another.

## 4. Extract passages and classify in Python

1. **Read the document structure.** Parse section labels from PubMed XML and headings, paragraphs and tables from Europe PMC JATS XML. Map labels such as “Patients and Methods” to Methods and “Findings” to Results. Keep the original heading and locator. For an unstructured abstract, use the abstract and sentence position as the locator.
2. **Find two kinds of evidence.** First find where the document identifies the trial or explains which cohort contributed data. Then find what the authors did with those data. Prioritize purpose, Methods and Results. A registry reference or indexed NCT ID can surface a paper. An ID in a bibliography can support a citation, while participation in the analysis requires evidence from the body or abstract.
3. **Compare the facts.** Normalize explicit endpoint aliases such as “progression-free survival” and “PFS.” Compare the reported endpoint, assessment method and analysis population with the registry. Check whether the paper uses multiple trial cohorts or describes a later analysis of the same trial. Save the source passages that led to the decision. For the pilot, capture clearly reported results in evidence alongside their endpoint, group and unit, such as 23.8 months versus 13.0 months for investigator-assessed PFS. [Primary paper](https://pubmed.ncbi.nlm.nih.gov/29804902/)

| Relationship | Evidence needed for a proposal |
| --- | --- |
| Reports primary results | The paper reports its own trial-level results for a registered primary endpoint in the main prespecified analysis population and matches the trial identity. Compare endpoint wording, assessment and analysis population. Prior reports or later data cutoffs can identify an update even when the endpoint is the same. Preserve multiple supported primary reports when the design has distinct prespecified primary analyses. |
| Reports follow-up | The identified trial supplies the study cohort, and the paper states a later cutoff, extended follow-up or an update to a previously reported analysis. Capture the timing or explicit update statement and the reported outcome. |
| Pools results | The analysis combines data across at least two trials and identifies the target trial as a contributor to the analyzed dataset. Record the other trials when explicit and create links only for participants with supported NCT identities. |
| Mentions trial | The paper explicitly discusses or cites the trial in a review or background passage and the available text supports that the trial contributes no primary, follow-up or pooled analysis to the paper. |

A pooled population governs the pooled role even if it uses extended follow-up. A paper with credible evidence for several roles for the same trial goes to review so the reviewer can select its principal role and explain it. A paper reporting a new secondary endpoint, a subgroup-only analysis, an India-only substudy, a protocol, or a formal aggregate-data synthesis goes to **Needs review** if it falls outside the defined roles. Allow **Outside taxonomy**, **Insufficient evidence**, and **Unrelated** review dispositions. Keep these distinct from a genuine mention. Reject retracted items from verified results pending review, keeping their history visible.

Use transparent, versioned rules with reason codes such as `primary_endpoint_match`, `explicit_follow_up`, and `multiple_contributing_trials`. Check for pooling before treating an analysis as a single-trial result. For a single trial, an explicit update supports follow-up even when it reports the registered primary endpoint again. Test for a mention when the available text supports a citation or discussion role. Withhold a label when identity is missing, evidence conflicts, or the paper falls outside the four roles. When XML is unavailable, display **Abstract only** and allow a proposal if the abstract supports identity and role.

### Optional LLM for ambiguous passages

When rules find relevant text but leave a specific ambiguity, such as whether a paper combines participant data or merely discusses several trials, send the LLM only the selected passages, their locators and the relevant trial or outcome fields. Ask for a proposed role or an abstention, a reason and exact evidence citations. Python checks that the citations point to the supplied passages. Save any valid suggestion as **LLM-assisted** and keep the case in **Needs review** until a reviewer accepts or corrects it. Missing source text goes straight to review. If the LLM is disabled or unavailable, the review queue still works.

## 5. Streamlit workflow

**User-facing explanation comes from structured SQLite records.** Python queries the selected trial, joins its publication links to evidence and review history, and passes them to Streamlit. The page displays the saved label, status, source passages and a short explanation generated from the saved reason code and fields. An LLM has no direct database access and is never called to answer a trial lookup or render the page. For example, a verified primary-results card can say “The paper reports investigator-assessed progression-free survival, which matches the trial’s registered primary endpoint.” The source links and excerpts appear beneath it.

1. Submit a trial ID through a search form. Load SQLite first. Offer a refresh or import action that calls the same service as the CLI. Keep the selected trial and paper stable across Streamlit reruns.
2. Display registry link, sponsor, status, registered primary outcomes and India sites. Show the last search time and which sources succeeded, failed or lacked full text.
3. Group papers by effective role and badge them **Proposed** or **Verified**. Keep unresolved links in **Needs review**. Show the PMID, title, citation and a source link. If no accepted primary link exists, show **“No primary paper verified in the sources searched”** and indicate any incomplete search.
4. Open **Why this classification?** to see the reason, annotated identity and role excerpts, location within the source, registered outcome comparison if relevant, and reviewer history. A missing or restricted passage shows a source link and an availability status.
5. Submit confirm, correct, defer or exclude through a review form with a required reason. A correction supplies the new role and cites evidence, with an option to add a source and excerpt. Reload the paper from SQLite after saving so a reviewer can verify the change.

## 6. Work packages and acceptance gates

| Order | Work to implement | Acceptance gate |
| --- | --- | --- |
| 1. Pilot slice | Create a Python package, SQLite migrations, compact curated fixture, lookup service and a Streamlit evidence page. | A fresh database loaded from the fixture shows four India sites and the three requested papers with clickable sources, separate identity and role evidence, and saved manual decisions. The narrative review appears under Mentions if included in the seeded screen. |
| 2. Source clients | Build ClinicalTrials.gov, PubMed and Europe PMC adapters, candidate unions, parsing, refresh and coverage reporting. | Live registry and PubMed retrieval work for the pilot. Confirm Europe PMC parsing with a known accessible JATS document and exercise both successful and unavailable-document paths. The same PMID from two paths yields one publication and link. Refreshing twice preserves counts and review history. |
| 3. Proposals and reviewer actions | Add rules, structured reasons, review events and evidence panels. | Exercise the three pilot roles independently of manual seed decisions. Verify the narrative review, a cited-only ID, a new secondary endpoint and a missing or conflicting source. A saved correction survives app restart and refresh, with an auditable history. |
| 4. Cohort and evaluation | Add cohort discovery, annotation sheets, baseline runner, metrics and a report. | Rerun on frozen inputs and reproduce the per-trial comparisons, role confusion matrix and queue totals. The evaluation includes 20 eligible trials beyond MONALEESA-7. |
| 5. Post-pilot CTRI | Add `registry_identifier` and cross-reference import with proposed or verified status, source and reviewer. | A documented cross-reference or manually verified match creates a CTRI alias to the existing NCT entity. Ambiguous matches stay in review. The initial release operates with ClinicalTrials.gov, PubMed and Europe PMC. [CTRI public search](https://www.ctri.nic.in/Clinicaltrials/gsearch.php) |

Use Python 3.12, `sqlite3`, an HTTP client with explicit timeout configuration, an XML parser with external entity resolution disabled, Streamlit and pytest. Start with `pyproject.toml`, `src/evidence_tracker/` for sources, storage, rules, CLI and evaluation, `streamlit_app.py`, and `tests/fixtures/`. Provide CLI entry points for `init-db`, `seed-pilot`, `refresh <NCT>`, `discover-cohort` and `evaluate`. Launch the UI with `streamlit run streamlit_app.py`. The app and CLI use the same service and a configurable local database file.

Keep fixture-driven tests offline by default. Cover response pagination, optional fields, duplicate PMIDs, failed refresh, exact-ID context, a pooled paper linked to multiple trials, review conflicts and evidence provenance. Add a Streamlit smoke test for lookup and the no-verified-primary state. Run live provider smoke checks separately so an outage does not fail deterministic tests.

Ship the pilot with rules and human review first. If the optional LLM is enabled for evaluation, save its suggestions alongside the rules-only results so its effect on classification and review workload can be measured.

## 7. Evaluation protocol for 20 trials

1. Freeze a candidate registry snapshot and sample 20 eligible trials across cancer groups and completion periods using a fixed seed. Use a prespecified mix of trials with and without listed publication references to test coverage. Record the query, selection seed, eligibility decisions, source dates and NCT list. Use MONALEESA-7 for development and the walkthrough.
2. Before opening predictions, have a reviewer label the union of baseline and tracker candidates plus papers from an independent search by acronym, sponsor protocol ID or trial title and relevant citations. Record NCT, PMID, relationship or disposition, evidence locator, rationale and reviewer. Lock the labels before scoring. Where possible, second-review primary labels and ambiguous cases and log adjudication. Keep unresolved gold labels visible separately.
3. Freeze both methods at the same cutoff. The baseline is the exact-ID PubMed query from ingestion, ranked by PubMed relevance. The tracker adds registry references and evidence-based ranking, placing proposed primary links ahead of other candidates for primary-paper search. Save every ranked candidate, raw proposal and review flag before opening labels. Report exact-ID search as a retrieval baseline since it produces no role labels. Score role accuracy separately for the tracker. An optional ablation can run the same rules on PubMed-only candidates to quantify the registry’s contribution.
4. Export a per-trial comparison and summary with counts and denominators. Include retrieval misses, role errors, unavailable sources and cases with no verified primary. Treat the 20 trials as a pilot and document the sampling choices in the report.

| Metric | Definition |
| --- | --- |
| Primary-paper retrieval | Among trials with at least one independently verified primary PMID, fraction where any gold primary is present in all candidates, the first result, or the first five results. Report both methods at each cutoff. |
| Primary proposal precision | Gold-confirmed primary proposals divided by all resolved primary proposals before human review. Report false-primary counts and examples separately. |
| Relationship accuracy and coverage | Correct role proposals divided by all proposals on gold-resolved links. Report per-role precision and recall and a confusion matrix with abstentions and missed candidates visible. Show the share of all gold-resolved links with a proposed role alongside accuracy. |
| Manual workload | Number and share routed to **Needs review**, broken down by missing text, ambiguous evidence, conflicting evidence and taxonomy gaps. Report the total number of links requiring human verification, including proposals, and reviewer minutes per trial if recorded. |
| Reviewer task outcome | Optional small paired walkthrough with trial order randomized. Measure time to locate and substantiate a correct primary paper in each interface and record wrong or unresolved selections. |

The completed project deliverables are the runnable pilot, source and review history in SQLite, reproducible 20-trial evaluation inputs and outputs, and a report comparing the tracker with exact-ID search. CTRI matching is a subsequent milestone.
