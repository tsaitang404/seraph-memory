from test_schema_fixture import without_forgetting_schema
"""First-adoption rich text, uncertain delivery and local atomic binding."""
import json
from contextlib import closing
import sqlite3
import unittest
from unittest.mock import patch
from seraph_platform import PlatformStore,PlatformError
from seraph_platform.legacy_access import LegacyAccess
from seraph_platform.trilium_adoption import TriliumAdoption
from seraph_platform.trilium_connections import TriliumConnections
from seraph_platform.trilium_connector import TriliumConnector
from seraph_platform.trilium_html import decode
from seraph_platform.maintenance import ScopeMaintenance
import test_decision_executor as fixtures
import test_trilium_connector as transport


class AdoptionTests(unittest.TestCase):
    def setUp(self):
        self.f=fixtures.ExecutorTests();self.f.setUp();self.addCleanup(self.f.doCleanups)
        self.f.apply()
        self.store,self.session,self.scope=self.f.store,self.f.session,self.f.scope
        self.entity=LegacyAccess(self.store).note_targets(self.session,self.scope,instance_id='fixture',note_id='unbound')['entity_ids'][0]
        self.remote=transport.ConnectorTests();self.remote.setUp();self.addCleanup(self.remote.tearDown)
        self.raw='<p>原始 <strong>富文本</strong><img src="api/attachments/example/image" /></p><figure class="table"><table><tr><td>Original</td></tr></table></figure>'
        self.remote.reply.update(note_id='unbound',content=self.raw,blob_id='old-blob')
        self.changed=0
        self.remote.respond=self.respond
        self.registry=TriliumConnections(self.store)
        self.registry.configure(self.session,self.scope,instance_id='fixture',endpoint=self.remote.endpoint,
            credential_ref='secret://fixture',expected_revision=0,enabled=True,mode='read_write',reason='Fixture',operation_id='config')
        self.host=TriliumAdoption(self.store,resolver=lambda _:self.remote.token,read_enabled=True,write_enabled=True)

    def respond(self,payload):
        if payload['action']=='capabilities':
            return 200,dict(protocol='seraph.trilium-cas/1',write_enabled=True,atomic_observe=True,
                concurrency='synchronous_transaction',replay='desired_state',operation_ledger=False)
        if payload['action']=='observe':return 200,self.remote.reply
        if payload['expected_content']!=self.remote.reply['content'] or payload['expected_blob_id']!=self.remote.reply['blob_id']:
            return 409,{'error':'NOTE_CHANGED'}
        self.remote.reply.update(content=payload['content'],blob_id='new-blob');self.changed+=1
        return 200,dict(note_id='unbound',blob_id='new-blob',state='updated')

    def stage(self,**changes):
        args=dict(instance_id='fixture',entity_id=self.entity,note_id='unbound',configuration_revision=1,
                  reason='Explicit review of existing note',operation_id='adopt-stage');args.update(changes)
        return self.host.stage(self.session,self.scope,**args)

    def send(self,intent,**changes):
        args=dict(adoption_id=intent,operation_id='adopt-send');args.update(changes)
        return self.host.send(self.session,self.scope,**args)

    def test_stage_retains_exact_rich_text_send_binds_and_replays(self):
        staged=self.stage();self.assertEqual(staged,self.stage())
        self.assertEqual(self.changed,0)
        intent=self.host.get(self.session,self.scope,adoption_id=staged['adoption_id'])
        self.assertEqual(intent['expected_content'],self.raw)
        self.assertTrue(decode(intent['target_content']).manual_html.endswith(self.raw))
        self.assertTrue(intent['target_content'].endswith(self.raw))
        self.assertEqual(self.store.db.execute('SELECT COUNT(*) FROM trilium_sync_maps').fetchone()[0],0)
        done=self.send(staged['adoption_id']);self.assertEqual(done['state'],'confirmed')
        self.assertEqual(self.changed,1)
        calls=len(self.remote.calls)
        self.assertEqual(done,self.send(staged['adoption_id']))
        self.assertEqual(len(self.remote.calls),calls)
        self.assertTrue(decode(self.remote.reply['content']).manual_html.endswith(self.raw))
        self.assertEqual(self.store.db.execute('SELECT COUNT(*) FROM trilium_sync_maps').fetchone()[0],1)
        for table in ('trilium_adoptions','trilium_adoption_attempts','trilium_adoption_confirmations'):
            with self.assertRaises(sqlite3.IntegrityError):self.store.db.execute('DELETE FROM '+table)

    def test_lost_response_and_crash_after_remote_write_recovers_without_resend(self):
        staged=self.stage()['adoption_id']
        # Simulate a process failure after the remote accepted CAS and before local confirmation.
        compare=TriliumConnector.compare_replace
        def interrupted(client,**kwargs):
            compare(client,**kwargs)
            raise RuntimeError('synthetic host interruption')
        with patch.object(TriliumConnector,'compare_replace',interrupted):
            with self.assertRaises(RuntimeError):self.send(staged)
        self.assertEqual(self.changed,1)
        self.assertEqual(self.store.db.execute('SELECT COUNT(*) FROM trilium_sync_maps').fetchone()[0],0)
        with self.assertRaises(PlatformError) as caught:
            ScopeMaintenance(self.store).configure(self.session,self.scope,frozen=True,expected_revision=0,
                reason='Must drain adoption',operation_id='freeze-unresolved')
        self.assertEqual(caught.exception.code,'SCOPE_REMOTE_NOT_QUIET')
        from seraph_platform.importer import OfflineImporter
        with self.assertRaises(PlatformError) as rollback:
            OfflineImporter(self.store).rollback(self.session,self.f.batch)
        self.assertEqual(rollback.exception.code,'SCOPE_REMOTE_NOT_QUIET')
        reopened=PlatformStore(self.f.path)
        try:
            host=TriliumAdoption(reopened,resolver=lambda _:self.remote.token,read_enabled=True)
            result=host.confirm(self.session,self.scope,adoption_id=staged,operation_id='recover-adoption')
            self.assertEqual(result['state'],'confirmed');self.assertEqual(self.changed,1)
            self.assertEqual(result,host.confirm(self.session,self.scope,adoption_id=staged,operation_id='recover-adoption'))
            self.assertTrue(ScopeMaintenance(reopened).configure(self.session,self.scope,frozen=True,expected_revision=0,
                reason='Confirmed adoption is quiet',operation_id='freeze-confirmed')['frozen'])
        finally:reopened.close()

    def test_crash_before_send_never_automatically_resends(self):
        staged=self.stage()['adoption_id']
        with patch.object(TriliumConnector,'compare_replace',side_effect=RuntimeError('before network')):
            with self.assertRaises(RuntimeError):self.send(staged)
        calls=len(self.remote.calls)
        self.assertEqual(self.send(staged)['state'],'expected_present')
        self.assertEqual(self.changed,0)
        self.assertGreater(len(self.remote.calls),calls)  # observation only
        with self.assertRaises(PlatformError):self.send(staged,operation_id='another-send')
        self.assertEqual(self.changed,0)

    def test_human_change_or_stale_knowledge_does_not_bind_or_overwrite(self):
        staged=self.stage()['adoption_id']
        self.remote.reply.update(content=self.raw+'<p>Human change</p>',blob_id='human')
        self.assertEqual(self.send(staged)['state'],'conflict');self.assertEqual(self.changed,0)
        self.assertEqual(self.store.db.execute('SELECT COUNT(*) FROM trilium_sync_maps').fetchone()[0],0)
        self.store.revise_entity(self.session,self.scope,self.entity,name='New name',description='',
            expected_revision=1,reason='Concurrent local correction',operation_id='edit')
        with self.assertRaises(PlatformError) as caught:self.send(staged,operation_id='stale-send')
        self.assertEqual(caught.exception.code,'TRILIUM_ADOPTION_STALE')

    def test_unreviewed_identity_default_gates_and_duplicate_stage(self):
        disabled=TriliumAdoption(self.store)
        with self.assertRaises(PlatformError):disabled.stage(self.session,self.scope,instance_id='fixture',entity_id=self.entity,
            note_id='unbound',configuration_revision=1,reason='Fixture',operation_id='disabled')
        self.assertEqual(self.remote.calls,[])
        event=self.store.db.execute("SELECT event_id FROM migration_decision_heads WHERE batch_id=? AND review_id='note:unbound'",(self.f.batch,)).fetchone()[0]
        self.f.executor.compensate(self.session,self.f.batch,'note:unbound',expected_head=event,reason='Unresolved identity',operation_id='undo')
        with self.assertRaises(PlatformError):self.stage()
        self.assertEqual(self.remote.calls,[])

    def test_cancel_unattempted_stale_plan_preserves_evidence_and_allows_new_stage(self):
        intent_id=self.stage()['adoption_id']
        intent=self.host.get(self.session,self.scope,adoption_id=intent_id)
        self.store.revise_entity(self.session,self.scope,self.entity,name='Reviewed correction',description='',
            expected_revision=1,reason='Changed before adoption',operation_id='correct')
        args=dict(adoption_id=intent_id,expected_content_digest=intent['content_digest'],
                  reason='Replan against corrected knowledge',operation_id='cancel')
        cancelled=self.host.cancel(self.session,self.scope,**args)
        self.assertEqual(cancelled,self.host.cancel(self.session,self.scope,**args))
        self.assertEqual(self.changed,0)
        replacement=self.stage(operation_id='replacement-stage')['adoption_id']
        self.assertNotEqual(intent_id,replacement)
        self.assertEqual(self.host.get(self.session,self.scope,adoption_id=intent_id)['expected_content'],self.raw)
        with self.assertRaises(PlatformError):self.send(intent_id)
        self.assertEqual(self.send(replacement)['state'],'confirmed')
        attempted=self.host.get(self.session,self.scope,adoption_id=replacement)
        with self.assertRaises(PlatformError):self.host.cancel(self.session,self.scope,
            adoption_id=replacement,expected_content_digest=attempted['content_digest'],reason='Not allowed',operation_id='cancel-attempt')

    def test_actual_mcp_stage_get_send_and_followup_sync(self):
        import hashlib,http.client,threading
        from seraph_platform.service import ToolService,Credential,local_server
        token='synthetic-adoption-mcp-token-123456789'
        credential=Credential(hashlib.sha256(token.encode()).hexdigest(),self.session.principal_id,
                              frozenset([self.scope]),self.store.clock()+3600)
        service=ToolService(self.store,[credential],trilium_resolver=lambda _:self.remote.token,
                            trilium_read_enabled=True,trilium_write_enabled=True)
        server=local_server(service)
        thread=threading.Thread(target=server.serve_forever,kwargs={'poll_interval':.01},daemon=True);thread.start()
        def stop():server.shutdown();thread.join(5);server.server_close()
        self.addCleanup(stop)
        def call(name,**args):
            connection=http.client.HTTPConnection('127.0.0.1',server.server_port,timeout=5)
            try:
                connection.request('POST','/mcp',json.dumps({'jsonrpc':'2.0','id':1,'method':'tools/call',
                    'params':{'name':name,'arguments':dict(scope_id=self.scope,**args)}}),
                    {'Authorization':'Bearer '+token,'Content-Type':'application/json',
                     'Accept':'application/json, text/event-stream','MCP-Protocol-Version':'2025-11-25'})
                response=connection.getresponse();self.assertEqual(response.status,200)
                result=json.loads(response.read())['result'];self.assertFalse(result['isError'],result)
                return json.loads(result['content'][0]['text'])
            finally:connection.close()
        staged=call('trilium_adoption_stage',instance_id='fixture',entity_id=self.entity,note_id='unbound',
                    configuration_revision=1,reason='MCP reviewed adoption',operation_id='mcp-stage')
        intent=call('trilium_adoption_get',adoption_id=staged['adoption_id'])
        self.assertEqual(intent['expected_content'],self.raw)
        result=call('trilium_adoption_send',adoption_id=staged['adoption_id'],operation_id='mcp-send')
        self.assertEqual(result['state'],'confirmed');self.assertEqual(self.changed,1)
        plan=call('trilium_note_observe',instance_id='fixture',configuration_revision=1,
                  mapping_id=result['mapping_id'],expected_revision=1,operation_id='followup-observe')
        self.assertEqual(plan['plan']['status'],'unchanged')

    def test_schema28_upgrade_preserves_existing_identity_and_source_history(self):
        before={name:[tuple(row) for row in self.store.db.execute('SELECT * FROM '+name)] for name in
                ('entities','entity_keys','entity_revisions','sources','source_revisions','migration_decision_events')}
        self.store.close()
        with closing(sqlite3.connect(self.f.path)) as db, db:
            for name in ('trilium_adoption_cancellations','trilium_adoption_confirmations','trilium_adoption_attempts','trilium_adoptions'):
                db.execute('DROP TABLE '+name)
            for plugin_table in ('plugin_sync_results', 'plugin_sync_attempts', 'plugin_document_baselines', 'plugin_documents', 'plugin_runtime_state', 'plugin_heads', 'plugin_revisions'):
                db.execute('DROP TABLE '+plugin_table)
            for delivery_table in ('gateway_authorization_bindings','gateway_session_cleanups','gateway_call_executors','gateway_approval_reconciliations','gateway_call_reconciliations','gateway_call_results','gateway_approval_uses','gateway_call_attempts','gateway_calls','gateway_call_approvals','gateway_route_heads','gateway_route_revisions','gateway_verifications','gateway_observations','gateway_requests','gateway_upstream_heads','gateway_upstream_revisions','plugin_state_heads','plugin_state_revisions','skill_git_publication_links','git_publication_confirmations','git_publication_check_results','git_publication_attempt_results','git_publication_attempts','git_publication_approvals','git_publication_preparations','git_publication_tasks','git_publications','skill_git_link_observations','git_repository_observations','git_repository_requests','skill_git_links','profile_binding_heads','profile_binding_revisions','profile_delivery_requests'):
                db.execute('DROP TABLE '+delivery_table)
            without_forgetting_schema(db);db.execute("DELETE FROM platform_meta WHERE key='migration_43_digest'");db.execute("DELETE FROM platform_meta WHERE key='migration_42_digest'");db.execute("DELETE FROM platform_meta WHERE key='migration_41_digest'")
            db.execute("DELETE FROM platform_meta WHERE key='migration_40_digest'")
            db.execute("DELETE FROM platform_meta WHERE key='migration_39_digest'")
            db.execute("DELETE FROM platform_meta WHERE key='migration_38_digest'")
            db.execute("DELETE FROM platform_meta WHERE key='migration_37_digest'")
            db.execute("DELETE FROM platform_meta WHERE key='migration_36_digest'")
            db.execute("DELETE FROM platform_meta WHERE key='migration_35_digest'")
            db.execute("DELETE FROM platform_meta WHERE key='migration_34_digest'")
            db.execute("DELETE FROM platform_meta WHERE key='migration_33_digest'")
            db.execute("DELETE FROM platform_meta WHERE key='migration_32_digest'")
            for profile_table in ('profile_selection_revisions','profile_selections','profile_file_revisions','profile_files','profile_preset_revisions','profile_presets'):
                db.execute('DROP TABLE '+profile_table)
            db.execute("DELETE FROM platform_meta WHERE key='migration_31_digest'")
            db.execute("DELETE FROM platform_meta WHERE key='migration_30_digest'")
            db.execute("DELETE FROM platform_meta WHERE key='migration_29_digest'")
            db.execute("UPDATE platform_meta SET value='28' WHERE key='schema_version'")
        reopened=PlatformStore(self.f.path)
        try:
            for name,rows in before.items():self.assertEqual(rows,[tuple(row) for row in reopened.db.execute('SELECT * FROM '+name)])
            self.assertEqual(reopened.db.execute('SELECT COUNT(*) FROM trilium_adoptions').fetchone()[0],0)
            self.assertEqual(reopened.db.execute('PRAGMA integrity_check').fetchone()[0],'ok')
            self.assertEqual(reopened.db.execute('PRAGMA foreign_key_check').fetchall(),[])
        finally:reopened.close()

    def test_lost_http_response_is_confirmed_without_duplicate_remote_mutation(self):
        intent=self.stage()['adoption_id']
        self.remote.drop_write_reply=True
        self.assertEqual(self.send(intent)['state'],'confirmed')
        self.assertEqual(self.changed,1)
        self.assertEqual(self.store.db.execute('SELECT COUNT(*) FROM trilium_adoption_attempts').fetchone()[0],1)

    def test_failure_after_local_bind_rolls_back_mapping_and_confirmation(self):
        intent=self.stage()['adoption_id']
        original=self.host.mapping.bind
        def interrupted(*args,**kwargs):
            original(*args,**kwargs)
            raise RuntimeError('synthetic local failure after bind')
        with patch.object(self.host.mapping,'bind',side_effect=interrupted):
            with self.assertRaises(RuntimeError):self.send(intent)
        self.assertEqual(self.changed,1)
        self.assertEqual(self.store.db.execute('SELECT COUNT(*) FROM trilium_sync_maps').fetchone()[0],0)
        self.assertEqual(self.store.db.execute('SELECT COUNT(*) FROM trilium_adoption_confirmations').fetchone()[0],0)
        self.assertEqual(self.send(intent)['state'],'confirmed')
        self.assertEqual(self.changed,1)

    def test_already_managed_note_is_not_wrapped_again(self):
        from seraph_platform.trilium_mapping import TriliumMapping
        from seraph_platform.trilium_html import compose
        document=TriliumMapping(self.store).snapshot(self.session,self.scope,self.entity)['document']
        self.remote.reply['content']=compose(document,manual_html=self.raw)
        with self.assertRaises(PlatformError) as caught:self.stage()
        self.assertEqual(caught.exception.code,'TRILIUM_TEMPLATE_EXISTS')
        self.assertEqual(self.changed,0)
        self.assertEqual(self.store.db.execute('SELECT COUNT(*) FROM trilium_adoptions').fetchone()[0],0)
