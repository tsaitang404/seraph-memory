import hashlib
import json
import threading
import unittest
from unittest.mock import patch
from seraph_platform.client import PlatformClient,ClientError
from seraph_platform.hermes_adapter import NativeHermesProvider
from seraph_platform.service import Credential,ToolService,local_server
import test_legacy_fact_tools as fixtures


class LegacyAliasTests(unittest.TestCase):
    def setUp(self):
        self.base=fixtures.LegacyFactReadTests();self.base.setUp();self.addCleanup(self.base.doCleanups)
        self.store,self.session,self.scope=self.base.store,self.base.session,self.base.scope
        token='synthetic-legacy-alias-token-123456789'
        credential=Credential(hashlib.sha256(token.encode()).hexdigest(),self.session.principal_id,
            frozenset({self.scope}),self.store.clock()+3600)
        self.server=local_server(ToolService(self.store,[credential]))
        self.thread=threading.Thread(target=self.server.serve_forever,kwargs={'poll_interval':.01},daemon=True);self.thread.start()
        self.addCleanup(self.stop)
        self.client=PlatformClient(f'http://127.0.0.1:{self.server.server_port}',self.scope,'secret://fixture',lambda _:token)
        self.provider=NativeHermesProvider(self.client,legacy_instance_id='fixture')
        self.provider.initialize('session-a')

    def stop(self):self.server.shutdown();self.thread.join(5);self.server.server_close()
    def read(self):return json.loads(self.provider.handle_tool_call('fact_store',{'action':'list'}))
    def feedback(self,**kwargs):
        return json.loads(self.provider.handle_tool_call('fact_feedback',{'action':'helpful','fact_id':7},**kwargs))

    def test_related_alias_schema_http_read_and_feedback_versions(self):
        schema=next(item for item in self.provider.get_tool_schemas() if item['name']=='fact_store')
        self.assertIn('related',schema['parameters']['properties']['action']['enum'])
        descriptor=next(item for item in self.client.tools()['tools'] if item['name']=='legacy_fact_read')
        self.assertIn('related',descriptor['inputSchema']['properties']['action']['enum'])
        result=json.loads(self.provider.handle_tool_call('fact_store',{'action':'related','entity':'Host'}))
        self.assertEqual([item['fact_id'] for item in result['results']],[7])
        self.assertEqual(result['method'],'structural_one_hop_legacy_projection')
        self.assertFalse(self.feedback(tool_call_id='related-feedback')['confidence_increased'])

    def test_explicit_alias_schema_and_stable_call_id_feedback(self):
        names=[item['name'] for item in self.provider.get_tool_schemas()]
        self.assertIn('fact_store',names);self.assertIn('fact_feedback',names)
        self.assertEqual(self.read()['facts'][0]['fact_id'],7)
        first=self.feedback(tool_call_id='stable-call')
        self.assertFalse(first['confidence_increased']);self.assertEqual(first,self.feedback(tool_call_id='stable-call'))
        self.assertEqual(self.store.db.execute('SELECT COUNT(*) FROM knowledge_feedback').fetchone()[0],1)
        default=NativeHermesProvider(self.client);default.initialize('default')
        self.assertNotIn('fact_store',[item['name'] for item in default.get_tool_schemas()])

    def test_no_feedback_without_read_or_stable_call_and_session_reset(self):
        self.assertEqual(self.feedback(tool_call_id='call')['error'],'LEGACY_READ_REQUIRED')
        self.read()
        self.assertEqual(self.feedback()['error'],'LEGACY_OPERATION_ID_REQUIRED')
        self.provider.initialize('session-b')
        self.assertEqual(self.feedback(tool_call_id='call')['error'],'LEGACY_READ_REQUIRED')

    def test_scope_instance_and_unsupported_writes_cannot_be_selected(self):
        for args in ({'action':'remove_entity','entity_id':1}, {'action':'list','instance_id':'other'}):
            value=json.loads(self.provider.handle_tool_call('fact_store',args))
            self.assertEqual(value['error'],'LEGACY_ACTION_NOT_SUPPORTED')

    def test_lost_feedback_reply_reuses_exact_cached_request(self):
        self.read();original=self.client.call;failed=False
        def ambiguous(name,args):
            nonlocal failed
            result=original(name,args)
            if name=='legacy_fact_feedback' and not failed:
                failed=True;raise ClientError('CLIENT_TRANSPORT_ERROR')
            return result
        with patch.object(self.client,'call',side_effect=ambiguous):
            self.assertEqual(self.feedback(tool_call_id='ambiguous')['error'],'CLIENT_TRANSPORT_ERROR')
            self.assertFalse(self.feedback(tool_call_id='ambiguous')['confidence_increased'])
        self.assertEqual(self.store.db.execute('SELECT COUNT(*) FROM knowledge_feedback').fetchone()[0],1)

    def test_unknown_import_does_not_register_aliases_or_create_fallback(self):
        provider=NativeHermesProvider(self.client,legacy_instance_id='missing')
        with self.assertRaises(ClientError):provider.initialize('missing-instance')
        self.assertIsNone(provider._schemas)
        self.assertEqual(self.store.db.execute('SELECT COUNT(*) FROM import_batches').fetchone()[0],1)

    def test_stale_feedback_retry_never_rebinds_to_newly_read_revision(self):
        item=self.read()['facts'][0]
        assertion,version=next(iter(item['native_revisions'].items()))
        source=self.store.record_source(self.base.f.admin,self.scope,system='fixture.new',external_id='new',
            content='Corrected fact',operation_id='alias-new-source')
        self.store.revise_assertion(self.base.f.admin,self.scope,assertion,body={'text':'Corrected fact'},
            source_id=source['source_id'],source_revision=1,expected_revision=version,
            reason='Fixture',operation_id='alias-new-revision')
        self.assertIn('error',self.feedback(tool_call_id='stale'))
        self.read()
        self.assertIn('error',self.feedback(tool_call_id='stale'))
        self.assertFalse(self.feedback(tool_call_id='new-request')['confidence_increased'])
        self.assertEqual(self.store.db.execute('SELECT COUNT(*) FROM knowledge_feedback').fetchone()[0],1)

    def test_old_add_uses_stable_call_and_new_fact_is_readable_without_fake_trust(self):
        args={'action':'add','content':'A new native legacy fact','category':'project','tags':'compat'}
        missing=json.loads(self.provider.handle_tool_call('fact_store',args))
        self.assertEqual(missing['error'],'LEGACY_OPERATION_ID_REQUIRED')
        first=json.loads(self.provider.handle_tool_call('fact_store',args,tool_call_id='add-call'))
        self.assertEqual((first['fact_id'],first['status']),(9,'added'))
        self.assertEqual(first,json.loads(self.provider.handle_tool_call('fact_store',args,tool_call_id='add-call')))
        duplicate=json.loads(self.provider.handle_tool_call('fact_store',args,tool_call_id='duplicate-call'))
        self.assertEqual(duplicate['fact_id'],9);self.assertTrue(duplicate['already_existed'])
        found=json.loads(self.provider.handle_tool_call('fact_store',{'action':'search','query':'new native'}))
        self.assertEqual(found['results'][0]['fact_id'],9);self.assertIsNone(found['results'][0]['trust_score'])
        self.assertEqual(self.store.db.execute('SELECT COUNT(*) FROM legacy_tool_facts').fetchone()[0],1)

    def test_duplicate_after_negative_feedback_reports_review_required(self):
        item=self.read()['facts'][0]
        json.loads(self.provider.handle_tool_call('fact_feedback',{'action':'unhelpful','fact_id':7},tool_call_id='negative'))
        args={'action':'add','content':item['content']}
        result=json.loads(self.provider.handle_tool_call('fact_store',args,tool_call_id='repeat-held'))
        self.assertEqual(result['status'],'review_required')
        self.assertTrue(result['already_existed'])
        self.assertFalse(result['retrieval_eligible_at_write'])
        self.assertEqual(self.read()['count'],0)

    def test_remove_requires_read_and_replays_lost_reply_without_hiding_readd(self):
        args={'action':'remove','fact_id':7}
        first=json.loads(self.provider.handle_tool_call('fact_store',args,tool_call_id='remove-call'))
        self.assertEqual(first['error'],'LEGACY_READ_REQUIRED')
        item=self.read()['facts'][0];original=self.client.call;lost=False
        def ambiguous(name,args):
            nonlocal lost
            result=original(name,args)
            if name=='legacy_fact_remove' and not lost:
                lost=True;raise ClientError('CLIENT_TRANSPORT_ERROR')
            return result
        with patch.object(self.client,'call',side_effect=ambiguous):
            result=json.loads(self.provider.handle_tool_call('fact_store',args,tool_call_id='remove-call'))
            self.assertEqual(result['error'],'CLIENT_TRANSPORT_ERROR')
            result=json.loads(self.provider.handle_tool_call('fact_store',args,tool_call_id='remove-call'))
            self.assertTrue(result['removed'])
        added=json.loads(self.provider.handle_tool_call('fact_store',{'action':'add','content':item['content']},tool_call_id='readd'))
        self.assertEqual((added['fact_id'],added['status']),(9,'review_required'))
        self.assertEqual(result,json.loads(self.provider.handle_tool_call('fact_store',args,tool_call_id='remove-call')))
        self.assertEqual(self.store.db.execute('SELECT COUNT(*) FROM legacy_fact_withdrawals').fetchone()[0],1)

    def test_update_freezes_read_versions_and_recovers_lost_reply(self):
        args={'action':'update','fact_id':7,'tags':'new metadata'}
        result=json.loads(self.provider.handle_tool_call('fact_store',args,tool_call_id='update-call'))
        self.assertEqual(result['error'],'LEGACY_READ_REQUIRED')
        self.read();original=self.client.call;lost=False
        def ambiguous(name,args):
            nonlocal lost
            result=original(name,args)
            if name=='legacy_fact_update' and not lost:
                lost=True;raise ClientError('CLIENT_TRANSPORT_ERROR')
            return result
        with patch.object(self.client,'call',side_effect=ambiguous):
            self.assertEqual(json.loads(self.provider.handle_tool_call('fact_store',args,tool_call_id='update-call'))['error'],'CLIENT_TRANSPORT_ERROR')
            result=json.loads(self.provider.handle_tool_call('fact_store',args,tool_call_id='update-call'))
            self.assertTrue(result['updated']);self.assertEqual(result['fact_revision'],2)
        stale=json.loads(self.provider.handle_tool_call('fact_store',{'action':'update','fact_id':7,'category':'tool'},tool_call_id='stale-update'))
        self.assertEqual(stale['error'],'CLIENT_REMOTE_ERROR')
        self.assertEqual(self.read()['facts'][0]['fact_revision'],2)
        self.assertEqual(result,json.loads(self.provider.handle_tool_call('fact_store',args,tool_call_id='update-call')))
        corrected=json.loads(self.provider.handle_tool_call('fact_store',{'action':'update','fact_id':7,'content':'Corrected via HTTP alias'},tool_call_id='fresh-update'))
        self.assertEqual(corrected['fact_revision'],3)
        self.read()
        removed=json.loads(self.provider.handle_tool_call('fact_store',{'action':'remove','fact_id':7},tool_call_id='remove-updated'))
        self.assertTrue(removed['removed'])

    def test_explicit_no_vector_mode_preserves_old_probe_related_and_reason_fallback(self):
        provider=NativeHermesProvider(self.client,legacy_instance_id='fixture',legacy_retrieval_mode='legacy-no-vector')
        provider.initialize('no-vector-session');before=self.store.db.total_changes
        for action in ('probe','related','reason'):
            arguments={'action':action,**({'entities':['Cloudflare','unmatched']} if action=='reason' else {'entity':'Cloudflare'})}
            result=json.loads(provider.handle_tool_call('fact_store',arguments))
            self.assertEqual([r['fact_id'] for r in result['results']],[7])
            self.assertEqual(result['method'],'legacy_no_vector_search_fallback')
            self.assertFalse(result['semantic_analysis_performed']);self.assertFalse(result['entity_resolution_performed'])
        self.assertEqual(self.store.db.total_changes,before)
        self.assertIn('legacy lexical search fallback',next(s for s in provider.get_tool_schemas() if s['name']=='fact_store')['description'])

    def test_no_vector_mode_rejects_bad_configuration_and_unvalidated_hrr(self):
        for options in ({'legacy_instance_id':'fixture','legacy_retrieval_mode':'auto'}, {'legacy_retrieval_mode':'legacy-no-vector'}):
            with self.assertRaises(ClientError):NativeHermesProvider(self.client,**options)
        provider=NativeHermesProvider(self.client,legacy_instance_id='fixture',legacy_retrieval_mode='legacy-no-vector')
        original=self.client.call
        def incompatible(name,args):
            if name=='legacy_fact_read' and args.get('action')=='contradict':raise ClientError('LEGACY_HRR_UNSUPPORTED')
            return original(name,args)
        with patch.object(self.client,'call',side_effect=incompatible):
            with self.assertRaises(ClientError):provider.initialize('incompatible')
        self.assertIsNone(provider._schemas)
