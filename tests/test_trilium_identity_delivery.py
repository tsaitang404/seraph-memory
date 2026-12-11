"""Actual synthetic loopback CAS, crash recovery and exact local confirmation."""
import json,unittest
from contextlib import closing
from unittest.mock import patch
from seraph_platform import PlatformStore,PlatformError
from seraph_platform.core import request_authority
from seraph_platform.trilium_identity_delivery import TriliumIdentityDelivery
from seraph_platform.trilium_connector import TriliumConnector
from seraph_platform.trilium_mapping import TriliumMapping
from seraph_platform.trilium_html import decode
from seraph_platform.legacy_access import LegacyAccess
from seraph_platform.sync_identity_interlock import inspect_sync_interlock
from seraph_platform.maintenance import ScopeMaintenance
import test_trilium_identity_intents as fixtures


class IdentityDeliveryTests(unittest.TestCase):
    def setUp(self):
        h=self.h=fixtures.IdentityIntentTests();h.setUp();self.addCleanup(h.doCleanups)
        self.store,self.session,self.scope=h.store,h.session,h.scope
        self.merged=h.f.f;self.mapping=h.f.mapping;self.remote=h.remote
        self.staged=h.stage();self.changed=0
        self.remote.respond=self.respond
        self.api=TriliumIdentityDelivery(self.store,resolver=lambda _:self.remote.token,read_enabled=True,write_enabled=True)

    def respond(self,payload):
        if payload['action']=='capabilities':
            return 200,dict(protocol='seraph.trilium-cas/1',write_enabled=True,atomic_observe=True,
                concurrency='synchronous_transaction',replay='desired_state',operation_ledger=False)
        if payload['action']=='observe':return 200,self.remote.reply
        if payload['expected_blob_id']!=self.remote.reply['blob_id'] or payload['expected_content']!=self.remote.reply['content']:
            return 409,{'error':'NOTE_CHANGED'}
        self.remote.reply.update(content=payload['content'],blob_id='confirmed-blob');self.changed+=1
        return 200,dict(note_id='hostNote',blob_id='confirmed-blob',state='updated')

    def args(self,operation):
        return dict(review_id=self.staged['review_id'],expected_content_digest=self.staged['content_digest'],operation_id=operation)

    def send(self):return self.api.send(self.session,self.scope,**self.args('identity-send'))
    def confirm(self,api=None):return (api or self.api).confirm(self.session,self.scope,**self.args('identity-confirm'))
    def interlock(self):
        with self.store.transaction(read_only=True):return inspect_sync_interlock(self.store,self.scope,self.merged.ids)

    def test_one_shot_cas_atomically_rebinds_existing_mapping_and_preserves_import_evidence(self):
        tables=('trilium_notes','trilium_bindings','import_items','legacy_refs')
        before={table:[tuple(row) for row in self.store.db.execute('SELECT * FROM '+table)] for table in tables}
        raw=self.remote.reply['content'];result=self.send()
        self.assertEqual(result['state'],'confirmed');self.assertEqual(result['mapping_id'],self.mapping)
        self.assertEqual(result['mapping_revision'],2);self.assertFalse(result['sync_resumed']);self.assertEqual(self.changed,1)
        self.assertEqual(decode(raw).manual_html,decode(self.remote.reply['content']).manual_html)
        current=TriliumMapping(self.store).get(self.session,self.scope,mapping_id=self.mapping)
        self.assertEqual(current['entity_id'],self.merged.ids[1]);self.assertEqual(current['revision'],2)
        self.assertFalse(current['sync_write_blocked']);self.assertTrue(current['sync_identity_admission']['resume_eligible'])
        binding=LegacyAccess(self.store).note_targets(self.session,self.scope,instance_id='merge-import',note_id='hostNote')
        self.assertEqual(binding['entity_ids'],[self.merged.ids[1]]);self.assertIsNotNone(binding['event_id'])
        for table,rows in before.items():self.assertEqual(rows,[tuple(row) for row in self.store.db.execute('SELECT * FROM '+table)])
        calls=len(self.remote.calls);self.assertEqual(self.send(),result);self.assertEqual(calls,len(self.remote.calls))
        self.assertEqual(self.store.db.execute('SELECT COUNT(*) FROM trilium_identity_review_attempts').fetchone()[0],1)
        self.assertFalse(self.interlock()['blocked']);self.assertFalse(self.store.db.execute('PRAGMA foreign_key_check').fetchall())

    def test_crash_after_remote_write_recovers_after_reopen_without_resending(self):
        native=TriliumConnector.compare_replace
        def crash(client,**kwargs):native(client,**kwargs);raise RuntimeError('Synthetic crash after CAS')
        with patch.object(TriliumConnector,'compare_replace',crash),self.assertRaises(RuntimeError):self.send()
        self.assertEqual(self.changed,1);self.assertTrue(self.interlock()['blocked'])
        self.assertEqual(self.store.db.execute('SELECT revision FROM trilium_sync_maps WHERE id=?',(self.mapping,)).fetchone()[0],1)
        with closing(PlatformStore(self.store.path)) as reopened:
            api=TriliumIdentityDelivery(reopened,resolver=lambda _:self.remote.token,read_enabled=True)
            result=api.confirm(self.session,self.scope,**self.args('recover-confirm'))
            self.assertEqual(result['state'],'confirmed');self.assertEqual(self.changed,1)
        self.assertFalse(self.interlock()['blocked'])

    def test_crash_before_network_does_not_resend_and_prevents_barriers_rollback_and_identity_change(self):
        with patch.object(TriliumConnector,'compare_replace',side_effect=RuntimeError('Synthetic crash before CAS')),self.assertRaises(RuntimeError):self.send()
        self.assertEqual(self.changed,0);self.assertEqual(self.send()['state'],'expected_present')
        self.assertEqual(self.changed,0);self.assertTrue(self.interlock()['blocked'])
        # A different operation is still observation-only for this same intent.
        self.assertEqual(self.api.send(self.session,self.scope,**self.args('another-send'))['state'],'expected_present')
        self.assertEqual(self.changed,0)
        with self.assertRaises(PlatformError) as error:
            ScopeMaintenance(self.store).configure(self.session,self.scope,frozen=True,expected_revision=0,reason='Synthetic barrier',operation_id='freeze')
        self.assertEqual(error.exception.code,'SCOPE_REMOTE_NOT_QUIET')
        from seraph_platform.importer import OfflineImporter
        with self.assertRaises(PlatformError) as error:OfflineImporter(self.store).rollback(self.session,self.merged.batch)
        self.assertEqual(error.exception.code,'SCOPE_REMOTE_NOT_QUIET')
        from seraph_platform.entity_redirects import EntityRedirects
        with self.store.transaction(),self.assertRaises(PlatformError) as error:
            EntityRedirects(self.store)._append_in_transaction(self.session,self.scope,source_id=self.merged.ids[0],target_id=None,
                state='released',expected_redirect_revision=1,expected_source_revision=1,expected_target_revision=None,
                reason='Synthetic forbidden release',operation_id='release')
        self.assertEqual(error.exception.code,'SYNC_IDENTITY_IN_FLIGHT')

    def test_human_change_is_not_overwritten_or_confirmed(self):
        self.remote.reply.update(content=self.remote.reply['content']+'<p>Human correction</p>',blob_id='human-blob')
        self.assertEqual(self.send()['state'],'conflict');self.assertEqual(self.changed,0)
        self.assertEqual(self.store.db.execute('SELECT COUNT(*) FROM trilium_identity_review_attempts').fetchone()[0],0)
        self.assertEqual(self.store.db.execute('SELECT revision FROM trilium_sync_maps WHERE id=?',(self.mapping,)).fetchone()[0],1)

    def test_missing_host_write_gate_limited_permissions_and_bad_digest_never_deliver(self):
        disabled=TriliumIdentityDelivery(self.store)
        with self.assertRaises(PlatformError):disabled.send(self.session,self.scope,**self.args('disabled'))
        with request_authority([self.scope],['read','write','admin']),self.assertRaises(PlatformError):self.send()
        with self.assertRaises(PlatformError):self.api.send(self.session,self.scope,**(self.args('bad-digest')|{'expected_content_digest':'0'*64}))
        self.assertEqual(self.changed,0)
        self.assertEqual(self.store.db.execute('SELECT COUNT(*) FROM trilium_identity_review_attempts').fetchone()[0],0)

    def test_local_commit_failure_keeps_old_binding_and_mapping_and_recovers_without_cas(self):
        native=TriliumMapping._append
        def crash(mapping,*args,**kwargs):native(mapping,*args,**kwargs);raise RuntimeError('Synthetic before confirmation commit')
        with patch.object(TriliumMapping,'_append',crash),self.assertRaises(RuntimeError):self.send()
        self.assertEqual(self.changed,1)
        self.assertEqual(self.store.db.execute('SELECT revision,entity_id FROM trilium_sync_maps WHERE id=?',(self.mapping,)).fetchone()[:],(1,self.merged.ids[0]))
        self.assertEqual(LegacyAccess(self.store).note_targets(self.session,self.scope,instance_id='merge-import',note_id='hostNote')['entity_ids'],[self.merged.ids[0]])
        self.assertEqual(self.store.db.execute('SELECT COUNT(*) FROM trilium_identity_review_confirmations').fetchone()[0],0)
        self.assertTrue(self.interlock()['blocked']);self.assertEqual(self.confirm()['state'],'confirmed');self.assertEqual(self.changed,1)

    def test_local_change_during_cas_rejects_stale_confirmation_and_keeps_uncertainty(self):
        native=self.respond
        def respond(payload):
            result=native(payload)
            if payload['action']=='compare_replace':
                self.store.revise_entity(self.session,self.scope,self.merged.ids[1],name='Concurrent edit',description='',
                    expected_revision=1,reason='Synthetic concurrent correction',operation_id='concurrent-cas-edit')
            return result
        self.remote.respond=respond
        with self.assertRaises(PlatformError) as error:self.send()
        self.assertEqual(error.exception.code,'REVISION_CONFLICT');self.assertEqual(self.changed,1)
        self.assertTrue(self.interlock()['blocked']);self.assertEqual(self.store.db.execute('SELECT COUNT(*) FROM trilium_identity_review_confirmations').fetchone()[0],0)

    def test_lost_cas_reply_is_confirmed_by_fresh_read_not_retransmitted(self):
        self.remote.drop_write_reply=True
        self.assertEqual(self.send()['state'],'confirmed');self.assertEqual(self.changed,1)
        writes=[call for call in self.remote.calls if call[-1]['action']=='compare_replace']
        self.assertEqual(len(writes),1)
        rows=self.store.db.execute('SELECT state,error_code FROM trilium_identity_review_observations ORDER BY revision').fetchall()
        self.assertIn(('unavailable','TRILIUM_TRANSPORT_ERROR'),[tuple(row) for row in rows])
        self.assertEqual(rows[-1]['state'],'target_present');self.assertFalse(self.interlock()['blocked'])

    def test_human_change_after_preflight_causes_cas_conflict_and_retains_pending_attempt(self):
        native=self.respond
        def respond(payload):
            result=native(payload)
            if payload['action']=='capabilities':self.remote.reply.update(content=self.remote.reply['content']+'<p>Concurrent human</p>',blob_id='human-concurrent')
            return result
        self.remote.respond=respond
        self.assertEqual(self.send()['state'],'conflict');self.assertEqual(self.changed,0)
        self.assertTrue(self.interlock()['blocked'])
        value=self.h.api.get(self.session,self.scope,review_id=self.staged['review_id'])
        self.assertEqual(value['state'],'attempted');self.assertEqual(value['latest_observation']['state'],'conflict')
        self.assertNotIn('Concurrent human',json.dumps(value))

    def test_read_gate_and_cancellation_prevent_observation(self):
        calls=len(self.remote.calls)
        with self.assertRaises(PlatformError) as error:self.confirm(TriliumIdentityDelivery(self.store))
        self.assertEqual(error.exception.code,'TRILIUM_HOST_READ_DISABLED')
        self.h.api.cancel(self.session,self.scope,review_id=self.staged['review_id'],expected_content_digest=self.staged['content_digest'],
            reason='Synthetic cancelled',operation_id='cancel-delivery')
        with self.assertRaises(PlatformError) as error:self.send()
        self.assertEqual(error.exception.code,'TRILIUM_IDENTITY_REVIEW_CANCELLED');self.assertEqual(len(self.remote.calls),calls)

    def test_confirmed_history_replay_still_checks_delegated_permissions(self):
        self.send();calls=len(self.remote.calls)
        with request_authority([self.scope],['read','admin']),self.assertRaises(PlatformError):self.send()
        with request_authority([self.scope],['read','admin']),self.assertRaises(PlatformError):self.confirm()
        self.assertEqual(len(self.remote.calls),calls)

    def test_changed_confirmation_baseline_cannot_retire_the_interlock(self):
        self.send()
        self.store.db.execute('UPDATE trilium_sync_baselines SET remote_revision=? WHERE mapping_id=? AND revision=2',
            ('synthetic-corrupted-proof',self.mapping))
        with self.assertRaises(PlatformError) as error:self.interlock()
        self.assertEqual(error.exception.code,'MAPPING_INTEGRITY')
        with self.assertRaises(PlatformError) as error:self.confirm()
        self.assertEqual(error.exception.code,'MAPPING_INTEGRITY')

    def test_complete_attempt_inventory_refuses_partial_results(self):
        fixture=self.h.f
        with self.store.transaction():
            for i in range(1001):
                fixture.record(id='budget-review-'+str(i),operation_id='budget-stage-'+str(i))
                fixture.values['id']='budget-review-'+str(i);fixture.attempt('budget-attempt-'+str(i))
        with self.assertRaises(PlatformError) as error:self.interlock()
        self.assertEqual(error.exception.code,'MERGE_PREVIEW_LIMIT')

    def test_reused_mapping_for_another_note_is_not_a_valid_confirmation(self):
        self.send()
        self.store.db.execute('UPDATE trilium_sync_maps SET note_id=? WHERE id=?',('zz-target-note',self.mapping))
        with self.assertRaises(PlatformError) as error:self.confirm()
        self.assertEqual(error.exception.code,'MAPPING_INTEGRITY')
        with self.assertRaises(PlatformError) as error:self.interlock()
        self.assertEqual(error.exception.code,'MAPPING_INTEGRITY')

    def test_actual_authenticated_mcp_send_and_http_confirmation_use_existing_authority(self):
        import hashlib,http.client,threading
        from seraph_platform.service import ToolService,Credential,local_server
        from seraph_platform.client import PlatformClient
        token='synthetic-identity-delivery-full-token-123';limited='synthetic-identity-delivery-limited-token-123'
        creds=[Credential(hashlib.sha256(value.encode()).hexdigest(),self.session.principal_id,frozenset({self.scope}),
            self.store.clock()+900,permissions=frozenset(rights)) for value,rights in
            ((token,['read','write','accept','admin']),(limited,['read','admin']))]
        service=ToolService(self.store,creds,trilium_resolver=lambda _:self.remote.token,trilium_read_enabled=True,trilium_write_enabled=True)
        server=local_server(service);thread=threading.Thread(target=server.serve_forever,kwargs={'poll_interval':.01},daemon=True);thread.start()
        def rpc(name,args,credential=token,expected_status=200):
            conn=http.client.HTTPConnection('127.0.0.1',server.server_port,timeout=10)
            conn.request('POST','/mcp',json.dumps({'jsonrpc':'2.0','id':'identity-delivery','method':'tools/call',
                'params':{'name':name,'arguments':{'scope_id':self.scope,**args}}}),
                {'Authorization':'Bearer '+credential,'Content-Type':'application/json',
                 'Accept':'application/json, text/event-stream','MCP-Protocol-Version':'2025-11-25'})
            try:
                response=conn.getresponse();body=json.loads(response.read());self.assertEqual(response.status,expected_status,body)
                return body['result'] if expected_status==200 else body
            finally:conn.close()
        try:
            before=len(self.remote.calls)
            denied=rpc('trilium_identity_review_send',self.args('mcp-denied'),limited,expected_status=400)
            self.assertEqual(denied['error'],'INSUFFICIENT_SCOPE');self.assertEqual(len(self.remote.calls),before)
            delivered=rpc('trilium_identity_review_send',self.args('mcp-send'))
            self.assertFalse(delivered['isError']);self.assertEqual(json.loads(delivered['content'][0]['text'])['state'],'confirmed')
            self.assertEqual(self.changed,1)
            client=PlatformClient(f'http://127.0.0.1:{server.server_port}',self.scope,'secret://synthetic-delivery',lambda _:token)
            calls=len(self.remote.calls)
            confirmed=client.call('trilium_identity_review_confirm',self.args('http-confirm'))
            self.assertEqual(confirmed['state'],'confirmed');self.assertTrue(confirmed['confirmation_is_historical'])
            self.assertEqual(len(self.remote.calls),calls)
            metadata=client.call('trilium_identity_review_get',{'review_id':self.staged['review_id']})
            self.assertEqual(metadata['latest_observation']['state'],'target_present');self.assertFalse(metadata['sync_resumed'])
        finally:server.shutdown();thread.join();server.server_close()
