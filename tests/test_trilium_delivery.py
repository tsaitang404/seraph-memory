import sqlite3
import unittest
from contextlib import closing
from unittest.mock import patch
from seraph_platform import PlatformStore,PlatformError
from seraph_platform.trilium_connector import TriliumConnector
from seraph_platform.trilium_delivery import TriliumPushDelivery
import test_trilium_intents as fixtures


class DeliveryTests(unittest.TestCase):
    def setUp(self):
        self.base=fixtures.IntentTests();self.base.connection_mode='read_write';self.base.setUp()
        self.addCleanup(self.base.doCleanups)
        self.store,self.session,self.scope=self.base.f.store,self.base.f.session,self.base.f.scope
        self.remote=self.base.remote
        self.intent=self.base.stage()['intent_id']
        self.delivery=TriliumPushDelivery(self.store,resolver=lambda _:self.remote.token,enabled=True)
        self.remote.respond=self.respond
        self.disable_at_capabilities=False

    def respond(self,payload):
        if payload['action']=='capabilities':
            if self.disable_at_capabilities:
                self.base.registry.configure(self.session,self.scope,instance_id='fixture',endpoint=self.remote.endpoint,
                    credential_ref='secret://fixture',expected_revision=1,reason='Disable fixture',operation_id='disable')
            return 200,dict(protocol='seraph.trilium-cas/1',write_enabled=True,atomic_observe=True,
                concurrency='synchronous_transaction',replay='desired_state',operation_ledger=False)
        if payload['action']=='observe':return 200,self.remote.reply
        # A separate reader proves the attempt committed before external write.
        with closing(sqlite3.connect(f'file:{self.base.f.path}?mode=ro',uri=True)) as reader:
            self.assertGreater(reader.execute('SELECT COUNT(*) FROM trilium_push_attempts').fetchone()[0],0)
        if payload['content']==self.remote.reply['content']:
            return 200,dict(note_id='unbound',blob_id=self.remote.reply['blob_id'],state='already_current')
        if payload['expected_content']!=self.remote.reply['content'] or payload['expected_blob_id']!=self.remote.reply['blob_id']:
            return 409,dict(error='NOTE_CHANGED')
        self.remote.reply.update(content=payload['content'],blob_id='newblob')
        return 200,dict(note_id='unbound',blob_id='newblob',state='updated')

    def send(self,operation='send'):
        return self.delivery.send(self.session,self.scope,intent_id=self.intent,operation_id=operation)

    def writes(self):return sum(call[3]['action']=='compare_replace' for call in self.remote.calls)

    def test_default_host_gate_has_no_network_effect(self):
        delivery=TriliumPushDelivery(self.store,resolver=lambda _:self.remote.token)
        with self.assertRaises(PlatformError):delivery.send(self.session,self.scope,intent_id=self.intent,operation_id='off')
        self.assertEqual(self.remote.calls,[])

    def test_committed_attempt_send_reconcile_confirm_and_replay(self):
        result=self.send();self.assertEqual(result['state'],'confirmed');self.assertEqual(self.writes(),1)
        self.assertEqual(self.store.db.execute('SELECT state FROM trilium_push_observations').fetchone()[0],'target_present')
        calls=len(self.remote.calls)
        self.assertEqual(result,self.send());self.assertEqual(len(self.remote.calls),calls)

    def test_lost_write_reply_is_reconciled_without_retrying_write(self):
        self.remote.drop_write_reply=True
        result=self.send();self.assertEqual(result['state'],'confirmed');self.assertEqual(self.writes(),1)
        self.assertEqual(self.store.db.execute('SELECT error_code FROM trilium_push_observations').fetchone()[0],'TRILIUM_TRANSPORT_ERROR')
        reopened=PlatformStore(self.base.f.path)
        try:
            delivery=TriliumPushDelivery(reopened,resolver=lambda _:self.remote.token,enabled=True)
            self.assertEqual(result,delivery.send(self.session,self.scope,intent_id=self.intent,operation_id='send'))
        finally:reopened.close()
        self.assertEqual(self.writes(),1)

    def test_interruption_after_attempt_commit_requires_reconciliation(self):
        with patch.object(TriliumConnector,'compare_replace',side_effect=RuntimeError('Synthetic process interruption')):
            with self.assertRaises(RuntimeError):self.send()
        self.assertEqual(self.store.db.execute('SELECT COUNT(*) FROM trilium_push_attempts').fetchone()[0],1)
        with self.assertRaises(PlatformError) as caught:self.send('another-send')
        self.assertEqual(caught.exception.code,'TRILIUM_ATTEMPT_UNRESOLVED')
        self.assertEqual(self.send()['state'],'expected_present');self.assertEqual(self.writes(),0)
        self.assertEqual(self.send('explicit-retry')['state'],'confirmed');self.assertEqual(self.writes(),1)

    def test_human_conflict_is_retained_without_baseline_advance(self):
        human=self.remote.reply['content']+'<p>Human update</p>'
        self.remote.reply.update(content=human,blob_id='humanblob')
        self.assertEqual(self.send()['state'],'conflict')
        self.assertEqual(self.remote.reply['content'],human)
        self.assertEqual(self.base.f.sync.get(self.session,self.scope,mapping_id=self.base.f.mapping)['revision'],1)

    def test_disable_during_capability_probe_prevents_write(self):
        self.disable_at_capabilities=True
        with self.assertRaises(PlatformError):self.send()
        self.assertEqual(self.writes(),0)
