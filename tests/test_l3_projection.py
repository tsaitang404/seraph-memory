"""L3 result reuse requires fresh authorization, DB observation and all times."""
from datetime import datetime,timezone
from unittest.mock import patch
import unittest
from seraph_platform.core import PlatformError
from seraph_platform.retrieval import Retrieval
import test_grouped_structural as grouped_fixtures

class L3ProjectionTests(unittest.TestCase):
    search=grouped_fixtures.GroupedStructuralTests.search
    def setUp(self):
        grouped_fixtures.GroupedStructuralTests.setUp(self)
        self.fast=Retrieval(self.reader,grouped_structural=True,l3_projection=True)
        self.reference=Retrieval(self.reader)

    def test_warm_pages_match_without_recomputing_and_mutations_are_isolated(self):
        with patch.object(self.fast,'_eligible',wraps=self.fast._eligible) as scan:
            first=self.search(self.fast,limit=1);calls=scan.call_count
            self.assertGreater(calls,0)
            original=self.search(self.reference,limit=1)
            first['items'][0]['body']['text']='caller edit'
            warm=self.search(self.fast,limit=1);self.assertEqual(warm,original)
            cursor=warm['next_cursor']
            while cursor:
                page=self.search(self.fast,limit=1,cursor=cursor)
                self.assertEqual(page,self.search(self.reference,limit=1,cursor=cursor));cursor=page['next_cursor']
            self.assertEqual(scan.call_count,calls)
        self.assertGreater(self.fast._l3_projection.statistics()['hits'],0)
        self.assertEqual(self.reader.db.total_changes,0)

    def test_unaccepted_future_challenger_invalidates_at_exact_boundary(self):
        f=self.f;stamp=datetime.fromtimestamp(1800000001.,timezone.utc).isoformat()
        f.add('future challenger',subject_id=self.host,predicate='value',object_value={'type':'number','value':0},polarity='negative',valid_from=stamp)
        before=self.search(self.fast);self.assertFalse(any(row.get('requires_conflict_review') for row in before['items']))
        self.reader.clock=lambda:1800000001.
        after=self.search(self.fast);self.assertEqual(after,self.search(self.reference))
        self.assertTrue(any(row.get('requires_conflict_review') for row in after['items']))
        self.assertGreater(self.fast._l3_projection.statistics()['time_invalidations'],0)

    def test_revocation_without_outbox_is_checked_before_lookup(self):
        self.search(self.fast)
        f=self.f;before=f.store.db.execute('SELECT COUNT(*) FROM outbox').fetchone()[0]
        f.store.set_grants(f.admin,f.agent.principal_id,f.scope,[])
        self.assertEqual(f.store.db.execute('SELECT COUNT(*) FROM outbox').fetchone()[0],before)
        with patch.object(self.fast._l3_projection,'get',wraps=self.fast._l3_projection.get) as lookup:
            with self.assertRaises(PlatformError):self.search(self.fast)
            self.assertEqual(lookup.call_count,0)

    def test_source_commit_invalidates_old_results_and_cursor(self):
        first=self.search(self.fast,limit=1);f=self.f
        f.store.record_source(f.admin,f.scope,system='test',external_id='1',content='source changed',expected_revision=1,operation_id='l3-projection-source')
        actual=self.search(self.fast,limit=1);self.assertEqual(actual,self.search(self.reference,limit=1))
        self.assertEqual(actual['total'],3)
        with self.assertRaises(PlatformError) as error:self.search(self.fast,limit=1,cursor=first['next_cursor'])
        self.assertEqual(error.exception.code,'CURSOR_STALE')

    def test_rollback_invalidates_untimed_projection(self):
        self.search(self.fast);self.reader.clock=lambda:1799999999.
        self.assertEqual(self.search(self.fast),self.search(self.reference))
        self.assertGreater(self.fast._l3_projection.statistics()['time_invalidations'],0)

    def test_constructor_rejects_writer_and_nonboolean(self):
        with self.assertRaises(ValueError):Retrieval(self.f.store,l3_projection=True)
        with self.assertRaises(ValueError):Retrieval(self.reader,l3_projection=1)
        with self.assertRaises(ValueError):Retrieval(self.reader,l3_projection=True,candidate_index=object())

    def test_crossing_during_build_does_not_publish_projection(self):
        from seraph_platform.read_temporal_span import ReadTemporalSpan
        with patch.object(ReadTemporalSpan,'stable_interval',return_value=None):
            self.assertEqual(self.search(self.fast),self.search(self.reference))
        self.assertEqual(self.fast._l3_projection.statistics()['entries'],0)
        self.search(self.fast)
        self.assertEqual(self.fast._l3_projection.statistics()['entries'],1)

    def test_decode_failure_falls_back_to_complete_native_read(self):
        from seraph_platform.retrieval_projection import _Projection,ProjectionUnavailable
        expected=self.search(self.reference);self.search(self.fast)
        with patch.object(_Projection,'page',side_effect=ProjectionUnavailable('synthetic')):
            self.assertEqual(self.search(self.fast),expected)
        self.assertEqual(self.fast._l3_projection.statistics()['decode_failures'],1)

    def test_principal_and_query_do_not_share_an_entry(self):
        from seraph_platform import Session
        f=self.f;self.search(self.fast)
        other=Session(f.store.provision_principal(f.admin,'Other reader'))
        f.store.set_grants(f.admin,other.principal_id,f.scope,['read'])
        # Rebuild after the principal creation commit, then exercise identity
        # isolation with no intervening database change.
        self.search(self.fast)
        with patch.object(self.fast,'_eligible',wraps=self.fast._eligible) as scan:
            self.fast.search(other,f.scope,query='memory',layer='L3')
            self.assertGreater(scan.call_count,0)
        self.assertEqual(self.fast.search(other,f.scope,query='not-present',layer='L3')['total'],0)

    def test_oversized_projection_returns_complete_native_result(self):
        from seraph_platform.retrieval_projection import L2ResultProjections
        self.fast._l3_projection=L2ResultProjections(max_bytes=512)
        expected=self.search(self.reference)
        self.assertEqual(self.search(self.fast),expected)
        stats=self.fast._l3_projection.statistics()
        self.assertEqual(stats['entries'],0);self.assertGreater(stats['oversized'],0)
        self.assertLessEqual(stats['accounted_bytes'],stats['max_bytes'])

    def test_managed_promotion_rollback_does_not_publish_projection(self):
        from test_promotion import PromotionTests
        f=PromotionTests();f.setUp();self.addCleanup(f.doCleanups);f.ready()
        reader=f.store.open_reader();self.addCleanup(reader.close)
        # Cache lookup, outer eligibility, then the independent promotion clock.
        ticks=iter((1800000002.,1800000002.,1800000000.))
        reader.clock=lambda:next(ticks,1800000002.)
        api=Retrieval(reader,grouped_structural=True,l3_projection=True)
        result=api.search(f.agent,f.scope,query='Service',layer='L3')
        self.assertEqual(result['total'],1)
        self.assertEqual(api._l3_projection.statistics()['entries'],0)
        self.assertEqual(result,Retrieval(reader).search(f.agent,f.scope,query='Service',layer='L3'))
