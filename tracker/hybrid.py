"""Combine explicit source cues with the supervised text prediction."""

import re
from dataclasses import replace
from pathlib import Path

from tracker.rules import ROLES, trial_ids
from tracker.text_features import evidence_text, mask_identifiers

ABSTAIN = "needs_review"
HYBRID_VERSION = "hybrid-1"
MODEL_PATH = Path(__file__).resolve().parents[1] / "data/training/evaluation/text_classifier.joblib"
PRIMARY_SCORE = 0.60
POOLING = re.compile(
    r"\b(?:pooled (?:analysis|data|results|patients|population|cohort)|"
    r"pool(?:ed|ing) [^.!?;]{0,130}\b(?:trials|studies|datasets|cohorts)|"
    r"(?:data|patients|results) from [^.!?;]{1,220}\b(?:were|was) (?:pooled|combined)|"
    r"combined (?:data|results|analysis) (?:from|of)|"
    r"individual (?:patient|participant)[- ](?:level )?(?:data )?meta[- ]analysis)\b", re.I,
)
FOLLOW_UP = re.compile(
    r"\b(?:extended|long[- ]term) (?:survival |efficacy and safety )?follow[- ]up\b|"
    r"\b(?:updated|mature|final) (?:analysis of )?overall survival\b|"
    r"\boverall survival (?:update|updated analysis|at the final analysis)\b|"
    r"\b(?:later|updated|additional) data cut[- ]?off\b|"
    r"\b(?:long[- ]term|extended)[- ](?:survival|outcomes|results|efficacy|safety)\b|"
    r"(?<!\bmedian )(?<!\bmean )\b(?:\d+(?:\.\d+)?|two|three|four|five|ten)[- ]"
    r"(?:year|month)[- ](?:(?:efficacy and safety|efficacy|safety) )?"
    r"(?:follow[- ]up|results|outcomes)\b|"
    r"\bopen[- ]label extension (?:study|phase)\b", re.I,
)
MAIN_REPORT = re.compile(
    r"\b(?:primary (?:end[ -]?points?|outcomes?|objectives?)|"
    r"randomly assigned|were rand[oa]m[izs]+ed|we rand[oa]m[izs]+ed|"
    r"randomised to|randomized to)\b", re.I,
)
NONPRIMARY_ANALYSIS = re.compile(
    r"\b(?:post hoc|post-hoc|secondary|exploratory|subgroup) analysis\b|"
    r"\b(?:cost[- ]effectiveness|cost[- ]utility|indirect treatment comparison)\b", re.I,
)
SENTENCE_BREAK = re.compile(r"(?<=[.!?])\s+(?=[A-Z])")


def cue(passages, pattern, identity_check=lambda _: True):
    for passage in passages:
        if not identity_check(passage):
            continue
        for sentence in SENTENCE_BREAK.split(passage.text):
            if pattern.search(sentence):
                return passage, sentence
    return None


def hybrid_label(nct_id, passages, rules, rule_evidence, predicted, model_score):
    """Return a role, decision reason, and optional source passage and excerpt."""
    target = {nct_id}
    article_ids = set().union(*(trial_ids(p.text) for p in passages))
    purpose = [p for p in passages if p.section in ("Title", "Purpose", "Objective", "Background")]
    methods = [p for p in passages if p.section in ("Methods", "Abstract")]
    open_abstract = [p for p in passages if p.section == "Abstract"]

    pooling = cue(purpose + methods, POOLING, lambda p: (
        nct_id in trial_ids(p.text) or article_ids == target))
    if rules == "pooled" or pooling:
        reason = ("The existing rule confirms a pool that includes the target trial." if rules == "pooled"
                  else "The article describes pooling and identifies the target among its trial sources.")
        return "pooled", reason, pooling or rule_excerpt(rule_evidence)

    # In an unstructured abstract, limit update cues to the opening aim or context.
    opening_update = None
    for passage in open_abstract:
        if article_ids == target:
            for sentence in SENTENCE_BREAK.split(passage.text)[:2]:
                if FOLLOW_UP.search(sentence):
                    opening_update = passage, sentence
                    break
        if opening_update:
            break
    update = cue(purpose, FOLLOW_UP, lambda p: (
        trial_ids(p.text) == target or article_ids == target)) or opening_update
    if rules == "follow_up" or update:
        reason = ("The existing rule identifies a later analysis of the target trial." if rules == "follow_up"
                  else "The article describes a later analysis of the identified trial.")
        return "follow_up", reason, update or rule_excerpt(rule_evidence)

    if rules == "mentions":
        return rules, "The existing rule identifies a reference to prior findings.", rule_excerpt(rule_evidence)
    if predicted != "primary":
        return predicted, "The text classifier proposes this role without an overriding source rule.", None
    if rules == "primary":
        return rules, "The existing rule matches a reported result to the registered primary endpoint.", rule_excerpt(rule_evidence)

    secondary = cue(purpose + methods, NONPRIMARY_ANALYSIS)
    if secondary:
        return ABSTAIN, "Secondary or specialized analysis language makes a primary label uncertain.", secondary
    main_report = cue(methods, MAIN_REPORT, lambda p: (
        trial_ids(p.text) <= target and (nct_id in article_ids or not article_ids)))
    if not main_report:
        return ABSTAIN, "No primary rule or qualifying trial-design cue supports the model prediction.", None
    if model_score < PRIMARY_SCORE:
        reason = f"The abstract describes trial design, but the model score is below {PRIMARY_SCORE:.2f}."
        return ABSTAIN, reason, main_report
    reason = "The text classifier meets the primary score threshold and the abstract describes the trial design."
    return "primary", reason, main_report


def rule_excerpt(evidence):
    return next(((p, p.text) for kind, p in evidence if kind == "role"), None)


def load_model(path=MODEL_PATH):
    """Load the locally trained classifier artifact."""
    import joblib

    model = joblib.load(path)
    if (not callable(getattr(model, "predict_proba", None))
            or set(getattr(model, "classes_", ())) != set(ROLES)):
        raise ValueError("The saved classifier does not support the four trial–paper roles.")
    return model


def model_signal(model, context, passages, best, score):
    """Find the abstract passage whose omission most lowers the proposed role score."""
    candidates = []
    variants = []
    for i, passage in enumerate(passages):
        if passage.section in ("Title", "Funding", "References") or not passage.text:
            continue
        remaining = evidence_text(context, passages[:i] + passages[i + 1:])
        if remaining:
            candidates.append(passage)
            variants.append(mask_identifiers(remaining))
    if not variants:
        return None
    scores = model.predict_proba(variants)[:, best]
    weakest = int(scores.argmin())
    return candidates[weakest] if scores[weakest] < score - 1e-6 else None


def classify_live(model, trial, outcomes, abstract, rules):
    """Apply the evaluated decision policy with live rules and PubMed model inputs."""
    context = {
        "nct_id": trial["nct_id"],
        "registered_primary_outcomes": "; ".join(
            outcome["measure"] for outcome in outcomes if outcome["category"] == "primary"
        ),
    }
    text = evidence_text(context, abstract)
    if not text:
        if rules.role:
            return rules
        return replace(rules, ambiguous=True, reason=(
            f"The classifier needs a PubMed abstract. {rules.reason}"
        ))

    probabilities = model.predict_proba([mask_identifiers(text)])[0]
    best = int(probabilities.argmax())
    predicted, score = str(model.classes_[best]), float(probabilities[best])
    role, reason, excerpt = hybrid_label(
        trial["nct_id"], abstract, rules.role or ABSTAIN, rules.evidence, predicted, round(score, 6)
    )
    abstained = role == ABSTAIN
    evidence = [(kind, passage) for kind, passage in rules.evidence
                if role == rules.role or kind == "identity" or (abstained and kind == "review_context")]
    if not any(kind == "identity" for kind, _ in evidence):
        identity = next((p for p in abstract if trial["nct_id"] in trial_ids(p.text)), None)
        if identity:
            evidence.append(("identity", identity))
    if excerpt:
        passage, sentence = excerpt
        if ("role", passage) not in evidence or sentence != passage.text:
            evidence.append(("review_context" if abstained else "role", replace(passage, text=sentence)))
    if abstained or (role != rules.role and not excerpt):
        reason += f" Model suggestion: {ROLES[predicted]} (score {score:.2f})."
        if abstained:
            reason += f" Rules assessment: {rules.reason}"
        signal = model_signal(model, context, abstract, best, score)
        if signal:
            evidence.append(("model_signal", signal))
        elif not any(kind == "review_context" for kind, _ in evidence):
            evidence.append(("review_context", next(
                p for p in abstract if p.section != "Title" and p.text
            )))
    if not evidence:
        passage = next((p for p in abstract if p.section != "Title" and p.text), abstract[0])
        evidence.append(("review_context", passage))
    return replace(rules, role=None if abstained else role, reason=reason, evidence=evidence,
                   ambiguous=abstained, version=HYBRID_VERSION,
                   pool_ids=rules.pool_ids if role == "pooled" else ())
