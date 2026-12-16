import json
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

import numpy as np

from tracker import hybrid, service, sources, store


class PrimaryModel:
    classes_ = ("follow_up", "mentions", "pooled", "primary")

    def predict_proba(self, texts):
        return np.array([[0.1, 0.1, 0.1, 0.7] for _ in texts])


class HybridRefreshTest(unittest.TestCase):
    def test_refresh_stores_hybrid_role_and_review_reason_for_another_trial(self):
        nct = "NCT01234567"
        registry = {"protocolSection": {
            "identificationModule": {"nctId": nct, "briefTitle": "Example clinical trial"},
            "statusModule": {}, "designModule": {},
        }}
        pubmed = f"""
        <PubmedArticleSet>
          <PubmedArticle><MedlineCitation><PMID>100</PMID><Article>
            <ArticleTitle>Extended follow-up of the trial</ArticleTitle>
            <Abstract><AbstractText>We report results for {nct}.</AbstractText></Abstract>
          </Article></MedlineCitation></PubmedArticle>
          <PubmedArticle><MedlineCitation><PMID>101</PMID><Article>
            <ArticleTitle>Another report</ArticleTitle>
            <Abstract><AbstractText Label="METHODS">We analyzed response in {nct}.</AbstractText>
              <AbstractText Label="RESULTS">Response was observed.</AbstractText>
            </Abstract>
          </Article></MedlineCitation></PubmedArticle>
        </PubmedArticleSet>
        """.encode()
        database = store.database
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "test.sqlite3"
            with (
                patch.object(store, "database", side_effect=lambda: database(path)),
                patch.object(sources, "fetch", return_value=json.dumps(registry).encode()),
                patch.object(sources, "search_pubmed", return_value=["100", "101"]),
                patch.object(sources, "eutils", return_value=pubmed),
                patch.object(hybrid, "load_model", return_value=PrimaryModel()),
            ):
                service.refresh_trial(nct)
            with database(path) as conn:
                links = {row["pmid"]: row for row in store.trial_links(conn, nct)}
                self.assertEqual(links["100"]["proposed_role"], "follow_up")
                self.assertEqual(links["100"]["rule_version"], hybrid.HYBRID_VERSION)
                self.assertIsNone(links["101"]["proposed_role"])
                self.assertIn("trial-design cue", links["101"]["reason"])
                self.assertIsNone(links["101"]["llm_suggestion"])
                evidence = store.rows(conn, """
                    SELECT kind, excerpt, source_url FROM evidence
                    WHERE link_id=? AND is_current=1 AND kind='role'
                    """, (links["100"]["link_id"],))
                self.assertEqual(evidence[0]["excerpt"], "Extended follow-up of the trial")
                self.assertEqual(evidence[0]["source_url"], f"{sources.PUBMED}/100/")
