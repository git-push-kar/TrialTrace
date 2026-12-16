"""Prepare identical text features for training and live prediction."""

import re


def evidence_text(trial, passages):
    """Select abstract sections without consulting a verdict or review note."""
    abstract = [p for p in passages if p.section != "Title" and p.text]
    if not abstract:
        return ""
    selected = [p for p in abstract if p.section not in ("Funding", "References")] or abstract
    context = [
        f"Target trial: {trial['nct_id']}",
        f"Registered primary outcomes: {trial['registered_primary_outcomes']}",
    ]
    return "\n".join(context + [f"{p.section}: {p.text}" for p in selected])


def mask_identifiers(text):
    first_line, _, remaining = text.partition("\n")
    target = re.fullmatch(r"Target trial:\s*(NCT[0-9]{8})", first_line, re.I)
    target_nct = target[1].upper() if target else None
    body = remaining if target else text
    return re.sub(r"\bNCT[0-9]{8}\b",
                  lambda match: (" target_trial_id " if match[0].upper() == target_nct
                                 else " other_trial_id "), body, flags=re.I)
