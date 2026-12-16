import sqlite3
import unittest
from contextlib import closing

from tracker import service, store
from ui.ontology_records import records_for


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
