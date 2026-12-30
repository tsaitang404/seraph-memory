"""Visibility budgets cannot disclose hidden collection sizes."""
import unittest
from unittest.mock import patch
import test_recall_observations as fixtures
from seraph_platform.observability import snapshot
from seraph_platform.observability_quality import promotion_snapshot


class ObservationBoundaryTests(unittest.TestCase):
    def setUp(self):
        self.f=fixtures.RecallObservationTests()
        self.addCleanup(self.f.doCleanups)
        self.f.setUp()

    def test_other_instance_caches_do_not_consume_visible_budget(self):
        self.f.cache('hidden-extra', [self.f.second])
        with patch('seraph_platform.observability.MAX_VISIBLE_CACHES',1):
            data=snapshot(self.f.store,self.f.agent,self.f.scope,instance_id=self.f.first)
        self.assertEqual(data['summary']['l1_files'],1)
        self.assertNotIn('hidden-extra',str(data))

    def test_mixed_private_candidates_do_not_consume_promotion_budget(self):
        for index in range(3):
            aid=self.f.assertion_at(self.f.shared,'mixed '+str(index))
            self.f.store.db.execute('INSERT INTO assertion_evidence VALUES (?,?,?,?,?)',
                (aid,1,self.f.scope,self.f.private_source,1))
        with patch('seraph_platform.observability_quality.MAX_VISIBLE_CANDIDATES',2):
            data=promotion_snapshot(self.f.store,self.f.scope,{(self.f.shared,1)})
        self.assertEqual(data['denominator'],2)
        self.assertEqual({row['assertion_id'] for row in data['items']},{self.f.alpha,self.f.beta})
