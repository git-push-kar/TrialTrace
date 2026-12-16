"""Evaluate an evidence-gated hybrid on the saved grouped benchmark."""

import argparse
import json
from pathlib import Path

from tracker.build_dataset import write_csv
from tracker.hybrid import PRIMARY_SCORE, hybrid_label
from tracker.rules import ROLES
from tracker.train_classifier import ABSTAIN, LABELS, cross_validate, load_inputs, pair_key, read_rows, score


def verify_baselines(examples, saved):
    previous = {pair_key(row): row for row in saved}
    if len(previous) != len(saved) or previous.keys() != {pair_key(row) for row in examples}:
        raise ValueError("The evaluated pairs differ from the previous benchmark.")
    fields = ("expected", "fold", "component", "rules", "supervised")
    for row in examples:
        original = previous[pair_key(row)]
        if (any(str(row[key]) != original[key] for key in fields)
                or abs(float(original["model_score"]) - row["model_score"]) > 1e-6):
            raise ValueError(f"Benchmark split or baseline changed for {pair_key(row)}.")


def write_report(output, results, rows):
    approaches = ("rules", "supervised", "hybrid")
    report = [
        "# Hybrid classification on held-out trials", "",
        f"Same five folds as the original benchmark, covering {len(rows)} resolved pairs "
        f"from {results['trials']} trials. Trial IDs and shared PMIDs stay together.", "",
        "| Approach | Accuracy | Macro F1 | Coverage | Accuracy when assigned | False primary labels |",
        "| --- | ---: | ---: | ---: | ---: | ---: |",
    ]
    for key in approaches:
        m = results[key]
        report.append(f"| {key} | {m['accuracy']:.1%} | {m['macro_f1']:.3f} | {m['coverage']:.1%} | "
                      f"{m['accuracy_when_assigned']:.1%} | {m['per_label']['primary']['false_positive']} |")
    for key in approaches:
        report += [
            "", f"## {key.capitalize()} errors by reviewed label", "",
            "| Reviewed label | Predicted primary | Follow-up | Pooled | Mentions | Needs review | Precision | Recall |",
            "| --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: |",
        ]
        for label in LABELS:
            counts = results[key]["confusion"][label]
            stats = results[key]["per_label"][label]
            cells = [f"**{counts[k]}**" if k == label else str(counts[k]) for k in (*LABELS, ABSTAIN)]
            report.append(f"| {ROLES[label]} | " + " | ".join(cells) +
                          f" | {stats['precision']:.1%} | {stats['recall']:.1%} |")
    report += [
        "", "## Hybrid error examples", "",
        "One example per reviewed label. Examples prioritize newly introduced errors, then the "
        "highest original supervised score.", "",
    ]
    for label in LABELS:
        errors = [row for row in rows if row["expected"] == label and row["hybrid"] != label]
        if errors:
            row = max(errors, key=lambda entry: (entry["supervised"] == label, entry["model_score"]))
            report += [
                f"- **{ROLES[label]} → {ROLES.get(row['hybrid'], 'Needs review')}** "
                f"({row['nct_id']}). {row['hybrid_reason']} "
                f"The source review recorded this evidence. {row['review_evidence']} "
                f"[PubMed {row['pmid']}]({row['pubmed_url']})"
            ]
    report += [
        "", "## Evaluation scope", "",
        "The hybrid uses the frozen PubMed title and abstract, the existing registry-aware rules, "
        f"and the out-of-fold text model. It requires a model score of at least {PRIMARY_SCORE:.2f} "
        "and a trial-design cue for a primary label without rule confirmation. "
        "The model score is uncalibrated. Review verdicts and notes are used for scoring and error display.", "",
        "This is an exploratory comparison on the reused benchmark. The assistant-reviewed labels "
        "are pending human approval. The benchmark covers four resolved roles among discovered papers, "
        "and abstentions count as misses. It does not measure retrieval or out-of-scope rejection.", "",
        "[All predictions](held_out_predictions.csv) · [All errors](held_out_errors.csv) · [Metrics](metrics.json)",
    ]
    (output / "report.md").write_text("\n".join(report) + "\n", encoding="utf-8")


def run(training, snapshot, xml_dir, baseline, output):
    examples, components = load_inputs(training, snapshot, xml_dir, include_passages=True)
    folds = cross_validate(examples, components)
    verify_baselines(examples, read_rows(baseline))
    for row in examples:
        role, reason, evidence = hybrid_label(
            row["nct_id"], row.pop("passages"), row["rules"], row.pop("rule_evidence"),
            row["supervised"], row["model_score"],
        )
        passage, excerpt = evidence or (None, "")
        row.update(hybrid=role, hybrid_reason=reason, hybrid_evidence=excerpt,
                   hybrid_locator=passage.locator if passage else "",
                   hybrid_source_url=passage.url if passage else "")
        del row["text"]
    metrics = {
        "pairs": len(examples), "trials": len({row["nct_id"] for row in examples}), "folds": folds,
        **{key: score(examples, key) for key in ("rules", "supervised", "hybrid")},
    }
    output.mkdir(parents=True, exist_ok=True)
    (output / "metrics.json").write_text(json.dumps(metrics, indent=2) + "\n", encoding="utf-8")
    write_csv(output / "held_out_predictions.csv", list(examples[0]), examples)
    write_csv(output / "held_out_errors.csv", list(examples[0]),
              [row for row in examples if any(row[key] != row["expected"]
                                             for key in ("rules", "supervised", "hybrid"))])
    write_report(output, metrics, examples)
    print(output / "report.md")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--training", type=Path, default=Path("data/training"))
    parser.add_argument("--snapshot", type=Path, default=Path("dataset/approval"))
    parser.add_argument("--pubmed-xml", type=Path, default=Path("data/annotation"))
    parser.add_argument("--baseline", type=Path, default=Path("data/training/evaluation/held_out_predictions.csv"))
    parser.add_argument("--output", type=Path, default=Path("data/training/hybrid_evaluation"))
    args = parser.parse_args()
    run(args.training, args.snapshot, args.pubmed_xml, args.baseline, args.output)
