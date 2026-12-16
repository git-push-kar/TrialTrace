import sqlite3
import unittest
from contextlib import closing

from tracker import service, store
from ui.ontology_records import current_evidence, other_trial_links, records_for
from ui.paper_comparison import comparison_differences, comparison_fields
from ui.trial_graph import record_items, shared_paper


class OntologyRecordsTest(unittest.TestCase):
    def test_shared_publication_uses_the_selected_trials_link(self):
        with closing(sqlite3.connect(":memory:")) as conn:
            conn.row_factory = sqlite3.Row
            store.initialize(conn)
            service.seed_pilot(conn)
            pilot = records_for(conn, service.PILOT, "publication")
            other = records_for(conn, "NCT01958021", "publication")
            pooled = next(row for row in pilot if row["pmid"] == "39826197")
            self.assertEqual([row["pmid"] for row in other], ["39826197"])
            self.assertNotEqual(other[0]["link_id"], pooled["link_id"])
            self.assertTrue(records_for(conn, service.PILOT, "trial_publication", provider="PubMed"))
            self.assertFalse(records_for(conn, "NCT01958021", "trial_publication", provider="PubMed"))

    def test_review_snapshot_includes_inactive_evidence_for_the_same_link(self):
        with closing(sqlite3.connect(":memory:")) as conn:
            conn.row_factory = sqlite3.Row
            store.initialize(conn)
            service.seed_pilot(conn)
            before = records_for(conn, service.PILOT, "evidence", context="review")
            self.assertTrue(before)
            evidence_id = before[0]["evidence_id"]
            conn.execute("UPDATE evidence SET is_current=0 WHERE evidence_id=?", (evidence_id,))
            current = records_for(conn, service.PILOT, "evidence")
            review = records_for(conn, service.PILOT, "evidence", context="review")
            self.assertNotIn(evidence_id, {row["evidence_id"] for row in current})
            self.assertIn(evidence_id, {row["evidence_id"] for row in review})
            self.assertFalse(records_for(conn, "NCT01958021", "evidence", context="review"))

    def test_pooled_graph_has_other_trial_nodes_and_link_specific_evidence(self):
        with closing(sqlite3.connect(":memory:")) as conn:
            conn.row_factory = sqlite3.Row
            store.initialize(conn)
            service.seed_pilot(conn)
            nct = service.PILOT
            trial = records_for(conn, nct, "trial")[0]
            pooled = next(link for link in store.trial_links(conn, nct) if link["pmid"] == "39826197")
            others = other_trial_links(conn, nct, [pooled["pmid"]])
            link_id = pooled["link_id"]
            passages = [row for row in records_for(conn, nct, "evidence") if row["link_id"] == link_id]
            graph, _ = record_items(trial, [pooled], {link_id: passages}, {pooled["pmid"]: others})
            self.assertEqual(graph[f"label:{link_id}"]["edge_label"], "Pools results")
            self.assertEqual({key for key in graph if key.startswith("trial:")},
                             {"trial:NCT01958021", "trial:NCT02422615"})
            self.assertEqual(list(graph["trial:NCT01958021"]["papers"]), ["39826197"])
            for other in others:
                edge = graph[f"cohort:{other['link_id']}"]
                self.assertEqual(edge["link"]["nct_id"], other["nct_id"])
                self.assertEqual(edge["link"]["pmid"], pooled["pmid"])
            self.assertTrue(passages)
            for passage in passages:
                node = graph[f"evidence:{passage['evidence_id']}"]
                self.assertEqual(node["link"]["link_id"], link_id)
                self.assertEqual(node["evidence"]["source_url"], passage["source_url"])

    def test_shared_paper_prefers_the_active_pmid_and_avoids_an_arbitrary_choice(self):
        papers = {"39826197": "First paper", "33769862": "Second paper"}
        self.assertEqual(shared_paper(papers, "33769862"), "33769862")
        self.assertIsNone(shared_paper(papers, "29804902"))
        self.assertEqual(shared_paper({"39826197": "Only paper"}, None), "39826197")

    def test_paper_comparison_uses_each_links_own_reason_review_and_current_passages(self):
        with closing(sqlite3.connect(":memory:")) as conn:
            conn.row_factory = sqlite3.Row
            store.initialize(conn)
            service.seed_pilot(conn)
            pmid = "39826197"
            left = next(link for link in store.trial_links(conn, service.PILOT) if link["pmid"] == pmid)
            other = other_trial_links(conn, service.PILOT, [pmid])[0]
            left_passages = current_evidence(conn, left["link_id"])
            other_passages = current_evidence(conn, other["link_id"])
            changed, shared, left_only, right_only = comparison_differences(
                comparison_fields(left), comparison_fields(other), left_passages, other_passages,
            )
            self.assertEqual(changed, {"Review status", "Reviewer note"})
            self.assertEqual(len(shared), len(left_passages))
            self.assertFalse(left_only or right_only)

            conn.execute("UPDATE trial_publication SET proposed_role='follow_up', reason=? WHERE link_id=?",
                         ("Later analysis of this trial.", other["link_id"]))
            conn.execute("UPDATE evidence SET is_current=0 WHERE evidence_id=?", (other_passages[0]["evidence_id"],))
            other = other_trial_links(conn, service.PILOT, [pmid])[0]
            changed, shared, left_only, right_only = comparison_differences(
                comparison_fields(left), comparison_fields(other), left_passages,
                current_evidence(conn, other["link_id"]),
            )
            self.assertTrue({"Paper label", "Proposed label", "Classification reason"} <= changed)
            self.assertEqual(len(shared), len(left_passages) - 1)
            self.assertEqual(len(left_only), 1)
            self.assertFalse(right_only)
