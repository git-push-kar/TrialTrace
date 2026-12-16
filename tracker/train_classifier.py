"""Compare a supervised baseline with rules on grouped, held-out trial pairs."""

import argparse
import json
import re
from collections import Counter, defaultdict
from pathlib import Path

import joblib
import numpy as np
import sklearn
from sklearn.feature_extraction.text import TfidfVectorizer
from sklearn.linear_model import LogisticRegression
from sklearn.metrics import accuracy_score, confusion_matrix, precision_recall_fscore_support
from sklearn.model_selection import StratifiedGroupKFold
from sklearn.pipeline import FeatureUnion, Pipeline

from tracker.build_dataset import write_csv
from tracker.export_training import read_rows
from tracker.rules import ROLES, RULE_VERSION, classify
from tracker.sources import parse_pubmed
from tracker.text_features import evidence_text, mask_identifiers

LABELS = tuple(ROLES)
ABSTAIN = "needs_review"
SEED = 42
FOLDS = 5


def pair_key(row):
    return row["nct_id"], row["pmid"]


def trial_components(pairs):
    """Connect trials transitively through any shared PMID in the snapshot."""
    parent = {row["nct_id"]: row["nct_id"] for row in pairs}

    def root(nct):
        while parent[nct] != nct:
            parent[nct] = parent[parent[nct]]
            nct = parent[nct]
        return nct

    first_trial = {}
    for nct, pmid in sorted(map(pair_key, pairs)):
        a, b = sorted((root(nct), root(first_trial.setdefault(pmid, nct))))
        parent[b] = a
    return {nct: root(nct) for nct in parent}


def make_model():
    return Pipeline([
        ("features", FeatureUnion([
            ("word", TfidfVectorizer(ngram_range=(1, 2), min_df=2, sublinear_tf=True)),
            ("character", TfidfVectorizer(analyzer="char_wb", ngram_range=(3, 5), min_df=2,
                                          sublinear_tf=True, max_features=45000)),
        ])),
        ("classifier", LogisticRegression(C=2.0, class_weight="balanced", max_iter=1500,
                                          random_state=SEED)),
    ])


def rule_baseline(trial, passages):
    title = trial["trial_title"]
    alias = re.search(r"\((?:[^()]+/)?([A-Za-z][A-Za-z0-9]{2,19}[- ]\d{2,5}[A-Za-z]?)\)\s*$", title)
    trial_context = {"nct_id": trial["nct_id"], "source_url": trial["registry_url"],
                     "acronym": alias[1] if alias else None}
    outcomes = [{"category": "primary", "measure": text.strip()}
                for text in trial["registered_primary_outcomes"].split(";") if text.strip()]
    return classify(trial_context, outcomes, passages)


def load_inputs(training_dir, snapshot, xml_dir, *, include_passages=False):
    examples = read_rows(training_dir / "training.csv")
    index = read_rows(training_dir / "training_index.csv")
    pairs = read_rows(snapshot / "trial_papers.csv")
    reviews = {pair_key(row): row for row in read_rows(snapshot / "source_reviews.csv")}
    trials = {row["nct_id"]: row for row in read_rows(snapshot / "trials.csv")}
    papers = {}
    for path in sorted(xml_dir.glob("pubmed-*.xml")):
        papers.update((paper["pmid"], (paper, passages))
                      for paper, passages in parse_pubmed(path.read_bytes()))
    if len({pair_key(row) for row in index}) != len(index):
        raise ValueError("Duplicate trial–paper keys in training index.")
    results = []
    for number, (example, info) in enumerate(zip(examples, index, strict=True), 1):
        nct, pmid = pair_key(info)
        review = reviews[(nct, pmid)]
        if number != int(info["row_number"]) or example["Y"] not in LABELS:
            raise ValueError(f"Invalid row number or role for {nct}/{pmid}.")
        if review["verdict"] != example["Y"]:
            raise ValueError(f"Review and training verdict differ for {nct}/{pmid}.")
        paper, passages = papers[pmid]
        if evidence_text(trials[nct], passages) != example["X"]:
            raise ValueError(f"Training evidence differs from cached extraction for {nct}/{pmid}.")
        proposal = rule_baseline(trials[nct], passages)
        results.append({
            "nct_id": nct, "pmid": pmid, "pubmed_url": info["pubmed_url"],
            "paper_title": paper["title"], "expected": example["Y"],
            "text": mask_identifiers(example["X"]), "rules": proposal.role or ABSTAIN,
            "rules_reason": proposal.reason, "review_evidence": review["evidence"],
        })
        if include_passages:
            results[-1]["passages"] = passages
            results[-1]["rule_evidence"] = proposal.evidence
    return results, trial_components(pairs)


def score(examples, field):
    expected = [row["expected"] for row in examples]
    predicted = [row[field] for row in examples]
    precision, recall, f1, support = precision_recall_fscore_support(
        expected, predicted, labels=LABELS, zero_division=0)
    matrix = confusion_matrix(expected, predicted, labels=(*LABELS, ABSTAIN))
    per_label = {}
    for i, label in enumerate(LABELS):
        per_label[label] = {
            "support": int(support[i]), "correct": int(matrix[i, i]),
            "precision": round(float(precision[i]), 6), "recall": round(float(recall[i]), 6),
            "f1": round(float(f1[i]), 6), "abstained": int(matrix[i, -1]),
            "false_positive": int(matrix[:, i].sum() - matrix[i, i]),
        }
    coverage = [row for row in examples if row[field] != ABSTAIN]
    return {
        "accuracy": round(float(accuracy_score(expected, predicted)), 6),
        "macro_f1": round(float(np.mean(f1)), 6),
        "coverage": round(len(coverage) / len(examples), 6),
        "accuracy_when_assigned": round(
            sum(row["expected"] == row[field] for row in coverage) / len(coverage), 6)
        if coverage else None,
        "per_label": per_label,
        "confusion": {label: {role: int(value) for role, value in zip((*LABELS, ABSTAIN), matrix[i])}
                      for i, label in enumerate(LABELS)},
    }


def cross_validate(examples, components):
    x = [row["text"] for row in examples]
    y = np.array([row["expected"] for row in examples])
    groups = np.array([components[row["nct_id"]] for row in examples])
    splitter = StratifiedGroupKFold(n_splits=FOLDS, shuffle=True, random_state=SEED)
    folds = []
    for number, (train, test) in enumerate(splitter.split(x, y, groups), 1):
        for key in ("nct_id", "pmid"):
            if {examples[i][key] for i in train} & {examples[i][key] for i in test}:
                raise ValueError(f"Leakage through {key} in fold {number}.")
        if set(groups[train]) & set(groups[test]) or set(y[train]) != set(LABELS):
            raise ValueError(f"Invalid group assignment or missing training class in fold {number}.")
        model = make_model().fit([x[i] for i in train], y[train])
        probabilities = model.predict_proba([x[i] for i in test])
        for i, probs in zip(test, probabilities, strict=True):
            if "fold" in examples[i]:
                raise ValueError("A pair was evaluated twice.")
            best = int(probs.argmax())
            examples[i].update(fold=number, component=groups[i], supervised=model.classes_[best],
                               model_score=round(float(probs[best]), 6))
        folds.append({
            "fold": number, "train_pairs": len(train), "test_pairs": len(test),
            "test_trials": len({examples[i]["nct_id"] for i in test}),
            "test_labels": dict(Counter(y[test])),
        })
    if any("fold" not in row for row in examples):
        raise ValueError("At least one training example has no held-out prediction.")
    return folds


def write_report(output, results, predictions):
    labels = ("primary", "follow_up", "pooled", "mentions")
    models = ("supervised", "rules")
    summary = [
        "# Held-out trial classifier comparison", "",
        f"Evaluated {results['pairs']} resolved trial–paper pairs across {results['trials']} trials "
        f"and {results['components']} trial components in {FOLDS} grouped folds.", "",
        "| Approach | Accuracy | Macro F1 | Coverage | Accuracy when assigned |",
        "| --- | ---: | ---: | ---: | ---: |",
    ]
    for model in models:
        m = results[model]
        summary.append(f"| {model} | {m['accuracy']:.1%} | {m['macro_f1']:.3f} | "
                       f"{m['coverage']:.1%} | {m['accuracy_when_assigned']:.1%} |")
    summary += ["", "| Label | Support | Model precision | Model recall | Model F1 | "
                "Rules precision | Rules recall | Rules F1 | Rules abstained |",
                "| --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: |"]
    for label in labels:
        a, b = (results[model]["per_label"][label] for model in models)
        summary.append(f"| {ROLES[label]} | {a['support']} | {a['precision']:.1%} | {a['recall']:.1%} | "
                       f"{a['f1']:.3f} | {b['precision']:.1%} | {b['recall']:.1%} | "
                       f"{b['f1']:.3f} | {b['abstained']} |")
    for model in models:
        summary += ["", f"## {model.capitalize()} confusion counts", "",
                    "| Reviewed role | Primary | Follow-up | Pooled | Mentions | Needs review |",
                    "| --- | ---: | ---: | ---: | ---: | ---: |"]
        for label in labels:
            values = results[model]["confusion"][label]
            summary.append(f"| {ROLES[label]} | " + " | ".join(str(values[k]) for k in (*labels, ABSTAIN)) + " |")
    summary += [
        "", "## Example errors", "",
        "One held-out example per reviewed role, selected from the supervised errors by highest predicted score. "
        "If the supervised model got every example right for a role, the row shows a rules error instead.", "",
        "| Reviewed role | Paper | Supervised | Rules | Evidence from source review |",
        "| --- | --- | --- | --- | --- |",
    ]
    for label in labels:
        mistakes = [row for row in predictions if row["expected"] == label
                    and (row["supervised"] != label or row["rules"] != label)]
        if not mistakes:
            continue
        row = max(mistakes, key=lambda row: (row["supervised"] != label, row["model_score"]))
        evidence = " ".join(row["review_evidence"].split()).replace("|", "\\|")
        summary.append(f"| {ROLES[label]} | [{row['pmid']}]({row['pubmed_url']}) · {row['nct_id']} | "
                       f"{ROLES[row['supervised']]} | {ROLES.get(row['rules'], 'Needs review')} | {evidence} |")
    summary += [
        "", "## Evaluation scope", "",
        "Trial components are built from the complete candidate snapshot, including excluded and unresolved "
        "links. No NCT ID or PMID is shared by training and held-out sets within a fold. "
        "The model normalizes NCT identifiers into target and other trial markers. TF-IDF and the classifier "
        "are fit within each fold. The rules use the cached PubMed abstract, title and registered outcome fields. "
        "Both approaches use the same held-out pairs, and abstentions count as misses in the overall comparison.", "",
        "The reference labels are assistant-reviewed and pending human approval. This experiment covers the four "
        "resolved roles on already discovered pairs. It does not measure paper retrieval, out-of-scope rejection, "
        "or performance on an independent manually adjudicated corpus.", "",
        "The all-data model was refit after evaluation using the same settings. Its performance is represented by "
        "the held-out predictions from the five fold models. Apply the recorded NCT masking function before prediction.",
    ]
    (output / "report.md").write_text("\n".join(summary) + "\n", encoding="utf-8")


def run(training_dir, snapshot, xml_dir, output):
    examples, components = load_inputs(training_dir, snapshot, xml_dir)
    folds = cross_validate(examples, components)
    results = {
        "pairs": len(examples), "trials": len({row["nct_id"] for row in examples}),
        "components": len({row["component"] for row in examples}), "folds": folds,
        "seed": SEED, "scikit_learn": sklearn.__version__, "rule_version": RULE_VERSION,
        "supervised": score(examples, "supervised"), "rules": score(examples, "rules"),
    }
    output.mkdir(parents=True, exist_ok=True)
    (output / "metrics.json").write_text(json.dumps(results, indent=2) + "\n", encoding="utf-8")
    fields = [key for key in examples[0] if key != "text"]
    predictions = [{field: row[field] for field in fields} for row in examples]
    write_csv(output / "held_out_predictions.csv", fields, predictions)
    write_csv(output / "held_out_errors.csv", fields,
              [row for row in predictions
               if row["supervised"] != row["expected"] or row["rules"] != row["expected"]])
    write_report(output, results, predictions)
    model = make_model().fit([row["text"] for row in examples], [row["expected"] for row in examples])
    joblib.dump(model, output / "text_classifier.joblib", compress=3)
    print(json.dumps(results, indent=2))


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--training", type=Path, default=Path("data/training"))
    parser.add_argument("--snapshot", type=Path, default=Path("dataset/approval"))
    parser.add_argument("--pubmed-xml", type=Path, default=Path("data/annotation"))
    parser.add_argument("--output", type=Path, default=Path("data/training/evaluation"))
    args = parser.parse_args()
    run(args.training, args.snapshot, args.pubmed_xml, args.output)
