"""Admitted read waits happen before snapshots and recheck current authority."""
from concurrent.futures import ThreadPoolExecutor
from threading import Event,Thread
from unittest.mock import patch,Mock
import unittest
import test_platform_service as fixtures
from seraph_platform import PlatformError
from seraph_platform.service import ToolService,local_server

class ReadExecutionTests(unittest.TestCase):
    def setUp(self):
        self.h=fixtures.ServiceTests();self.h.setUp();self.addCleanup(self.h.doCleanups)
        h=self.h;h.stop();credentials=h.service.credentials
        h.service=ToolService(h.store,credentials,read_connections=2,read_execution_slots=1)
        h.server=local_server(h.service);h.thread=Thread(target=h.server.serve_forever,kwargs={'poll_interval':.01},daemon=True);h.thread.start()

    def queued(self,change,expected):
        h=self.h;pool=h.service.read_pool;entered=Event();semaphore=pool._execution
        class Observed:
            def acquire(self,**kwargs):entered.set();return semaphore.acquire(**kwargs)
            def release(self):return semaphore.release()
        pool._execution=Observed()
        with ThreadPoolExecutor(max_workers=1) as executor:
            with pool.lease(),patch.object(pool,'_new',wraps=pool._new) as opened:
                entered.clear();future=executor.submit(h.call,'memory_search',query='synthetic')
                self.assertTrue(entered.wait(2));self.assertFalse(future.done())
                opened.assert_not_called()
                self.assertEqual(h.call('memory_search',query='synthetic')[0],503)
                change()
            status,body=future.result(5)
        self.assertEqual(status,expected)
        return body

    def test_queued_read_sees_revoked_grant(self):
        h=self.h
        self.queued(lambda:h.store.set_grants(h.owner,h.agent.principal_id,h.scope,[]),404)

    def test_queued_read_rejects_expired_credential(self):
        h=self.h
        self.assertEqual(self.queued(lambda:setattr(h,'now',h.now+4000),401)['error'],'UNAUTHENTICATED')

    def test_queued_read_rejects_removed_credential(self):
        h=self.h
        self.assertEqual(self.queued(lambda:setattr(h.service,'credentials',()),401)['error'],'UNAUTHENTICATED')

    def test_queued_read_executes_after_release_without_losing_request(self):
        self.assertEqual(self.queued(lambda:None,200)['result']['items'],[])

    def test_wait_timeout_returns_admission_slot_and_does_not_open_reader(self):
        pool=self.h.service.read_pool
        with patch.object(pool,'_execution',Mock(acquire=Mock(return_value=False))) as gate,patch.object(pool,'_new') as opened:
            with self.assertRaises(PlatformError) as error:
                with pool.lease():self.fail('Timed out lease entered')
            self.assertEqual(error.exception.code,'SERVER_BUSY');opened.assert_not_called();gate.release.assert_not_called()
            gate.acquire.assert_called_once_with(timeout=5)
        self.assertTrue(pool._slots.acquire(blocking=False));self.assertTrue(pool._slots.acquire(blocking=False))
        self.assertFalse(pool._slots.acquire(blocking=False));pool._slots.release();pool._slots.release()

    def test_invalid_or_disabled_pool_execution_configuration_is_rejected(self):
        h=self.h
        for readers,slots in ((0,1),(2,3),(2,-1),(2,True),(2,1.5)):
            with self.subTest(readers=readers,slots=slots),self.assertRaises(ValueError):
                ToolService(h.store,[],read_connections=readers,read_execution_slots=slots)

    def test_queued_dynamic_credential_is_rechecked_after_wait(self):
        h=self.h;credential=h.service.credentials[0];active=[True]
        h.service.credentials=()
        h.service.credential_lookup=lambda digest:credential if active[0] and digest==credential.digest else None
        self.assertEqual(self.queued(lambda:active.__setitem__(0,False),401)['error'],'UNAUTHENTICATED')

    def test_cli_rejects_invalid_limit_before_opening_any_database(self):
        import contextlib,io
        import seraph_platform.service as service_module
        import seraph_platform.web_server as web_module
        import seraph_platform.core as core_module
        for module,args in ((service_module,['--database',str(self.h.store.path),'--credentials','unused']),
                            (web_module,['serve'])):
            with self.subTest(module=module.__name__),patch.object(web_module if module is web_module else core_module,'PlatformStore') as opened,contextlib.redirect_stderr(io.StringIO()):
                with self.assertRaises(SystemExit) as error:
                    module.main([*args,'--read-connections','2','--read-execution-slots','3'])
                self.assertEqual(error.exception.code,2);opened.assert_not_called()
