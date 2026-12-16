import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from tracker import service, sources, store
from tracker.rules import Passage, classify


class PilotTest(unittest.TestCase):
    def test_default_database_copies_snapshot_once_and_preserves_local_changes(self):
        with tempfile.TemporaryDirectory() as directory:
            snapshot = Path(directory) / "preloaded.sqlite3"
            local = Path(directory) / "evidence.sqlite3"
            with store.database(snapshot) as conn:
                store.initialize(conn)
                conn.execute("INSERT INTO trial(nct_id, title) VALUES (?, ?)", (service.PILOT, "Bundled"))
            with patch.multiple(store, DB_PATH=local, LOCAL_DB_PATH=local, PRELOADED_DB_PATH=snapshot):
                with store.database() as conn:
                    self.assertEqual(conn.execute("SELECT title FROM trial").fetchone()[0], "Bundled")
                    conn.execute("UPDATE trial SET title='Local edit'")
                with store.database() as conn:
                    self.assertEqual(conn.execute("SELECT title FROM trial").fetchone()[0], "Local edit")
            with store.database(snapshot) as conn:
                self.assertEqual(conn.execute("SELECT title FROM trial").fetchone()[0], "Bundled")

    def test_invalid_nct_is_rejected_before_fetch(self):
        with patch.object(sources, "fetch") as fetch:
            with self.assertRaises(ValueError):
                service.refresh_trial("not-an-nct")
        fetch.assert_not_called()

    def test_registry_title_can_supply_an_alias(self):
        data = {"protocolSection": {
            "identificationModule": {
                "nctId": "NCT01844505", "briefTitle": "A study in melanoma (CheckMate 067)"
            },
            "statusModule": {}, "designModule": {},
        }}
        trial, _, _, _ = sources.registry_record(data)
        self.assertEqual(trial["acronym"], "CheckMate 067")

    def test_single_trial_registration_in_conclusions_and_coprimary_analysis(self):
        nct = "NCT01844505"
        url = "https://pubmed.ncbi.nlm.nih.gov/26027431/"
        trial = {"nct_id": nct, "source_url": f"https://clinicaltrials.gov/study/{nct}"}
        outcomes = [{"category": "primary", "measure": "Progression Free Survival (PFS)"}]
        passages = [
            Passage("Methods", "methods", "We assigned, in a 1:1:1 ratio, 945 patients. "
                    "Progression-free survival and overall survival were coprimary end points.", url, "test"),
            Passage("Results", "results", "Median progression-free survival was 11.5 months.", url, "test"),
            Passage("Conclusions", "conclusions", f"ClinicalTrials.gov number, {nct}.", url, "test"),
        ]
        self.assertEqual(classify(trial, outcomes, passages).role, "primary")
        update = Passage("Background", "background", "We now report 5-year outcomes in the trial.",
                         url, "test")
        self.assertEqual(classify(trial, outcomes, passages + [update]).role, "follow_up")
        cost = Passage("Title", "title", "Cost-Utility of Treatment Using 5-Year Outcomes",
                       url, "test")
        self.assertIsNone(classify(trial, outcomes, passages + [update, cost]).role)

    def test_jats_extracts_nested_method_and_result_with_locators(self):
        passages = sources.parse_jats(b"""
            <article><body>
              <sec><title>Patients and Methods</title>
                <sec><title>Endpoints</title><p>Primary endpoint was PFS.</p></sec>
              </sec>
              <sec><title>Results</title><p>Median PFS was 23.8 months.</p></sec>
            </body></article>
            """, "PMC9377723")
        self.assertEqual([p.section for p in passages], ["Methods", "Results"])
        self.assertEqual(passages[0].locator, "Endpoints · body/sec[1]/sec[2]/p[2]")
        self.assertTrue(passages[0].url.endswith("/PMC9377723/"))

    def test_seed_is_repeatable_and_pooled_links_share_a_publication(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "test.sqlite3"
            for _ in range(2):
                with store.database(path) as conn:
                    store.initialize(conn)
                    service.seed_pilot(conn)
            with store.database(path) as conn:
                self.assertEqual(len(store.browse_table(conn, "publication")), 4)
                self.assertEqual(len(store.browse_table(conn, "study_site")), 4)
                self.assertEqual(len(store.browse_table(conn, "review_event")), 4)
                pooled = store.rows(conn, """
                    SELECT nct_id FROM trial_publication
                    WHERE pmid = '39826197' AND proposed_role = 'pooled'
                    """)
                self.assertEqual({r["nct_id"] for r in pooled},
                                 {"NCT01958021", "NCT02422615", service.PILOT})
                self.assertEqual(conn.execute("PRAGMA foreign_key_check").fetchall(), [])

    def test_bibliography_id_does_not_classify_participation(self):
        trial = service.pilot_data()["trial"]
        citation = Passage("References", "reference 1", service.PILOT, trial["source_url"], "test")
        proposal = classify(trial, [], [citation])
        self.assertIsNone(proposal.role)

    def test_biomarker_analysis_cannot_inherit_primary_label(self):
        fixture = service.pilot_data()
        trial = fixture["trial"]
        abstract = [
            Passage("Title", "title", "Correlative Biomarker Analysis of MONALEESA-7",
                    trial["source_url"], "test"),
            Passage("Methods", "methods", f"{service.PILOT} had PFS as its primary endpoint.",
                    trial["source_url"], "test"),
            Passage("Results", "results", "PFS was 23.8 months in the biomarker dataset.",
                    trial["source_url"], "test"),
        ]
        proposal = classify(trial, fixture["outcomes"], abstract)
        self.assertIsNone(proposal.role)
        self.assertTrue(any(kind == "review_context" for kind, _ in proposal.evidence))

    def test_pooled_methods_can_name_cohorts_between_data_and_pooled(self):
        fixture = service.pilot_data()
        paper = next(p for p in fixture["papers"] if p["pmid"] == "39826197")
        passages = service.fixture_passages(paper)
        method = passages[1]
        passages[1] = Passage(method.section, method.locator,
                              "Data from MONALEESA-2, -3, and -7 were pooled.",
                              method.url, method.source_format)
        proposal = classify(fixture["trial"], fixture["outcomes"], passages)
        self.assertEqual(proposal.role, "pooled")
        self.assertEqual(len(proposal.pool_ids), 3)

    def test_model_suggestion_needs_valid_passage_indices(self):
        trial = service.pilot_data()["trial"]
        passage = Passage("Methods", "paragraph 1", f"Data for {service.PILOT} were analyzed.",
                          trial["source_url"], "test")
        proposal = classify(trial, [], [passage])
        bad = {"role": "primary", "reason": "Claim", "passage_indices": [2]}
        self.assertIsNone(service.suggest_role(lambda _: bad, trial, [], [passage], proposal))
        good = {**bad, "passage_indices": [0]}
        self.assertIsNotNone(service.suggest_role(lambda _: good, trial, [], [passage], proposal))
        self.assertIsNone(proposal.role)
