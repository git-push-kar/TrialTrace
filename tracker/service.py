import json
import re
from concurrent.futures import ThreadPoolExecutor
from dataclasses import asdict
from importlib import import_module
from pathlib import Path
from pickle import UnpicklingError
from urllib.error import HTTPError
from xml.etree.ElementTree import ParseError

from tracker import hybrid, sources, store
from tracker.rules import ROLES, Passage, classify

PILOT = "NCT02278120"


class TrialFetchError(Exception):
    """The registry lookup could not establish the requested trial."""


def normalize_nct(value):
    nct = value.strip().upper()
    if not re.fullmatch(r"NCT[0-9]{8}", nct):
        raise ValueError("Enter an NCT ID with eight digits, such as NCT02278120.")
    return nct


def pilot_data():
    return json.loads(Path(__file__).with_name("pilot.json").read_text(encoding="utf-8"))


def fixture_passages(paper):
    url = f"{sources.PUBMED}/{paper['pmid']}/"
    result = [Passage("Title", "Article title", paper["title"], url, "PubMed")]
    for section, locator, text, *extra in paper["passages"]:
        result.append(Passage(section, locator, text, extra[1] if len(extra) > 1 else url,
                              extra[0] if extra else "excerpt"))
    return result


def collect_links(trial, paper, proposal, origins, access, suggestion=None):
    yield trial, paper, origins, proposal, access, suggestion
    for nct in proposal.pool_ids:
        if nct != trial["nct_id"]:
            pooled = {"nct_id": nct, "source_url": f"{sources.REGISTRY}/study/{nct}"}
            yield pooled, paper, ["explicit pooled cohort"], proposal, access, None


def write_links(conn, links, refreshed_nct=None):
    link_ids = {}
    for trial, paper, origins, proposal, access, suggestion in links:
        nct = trial["nct_id"]
        if refreshed_nct and nct != refreshed_nct and conn.execute(
            "SELECT 1 FROM trial_publication WHERE nct_id=? AND pmid=?", (nct, paper["pmid"])
        ).fetchone():
            continue
        conn.execute("INSERT OR IGNORE INTO trial(nct_id, source_url) VALUES (?, ?)",
                     (nct, trial["source_url"]))
        link_ids[nct, paper["pmid"]] = store.store_link(
            conn, nct, paper, origins, proposal, access, suggestion)
    return link_ids


def seed_pilot(conn):
    data = pilot_data()
    trial = data["trial"]
    conn.execute("BEGIN IMMEDIATE")
    if conn.execute("SELECT 1 FROM source_run WHERE nct_id=? AND provider='Pilot fixture'",
                    (PILOT,)).fetchone():
        return
    store.store_trial(conn, trial, data["sites"], data["outcomes"])
    for paper in data["papers"]:
        proposal = classify(trial, data["outcomes"], fixture_passages(paper))
        if proposal.role != paper["expected"]:
            raise ValueError(f"Pilot rules did not reproduce the expected role for {paper['pmid']}")
        ids = write_links(conn, collect_links(
            trial, paper, proposal, ["ClinicalTrials.gov derived reference", "PubMed NCT search"],
            "Curated abstract and full-text evidence" if paper.get("pmcid") else "Curated abstract evidence"))
        link_id = ids[PILOT, paper["pmid"]]
        if not conn.execute("SELECT 1 FROM review_event WHERE link_id=?", (link_id,)).fetchone():
            store.save_review(conn, link_id, "verify", paper["expected"], "Pilot curation",
                              proposal.reason)
    conn.execute("""
        INSERT INTO source_run(nct_id, provider, status, details) VALUES (?, ?, ?, ?)
        """, (PILOT, "Pilot fixture", "ready", "Four curated papers from the source walkthrough."))


def load_assistant(spec):
    module, _, name = spec.partition(":")
    if not module or not name:
        raise ValueError("Specify the optional LLM adapter as MODULE:FUNCTION.")
    assistant = getattr(import_module(module), name)
    if not callable(assistant):
        raise ValueError("The optional LLM adapter must be callable.")
    return assistant


def suggest_role(assistant, trial, outcomes, passages, proposal):
    """Optional adapter hook. The adapter receives text and returns a proposal."""
    if assistant is None or not proposal.ambiguous:
        return None
    selected = [p for p in passages if p.section in
                ("Title", "Abstract", "Purpose", "Methods", "Results")][:12]
    if not selected:
        return None
    answer = assistant({
        "task": "Propose one allowed role with supporting passage indices, or abstain.",
        "allowed_roles": ROLES,
        "trial": {key: trial.get(key) for key in ("nct_id", "acronym", "title")},
        "primary_outcomes": [o["measure"] for o in outcomes if o["category"] == "primary"],
        "ambiguity": proposal.reason,
        "passages": [dict(index=i, **asdict(p)) for i, p in enumerate(selected)],
    })
    if not isinstance(answer, dict) or answer.get("role") not in ROLES:
        return None
    indices = answer.get("passage_indices")
    if not isinstance(indices, list) or not indices or not all(
        type(i) is int and 0 <= i < len(selected) for i in indices
    ):
        return None
    if not isinstance(answer.get("reason"), str) or not answer["reason"].strip():
        return None
    for i in dict.fromkeys(indices):
        proposal.evidence.append(("llm_suggestion", selected[i]))
    return {"role": answer["role"], "reason": answer["reason"].strip()}


def read_full_text(pmcid):
    try:
        passages = sources.parse_jats(sources.fetch(f"{sources.EUROPE_PMC}/{pmcid}/fullTextXML"), pmcid)
        return passages, ("Europe PMC", "ok" if passages else "unavailable", pmcid)
    except (OSError, ValueError, ParseError) as error:
        status = "unavailable" if isinstance(error, HTTPError) and error.code == 404 else "failed"
        return [], ("Europe PMC", status, f"{pmcid}: {error}")


def registry_trial(nct):
    try:
        data = json.loads(sources.fetch(f"{sources.REGISTRY}/api/v2/studies/{nct}"))
        trial, sites, outcomes, refs = sources.registry_record(data)
    except HTTPError as error:
        if error.code == 404:
            raise TrialFetchError(f"ClinicalTrials.gov has no record for {nct}.") from error
        raise TrialFetchError(f"ClinicalTrials.gov returned HTTP {error.code} for {nct}. Try again.") from error
    except (OSError, ValueError, KeyError) as error:
        raise TrialFetchError(f"Could not retrieve the registry record for {nct}. Try again.") from error
    if trial["nct_id"] != nct:
        raise TrialFetchError(f"The registry did not return the requested ID {nct}.")
    return trial, sites, outcomes, refs


def registry_origins(refs):
    origins = {}
    for ref in refs:
        if ref.get("pmid"):
            origins.setdefault(ref["pmid"], set()).add(
                f"ClinicalTrials.gov {(ref.get('type') or 'reference').lower()} reference")
    return origins


def saved_trial(conn, nct):
    return conn.execute("""
        SELECT retrieved_at FROM source_run
        WHERE nct_id=? AND provider IN ('ClinicalTrials.gov', 'Local snapshot')
        AND status='ok' ORDER BY run_id DESC LIMIT 1
        """, (nct,)).fetchone()


def classify_paper(trial, outcomes, passages, full, proposal, model):
    access = "Abstract only" if len(passages) > 1 else "Title only"
    if full:
        proposal = classify(trial, outcomes, passages + full)
        access = "Abstract and full text" if len(passages) > 1 else "Title and full text"
    if model is not None:
        proposal = hybrid.classify_live(model, trial, outcomes, passages, proposal)
    return proposal, access


def refresh_trial(nct_id, full_text=True, assistant=None):
    nct = normalize_nct(nct_id)
    # Finish network work before opening a SQLite write transaction.
    trial, sites, outcomes, refs = registry_trial(nct)
    origins = registry_origins(refs)
    runs = [("ClinicalTrials.gov", "ok", f"{len(refs)} registry references.")]
    try:
        ids = sources.search_pubmed(nct)
        for pmid in ids:
            origins.setdefault(pmid, set()).add("PubMed NCT search")
    except (OSError, ValueError, KeyError) as error:
        runs.append(("PubMed search", "failed", str(error)))

    candidates = list(origins)
    papers = []
    for start in range(0, len(candidates), 100):
        try:
            payload = sources.eutils("efetch", id=",".join(candidates[start:start + 100]), retmode="xml")
            papers.extend(sources.parse_pubmed(payload))
        except (OSError, ValueError, ParseError) as error:
            runs.append(("PubMed fetch", "failed", f"Batch {start // 100 + 1}: {error}"))
    status = "ok" if len(papers) == len(candidates) else ("partial" if papers else "failed")
    runs.append(("PubMed", status, f"{len(papers)} publications fetched from {len(candidates)} PMIDs."))

    model = None
    if papers:
        try:
            model = hybrid.load_model()
        except FileNotFoundError:
            runs.append(("Hybrid classifier", "unavailable", "Local model file missing. Rules used for this refresh."))
        except (OSError, ValueError, ImportError, AttributeError, EOFError, UnpicklingError):
            runs.append(("Hybrid classifier", "unavailable", "Local model could not be loaded. Rules used for this refresh."))
        else:
            runs.append(("Hybrid classifier", "ok", f"{hybrid.HYBRID_VERSION} loaded."))

    proposed = [(paper, passages, classify(trial, outcomes, passages)) for paper, passages in papers]
    pmcids = list(dict.fromkeys(paper["pmcid"] for paper, _, proposal in proposed
                              if full_text and paper.get("pmcid")
                              and proposal.role in (None, "follow_up")))
    full_texts = {}
    if pmcids:
        with ThreadPoolExecutor(max_workers=3) as executor:
            for pmcid, (passages, run) in zip(pmcids, executor.map(read_full_text, pmcids)):
                full_texts[pmcid] = passages
                runs.append(run)

    links = []
    for paper, passages, proposal in proposed:
        full = full_texts.get(paper.get("pmcid"), [])
        proposal, access = classify_paper(trial, outcomes, passages, full, proposal, model)
        suggestion = None
        if assistant and proposal.role is None and proposal.ambiguous:
            try:
                suggestion = suggest_role(assistant, trial, outcomes, passages + full, proposal)
            except Exception as error:
                runs.append(("Optional LLM", "failed", type(error).__name__))
        links.extend(collect_links(trial, paper, proposal, origins[paper["pmid"]], access, suggestion))
    if not any(provider == "Europe PMC" for provider, _, _ in runs):
        runs.append(("Europe PMC", "skipped", "No full-text requests made."))
    with store.database() as conn:
        store.initialize(conn)
        store.store_trial(conn, trial, sites, outcomes)
        write_links(conn, links, refreshed_nct=nct)
        conn.executemany("INSERT INTO source_run(nct_id, provider, status, details) VALUES (?,?,?,?)",
                         [(nct, *run) for run in runs])
    return runs
