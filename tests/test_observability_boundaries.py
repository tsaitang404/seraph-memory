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

    def test_review_only_changes_are_visible_without_same_period_source_changes(self):
        from seraph_platform.review import KnowledgeReview
        self.f.clock.now=86420.0
        KnowledgeReview(self.f.store).assess(self.f.admin,self.f.scope,self.f.alpha,
            assertion_revision=1,expected_review_revision=0,status='verified',confidence=.8,
            evidence=[{'source_id':self.f.shared,'source_revision':1}],
            reason='Synthetic review-only change',operation_id=self.f.op())
        self.f.clock.now=172820.0
        data=snapshot(self.f.store,self.f.agent,self.f.scope,instance_id=self.f.first,
                      start=86400,end=172800)
        self.assertEqual(data['summary']['distinct_source_versions'],0)
        self.assertEqual(data['current_review']['cohort_count'],2)
        self.assertEqual(data['review_trend_utc'][0]['cohort_count'],2)
        self.assertEqual(data['review_trend_utc'][0]['confidence_buckets']['from_0_8_to_1'],1)
        self.assertNotIn(self.f.hidden,str(data))

    def test_plain_candidates_do_not_consume_graph_relation_budget(self):
        with patch('seraph_platform.observability_graph.MAX_IDS',1):
            data=snapshot(self.f.store,self.f.agent,self.f.scope,instance_id=self.f.first)
        self.assertEqual(data['graph_changes']['snapshots']['end']['layers']['L2']['edge_count'],0)

    def test_query_recording_and_feedback_do_not_execute_unrelated_graph_or_quality_metrics(self):
        from seraph_platform.recall_observations import feedback
        with patch('seraph_platform.observability_graph.snapshot',side_effect=AssertionError('graph must not run')), \
             patch('seraph_platform.observability_quality.confidence_trend',side_effect=AssertionError('trend must not run')), \
             patch('seraph_platform.observability_quality.recall_coverage',side_effect=AssertionError('coverage must not run')):
            run=self.f.record()
            result=feedback(self.f.store,self.f.agent,self.f.scope,run_id=run['run_id'],
                            useful=True,operation_id=self.f.op())
        self.assertTrue(result['feedback_recorded'])

    def test_metric_capacity_is_local_and_query_recording_still_works(self):
        from seraph_platform import PlatformError
        from seraph_platform.recall_observations import feedback
        self.f.clock.now=86420.0
        with patch('seraph_platform.observability_quality.MAX_HISTORY_CANDIDATES',1), \
             patch('seraph_platform.observability_graph.snapshot',side_effect=PlatformError('LIMIT_EXCEEDED','Synthetic graph bound')):
            run=self.f.record()
            feedback(self.f.store,self.f.agent,self.f.scope,run_id=run['run_id'],useful=True,
                     operation_id=self.f.op())
            current=snapshot(self.f.store,self.f.agent,self.f.scope,instance_id=self.f.first)
            period=snapshot(self.f.store,self.f.agent,self.f.scope,instance_id=self.f.first,start=0,end=172800)
        self.assertIsNone(current['recall_coverage']['layers'])
        self.assertEqual(current['current_review']['cohort_count'],2)
        self.assertEqual(current['recall_observations']['online']['queries'],1)
        self.assertTrue(period['review_trend_unavailable'])
        self.assertIsNone(period['review_trend_utc'])
        self.assertEqual(current['graph_changes'],{'unavailable':'too_much_graph_history'})
        self.assertEqual(current['recall_observations']['online']['useful_feedback_rate']['value'],1)
