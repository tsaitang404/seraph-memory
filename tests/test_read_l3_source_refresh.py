"""Standalone L3 refresh equals independent full native eligibility."""
from unittest.mock import patch
import unittest
import test_read_l3_source_impact as fixtures
from seraph_platform.read_l3_source_refresh import L3SourceRefresh
from seraph_platform.retrieval import Retrieval,results_digest
from seraph_platform.core import PlatformError

class L3SourceRefreshTests(unittest.TestCase):
    def setUp(self):
        self.f=fixtures.L3SourceImpactTests();self.f.setUp();self.addCleanup(self.f.doCleanups)
        self.fixture=self.f.f;self.reader=self.f.reader;self.api=Retrieval(self.reader,grouped_structural=True)
    def capture(self,**kwargs):
        with self.reader.transaction(read_only=True):
            return L3SourceRefresh.capture(self.api,self.fixture.agent,self.fixture.scope,query='memory',**kwargs)
    def assert_full(self,state):
        self.assertIsNotNone(state)
        expected=self.api._eligible(self.fixture.agent,self.fixture.scope,'L3',None,['memory'])
        expected.sort(key=lambda r:(-r['score'],r['assertion_id']))
        self.assertEqual(state.projection.page(0,100),expected)
        self.assertEqual(state.projection.result_hash,results_digest(expected))

    def test_unaccepted_challenger_update_refreshes_other_accepted_reports(self):
        old=self.capture();self.assertIsNotNone(old);self.f.advance()
        with self.reader.transaction(read_only=True):
            with patch.object(self.api,'_eligible',wraps=self.api._eligible) as scan:
                state=old.refresh(self.fixture.agent)
            self.assert_full(state)
            ids=scan.call_args.kwargs['_assertion_ids']
            self.assertIs(scan.call_args.kwargs['_grouped'],True)
            self.assertEqual(len(ids),4);self.assertNotIn(self.f.challenger['assertion_id'],ids)
        self.assertEqual(self.reader.db.total_changes,0)

    def test_direct_source_update_removes_old_accepted_row_and_keeps_hash(self):
        old=self.capture();f=self.fixture
        source=f.store.db.execute("SELECT id FROM sources WHERE system='test' AND external_id='1'").fetchone()[0]
        self.f.advance({'source_id':source})
        with self.reader.transaction(read_only=True):
            state=old.refresh(f.agent);self.assert_full(state)
            self.assertEqual(state.projection.record_count,3)

    def test_unproven_mutation_or_changed_options_fall_back(self):
        old=self.capture();self.api.grouped_structural=False
        with self.reader.transaction(read_only=True):self.assertIsNone(old.refresh(self.fixture.agent))
        self.api.grouped_structural=True
        self.fixture.store.db.execute('UPDATE scopes SET name=? WHERE id=?',('changed',self.fixture.scope))
        with self.reader.transaction(read_only=True):self.assertIsNone(old.refresh(self.fixture.agent))

    def test_revoked_access_rejects_and_tiny_budget_does_not_publish(self):
        self.assertIsNone(self.capture(max_bytes=512))
        old=self.capture();f=self.fixture;f.store.set_grants(f.admin,f.agent.principal_id,f.scope,[])
        with self.reader.transaction(read_only=True),self.assertRaises(PlatformError):old.refresh(f.agent)

    def test_no_change_and_repeated_refresh_match_full_native(self):
        state=self.capture()
        with self.reader.transaction(read_only=True):state=state.refresh(self.fixture.agent);self.assert_full(state)
        self.f.advance()
        with self.reader.transaction(read_only=True):state=state.refresh(self.fixture.agent);self.assert_full(state)
        with self.reader.transaction(read_only=True):state=state.refresh(self.fixture.agent);self.assert_full(state)

    def test_expired_original_interval_requires_full_rebuild(self):
        from datetime import datetime,timezone
        f=self.fixture;stamp=datetime.fromtimestamp(1800000001.,timezone.utc).isoformat()
        fact,_=f.add('memory expiring',valid_until=stamp)
        f.store.accept(f.admin,f.scope,fact['assertion_id'],assertion_revision=1,expected_assertion_revision=1,expected_acceptance_revision=0,reason='Synthetic',operation_id='l3-refresh-timed')
        old=self.capture();self.assertIsNotNone(old)
        self.reader.clock=lambda:1800000001.
        with self.reader.transaction(read_only=True):self.assertIsNone(old.refresh(f.agent))

    def test_newly_eligible_accepted_record_is_inserted_from_missing_old_result(self):
        import json
        from seraph_platform.core import digest
        from seraph_platform.cache_lineage import SYSTEM
        f=self.fixture
        child=f.store.db.execute("SELECT id FROM sources WHERE system='test' AND external_id='1'").fetchone()[0]
        parent=f.store.db.execute("SELECT id FROM sources WHERE system='test' AND external_id='2'").fetchone()[0]
        third=f.store.db.execute("SELECT id FROM sources WHERE system='test' AND external_id='3'").fetchone()[0]
        def restore(target,revision):
            f.store.record_source(f.admin,f.scope,system=SYSTEM,external_id=digest([child,1]),content=json.dumps({'parent_source_id':target,'parent_source_revision':1,'kind':'original'}),expected_revision=revision,operation_id='l3-refresh-restore-'+str(revision))
        restore(parent,0)
        self.f.advance({'source_id':parent})
        old=self.capture();self.assertEqual(old.projection.record_count,2)
        restore(third,1)
        with self.reader.transaction(read_only=True):
            state=old.refresh(f.agent);self.assert_full(state)
            self.assertEqual(state.projection.record_count,3)

    def test_original_query_binding_cannot_be_replaced(self):
        from dataclasses import replace
        old=self.capture()
        with self.reader.transaction(read_only=True):
            self.assertIsNone(replace(old,terms=('different',)).refresh(self.fixture.agent))
            self.assertIsNone(replace(old,min_confidence=.9).refresh(self.fixture.agent))
            self.assertIsNone(replace(old,max_bytes=512).refresh(self.fixture.agent))

    def test_grouped_selected_clock_rollback_does_not_publish(self):
        old=self.capture();self.f.advance()
        # Preflight, selected root, then a structural child's independent clock.
        ticks=iter((1800000002.,1800000002.,1800000000.))
        self.reader.clock=lambda:next(ticks,1800000002.)
        with self.reader.transaction(read_only=True):
            self.assertIsNone(old.refresh(self.fixture.agent))

    def test_ungrouped_option_remains_a_native_selected_scan(self):
        self.api.grouped_structural=False;old=self.capture();self.f.advance()
        with self.reader.transaction(read_only=True):
            with patch.object(self.api,'_eligible',wraps=self.api._eligible) as scan:state=old.refresh(self.fixture.agent)
            self.assertIs(scan.call_args.kwargs['_grouped'],False)
            self.assert_full(state)
