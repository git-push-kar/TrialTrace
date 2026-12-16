"""Propose a link role and cite the passages used to make the decision."""

import re
from dataclasses import dataclass, field

ROLES = {
    "primary": "Reports primary results",
    "follow_up": "Reports follow-up",
    "pooled": "Pools results",
    "mentions": "Mentions trial",
}
RULE_VERSION = "pilot-4"


@dataclass(frozen=True)
class Passage:
    section: str
    locator: str
    text: str
    url: str
    source_format: str


@dataclass
class Proposal:
    role: str | None
    reason: str
    evidence: list[tuple[str, Passage]] = field(default_factory=list)
    pool_ids: tuple[str, ...] = ()
    ambiguous: bool = False
    version: str = RULE_VERSION


def contains(text, term):
    return bool(re.search(r"(?<![\w-])" + re.escape(term) + r"(?![\w-])", text, re.I))


def first(passages, pattern):
    return next((p for p in passages if re.search(pattern, p.text, re.I)), None)


def trial_ids(text):
    return set(re.findall(r"\bNCT[0-9]{8}\b", text.upper()))


def endpoint_pattern(measure):
    aliases = {
        "progression free survival": r"progression[- ]free survival|\bPFS\b",
        "overall survival": r"overall survival|\bOS\b",
    }
    normalized = measure.lower().replace("-", " ")
    for name, pattern in aliases.items():
        if name in normalized:
            return pattern
    return re.escape(measure)


def classify(trial, outcomes, passages):
    nct, acronym = trial["nct_id"], trial.get("acronym")
    body = [p for p in passages if p.section != "References"]
    methods = [p for p in body if p.section == "Methods"]
    results = [p for p in body if p.section == "Results"]
    purpose = [p for p in body if p.section in ("Purpose", "Title")]
    exact = next((p for p in methods + body if contains(p.text, nct)), None)
    named = next((p for p in methods + purpose + body
                  if acronym and contains(p.text, acronym)), None)
    identity = exact or named
    if not identity:
        context = (methods or purpose or body)[:1]
        return Proposal(None, f"The available passages do not identify {acronym or nct} as a study or data source.",
                        [("review_context", p) for p in context])

    evidence = [("identity", identity)]
    pooling = first(methods, r"\b(?:data (?:were |was )?(?:pooled|combined)|"
                    r"data from [^.]{1,300}\b(?:were|was) (?:pooled|combined)|"
                    r"(?:pooled|combined) (?:data|(?:analysis|dataset) (?:from|of|included)))\b")
    if pooling:
        # A compressed list like MONALEESA-2, -3, and -7 links the Methods
        # statement to the explicit trial-name/ID mapping in the abstract.
        mapped = []
        for p in body:
            for trial_name, trial_id in re.findall(
                r"\b([\w-]+)\s*[,(:]\s*(NCT[0-9]{8})\b", p.text, re.I
            ):
                family, _, number = trial_name.rpartition("-")
                compact = (family and number.isdigit() and
                           re.search(rf"\b{re.escape(family)}-\d+", pooling.text, re.I) and
                           re.search(rf"(?<!\w)-{number}\b", pooling.text))
                if contains(pooling.text, trial_name) or compact:
                    mapped.append((trial_id.upper(), p))
        ids = trial_ids(pooling.text) | {trial_id for trial_id, _ in mapped}
        if nct in ids and len(ids) >= 2:
            details = evidence + [("role", pooling)]
            details += [("identity", p) for _, p in mapped if p != identity]
            if results:
                details.append(("result", results[0]))
            return Proposal("pooled", "Methods combines data from multiple identified trials.",
                            details, tuple(sorted(ids)))
        # Other trial IDs are needed for cross-links. The target can still
        # have a role when its named cohort and another cohort are explicit.
        scopes = methods + purpose
        if acronym and "-" in acronym:
            family = re.escape(acronym.rsplit("-", 1)[0])
            listed = first(scopes, rf"\b{family}-\d+\s*(?:,\s*-\d+|(?:,\s*)?(?:and|&)\s*-\d+)")
            participant = next((p for p in methods if contains(p.text, acronym)), None)
            if listed and participant:
                return Proposal("pooled", f"The pooled analysis explicitly includes the {acronym} cohort.",
                                evidence + [("role", p) for p in dict.fromkeys(
                                    [pooling, listed, participant])],
                                tuple(sorted(ids | {nct})))
        return Proposal(None, "The paper describes pooling, but the available passages do not establish which trial cohorts contributed to that analysis.",
                        evidence + [("review_context", pooling)], ambiguous=True)

    review = first(purpose + body, r"\b(?:this review|a review of)\b")
    if review and not methods and not results:
        return Proposal("mentions", "The paper describes itself as a review of prior findings.",
                        evidence + [("role", review)])

    single_trial = any(contains(p.text, nct) or (acronym and contains(p.text, acronym))
                       for p in methods + purpose)
    # Many journals put the only registration statement in Conclusions.
    # Combine that statement with Methods that describe the enrolled cohort.
    registration = next((p for p in body if contains(p.text, nct)
                         and re.search(r"clinicaltrials\.gov|trial registration", p.text, re.I)
                         and trial_ids(p.text) == {nct}), None)
    assigned = first(methods, r"\brandomly assigned\b|\bwe assigned,? in a \d+:\d+")
    if registration and assigned:
        single_trial = True
        evidence = [("identity", registration), ("analysis_population", assigned)]

    economic = first(purpose + methods, r"\bcost[- ](?:utility|effectiveness)|"
                     r"partitioned survival model|indirect treatment comparison")
    update_pattern = (r"extended follow[- ]up|updated overall survival|later data cutoff|"
                      r"\b(?:\d+(?:\.\d+)?|two|three|four|five|ten)[- ]year "
                      r"(?:(?:efficacy and safety|efficacy|safety) )?(?:results|outcomes|follow[- ]up)\b")
    update = first([p for p in body if p.section in ("Purpose", "Background")] + methods + purpose,
                   update_pattern)
    if single_trial and update and results and not economic:
        return Proposal("follow_up", "The paper reports an updated analysis of the same trial.",
                        evidence + [("role", update), ("result", results[0])])

    if economic:
        return Proposal(None, "The paper uses trial results in an economic model or indirect comparison. "
                        "The available passages do not show an original trial follow-up.",
                        evidence + [("review_context", economic)])

    secondary = first(purpose + methods + [p for p in body if p.section == "Background"],
                      r"\b(?:secondary analysis|subgroup analysis|post.hoc analysis)\b|"
                      r"\banalysis of [^.!?]{0,70}\bsecondary end ?points?\b")
    specialized = first(purpose + methods, r"\b(?:correlative biomarker analysis|"
                        r"genomic profiling|work productivity (?:loss|analysis)|"
                        r"retrospective and exploratory|ctDNA analysis|pharmacokinetics?|"
                        r"pharmacology|integrating data)\b")
    if secondary or specialized:
        context = specialized or secondary
        reason = (
            "This is a specialized analysis of trial data. The available evidence does not establish "
            "a main trial report, a follow-up, or a pool with confirmed contributing cohorts."
            if specialized else
            "The paper describes a secondary endpoint or analysis. The available evidence does not "
            "establish the main primary analysis or an explicit update."
        )
        return Proposal(None, reason, evidence + [("review_context", context)], ambiguous=True)

    for outcome in outcomes:
        if outcome["category"] != "primary":
            continue
        pattern = endpoint_pattern(outcome["measure"])
        endpoint = next((p for p in methods
                         if re.search(r"primary (?:end ?points?|outcomes?)", p.text, re.I)
                         and re.search(pattern, p.text, re.I)), None)
        result = next((p for p in results if re.search(pattern, p.text, re.I)
                       and re.search(r"\d", p.text)), None)
        if single_trial and endpoint and result:
            registry = Passage("Registry", "Registered primary outcome", outcome["measure"],
                               trial["source_url"], "registry")
            reason = "The paper reports the trial’s primary outcome, as identified in Methods and the registry."
            if re.search(r"\brate\b|\bat month\b", outcome["measure"], re.I):
                reason = ("The paper reports the main analysis for the same primary outcome as the registry. "
                          "The reported statistic and registered time point may differ.")
            return Proposal("primary", reason,
                            evidence + [("role", endpoint), ("result", result),
                                        ("registered_outcome", registry)])

    if not methods and not results:
        reason = "The available text identifies the trial but gives too little detail about the authors’ analysis."
    else:
        reason = "The paper refers to the trial, but the available Methods or Results do not establish its role."
    context = (methods or results or purpose)[:1]
    return Proposal(None, reason, evidence + [("review_context", p) for p in context],
                    ambiguous=bool(methods or results))
