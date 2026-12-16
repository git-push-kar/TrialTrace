# Training data for the supervised classifier

The live candidate dataset is under [the approval package](dataset/approval/REVIEW.md). It covers each trial ID in the defined registry cohort and has a separate row for every discovered trial–paper pair. Review the cohort and label choices there before treating any row as training data.

The unit of training is one **trial–paper pair**, identified by an NCT ID and a PMID. A reviewer supplies the target label after checking the passages. The classifier learns from the paper’s objective, Methods and Results, along with registry facts such as the designated primary endpoint. IDs locate and join records. Use them for matching and splitting the dataset so the model cannot learn a shortcut from particular trial or paper IDs.

## Example annotation rows

These rows illustrate the format using the MONALEESA-7 source walkthrough. Evidence summaries show what an annotation records. The linked sources contain the original passages.

| Trial ID | PMID | Reviewer label | Inputs and evidence to save |
| --- | --- | --- | --- |
| NCT02278120 | 29804902 | Primary results | Registry designates investigator-assessed progression-free survival. Methods names it as primary and Findings reports it for the randomized groups. [Paper](https://pubmed.ncbi.nlm.nih.gov/29804902/) |
| NCT02278120 | 34965945 | Follow-up | Purpose describes extended follow-up and Results reports the updated overall-survival analysis for the same trial. [Paper](https://pubmed.ncbi.nlm.nih.gov/34965945/) |
| NCT02278120 | 39826197 | Pooled results | Methods combines data from MONALEESA-2, -3 and -7. The abstract maps those cohorts to their trial IDs. [Paper](https://pubmed.ncbi.nlm.nih.gov/39826197/) |
| NCT02278120 | 31305131 | Mentions trial | Title and abstract describe a review of previously reported MONALEESA findings. [Paper](https://pubmed.ncbi.nlm.nih.gov/31305131/) |
| NCT02278120 | 31166679 | Outside current labels | The paper presents a planned analysis of overall survival, a registered secondary endpoint. Keep this as a hard negative for Primary results. [Paper](https://pubmed.ncbi.nlm.nih.gov/31166679/) |

Keep an evidence locator, reviewer and source revision for every reviewed label. Distinguish **Outside current labels** from **Unresolved because evidence is missing**. Use adjudicated out-of-scope and unrelated examples to evaluate false positives. Treat genuinely unresolved items as a test of abstention.

## Available corpus and initial training size

A ClinicalTrials.gov API snapshot returned **272 candidate trial records** for the registry filters completed, interventional, India as a location and the indexed condition term **Neoplasms**. Of those, **155** had at least one registry-listed PMID, for **551 distinct PMIDs** and **568 trial–PMID pairs** after deduplication. This measures the registry-linked pool for a specific query. The PMIDs include papers that require screening, and PubMed searches can find papers beyond the registry references. The figures also exclude India-only registry records without a matching ClinicalTrials.gov record. [Registry API query](https://clinicaltrials.gov/api/v2/studies?query.term=AREA%5BStudyType%5DINTERVENTIONAL%20AND%20AREA%5BLocationCountry%5DIndia%20AND%20AREA%5BConditionMeshTerm%5DNeoplasms&filter.overallStatus=COMPLETED&countTotal=true&pageSize=1)

Start by labeling **200–400 pairs from roughly 40–60 trials** as a planning range for a small supervised baseline. Sample across cancer types, years and evidence availability. Look deliberately for the rarer roles, secondary analyses, subgroup papers and ambiguous citations. Hold the planned 20 evaluation trials apart from training and tuning, grouping trials that share papers to prevent leakage. Inspect learning curves and role-specific errors to decide whether to label more. The model can be trained on a representative subset and applied to newly retrieved papers.
