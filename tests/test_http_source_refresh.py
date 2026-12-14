"""Authenticated synthetic loopback HTTP exercises the host-only opt-in."""
from concurrent.futures import ThreadPoolExecutor
from threading import Barrier,Thread
from unittest.mock import patch
import platform
import unittest
import test_platform_service as fixtures
from seraph_platform.retrieval import Retrieval
from seraph_platform.service import ToolService,local_server


class HttpSourceRefreshTests(unittest.TestCase):
    def setUp(self):
        self.h=fixtures.ServiceTests();self.h.setUp();self.addCleanup(self.h.doCleanups)
        h=self.h;h.stop();credentials=h.service.credentials
        h.service=ToolService(h.store,credentials,read_connections=2,l2_source_refresh=True)
        h.server=local_server(h.service);h.thread=Thread(target=h.server.serve_forever,kwargs={'poll_interval':.01},daemon=True);h.thread.start()
        self.reference=ToolService(h.store,credentials)
        self.source=h.store.record_source(h.owner,h.scope,system='synthetic',external_id='one',content='Synthetic observation',operation_id='source')
        h.store.create_assertion(h.owner,h.scope,body={'text':'unique-needle observation'},source_id=self.source['source_id'],source_revision=1,operation_id='fact')

    def read(self):return self.h.call('memory_search',query='unique-needle')

    def expected(self):
        h=self.h
        return self.reference.call(h.service.credentials[0],'memory_search',{'scope_id':h.scope,'query':'unique-needle'})

    def test_authenticated_http_warm_source_refresh_and_no_reader_writes(self):
        first=self.read();self.assertEqual(first[0],200);self.assertEqual(first[1]['result'],self.expected())
        self.assertEqual(self.read(),first)
        h=self.h;reader,service=h.service.read_pool._idle[0]
        slot=service.retrieval._source_refresh;self.assertEqual(slot.statistics()['hits'],1)
        h.store.record_source(h.owner,h.scope,system='synthetic',external_id='one',content='Synthetic revision',expected_revision=1,operation_id='changed')
        status,result=self.read();self.assertEqual(status,200);self.assertEqual(result['result'],self.expected());self.assertEqual(result['result']['total'],0)
        self.assertEqual(slot.statistics()['refreshes'],1);self.assertEqual(reader.db.total_changes,0)
        self.assertLessEqual(slot.statistics()['accounted_bytes'],slot.statistics()['max_bytes'])

    def test_credential_expiry_and_revocation_precede_warm_cache_access(self):
        self.read();h=self.h;_,service=h.service.read_pool._idle[0];slot=service.retrieval._source_refresh
        before=slot.statistics();h.now+=3601;self.assertEqual(self.read()[0],401);self.assertEqual(slot.statistics(),before)
        h.now-=3601;h.store.set_grants(h.owner,h.agent.principal_id,h.scope,[])
        self.assertEqual(self.read()[0],404);self.assertEqual(slot.statistics(),before)

    def test_two_independent_http_readers_warm_then_see_current_source_revision(self):
        barrier=Barrier(2);native=Retrieval._eligible
        def pinned(api,*args,**kwargs):
            result=native(api,*args,**kwargs)
            if getattr(api.store,'_reader',False):barrier.wait(timeout=4)
            return result
        with patch.object(Retrieval,'_eligible',pinned),ThreadPoolExecutor(max_workers=2) as executor:
            first=list(executor.map(lambda _:self.read(),range(2)))
        self.assertTrue(all(status==200 and data['result']==self.expected() for status,data in first))
        h=self.h;self.assertEqual(len(h.service.read_pool._idle),2)
        self.assertTrue(all(service.retrieval._source_refresh.statistics()['entries']==1 for _,service in h.service.read_pool._idle))
        h.store.record_source(h.owner,h.scope,system='synthetic',external_id='one',content='Synthetic revision',expected_revision=1,operation_id='changed')
        expected=self.expected()
        with ThreadPoolExecutor(max_workers=2) as executor:
            for status,data in executor.map(lambda _:self.read(),range(2)):
                self.assertEqual(status,200);self.assertEqual(data['result'],expected)
        self.assertTrue(all(reader.db.total_changes==0 for reader,_ in h.service.read_pool._idle))

    def test_host_option_rejects_writer_only_and_incompatible_paths(self):
        h=self.h
        for kwargs in ({},{'read_connections':1,'l2_result_projection':True},{'read_connections':1,'lexical_index_enabled':True}):
            with self.assertRaises(ValueError):ToolService(h.store,[],l2_source_refresh=True,**kwargs)
        self.assertFalse(self.reference.l2_source_refresh)

    def test_ten_pinned_http_snapshots_keep_old_results_then_refresh_after_commit(self):
        from threading import Event,Lock
        h=self.h;h.stop();credentials=h.service.credentials
        h.service=ToolService(h.store,credentials,read_connections=10,l2_source_refresh=True)
        h.server=local_server(h.service);h.thread=Thread(target=h.server.serve_forever,kwargs={'poll_interval':.01},daemon=True);h.thread.start()
        expected=self.expected();reached=Event();release=Event();lock=Lock();seen=set();native=Retrieval._eligible
        # WSL serializes the bounded mutation checkpoint reads under load; this
        # is an environment allowance, not a change to the refresh semantics.
        wsl = platform.system() == 'Linux' and 'microsoft' in platform.release().lower()
        barrier_timeout = 25 if wsl else 3
        release_timeout = 30 if wsl else 4
        def pinned(api,*args,**kwargs):
            result=native(api,*args,**kwargs)
            if getattr(api.store,'_reader',False):
                with lock:
                    seen.add(id(api.store))
                    if len(seen)==10:reached.set()
                if not release.wait(release_timeout):raise RuntimeError('Synthetic snapshot wait expired')
            return result
        with patch.object(Retrieval,'_eligible',pinned),ThreadPoolExecutor(max_workers=10) as executor:
            pending=[executor.submit(self.read) for _ in range(10)]
            try:
                self.assertTrue(reached.wait(barrier_timeout))
                h.store.record_source(h.owner,h.scope,system='synthetic',external_id='one',content='Concurrent synthetic revision',expected_revision=1,operation_id='concurrent')
            finally:release.set()
            for future in pending:
                status,data=future.result();self.assertEqual(status,200);self.assertEqual(data['result'],expected)
        self.assertEqual(len(h.service.read_pool._idle),10);current=self.expected();self.assertEqual(current['total'],0)
        with ThreadPoolExecutor(max_workers=10) as executor:
            for status,data in executor.map(lambda _:self.read(),range(10)):
                self.assertEqual(status,200);self.assertEqual(data['result'],current)
        self.assertTrue(all(reader.db.total_changes==0 for reader,_ in h.service.read_pool._idle))
        self.assertGreaterEqual(sum(service.retrieval._source_refresh.statistics()['refreshes'] for _,service in h.service.read_pool._idle),1)

    def test_host_opt_in_cannot_be_selected_by_tool_arguments(self):
        status,_=self.h.call('memory_search',query='unique-needle',l2_source_refresh=True)
        self.assertEqual(status,400)

    def test_pool_close_discards_retained_refresh_state(self):
        self.read();pool=self.h.service.read_pool;_,service=pool._idle[0]
        slot=service.retrieval._source_refresh;self.assertEqual(slot.statistics()['entries'],1)
        pool.close();self.assertEqual(slot.statistics()['entries'],0);self.assertEqual(slot.statistics()['accounted_bytes'],0)
        self.assertEqual(pool._idle,[])
