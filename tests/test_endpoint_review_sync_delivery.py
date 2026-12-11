"""Real local CAS transport checks approval changes across queued send and confirmation boundaries."""
import unittest
from unittest.mock import patch
from seraph_platform import PlatformError
from seraph_platform.trilium_connector import TriliumConnector
from seraph_platform.trilium_tools import TriliumTools
from seraph_platform.trilium_mapping import TriliumMapping
from seraph_platform.trilium_connections import TriliumConnections
from seraph_platform.trilium_intents import TriliumWriteIntents
from seraph_platform.trilium_push_queue import TriliumPushQueue
from seraph_platform.trilium_html import compose
import test_endpoint_review_native_quarantine as fixtures
import test_trilium_connector as transport


class EndpointReviewSyncDeliveryTests(unittest.TestCase):
    def setUp(self):
        self.f=fixtures.NativeQuarantineRecheckTests();self.addCleanup(self.f.doCleanups);self.f.setUp()
        self.store=self.f.store;self.owner=self.f.owner;self.scope=self.f.scope;self.aid=self.f.aid
        self.f.f.apply()  # Existing imported note -> its existing root; no new note or identity.
        self.mapping=TriliumMapping(self.store);self.document=self.mapping.snapshot(self.owner,self.scope,self.f.root)['document']
        self.assertEqual(self.document['assertions'][self.aid]['status'],'accepted')
        self.manual='<p>Synthetic manual region</p>'
        self.mid=self.mapping.bind(self.owner,self.scope,instance_id='fixture',entity_id=self.f.root,note_id='unbound',
            note_document=self.document,manual_html=self.manual,remote_revision='blob1',operation_id='endpoint-sync-bind')['mapping_id']
        self.remote=transport.ConnectorTests();self.remote.setUp();self.addCleanup(self.remote.tearDown)
        self.remote.respond=self.respond;self.hook=None
        TriliumConnections(self.store).configure(self.owner,self.scope,instance_id='fixture',endpoint=self.remote.endpoint,
            credential_ref='secret://fixture',enabled=True,mode='read_write',expected_revision=0,reason='Synthetic local CAS',operation_id='endpoint-sync-connection')
        self.raw=compose(self.document,manual_html=self.manual);self.remote.reply.update(note_id='unbound',content=self.raw,blob_id='blob1')
        self.store.revise_entity(self.owner,self.scope,self.f.root,name='Synthetic reviewed platform correction',description='',expected_revision=1,
            reason='Synthetic platform push',operation_id='endpoint-sync-entity-edit')
        # The approval selects the separate object endpoint. A subject
        # presentation edit creates a real push without changing that approval.
        self.plan=self.mapping.prepare_html(self.owner,self.scope,mapping_id=self.mid,expected_revision=1,raw_content=self.raw,
            remote_revision='blob1',operation_id='endpoint-sync-observe')['plan_id']
        self.intents=TriliumWriteIntents(self.store)
        self.intent=self.intents.stage(self.owner,self.scope,plan_id=self.plan,configuration_revision=1,
            reason='Synthetic explicit reviewed push',operation_id='endpoint-sync-stage')['intent_id']
        self.lane=TriliumPushQueue(self.store,resolver=lambda _:self.remote.token,enabled=True)

    def respond(self,payload):
        if self.remote.calls[-1][1]!='Bearer '+self.remote.token:return 401,dict(error='UNAUTHORIZED')
        if self.hook:self.hook(payload)
        if payload['action']=='capabilities':return 200,dict(protocol='seraph.trilium-cas/1',write_enabled=True,atomic_observe=True,
            concurrency='synchronous_transaction',replay='desired_state',operation_ledger=False)
        if payload['action']=='observe':return 200,self.remote.reply
        if payload['content']==self.remote.reply['content']:return 200,dict(note_id='unbound',blob_id=self.remote.reply['blob_id'],state='already_current')
        if payload['expected_content']!=self.remote.reply['content'] or payload['expected_blob_id']!=self.remote.reply['blob_id']:
            return 409,dict(error='NOTE_CHANGED')
        self.remote.reply.update(content=payload['content'],blob_id='writtenblob')
        return 200,dict(note_id='unbound',blob_id='writtenblob',state='updated')

    def enqueue(self):return self.lane.enqueue(self.owner,self.scope,intent_id=self.intent,operation_id='endpoint-sync-enqueue')
    def writes(self):return sum(call[3]['action']=='compare_replace' for call in self.remote.calls)
    def baseline(self):return self.mapping.get(self.owner,self.scope,mapping_id=self.mid)['revision']

    def test_valid_approval_sends_once_and_confirms(self):
        self.enqueue();result=self.lane.process_one(self.owner,self.scope)
        self.assertEqual(result['state'],'succeeded');self.assertEqual(self.writes(),1);self.assertEqual(self.baseline(),2)

    def test_revoke_after_enqueue_refuses_before_remote_io(self):
        self.enqueue();self.f.revoke();result=self.lane.process_one(self.owner,self.scope)
        self.assertEqual(result['state'],'failed');self.assertEqual(result['error_code'],'TRILIUM_INTENT_STALE')
        self.assertEqual(self.remote.calls,[]);self.assertEqual(self.writes(),0);self.assertEqual(self.baseline(),1)

    def test_revoke_at_capabilities_refuses_before_compare_replace(self):
        self.enqueue()
        def revoke(payload):
            if payload['action']=='capabilities':self.hook=None;self.f.revoke()
        self.hook=revoke;result=self.lane.process_one(self.owner,self.scope)
        self.assertEqual(result['state'],'failed');self.assertEqual(self.writes(),0);self.assertEqual(self.baseline(),1)

    def test_revoke_before_enqueue_cannot_authorize_stale_intent(self):
        self.f.revoke()
        with self.assertRaises(PlatformError) as error:self.enqueue()
        self.assertEqual(error.exception.code,'TRILIUM_INTENT_STALE');self.assertEqual(self.remote.calls,[])

    def test_revoke_during_initial_observation_refuses_before_attempt_or_write(self):
        self.enqueue()
        def revoke(payload):
            if payload['action']=='observe':self.hook=None;self.f.revoke()
        self.hook=revoke;done=self.lane.process_one(self.owner,self.scope)
        self.assertEqual(done['state'],'failed');self.assertEqual(self.writes(),0);self.assertEqual(self.baseline(),1)
        self.assertEqual(self.store.db.execute('SELECT count(*) FROM trilium_push_attempts').fetchone()[0],0)

    def test_revoke_during_remote_write_never_advances_baseline_and_can_reconcile_read_only(self):
        self.enqueue()
        def revoke(payload):
            if payload['action']=='compare_replace':self.hook=None;self.f.revoke()
        self.hook=revoke;result=self.lane.process_one(self.owner,self.scope)
        self.assertEqual(result['state'],'failed');self.assertEqual(self.writes(),1);self.assertEqual(self.baseline(),1)
        attempt=self.store.db.execute('SELECT id FROM trilium_push_attempts WHERE intent_id=?',(self.intent,)).fetchone()[0]
        observed=self.lane.delivery.reconcile(self.owner,self.scope,attempt_id=attempt)
        self.assertEqual(observed['state'],'target_present');self.assertFalse(observed['knowledge_current']);self.assertFalse(observed['baseline_advanced'])
        self.assertEqual(self.writes(),1);self.assertEqual(self.baseline(),1)

    def attempt_without_write(self):
        self.enqueue()
        with patch.object(TriliumConnector,'compare_replace',side_effect=RuntimeError('Synthetic interruption before CAS')):
            with self.assertRaises(RuntimeError):self.lane.process_one(self.owner,self.scope)
        return self.store.db.execute('SELECT id FROM trilium_push_attempts WHERE intent_id=?',(self.intent,)).fetchone()[0]

    def test_current_to_stale_observation_cannot_replay_old_current_metadata(self):
        attempt=self.attempt_without_write()
        first=self.lane.delivery.reconcile(self.owner,self.scope,attempt_id=attempt)
        self.assertEqual(first['state'],'expected_present');self.assertTrue(first['knowledge_current'])
        self.f.revoke();second=self.lane.delivery.reconcile(self.owner,self.scope,attempt_id=attempt)
        self.assertFalse(second['knowledge_current']);self.assertTrue(second['requires_review']);self.assertGreater(second['revision'],first['revision'])
        again=self.lane.delivery.reconcile(self.owner,self.scope,attempt_id=attempt);self.assertEqual(again,second)
        self.assertEqual(self.writes(),0);self.assertEqual(self.baseline(),1)

    def test_stale_target_observation_cannot_confirm_or_resend(self):
        attempt=self.attempt_without_write();target=self.intents.get(self.owner,self.scope,intent_id=self.intent)['target_content']
        self.remote.reply.update(content=target,blob_id='writtenblob');self.f.revoke()
        observed=self.lane.delivery.reconcile(self.owner,self.scope,attempt_id=attempt)
        self.assertEqual(observed['state'],'target_present');self.assertFalse(observed['knowledge_current'])
        with self.assertRaises(PlatformError) as error:
            self.intents.confirm(self.owner,self.scope,intent_id=self.intent,operation_id='endpoint-stale-confirm',resolver=lambda _:self.remote.token)
        self.assertEqual(error.exception.code,'TRILIUM_INTENT_STALE')
        with self.assertRaises(PlatformError):self.lane.delivery.send(self.owner,self.scope,intent_id=self.intent,operation_id='endpoint-stale-resend')
        self.assertEqual(self.writes(),0);self.assertEqual(self.baseline(),1)

    def test_stale_reconciliation_still_obeys_configuration_revocation(self):
        attempt=self.attempt_without_write();self.f.revoke()
        TriliumConnections(self.store).configure(self.owner,self.scope,instance_id='fixture',endpoint=self.remote.endpoint,
            credential_ref='secret://fixture',enabled=False,mode='read_write',expected_revision=1,reason='Synthetic disabled access',operation_id='endpoint-sync-disabled')
        before=len(self.remote.calls)
        with self.assertRaises(PlatformError) as error:self.lane.delivery.reconcile(self.owner,self.scope,attempt_id=attempt)
        self.assertEqual(error.exception.code,'TRILIUM_WRITES_DISABLED');self.assertEqual(len(self.remote.calls),before)

    def test_current_knowledge_remote_conflict_still_requires_review(self):
        attempt=self.attempt_without_write();human=self.raw+'<p>Synthetic human update</p>'
        self.remote.reply.update(content=human,blob_id='humanblob')
        result=self.lane.delivery.reconcile(self.owner,self.scope,attempt_id=attempt)
        self.assertTrue(result['knowledge_current']);self.assertEqual(result['state'],'conflict');self.assertTrue(result['requires_review'])
        self.assertFalse(result['baseline_advanced']);self.assertEqual(self.remote.reply['content'],human)
        self.assertEqual(self.writes(),0);self.assertEqual(self.baseline(),1)

    def test_host_read_gate_remains_required_for_stale_reconciliation(self):
        attempt=self.attempt_without_write();self.f.revoke();before=len(self.remote.calls)
        tools=TriliumTools(self.store,resolver=lambda _:self.remote.token)
        with self.assertRaises(PlatformError) as error:tools.push_reconcile(self.owner,self.scope,attempt_id=attempt)
        self.assertEqual(error.exception.code,'TRILIUM_HOST_READ_DISABLED');self.assertEqual(len(self.remote.calls),before)
        readable=TriliumTools(self.store,resolver=lambda _:self.remote.token,read_enabled=True)
        result=readable.push_reconcile(self.owner,self.scope,attempt_id=attempt)
        self.assertEqual(result['state'],'expected_present');self.assertFalse(result['knowledge_current']);self.assertEqual(self.writes(),0)

    def test_lost_write_reply_with_revoked_approval_is_observed_without_repeating_write(self):
        self.enqueue();self.remote.drop_write_reply=True
        def revoke(payload):
            if payload['action']=='compare_replace':self.hook=None;self.f.revoke()
        self.hook=revoke;result=self.lane.process_one(self.owner,self.scope)
        self.assertEqual(result['state'],'failed');self.assertEqual(result['error_code'],'TRILIUM_NEEDS_REVIEW')
        self.assertEqual(self.writes(),1);self.assertEqual(self.baseline(),1)
        observation=self.store.db.execute('SELECT state,error_code FROM trilium_push_observations').fetchone()
        self.assertEqual(tuple(observation),('target_present','TRILIUM_TRANSPORT_ERROR'))

    def test_connection_revoked_during_read_prevents_observation_commit(self):
        attempt=self.attempt_without_write();self.f.revoke()
        def disable(payload):
            if payload['action']=='observe':
                self.hook=None
                TriliumConnections(self.store).configure(self.owner,self.scope,instance_id='fixture',endpoint=self.remote.endpoint,
                    credential_ref='secret://fixture',enabled=False,mode='read_write',expected_revision=1,
                    reason='Synthetic revoke during observation',operation_id='endpoint-sync-disable-during-read')
        self.hook=disable
        before=self.store.db.execute('SELECT count(*) FROM trilium_push_observations').fetchone()[0]
        with self.assertRaises(PlatformError):self.lane.delivery.reconcile(self.owner,self.scope,attempt_id=attempt)
        self.assertEqual(self.store.db.execute('SELECT count(*) FROM trilium_push_observations').fetchone()[0],before)
        self.assertEqual(self.writes(),0);self.assertEqual(self.baseline(),1)


if __name__=='__main__':unittest.main()
