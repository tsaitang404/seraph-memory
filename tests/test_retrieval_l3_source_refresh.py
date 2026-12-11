"""Integrated optional L3 slot retains full response and aggregate bounds."""
from unittest.mock import patch
from datetime import datetime,timezone
import unittest
import test_l3_projection as fixtures
from seraph_platform.retrieval import Retrieval
from seraph_platform.core import PlatformError
from seraph_platform.read_l3_refresh_slot import L3RefreshSlot
from seraph_platform.read_l2_refresh_slot import retained_bytes

class RetrievalL3RefreshTests(unittest.TestCase):
    search=fixtures.L3ProjectionTests.search
    def setUp(self):
        fixtures.L3ProjectionTests.setUp(self)
        self.fast=Retrieval(self.reader,grouped_structural=True,l3_source_refresh=True)

    def test_capture_hit_source_refresh_and_old_cursor_match_full_response(self):
        first=self.search(self.fast,limit=1);self.assertEqual(first,self.search(self.reference,limit=1))
        with patch.object(self.fast,'_eligible',wraps=self.fast._eligible) as scan:
            self.assertEqual(self.search(self.fast,limit=1),first);self.assertEqual(scan.call_count,0)
        f=self.f
        f.store.record_source(f.admin,f.scope,system='test',external_id='1',content='changed',expected_revision=1,operation_id='l3-slot-source')
        actual=self.search(self.fast,limit=1);self.assertEqual(actual,self.search(self.reference,limit=1));self.assertEqual(actual['total'],3)
        with self.assertRaises(PlatformError) as error:self.search(self.fast,limit=1,cursor=first['next_cursor'])
        self.assertEqual(error.exception.code,'CURSOR_STALE')
        stats=self.fast._l3_source_refresh.statistics()
        self.assertEqual(stats['captures'],1);self.assertEqual(stats['refreshes'],1);self.assertEqual(stats['hits'],1)
        self.assertGreater(retained_bytes(self.fast._l3_source_refresh._state),0)
        self.assertLessEqual(stats['accounted_bytes'],stats['max_bytes'])
        self.assertEqual(self.reader.db.total_changes,0)

    def test_aggregate_budget_declines_retention_without_losing_result(self):
        self.fast._l3_source_refresh=L3RefreshSlot(max_bytes=512)
        self.assertEqual(self.search(self.fast),self.search(self.reference))
        stats=self.fast._l3_source_refresh.statistics()
        self.assertEqual(stats['entries'],0);self.assertEqual(stats['oversized'],1)

    def test_unknown_mutation_and_expired_window_recapture(self):
        f=self.f;stamp=datetime.fromtimestamp(1800000001.,timezone.utc).isoformat()
        fact,_=f.add('memory timed',valid_until=stamp)
        f.store.accept(f.admin,f.scope,fact['assertion_id'],assertion_revision=1,expected_assertion_revision=1,expected_acceptance_revision=0,reason='Synthetic',operation_id='l3-slot-accept')
        self.search(self.fast)
        self.reader.clock=lambda:1800000001.
        self.assertEqual(self.search(self.fast),self.search(self.reference))
        f.store.db.execute('UPDATE scopes SET name=? WHERE id=?',('changed',f.scope))
        self.assertEqual(self.search(self.fast),self.search(self.reference))
        self.assertEqual(self.fast._l3_source_refresh.statistics()['captures'],3)

    def test_revocation_precedes_slot_and_options_are_exclusive(self):
        self.search(self.fast);f=self.f;f.store.set_grants(f.admin,f.agent.principal_id,f.scope,[])
        with patch.object(self.fast._l3_source_refresh,'get',wraps=self.fast._l3_source_refresh.get) as get:
            with self.assertRaises(PlatformError):self.search(self.fast)
            self.assertEqual(get.call_count,0)
        with self.assertRaises(ValueError):Retrieval(self.reader,l3_source_refresh=True,l3_projection=True)
        with self.assertRaises(ValueError):Retrieval(self.reader,l3_source_refresh=1)
        with self.assertRaises(ValueError):Retrieval(f.store,l3_source_refresh=True)

    def test_decode_failure_discards_state_and_returns_full_native_result(self):
        from seraph_platform.retrieval_projection import _Projection,ProjectionUnavailable
        expected=self.search(self.reference);self.search(self.fast)
        with patch.object(_Projection,'page',side_effect=ProjectionUnavailable('synthetic')):
            self.assertEqual(self.search(self.fast),expected)
        self.assertEqual(self.fast._l3_source_refresh.statistics()['entries'],0)

    def test_discard_removes_all_retained_state_and_query_change_captures(self):
        self.search(self.fast)
        other=self.fast.search(self.f.agent,self.f.scope,query='no-match',layer='L3')
        self.assertEqual(other['total'],0)
        self.assertEqual(self.fast._l3_source_refresh.statistics()['captures'],2)
        self.fast._l3_source_refresh.discard()
        stats=self.fast._l3_source_refresh.statistics()
        self.assertEqual(stats['entries'],0);self.assertEqual(stats['accounted_bytes'],0)
