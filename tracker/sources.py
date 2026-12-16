"""Fetch provider records and retain the origin of each extracted passage."""

import json
import os
import re
from urllib.parse import urlencode
from urllib.request import Request, urlopen

from defusedxml import ElementTree as XML

from tracker.rules import Passage

REGISTRY = "https://clinicaltrials.gov"
PUBMED = "https://pubmed.ncbi.nlm.nih.gov"
EUTILS = "https://eutils.ncbi.nlm.nih.gov/entrez/eutils"
EUROPE_PMC = "https://www.ebi.ac.uk/europepmc/webservices/rest"


def fetch(url, **params):
    if params:
        url += "?" + urlencode(params)
    with urlopen(Request(url, headers={"User-Agent": "clinical-trial-evidence-tracker/0.1"}),
                 timeout=12) as response:
        return response.read()


def eutils(operation, **params):
    email = os.environ.get("NCBI_EMAIL")
    if email:
        params["email"] = email
    return fetch(f"{EUTILS}/{operation}.fcgi", db="pubmed", tool="clinical_trial_evidence",
                 **params)


def registry_record(data):
    record = data["protocolSection"]
    id_info = record["identificationModule"]
    status = record["statusModule"]
    design = record["designModule"]
    nct = id_info["nctId"]
    title = id_info["briefTitle"]
    # Some registry records place the study alias at the end of the title.
    alias = re.search(r"\((?:[^()]+/)?([A-Za-z][A-Za-z0-9]{2,19}[- ]\d{2,5}[A-Za-z]?)\)\s*$", title)
    trial = {
        "nct_id": nct, "acronym": id_info.get("acronym") or (alias[1] if alias else None),
        "title": title,
        "sponsor": record.get("sponsorCollaboratorsModule", {}).get("leadSponsor", {}).get("name"),
        "status": status.get("overallStatus"), "study_type": design.get("studyType"),
        "condition": "; ".join(record.get("conditionsModule", {}).get("conditions", [])),
        "enrollment": design.get("enrollmentInfo", {}).get("count"),
        "completion_date": status.get("completionDateStruct", {}).get("date"),
        "source_url": f"{REGISTRY}/study/{nct}",
    }
    sites = [site for site in record.get("contactsLocationsModule", {}).get("locations", [])
             if site.get("country") == "India"]
    outcomes = [
        {"category": category, "measure": item["measure"], "time_frame": item.get("timeFrame")}
        for category in ("primary", "secondary")
        for item in record.get("outcomesModule", {}).get(f"{category}Outcomes", [])
    ]
    refs = record.get("referencesModule", {}).get("references", [])
    return trial, sites, outcomes, refs


def section_name(label):
    text = label.upper()
    if re.search(r"REFERENCES|BIBLIOGRAPHY", text):
        return "References"
    if re.search(r"METHOD|STUDY DESIGN|DESIGN, SETTING|ENDPOINT|STATISTICAL ANALYSIS", text):
        return "Methods"
    if re.search(r"RESULT|FINDING", text):
        return "Results"
    if re.search(r"PURPOSE|OBJECTIVE|AIM", text):
        return "Purpose"
    return label.title()


def xml_text(node):
    return " ".join("".join(node.itertext()).split()) if node is not None else ""


def parse_pubmed(payload):
    for record in XML.fromstring(payload).findall("PubmedArticle"):
        pmid = record.findtext("MedlineCitation/PMID")
        article = record.find("MedlineCitation/Article")
        if pmid is None or article is None:
            continue
        url = f"{PUBMED}/{pmid}/"
        title = xml_text(article.find("ArticleTitle"))
        ids = {i.get("IdType"): i.text for i in record.findall("PubmedData/ArticleIdList/ArticleId")}
        year = article.findtext("Journal/JournalIssue/PubDate/Year")
        publication = dict(pmid=pmid, title=title, year=int(year) if year and year.isdigit()
                           else None, doi=ids.get("doi"), pmcid=ids.get("pmc"))
        passages = [Passage("Title", "Article title", title, url, "PubMed")]
        for index, node in enumerate(article.findall("Abstract/AbstractText"), 1):
            label = node.get("Label") or "Abstract"
            passages.append(Passage(section_name(label), f"Abstract · {label} · {index}",
                                    xml_text(node), url, "PubMed abstract"))
        yield publication, passages


def parse_jats(payload, pmcid):
    root = XML.fromstring(payload)
    body = root.find(".//body")
    if body is None:
        return []
    url = f"https://pmc.ncbi.nlm.nih.gov/articles/{pmcid}/"

    def read(node, heading, path):
        if node.tag == "sec":
            heading = xml_text(node.find("title")) or heading
        for index, child in enumerate(node, 1):
            position = f"{path}/{child.tag}[{index}]"
            if child.tag == "p":
                yield Passage(section_name(heading), f"{heading} · {position}",
                              xml_text(child), url, "Europe PMC XML")
            elif child.tag == "sec" and section_name(heading) != "References":
                yield from read(child, heading, position)

    return list(read(body, "Body", "body"))


def search_pubmed(nct):
    term = f'"{nct}"[si] OR "{nct}"[tiab]'
    ids = []
    while True:
        result = json.loads(eutils("esearch", term=term, retmode="json", retmax=100,
                                   retstart=len(ids)))["esearchresult"]
        batch = result["idlist"]
        ids.extend(batch)
        if not batch or len(ids) >= int(result["count"]):
            return ids
