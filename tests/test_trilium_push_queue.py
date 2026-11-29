import unittest
from unittest.mock import patch
from seraph_platform import PlatformError
from seraph_platform.trilium_connector import TriliumConnector
from seraph_platform.trilium_push_queue import TriliumPushQueue,KIND
import test_trilium_delivery as fixtures


class PushQueueTests(unittest.TestCase):
    def setUp(self):
        self.fixture=fixtures.DeliveryTests();self.fixture.setUp();self.addCleanup(self.fixture.doCleanups)
        self.store,self.session,self.scope=self.fixture.store,self.fixture.session,self.fixture.scope
        self.now=1000.;self.store.clock=lambda:self.now
        self.lane=TriliumPushQueue(self.store,resolver=lambda _:self.fixture.remote.token,enabled=True)

    def enqueue(self):return self.lane.enqueue(self.session,self.scope,intent_id=self.fixture.intent,operation_id='enqueue')

    def test_trusted_job_delivery_and_deduplication(self):
        first=self.enqueue();self.assertEqual(first,self.enqueue())
        done=self.lane.process_one(self.session,self.scope)
        self.assertEqual(done['state'],'succeeded');self.assertEqual(done['result']['state'],'confirmed')
        self.assertIsNone(self.lane.process_one(self.session,self.scope))
        self.assertEqual(self.fixture.writes(),1)
        self.assertEqual(first,self.enqueue())

    def test_generic_job_without_admin_receipt_never_calls_remote(self):
        job=self.lane.queue.enqueue(self.session,self.scope,kind=KIND,dedupe_key='generic',payload={
            'intent_id':self.fixture.intent,'producer':self.session.principal_id,'operation_id':'forged'})
        done=self.lane.process_one(self.session,self.scope)
        self.assertEqual(done['id'],job['id']);self.assertEqual(done['state'],'failed')
        self.assertEqual(done['error_code'],'TRILIUM_QUEUE_UNTRUSTED')
        self.assertEqual(self.fixture.remote.calls,[])

    def test_expired_lease_at_capabilities_cannot_write(self):
        self.enqueue()
        original=self.fixture.remote.respond
        def respond(payload):
            if payload['action']=='capabilities':self.now+=3601
            return original(payload)
        self.fixture.remote.respond=respond
        with self.assertRaises(PlatformError) as caught:self.lane.process_one(self.session,self.scope)
        self.assertEqual(caught.exception.code,'STALE_LEASE')
        self.assertEqual(self.fixture.writes(),0)

    def test_process_interruption_after_confirm_replays_without_remote_write(self):
        self.enqueue()
        with patch.object(self.lane.queue,'complete',side_effect=RuntimeError('Synthetic crash before task completion')):
            with self.assertRaises(RuntimeError):self.lane.process_one(self.session,self.scope)
        self.assertEqual(self.fixture.writes(),1)
        calls=len(self.fixture.remote.calls)
        self.now+=3601
        done=self.lane.process_one(self.session,self.scope)
        self.assertEqual(done['state'],'succeeded');self.assertEqual(done['attempts'],2)
        self.assertEqual(len(self.fixture.remote.calls),calls)

    def test_expired_unresolved_attempt_recovers_read_only_then_requires_review(self):
        self.enqueue()
        with patch.object(TriliumConnector,'compare_replace',side_effect=RuntimeError('Synthetic process crash')):
            with self.assertRaises(RuntimeError):self.lane.process_one(self.session,self.scope)
        self.now+=3601
        done=self.lane.process_one(self.session,self.scope)
        self.assertEqual(done['state'],'failed');self.assertEqual(done['error_code'],'TRILIUM_NEEDS_REVIEW')
        self.assertEqual(self.fixture.writes(),0)

    def test_lease_expires_after_remote_write_new_owner_confirms_once(self):
        self.enqueue()
        original=self.fixture.remote.respond
        expired=False
        def respond(payload):
            nonlocal expired
            if payload['action']=='observe' and self.fixture.writes() and not expired:
                expired=True;self.now+=3601
            return original(payload)
        self.fixture.remote.respond=respond
        with self.assertRaises(PlatformError) as caught:self.lane.process_one(self.session,self.scope)
        self.assertEqual(caught.exception.code,'STALE_LEASE')
        self.assertEqual(self.fixture.base.f.sync.get(self.session,self.scope,mapping_id=self.fixture.base.f.mapping)['revision'],1)
        done=self.lane.process_one(self.session,self.scope)
        self.assertEqual(done['state'],'succeeded');self.assertEqual(self.fixture.writes(),1)
