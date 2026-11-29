"""Integer entity bridge through real loopback authentication and Hermes aliases."""
import json
import unittest
from unittest.mock import patch
from seraph_platform import PlatformError
from seraph_platform.client import ClientError
from seraph_platform.legacy_entity_tools import LegacyEntityTools
from seraph_platform.maintenance import ScopeMaintenance
import test_hermes_legacy_tools as fixtures


class LegacyEntityToolTests(unittest.TestCase):
    def setUp(self):
        self.f=fixtures.LegacyAliasTests();self.f.setUp();self.addCleanup(self.f.doCleanups)
        self.store,self.agent,self.scope=self.f.store,self.f.session,self.f.scope
        self.owner=self.f.base.f.admin;self.provider=self.f.provider;self.client=self.f.client
        self.entities=LegacyEntityTools(self.store)

    def read(self,entity_id=1):
        return json.loads(self.provider.handle_tool_call('fact_store',dict(action='get_entity',entity_id=entity_id)))

    def change(self,entity_id=1,entity_type='resource',**kwargs):
        return json.loads(self.provider.handle_tool_call('fact_store',
            dict(action='update_entity_type',entity_id=entity_id,entity_type=entity_type),**kwargs))

    def test_schema_exact_read_then_correction_preserves_legacy_and_native_ids(self):
        schema=next(item for item in self.provider.get_tool_schemas() if item['name']=='fact_store')
        self.assertIn('update_entity_type',schema['parameters']['properties']['action']['enum'])
        descriptor=next(item for item in self.client.tools()['tools'] if item['name']=='legacy_entity_get')
        self.assertEqual(descriptor['inputSchema']['properties']['entity_id']['type'],'integer')
        before=self.f.base.f.counts();entity=self.read()
        self.assertEqual(before,self.f.base.f.counts())
        self.assertTrue(entity['identity_only']);self.assertFalse(entity['retrieval_approved'])
        result=self.change(tool_call_id='correct')
        self.assertTrue(result['updated']);self.assertTrue(result['changed'])
        self.assertEqual(result['native_entity_id'],entity['native_entity_id'])
        self.assertEqual(self.read()['entity_type'],'resource')
        self.assertEqual(self.store.get_entity(self.owner,self.scope,entity['native_entity_id'],1)['type_key'],'service')
        self.assertEqual(self.store.db.execute('SELECT COUNT(*) FROM entities').fetchone()[0],2)

    def test_no_implicit_read_fact_read_and_native_resolve_do_not_prime_cache(self):
        self.f.read()
        self.client.call('legacy_resolve',dict(instance_id='fixture',kind='entity',legacy_id='1'))
        self.assertEqual(self.change(tool_call_id='unread')['error'],'LEGACY_ENTITY_READ_REQUIRED')
        self.read();self.assertTrue(self.change(tool_call_id='read')['updated'])

    def test_lost_reply_retry_retains_original_revision_after_fresh_read(self):
        self.read();original=self.client.call;failed=False
        def ambiguous(name,args):
            nonlocal failed
            result=original(name,args)
            if name=='legacy_entity_retype' and not failed:
                failed=True;raise ClientError('CLIENT_TRANSPORT_ERROR')
            return result
        with patch.object(self.client,'call',side_effect=ambiguous):
            self.assertEqual(self.change(tool_call_id='ambiguous')['error'],'CLIENT_TRANSPORT_ERROR')
            self.assertEqual(self.read()['entity_revision'],2)
            retry=self.change(tool_call_id='ambiguous')
            self.assertEqual(retry['entity_revision'],2)
        self.assertEqual(self.store.db.execute('SELECT COUNT(*) FROM entity_type_revisions').fetchone()[0],3)

    def test_stale_retry_does_not_rebind_after_read_or_session_change(self):
        entity=self.read()
        self.store.revise_entity(self.owner,self.scope,entity['native_entity_id'],name='Renamed',description='',
            expected_revision=1,reason='Concurrent correction',operation_id='native-edit')
        self.assertIn('error',self.change(tool_call_id='stale'))
        self.read();self.assertIn('error',self.change(tool_call_id='stale'))
        self.assertTrue(self.change(tool_call_id='fresh')['updated'])
        self.provider.initialize('session-b')
        self.assertEqual(self.change(tool_call_id='new-session')['error'],'LEGACY_ENTITY_READ_REQUIRED')

    def test_write_requires_stable_id_and_cannot_reuse_id_with_new_type(self):
        self.read()
        self.assertEqual(self.change()['error'],'LEGACY_OPERATION_ID_REQUIRED')
        self.assertTrue(self.change(tool_call_id='same')['updated'])
        self.assertEqual(self.change(entity_type='host',tool_call_id='same')['error'],'LEGACY_OPERATION_REUSED')

    def test_invalid_ids_and_unpinned_instance_are_rejected(self):
        for entity_id in (True,-1,2**63,'1',999):self.assertIn('error',self.read(entity_id))
        result=json.loads(self.provider.handle_tool_call('fact_store',dict(action='get_entity',entity_id=1,instance_id='other')))
        self.assertEqual(result['error'],'CLIENT_ARGUMENTS')
        for entity_id in (True,-1,2**63,'1'):
            with self.assertRaises(PlatformError):
                self.entities.get(self.agent,self.scope,instance_id='fixture',entity_id=entity_id)
        with self.assertRaises(PlatformError):
            self.entities.get(self.agent,self.scope,instance_id='other',entity_id=1)

    def test_backend_stale_check_and_replay_after_later_revision(self):
        entity=self.entities.get(self.agent,self.scope,instance_id='fixture',entity_id=1)
        args=dict(instance_id='fixture',entity_id=1,entity_type='resource',expected_revision=1,
            reason='Fixture correction',operation_id='direct-type')
        first=self.entities.retype(self.agent,self.scope,**args)
        self.store.revise_entity(self.owner,self.scope,entity['native_entity_id'],name='Later',description='',
            expected_revision=2,reason='Later revision',operation_id='later')
        self.assertEqual(first,self.entities.retype(self.agent,self.scope,**args))
        with self.assertRaises(PlatformError) as caught:
            self.entities.retype(self.agent,self.scope,**{**args,'operation_id':'stale'})
        self.assertEqual(caught.exception.code,'REVISION_CONFLICT')
        self.assertEqual(self.read()['entity_revision'],3)

    def test_freeze_revocation_and_scope_ceiling_block_cached_writes(self):
        self.read();ScopeMaintenance(self.store).configure(self.owner,self.scope,frozen=True,
            expected_revision=0,reason='Freeze fixture',operation_id='freeze')
        self.assertIn('error',self.change(tool_call_id='frozen'))
        ScopeMaintenance(self.store).configure(self.owner,self.scope,frozen=False,
            expected_revision=1,reason='Resume fixture',operation_id='resume')
        self.assertTrue(self.change(tool_call_id='after-freeze')['updated'])
        self.store.set_grants(self.owner,self.agent.principal_id,self.scope,[])
        self.assertIn('error',self.change(tool_call_id='after-freeze'))
        with self.assertRaises(ClientError):
            self.client.call('legacy_entity_get',dict(scope_id=self.f.base.f.private,instance_id='fixture',entity_id=1))

    def test_transaction_failure_keeps_wrapper_and_native_receipts_atomic(self):
        before=self.f.base.f.counts();original=self.store._event
        def event(*args,**kwargs):
            if args[4]=='entity.type_changed':raise RuntimeError('Fixture failure')
            return original(*args,**kwargs)
        with patch.object(self.store,'_event',side_effect=event):
            with self.assertRaises(RuntimeError):
                self.entities.retype(self.agent,self.scope,instance_id='fixture',entity_id=1,entity_type='resource',
                    expected_revision=1,reason='Fixture',operation_id='failure')
        self.assertEqual(before,self.f.base.f.counts())
        self.assertEqual(self.read()['entity_revision'],1)
