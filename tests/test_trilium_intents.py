import copy
import sqlite3
import unittest
import hashlib
from unittest.mock import patch
from seraph_platform import PlatformStore,PlatformError
from seraph_platform.trilium_connections import TriliumConnections
from seraph_platform.trilium_intents import TriliumWriteIntents
from seraph_platform.trilium_html import compose,decode
from seraph_platform.trilium_connector import TriliumObservation
from seraph_platform.trilium_mapping import TriliumMapping
import test_trilium_mapping as fixtures
import test_trilium_connector as transport


class IntentTests(unittest.TestCase):
    def setUp(self):
        self.f=fixtures.TriliumMappingTests()
        self.f.setUp();self.addCleanup(self.f.doCleanups)
        self.remote=transport.ConnectorTests();self.remote.setUp();self.addCleanup(self.remote.tearDown)
        self.registry=TriliumConnections(self.f.store)
        self.registry.configure(self.f.session,self.f.scope,instance_id='fixture',
            endpoint=getattr(self,'connection_endpoint',self.remote.endpoint),credential_ref='secret://fixture',enabled=True,mode=getattr(self,'connection_mode','read_only'),
            expected_revision=0,reason='Local fixture only',operation_id='config')
        self.raw=compose(self.f.document,manual_html=self.f.manual)
        self.f.store.revise_entity(self.f.session,self.f.scope,self.f.entity,name='Platform correction',
            description='中文\n',expected_revision=1,reason='Fixture',operation_id='revise')
        self.plan=self.f.sync.prepare_html(self.f.session,self.f.scope,mapping_id=self.f.mapping,
            expected_revision=1,raw_content=self.raw,remote_revision='blob1',operation_id='observe')['plan_id']
        self.intents=TriliumWriteIntents(self.f.store)
        self.remote.reply.update(note_id='unbound',content=self.raw,blob_id='blob1')

    def stage(self,**changes):
        args=dict(plan_id=self.plan,configuration_revision=1,reason='Reviewed local proposal',operation_id='stage')
        args.update(changes)
        return self.intents.stage(self.f.session,self.f.scope,**args)

    def test_immutable_intent_restart_and_receipt_replay(self):
        first=self.stage();self.assertEqual(first,self.stage())
        self.assertFalse(first['remote_write_enabled'])
        with self.assertRaises(PlatformError) as caught:self.stage(operation_id='another-stage')
        self.assertEqual(caught.exception.code,'TRILIUM_INTENT_EXISTS')
        stored=self.intents.get(self.f.session,self.f.scope,intent_id=first['intent_id'])
        self.assertEqual(stored['expected_content'],self.raw)
        self.assertEqual(decode(stored['target_content']).document['entity']['description'],'中文\n')
        self.assertEqual(decode(stored['target_content']).manual_html,decode(self.raw).manual_html)
        reopened=PlatformStore(self.f.path)
        try:self.assertEqual(TriliumWriteIntents(reopened).get(self.f.session,self.f.scope,intent_id=first['intent_id']),stored)
        finally:reopened.close()
        with self.assertRaises(sqlite3.IntegrityError):
            with self.f.store.transaction():self.f.store.db.execute('DELETE FROM trilium_write_intents')
        self.assertEqual(self.f.sync.get(self.f.session,self.f.scope,mapping_id=self.f.mapping)['revision'],1)

    def test_stale_knowledge_and_configuration_refuse_staging(self):
        self.f.store.revise_entity(self.f.session,self.f.scope,self.f.entity,name='Later correction',
            description='',expected_revision=2,reason='Fixture',operation_id='later')
        with self.assertRaises(PlatformError) as caught:self.stage()
        self.assertEqual(caught.exception.code,'TRILIUM_PLAN_STALE')
        self.assertEqual(self.f.store.db.execute('SELECT COUNT(*) FROM trilium_write_intents').fetchone()[0],0)

    def test_conflicting_note_changes_cannot_be_staged(self):
        note=copy.deepcopy(self.f.document);note['entity']['name']='Conflicting note'
        plan=self.f.sync.prepare_html(self.f.session,self.f.scope,mapping_id=self.f.mapping,
            expected_revision=1,raw_content=compose(note,manual_html=self.f.manual),remote_revision='blob2',operation_id='conflict')
        with self.assertRaises(PlatformError) as caught:self.stage(plan_id=plan['plan_id'])
        self.assertEqual(caught.exception.code,'TRILIUM_PUSH_REQUIRES_REVIEW')

    def test_changed_connection_revision_rejects_old_plan_binding(self):
        self.registry.configure(self.f.session,self.f.scope,instance_id='fixture',
            endpoint='https://existing.invalid/custom/seraph',credential_ref='secret://fixture',
            expected_revision=1,reason='Disable fixture',operation_id='disable')
        with self.assertRaises(PlatformError) as caught:self.stage()
        self.assertEqual(caught.exception.code,'REVISION_CONFLICT')

    def test_lost_response_diagnosis_never_acknowledges_or_advances_baseline(self):
        first=self.stage();intent=self.intents.get(self.f.session,self.f.scope,intent_id=first['intent_id'])
        for content,blob,state in [(intent['expected_content'],'blob1','expected_present'),
                (intent['target_content'],'newblob','target_present'),(self.raw+'<p>Human update</p>','humanblob','conflict'),
                (intent['expected_content'],'changedblob','conflict')]:
            observation=TriliumObservation(intent['note_id'],blob,content,hashlib.sha256(content.encode()).hexdigest(),intent['binding_id'])
            result=self.intents.classify_observation(self.f.session,self.f.scope,intent_id=first['intent_id'],observation=observation)
            self.assertEqual(result['state'],state);self.assertFalse(result['applied'])
        self.assertEqual(self.f.sync.get(self.f.session,self.f.scope,mapping_id=self.f.mapping)['revision'],1)

    def test_fresh_target_confirmation_and_lost_confirmation_reply_replay(self):
        intent=self.stage()['intent_id']
        target=self.intents.get(self.f.session,self.f.scope,intent_id=intent)['target_content']
        self.remote.reply.update(content=target,blob_id='newblob')
        args=dict(intent_id=intent,operation_id='confirm',resolver=lambda _:self.remote.token)
        confirmed=self.intents.confirm(self.f.session,self.f.scope,**args)
        self.assertEqual(confirmed['state'],'confirmed');self.assertEqual(confirmed['revision'],2)
        count=len(self.remote.calls)
        self.remote.reply.update(content='<p>Later human update</p>',blob_id='later')
        reopened=PlatformStore(self.f.path)
        try:self.assertEqual(confirmed,TriliumWriteIntents(reopened).confirm(self.f.session,self.f.scope,**args))
        finally:reopened.close()
        self.assertEqual(len(self.remote.calls),count)
        self.assertEqual(self.f.sync.get(self.f.session,self.f.scope,mapping_id=self.f.mapping)['remote_revision'],'newblob')

    def test_unconfirmed_target_cannot_advance_baseline(self):
        intent=self.stage()['intent_id']
        with self.assertRaises(PlatformError) as caught:
            self.intents.confirm(self.f.session,self.f.scope,intent_id=intent,operation_id='confirm',resolver=lambda _:self.remote.token)
        self.assertEqual(caught.exception.code,'TRILIUM_TARGET_NOT_CONFIRMED')
        self.assertEqual(self.f.sync.get(self.f.session,self.f.scope,mapping_id=self.f.mapping)['revision'],1)

    def test_disable_during_confirmation_io_rolls_back(self):
        intent=self.stage()['intent_id']
        self.remote.reply.update(content=self.intents.get(self.f.session,self.f.scope,intent_id=intent)['target_content'])
        def resolver(_):
            self.registry.configure(self.f.session,self.f.scope,instance_id='fixture',endpoint=self.remote.endpoint,
                credential_ref='secret://fixture',expected_revision=1,reason='Disable',operation_id='disable')
            return self.remote.token
        with self.assertRaises(PlatformError):
            self.intents.confirm(self.f.session,self.f.scope,intent_id=intent,operation_id='confirm',resolver=resolver)
        self.assertEqual(self.f.sync.get(self.f.session,self.f.scope,mapping_id=self.f.mapping)['revision'],1)

    def test_failure_after_acknowledge_rolls_back_all_then_retries(self):
        intent=self.stage()['intent_id']
        self.remote.reply.update(content=self.intents.get(self.f.session,self.f.scope,intent_id=intent)['target_content'],blob_id='newblob')
        args=dict(intent_id=intent,operation_id='confirm',resolver=lambda _:self.remote.token)
        plans=self.f.store.db.execute('SELECT COUNT(*) FROM trilium_sync_plans').fetchone()[0]
        original=TriliumMapping.acknowledge
        def fail_after(instance,*args,**kwargs):
            original(instance,*args,**kwargs)
            raise RuntimeError('Synthetic confirmation interruption')
        with patch.object(TriliumMapping,'acknowledge',autospec=True,side_effect=fail_after):
            with self.assertRaises(RuntimeError):self.intents.confirm(self.f.session,self.f.scope,**args)
        self.assertEqual(self.f.sync.get(self.f.session,self.f.scope,mapping_id=self.f.mapping)['revision'],1)
        self.assertEqual(self.f.store.db.execute('SELECT COUNT(*) FROM trilium_sync_plans').fetchone()[0],plans)
        self.assertEqual(self.intents.confirm(self.f.session,self.f.scope,**args)['revision'],2)
