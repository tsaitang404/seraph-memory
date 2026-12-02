"""Opt-in search integration uses the same public results/cursors and gates."""
from dataclasses import replace
from datetime import datetime,timezone
from unittest.mock import patch
import unittest
import test_retrieval as fixtures
from seraph_platform import Session,PlatformError
from seraph_platform.retrieval import Retrieval
from seraph_platform.read_l2_refresh_slot import SourceRefreshSlot,retained_bytes


class SourceRefreshSearchTests(unittest.TestCase):
    def setUp(self):
        self.f=fixtures.RetrievalTests();self.f.setUp();self.addCleanup(self.f.doCleanups)
        self.first,_=self.f.add('memory alpha');self.f.add('memory beta')
        self.reader=self.f.store.open_reader();self.addCleanup(self.reader.close)
        self.now=[1800000000.0];self.reader.clock=lambda:self.now[0]
        self.api=Retrieval(self.reader,source_refresh=True);self.reference=Retrieval(self.reader)

    def read(self,api=None,session=None,**kwargs):
        return (api or self.api).search(session or self.f.agent,self.f.scope,query=kwargs.pop('query','memory'),**kwargs)

    def advance(self):
        f=self.f;f.store.record_source(f.admin,f.scope,system='test',external_id='1',content='Changed source',expected_revision=1,operation_id='changed')

    def test_cold_warm_cursor_pages_and_source_refresh_match_canonical(self):
        with patch.object(self.api,'_eligible',wraps=self.api._eligible) as scan:
            first=self.read(limit=1);self.assertEqual(first,self.read(self.reference,limit=1))
            self.assertEqual(self.read(limit=1),first)
            self.assertEqual(self.read(limit=1,cursor=first['next_cursor']),self.read(self.reference,limit=1,cursor=first['next_cursor']))
            self.assertEqual(scan.call_count,1)
            self.advance();current=self.read(limit=1);self.assertEqual(current,self.read(self.reference,limit=1))
            self.assertEqual(scan.call_count,2);self.assertEqual(scan.call_args.kwargs['_assertion_ids'],(self.first['assertion_id'],))
        with self.assertRaises(PlatformError) as error:self.read(limit=1,cursor=first['next_cursor'])
        self.assertEqual(error.exception.code,'CURSOR_STALE')
        stats=self.api._source_refresh.statistics();self.assertEqual(stats['refreshes'],1);self.assertEqual(stats['entries'],1)
        self.assertLessEqual(stats['accounted_bytes'],stats['max_bytes']);self.assertEqual(self.reader.db.total_changes,0)

    def test_mixed_mutation_full_recapture_and_query_principal_separation(self):
        self.read();f=self.f;self.advance();f.store.db.execute('UPDATE scopes SET name=? WHERE id=?',('Renamed',f.scope))
        self.assertEqual(self.read(),self.read(self.reference));self.assertEqual(self.api._source_refresh.statistics()['captures'],2)
        other=Session(f.store.provision_principal(f.admin,'Other'))
        f.store.set_grants(f.admin,other.principal_id,f.scope,['read'])
        self.assertEqual(self.read(session=other),self.read(self.reference,session=other))
        self.assertEqual(self.read(query='beta'),self.read(self.reference,query='beta'))
        self.assertEqual(self.api._source_refresh.statistics()['entries'],1)

    def test_temporal_boundary_same_database_stales_cursor_and_recaptures(self):
        boundary=datetime.fromtimestamp(self.now[0]+1,timezone.utc).isoformat();self.f.add('memory scheduled',valid_from=boundary)
        first=self.read(limit=1);self.assertEqual(first['total'],2);self.now[0]+=1
        with self.assertRaises(PlatformError) as error:self.read(limit=1,cursor=first['next_cursor'])
        self.assertEqual(error.exception.code,'CURSOR_STALE')
        self.assertEqual(self.read(limit=1),self.read(self.reference,limit=1));self.assertEqual(self.read()['total'],3)

    def test_aggregate_budget_declines_retention_without_second_full_scan(self):
        self.api._source_refresh=SourceRefreshSlot(max_bytes=512)
        with patch.object(self.api,'_eligible',wraps=self.api._eligible) as scan:
            self.assertEqual(self.read(),self.read(self.reference));self.assertEqual(scan.call_count,1)
        stats=self.api._source_refresh.statistics();self.assertEqual(stats['entries'],0);self.assertEqual(stats['accounted_bytes'],0);self.assertEqual(stats['oversized'],1)

    def test_corrupt_cached_page_discards_state_and_returns_native_full_result(self):
        self.read();slot=self.api._source_refresh;state=slot._state
        bad=replace(state.projection,batches=(b'invalid',*state.projection.batches[1:]))
        slot._state=replace(state,projection=bad)
        self.assertEqual(self.read(),self.read(self.reference));self.assertEqual(slot.statistics()['entries'],0)

    def test_authorization_before_cache_access_and_layer_three_bypass(self):
        self.read();f=self.f
        with patch.object(self.api,'_eligible',wraps=self.api._eligible) as scan:
            self.assertEqual(self.read(layer='L3'),self.read(self.reference,layer='L3'));self.assertEqual(scan.call_args.args[2],'L3')
        f.store.set_grants(f.admin,f.agent.principal_id,f.scope,[])
        with patch.object(self.api._source_refresh,'get',side_effect=AssertionError('No cache access before authorization')):
            with self.assertRaises(PlatformError):self.read()

    def test_retained_accounting_counts_shared_facts_once_and_rejects_unknowns(self):
        self.read();state=self.api._source_refresh._state
        cost=retained_bytes(state);without=retained_bytes(replace(state,block_proofs=None))
        self.assertIsNotNone(cost);self.assertGreater(cost,without)
        self.assertIsNone(retained_bytes(replace(state,terms=['unknown mutable list'])))
        self.assertIsNone(retained_bytes(state,max_objects=1))
        with self.assertRaises(ValueError):retained_bytes(state,max_objects=True)

    def test_opt_in_is_native_exclusive_and_default_is_unchanged(self):
        self.assertIsNone(Retrieval(self.reader)._source_refresh)
        for store,kwargs in ((self.f.store,{}),(self.reader,{'result_projection':True}),(self.reader,{'candidate_index':object()})):
            with self.assertRaises(ValueError):Retrieval(store,source_refresh=True,**kwargs)
        with self.assertRaises(ValueError):SourceRefreshSlot(max_bytes=True)

    def test_same_principal_different_scope_evicts_without_cross_scope_records(self):
        self.read();f=self.f;scope=f.store.create_scope(f.admin,'Other scope')
        f.store.set_grants(f.admin,f.agent.principal_id,scope,['read'])
        source=f.store.record_source(f.admin,scope,system='test',external_id='private',content='memory other scope',operation_id='other-source')
        item=f.store.create_assertion(f.admin,scope,body={'text':'memory other scope'},source_id=source['source_id'],source_revision=1,operation_id='other-fact')
        result=self.api.search(f.agent,scope,query='memory')
        self.assertEqual(result,self.reference.search(f.agent,scope,query='memory'))
        self.assertEqual([row['assertion_id'] for row in result['items']],[item['assertion_id']])
        self.assertEqual(self.api._source_refresh.statistics()['entries'],1)
        self.assertEqual(self.read(),self.read(self.reference))
