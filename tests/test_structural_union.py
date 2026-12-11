"""Union domination may skip only successful versions in one native snapshot."""
from contextlib import nullcontext
from datetime import datetime,timezone
from unittest.mock import patch
import unittest
import test_retrieval as fixtures
from seraph_platform.core import _authority
from seraph_platform.promotion_conflicts import PromotionConflicts,_StructuralUnion
from seraph_platform.privacy import credential_like_json
from seraph_platform.retrieval import Retrieval

class StructuralUnionTests(unittest.TestCase):
    def setUp(self):
        self.f=fixtures.RetrievalTests();self.f.setUp();self.addCleanup(self.f.doCleanups);f=self.f
        self.host=f.store.create_entity(f.admin,f.scope,namespace='union',external_key='host',type_key='host',name='Host',operation_id='union-host')['entity_id']
        self.other_host=f.store.create_entity(f.admin,f.scope,namespace='union',external_key='other',type_key='host',name='Other',operation_id='union-other')['entity_id']
        self.facts=[]
        for i in range(6):self.add(i)
        self.reader=f.store.open_reader();self.addCleanup(self.reader.close)

    def add(self,i):
        f=self.f;fact,source=f.add('memory '+str(i),subject_id=self.host,predicate='value',object_value={'type':'number','value':i},polarity='positive')
        f.store.accept(f.admin,f.scope,fact['assertion_id'],assertion_revision=1,expected_assertion_revision=1,expected_acceptance_revision=0,reason='Synthetic',operation_id='union-accept-'+str(i))
        self.facts.append((fact,source));return fact,source

    def check(self,enabled,record=None,store=None):
        f=self.f;store=store or self.reader
        if record is None:record=store.get_assertion(f.agent,f.scope,self.facts[0][0]['assertion_id'])
        return PromotionConflicts(store,native_union=enabled).check(f.agent,f.scope,record)

    def test_same_revision_complete_report_and_privacy_work_reduction(self):
        f=self.f;counts={};reports={}
        with self.reader.transaction(read_only=True):
            record=self.reader.get_assertion(f.agent,f.scope,self.facts[0][0]['assertion_id'])
            for enabled in (False,True):
                with patch('seraph_platform.retrieval.credential_like_json',wraps=credential_like_json) as gate:
                    reports[enabled]=self.check(enabled,record);counts[enabled]=gate.call_count
        self.assertEqual(reports[True],reports[False]);self.assertEqual(reports[True]['checked_counterparts'],5)
        self.assertEqual(counts,{False:10,True:5});self.assertEqual(self.reader.db.total_changes,0)

    def test_historical_accepted_version_is_not_removed_by_current_id(self):
        from seraph_platform.predicate_policy import PredicatePolicy
        f=self.f;fact,source=self.facts[1]
        PredicatePolicy(f.store).configure(f.admin,f.scope,values={'predicates':{'value':'single'}},expected_revision=0,reason='Synthetic',operation_id='union-single')
        f.store.revise_assertion(f.admin,f.scope,fact['assertion_id'],body={'text':'memory changed','subject_id':self.host,'predicate':'value','object_value':{'type':'number','value':0},'polarity':'negative'},source_id=source['source_id'],source_revision=1,expected_revision=1,reason='Synthetic',operation_id='union-revise')
        with self.reader.transaction(read_only=True):
            actual=self.check(True);self.assertEqual(actual,self.check(False))
        versions={(v['assertion_id'],v['assertion_revision']) for v in actual['conflicts']}
        self.assertIn((fact['assertion_id'],1),versions);self.assertIn((fact['assertion_id'],2),versions)
        self.assertEqual(actual['checked_counterparts'],6)

    def test_future_and_expired_between_layers_keep_exact_union(self):
        f=self.f;fact,source=self.facts[1];start=1800000000.0
        stamp=lambda value:datetime.fromtimestamp(value,timezone.utc).isoformat()
        for number,mode in enumerate(('future','expiry','rollback','revival')):
            body={'text':'memory timed '+mode,'subject_id':self.host,'predicate':'value','object_value':{'type':'number','value':1},'polarity':'positive'}
            body['valid_from' if mode in ('future','rollback') else 'valid_until']=stamp(start+.5)
            # Keep each pair's current and accepted revision equal.
            revision=number+2
            f.store.revise_assertion(f.admin,f.scope,fact['assertion_id'],body=body,source_id=source['source_id'],source_revision=1,expected_revision=revision-1,reason='Synthetic',operation_id='union-'+mode)
            f.store.accept(f.admin,f.scope,fact['assertion_id'],assertion_revision=revision,expected_assertion_revision=revision,expected_acceptance_revision=revision-1,reason='Synthetic',operation_id='union-accept-'+mode)
            reports=[]
            for enabled in (False,True):
                sequence=(start+1,start) if mode in ('rollback','revival') else (start,start+1)
                ticks=iter(sequence);self.reader.clock=lambda:next(ticks,sequence[-1])
                with self.reader.transaction(read_only=True):reports.append(self.check(enabled))
            self.assertEqual(reports[0],reports[1]);self.assertEqual(reports[1]['checked_counterparts'],5)

    def test_writer_and_unmanaged_reads_keep_original_processing(self):
        f=self.f
        for managed in (False,True):
            counts=[]
            for enabled in (False,True):
                with f.store.transaction(read_only=True) if managed else nullcontext():
                    record=f.store.get_assertion(f.agent,f.scope,self.facts[0][0]['assertion_id'])
                    with patch('seraph_platform.retrieval.credential_like_json',wraps=credential_like_json) as gate:self.check(enabled,record,store=f.store)
                    counts.append(gate.call_count)
            self.assertEqual(counts,[10,10])
        with self.assertRaises(ValueError):PromotionConflicts(self.reader,native_union=1)

    def test_scope_principal_ceiling_and_transaction_boundaries(self):
        f=self.f;key=(self.facts[1][0]['assertion_id'],1)
        with self.reader.transaction(read_only=True):
            seen=_StructuralUnion(self.reader,f.agent,f.scope);seen.retain({key:None})
            self.assertTrue(seen.contains(self.reader,f.agent,f.scope,key))
            self.assertFalse(seen.contains(f.store,f.agent,f.scope,key));self.assertFalse(seen.contains(self.reader,f.admin,f.scope,key))
            self.assertFalse(seen.contains(self.reader,f.agent,'other',key))
            import threading
            observed=[];thread=threading.Thread(target=lambda:observed.append(seen.contains(self.reader,f.agent,f.scope,key)))
            thread.start();thread.join(2)
            self.assertFalse(thread.is_alive());self.assertEqual(observed,[False])
            token=_authority.set((frozenset(),frozenset()))
            try:self.assertFalse(seen.contains(self.reader,f.agent,f.scope,key))
            finally:_authority.reset(token)
        with self.reader.transaction(read_only=True):self.assertFalse(seen.contains(self.reader,f.agent,f.scope,key))

    def test_raw_budget_counts_versions_that_will_be_skipped(self):
        f=self.f
        for i in range(6,501):self.add(i)
        for i,(fact,source) in enumerate(self.facts[-2:]):
            f.store.revise_assertion(f.admin,f.scope,fact['assertion_id'],body={'text':'moved '+str(i),'subject_id':self.other_host,'predicate':'value','object_value':{'type':'number','value':900+i}},source_id=source['source_id'],source_revision=1,expected_revision=1,reason='Synthetic',operation_id='union-move-'+str(i))
        with self.reader.transaction(read_only=True):
            actual=self.check(True);self.assertEqual(actual,self.check(False))
        self.assertFalse(actual['complete']);self.assertEqual(actual['blocker'],'PROMOTION_CONFLICT_SCAN_LIMIT')

    def test_unmanaged_native_reader_does_not_reuse_versions(self):
        f=self.f;record=f.store.get_assertion(f.agent,f.scope,self.facts[0][0]['assertion_id']);counts=[]
        for enabled in (False,True):
            with patch('seraph_platform.retrieval.credential_like_json',wraps=credential_like_json) as gate:self.check(enabled,record)
            counts.append(gate.call_count)
        self.assertEqual(counts,[10,10])

    def test_default_native_search_matches_writer_reference_on_every_page(self):
        f=self.f;expected=[];cursor=None
        while True:
            result=Retrieval(f.store).search(f.agent,f.scope,query='memory',layer='L3',limit=2,cursor=cursor)
            expected.append(result);cursor=result['next_cursor']
            if cursor is None:break
        actual=[];cursor=None
        while True:
            result=Retrieval(self.reader).search(f.agent,f.scope,query='memory',layer='L3',limit=2,cursor=cursor)
            actual.append(result);cursor=result['next_cursor']
            if cursor is None:break
        self.assertEqual(actual,expected);self.assertEqual(self.reader.db.total_changes,0)

    def test_native_managed_promotion_recall_keeps_reference_result(self):
        import test_promotion as promotion_fixtures
        f=promotion_fixtures.PromotionTests();f.setUp();self.addCleanup(f.doCleanups);f.ready()
        other=f.store.create_assertion(f.admin,f.scope,body={**f.body,'text':'Independent counterpart','predicate':'observed_other'},source_id=f.a['source_id'],source_revision=1,operation_id='union-managed-other')
        f.store.accept(f.admin,f.scope,other['assertion_id'],assertion_revision=1,expected_assertion_revision=1,expected_acceptance_revision=0,reason='Synthetic',operation_id='union-managed-accept')
        reader=f.store.open_reader();self.addCleanup(reader.close)
        expected=Retrieval(f.store).search(f.agent,f.scope,query='runs',layer='L3')
        native=_StructuralUnion.contains;hits=[]
        def observed(owner,*args):
            result=native(owner,*args);hits.append(result);return result
        with patch.object(_StructuralUnion,'contains',observed):actual=Retrieval(reader).search(f.agent,f.scope,query='runs',layer='L3')
        self.assertEqual(actual,expected);self.assertEqual(actual['total'],1);self.assertTrue(any(hits))

    def test_real_authenticated_http_uses_native_union_without_contract_change(self):
        import hashlib,secrets,threading
        from seraph_platform.service import ToolService,Credential,local_server
        from seraph_platform.client import PlatformClient
        f=self.f;token=secrets.token_urlsafe(32)
        service=ToolService(f.store,[Credential(hashlib.sha256(token.encode()).hexdigest(),f.agent.principal_id,frozenset({f.scope}),f.store.clock()+300,frozenset({'read'}))],read_connections=1)
        server=local_server(service);thread=threading.Thread(target=server.serve_forever,kwargs={'poll_interval':.01},daemon=True);thread.start()
        native=_StructuralUnion.contains;hits=[]
        def observed(owner,*args):
            result=native(owner,*args);hits.append(result);return result
        try:
            client=PlatformClient('http://127.0.0.1:'+str(server.server_port),f.scope,'secret://synthetic',lambda _:token)
            with patch.object(_StructuralUnion,'contains',observed):actual=client.call('memory_search',{'query':'memory','layer':'L3'})
            self.assertEqual(actual,Retrieval(f.store).search(f.agent,f.scope,query='memory',layer='L3'))
            self.assertTrue(any(hits));self.assertEqual(actual['total'],6)
        finally:server.shutdown();thread.join();server.server_close()
