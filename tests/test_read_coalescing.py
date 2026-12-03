"""Real HTTP pending cohorts retain each caller's native authority and window."""
from concurrent.futures import ThreadPoolExecutor
from threading import Event,Lock,Thread
from unittest.mock import patch
import hashlib,secrets,time,unittest
import test_platform_service as fixtures
from seraph_platform import PlatformError
from seraph_platform.read_payload_index import ReadPayloadIndex
from seraph_platform.read_evidence_index import ReadEvidenceIndex
from seraph_platform.retrieval import Retrieval
from seraph_platform.service import Credential,ToolService,local_server


class CoalescedReadTests(unittest.TestCase):
    def setUp(self):
        h=self.h=fixtures.ServiceTests();h.setUp();self.addCleanup(h.doCleanups);h.stop()
        source=h.store.record_source(h.owner,h.scope,system='fixture',external_id='one',content='Synthetic source',operation_id='source')
        self.source=source
        h.store.create_assertion(h.owner,h.scope,body={'text':'Synthetic shared knowledge'},source_id=source['source_id'],source_revision=1,operation_id='claim')
        ReadPayloadIndex(h.store).rebuild();ReadEvidenceIndex(h.store).rebuild()
        credentials=h.service.credentials
        h.service=ToolService(h.store,credentials,read_connections=4,read_execution_slots=1,prepared_bodies=True,l2_source_refresh=True,coalesce_pending_reads=True)
        h.server=local_server(h.service);h.thread=Thread(target=h.server.serve_forever,kwargs={'poll_interval':.01},daemon=True);h.thread.start()
        self.pool=h.service.read_pool;self.groups=self.pool._coalescer.groups
        self.expected=Retrieval(h.store).search(h.agent,h.scope,query='Synthetic',layer='L2')

    def read(self,**args):return self.h.call('memory_search',query='Synthetic',layer='L2',**args)

    def wait_participants(self,count):
        deadline=time.monotonic()+3
        while self.groups.statistics()['participants']!=count:
            self.assertLess(time.monotonic(),deadline,'Synthetic cohort admission timed out');time.sleep(.001)

    def clean(self):
        self.assertEqual(self.groups.statistics()['participants'],0)
        self.assertEqual(self.groups.statistics()['retained_payload_bytes'],0)
        held=0
        while self.pool._slots.acquire(blocking=False):held+=1
        self.assertEqual(held,4)
        for _ in range(held):self.pool._slots.release()

    def cohort(self,count=3):
        # Caller must already hold pool.lease(), blocking native execution.
        executor=ThreadPoolExecutor(max_workers=count)
        self.addCleanup(executor.shutdown)
        futures=[executor.submit(self.read) for _ in range(count)]
        self.wait_participants(count)
        return executor,futures

    def test_waiting_identical_requests_share_one_native_snapshot_and_keep_admission_bound(self):
        h=self.h;native=ToolService.call;reads=[]
        def count(api,*args,**kwargs):
            if getattr(api.store,'_reader',False):reads.append(True)
            return native(api,*args,**kwargs)
        with patch.object(ToolService,'call',count):
            with self.pool.lease():
                executor,futures=self.cohort()
                self.assertEqual(self.groups.statistics()['open_groups'],1)
                self.assertEqual(self.read()[0],503)
            try:results=[f.result(4) for f in futures]
            finally:executor.shutdown()
        self.assertEqual(len(reads),1);self.assertTrue(all(r==results[0] for r in results));self.assertEqual(results[0][0],200)
        self.assertEqual(results[0][1]['result'],self.expected)
        self.assertEqual(results[0][1]['result']['total'],1);self.clean()

    def test_request_after_seal_and_source_commit_cannot_receive_earlier_snapshot(self):
        h=self.h;entered=Event();release=Event();native=Retrieval._eligible;calls=[0];lock=Lock()
        def pinned(api,*args,**kwargs):
            value=native(api,*args,**kwargs)
            if getattr(api.store,'_reader',False):
                with lock:calls[0]+=1;first=calls[0]==1
                if first:
                    entered.set()
                    if not release.wait(4):raise RuntimeError('Synthetic snapshot gate expired')
            return value
        with patch.object(Retrieval,'_eligible',pinned):
            with self.pool.lease():executor,futures=self.cohort()
            try:
                self.assertTrue(entered.wait(3))
                h.store.record_source(h.owner,h.scope,system='fixture',external_id='one',content='New source revision',expected_revision=1,operation_id='new-source')
                expected_latest=Retrieval(h.store).search(h.agent,h.scope,query='Synthetic',layer='L2')
                with ThreadPoolExecutor(max_workers=1) as later_executor:
                    later=later_executor.submit(self.read)
                    try:self.wait_participants(4);self.assertEqual(self.groups.statistics()['open_groups'],1)
                    finally:release.set()
                    earlier=[f.result(4) for f in futures];latest=later.result(4)
                self.assertTrue(all(r[0]==200 and r[1]['result']['total']==1 for r in earlier))
                self.assertTrue(all(r[1]['result']==self.expected for r in earlier))
                self.assertEqual(latest[0],200);self.assertEqual(latest[1]['result']['total'],0)
                self.assertEqual(latest[1]['result'],expected_latest)
            finally:release.set();executor.shutdown()
        self.clean()

    def test_each_queued_recipient_rechecks_revoked_grant(self):
        h=self.h
        with self.pool.lease():
            executor,futures=self.cohort()
            h.store.set_grants(h.owner,h.agent.principal_id,h.scope,[])
        try:results=[f.result(4) for f in futures]
        finally:executor.shutdown()
        self.assertTrue(all(r[0]==404 and r[1]['error']=='NOT_FOUND' for r in results));self.clean()

    def test_completed_shared_result_is_not_delivered_after_mid_read_revocation(self):
        h=self.h;entered=Event();release=Event();native=Retrieval._eligible
        def pinned(api,*args,**kwargs):
            result=native(api,*args,**kwargs)
            if getattr(api.store,'_reader',False):
                entered.set()
                if not release.wait(4):raise RuntimeError('Synthetic authorization gate expired')
            return result
        with patch.object(Retrieval,'_eligible',pinned):
            with self.pool.lease():executor,futures=self.cohort()
            try:
                self.assertTrue(entered.wait(3));h.store.set_grants(h.owner,h.agent.principal_id,h.scope,[]);release.set()
                results=[f.result(4) for f in futures]
            finally:release.set();executor.shutdown()
        self.assertTrue(all(r[0]==404 for r in results));self.clean()

    def test_credentials_expiring_during_native_read_are_rechecked_before_delivery(self):
        h=self.h;entered=Event();release=Event();native=Retrieval._eligible
        def pinned(api,*args,**kwargs):
            result=native(api,*args,**kwargs)
            if getattr(api.store,'_reader',False):
                entered.set()
                if not release.wait(4):raise RuntimeError('Synthetic expiry gate expired')
            return result
        with patch.object(Retrieval,'_eligible',pinned):
            with self.pool.lease():executor,futures=self.cohort()
            try:
                self.assertTrue(entered.wait(3));h.now+=4000;release.set()
                results=[f.result(4) for f in futures]
            finally:release.set();executor.shutdown()
        self.assertTrue(all(r[0]==401 for r in results));self.clean()

    def test_expired_or_removed_credentials_are_rechecked_for_all_members(self):
        h=self.h;credential=h.service.credentials[0]
        for mode in ('expired','removed','dynamic'):
            with self.subTest(mode=mode):
                h.service.credentials=(credential,);h.now=1800000000;active=[True]
                h.service.credential_lookup=lambda digest:credential if active[0] else None
                if mode=='dynamic':h.service.credentials=()
                with self.pool.lease():
                    executor,futures=self.cohort()
                    if mode=='expired':h.now+=4000
                    elif mode=='removed':h.service.credentials=();active[0]=False
                    else:active[0]=False
                try:results=[f.result(4) for f in futures]
                finally:executor.shutdown()
                self.assertTrue(all(r[0]==401 for r in results));self.clean()

    def test_different_credentials_never_join_even_for_same_principal_and_query(self):
        h=self.h;token=secrets.token_urlsafe(32);first=h.service.credentials[0]
        other=Credential(hashlib.sha256(token.encode()).hexdigest(),first.principal_id,first.scope_ids,first.expires_at)
        h.service.credentials+=(other,)
        payload={'name':'memory_search','arguments':{'scope_id':h.scope,'query':'Synthetic','layer':'L2'}}
        with ThreadPoolExecutor(max_workers=2) as executor:
            with self.pool.lease():
                a=executor.submit(self.read);b=executor.submit(h.request,payload,token=token)
                self.wait_participants(2);self.assertEqual(self.groups.statistics()['open_groups'],2)
            self.assertEqual(a.result(4),b.result(4))
        self.clean()

    def test_different_cursors_do_not_share_a_page_and_match_canonical_digests(self):
        h=self.h
        for n in range(2):
            h.store.create_assertion(h.owner,h.scope,body={'text':'Synthetic pagination '+str(n)},source_id=self.source['source_id'],source_revision=1,operation_id='page-'+str(n))
        ReadPayloadIndex(h.store).rebuild();ReadEvidenceIndex(h.store).rebuild()
        reference=Retrieval(h.store)
        first=reference.search(h.agent,h.scope,query='Synthetic',layer='L2',limit=1)
        second=reference.search(h.agent,h.scope,query='Synthetic',layer='L2',limit=1,cursor=first['next_cursor'])
        self.assertNotEqual(first['items'],second['items'])
        with ThreadPoolExecutor(max_workers=2) as executor:
            with self.pool.lease():
                a=executor.submit(self.read,limit=1);b=executor.submit(self.read,limit=1,cursor=first['next_cursor'])
                self.wait_participants(2);self.assertEqual(self.groups.statistics()['open_groups'],2)
            self.assertEqual(a.result(4),(200,{'result':first}))
            self.assertEqual(b.result(4),(200,{'result':second}))
        self.clean()

    def test_oversize_shared_buffer_falls_back_to_independent_native_reads(self):
        self.groups.max_result_bytes=256
        native=ToolService.call;reads=[]
        def count(api,*args,**kwargs):
            if getattr(api.store,'_reader',False):reads.append(True)
            return native(api,*args,**kwargs)
        with patch.object(ToolService,'call',count):
            with self.pool.lease():executor,futures=self.cohort()
            try:results=[f.result(4) for f in futures]
            finally:executor.shutdown()
        self.assertEqual(len(reads),3)
        self.assertTrue(all(r[0]==200 and r==results[0] for r in results));self.clean()

    def test_independent_fallback_does_not_reset_execution_wait_budget(self):
        self.groups.max_result_bytes=256;native=self.pool._call_native;budgets=[]
        def measured(*args,**kwargs):
            budgets.append(kwargs['_execution_timeout']);return native(*args,**kwargs)
        with patch('seraph_platform.read_coalescing.monotonic',return_value=100.0),patch('seraph_platform.read_request_batches.monotonic',return_value=101.0),patch.object(self.pool,'_call_native',side_effect=measured):
            with self.pool.lease():executor,futures=self.cohort()
            try:results=[f.result(4) for f in futures]
            finally:executor.shutdown()
        self.assertTrue(all(r[0]==200 for r in results));self.assertEqual(sorted(budgets),[4.0,4.0,5.0]);self.clean()

    def test_native_errors_are_not_replaced_by_empty_or_shared_success(self):
        native=Retrieval.search;reads=[]
        def failed(api,*args,**kwargs):
            if getattr(api.store,'_reader',False):
                reads.append(True);raise PlatformError('SYNTHETIC_READ_FAILURE','Synthetic private failure')
            return native(api,*args,**kwargs)
        with patch.object(Retrieval,'search',failed):
            with self.pool.lease():executor,futures=self.cohort()
            try:results=[f.result(4) for f in futures]
            finally:executor.shutdown()
        self.assertEqual(len(reads),3)
        self.assertTrue(all(r[1]=={'error':'SYNTHETIC_READ_FAILURE'} for r in results));self.clean()

    def test_producer_failure_before_seal_does_not_turn_waiters_into_empty_success(self):
        native=self.pool._call_native;release=Event()
        def failed(*args,**kwargs):
            if kwargs.get('_before_snapshot') is not None:
                if not release.wait(4):raise RuntimeError('Synthetic open failure gate expired')
                raise PlatformError('SYNTHETIC_OPEN_FAILURE','Synthetic private open failure')
            return native(*args,**kwargs)
        with patch.object(self.pool,'_call_native',side_effect=failed):
            with self.pool.lease():executor,futures=self.cohort()
            try:
                release.set();results=[f.result(4) for f in futures]
            finally:release.set();executor.shutdown()
        self.assertEqual(sorted(r[0] for r in results),[200,200,400])
        successes=[r for r in results if r[0]==200]
        self.assertTrue(all(r[1]['result']['total']==1 for r in successes));self.clean()

    def test_close_rejects_pending_participants_without_new_snapshot(self):
        with self.pool.lease():
            with patch.object(self.pool,'_new',wraps=self.pool._new) as opened:
                executor,futures=self.cohort();self.pool.close()
                opened.assert_not_called()
        try:results=[f.result(4) for f in futures]
        finally:executor.shutdown()
        self.assertTrue(all(r[0]==503 for r in results));self.clean()

    def test_recipient_start_timeout_releases_only_its_admission(self):
        from seraph_platform.read_request_batches import ReadParticipant
        with ThreadPoolExecutor(max_workers=1) as executor:
            with self.pool.lease():
                owner=executor.submit(self.read);self.wait_participants(1)
                with patch.object(ReadParticipant,'wait_started',return_value=False) as waiting:
                    self.assertEqual(self.read()[0],503)
                    self.assertEqual(self.read()[0],503)
                    self.assertEqual(waiting.call_count,2)
                self.assertEqual(self.groups.statistics()['participants'],1)
                self.assertEqual(self.groups.statistics()['open_groups'],1)
            self.assertEqual(owner.result(4),(200,{'result':self.expected}))
        self.clean()

    def test_effective_delegation_ceiling_is_part_of_the_group_key(self):
        from seraph_platform.core import request_authority
        from seraph_platform.read_coalescing import _key
        h=self.h;credential=h.service.credentials[0];args={'scope_id':h.scope,'query':'Synthetic'}
        base=_key(credential,'memory_search',args)
        with request_authority({h.scope},{'read'}):read_only=_key(credential,'memory_search',args)
        with request_authority({h.scope},{'read','write'}):wider=_key(credential,'memory_search',args)
        with request_authority({h.private},{'read'}):other_scope=_key(credential,'memory_search',args)
        self.assertNotEqual(base,read_only);self.assertNotEqual(read_only,wider)
        self.assertNotEqual(read_only,other_scope)
        self.assertIsNone(_key(credential,'memory_search',{'query':'x'*20000}))
        deep={};current=deep
        for _ in range(1200):current['next']={};current=current['next']
        self.assertIsNone(_key(credential,'memory_search',{'query':deep}))

    def test_mutating_python_arguments_cannot_redirect_delivery_authorization(self):
        h=self.h;entered=Event();release=Event();native=Retrieval._eligible
        original=h.service.credentials[0]
        h.service.credentials=(Credential(original.digest,original.principal_id,frozenset({h.scope,h.private}),original.expires_at),)
        arguments={'scope_id':h.scope,'query':'Synthetic','layer':'L2'}
        def pinned(api,*args,**kwargs):
            result=native(api,*args,**kwargs)
            if getattr(api.store,'_reader',False):
                entered.set()
                if not release.wait(4):raise RuntimeError('Synthetic mutable argument gate expired')
            return result
        with patch.object(Retrieval,'_eligible',pinned),ThreadPoolExecutor(max_workers=1) as executor:
            future=executor.submit(h.service.call,h.service.credentials[0],'memory_search',arguments)
            try:
                self.assertTrue(entered.wait(3))
                h.store.set_grants(h.owner,h.agent.principal_id,h.private,['read'])
                h.store.set_grants(h.owner,h.agent.principal_id,h.scope,[])
                arguments['scope_id']=h.private;release.set()
                with self.assertRaises(PlatformError) as error:future.result(4)
                self.assertEqual(error.exception.code,'NOT_FOUND')
            finally:release.set()
        self.clean()

    def test_opt_in_requires_source_refresh_and_explicit_bounded_execution(self):
        h=self.h
        for kwargs in ({'coalesce_pending_reads':True},{'coalesce_pending_reads':1},
                       {'coalesce_pending_reads':True,'read_connections':2,'l2_source_refresh':True},
                       {'coalesce_pending_reads':True,'read_connections':2,'read_execution_slots':1}):
            with self.subTest(kwargs=kwargs),self.assertRaises(ValueError):ToolService(h.store,[],**kwargs)
        ordinary=ToolService(h.store,h.service.credentials,read_connections=1,read_execution_slots=1)
        self.addCleanup(ordinary.read_pool.close);self.assertIsNone(ordinary.read_pool._coalescer)

    def test_primary_transaction_uses_independent_reader_not_nested_shared_authority(self):
        h=self.h
        with h.store.transaction(read_only=True),patch.object(self.groups,'join',side_effect=AssertionError('Must not group a pinned primary authority view')):
            result=h.service.call(h.service.credentials[0],'memory_search',{'scope_id':h.scope,'query':'Synthetic','layer':'L2'})
            self.assertEqual(result,self.expected)
        self.clean()
