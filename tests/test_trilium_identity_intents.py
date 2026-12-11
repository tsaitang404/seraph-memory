"""Synthetic loopback observations and durable review staging; no delivery."""
import json,unittest
from contextlib import closing
from unittest.mock import patch
from seraph_platform import PlatformStore,PlatformError
from seraph_platform.core import request_authority
from seraph_platform.trilium_connections import TriliumConnections
from seraph_platform.trilium_identity_intents import TriliumIdentityIntents
from seraph_platform.trilium_identity_review import TriliumIdentityReview
from seraph_platform.trilium_html import compose,decode
import test_trilium_identity_review_storage as fixtures
import test_trilium_connector as transport


class IdentityIntentTests(unittest.TestCase):
    def setUp(self):
        f=self.f=fixtures.IdentityReviewStorageTests();f.note_id='hostNote';f.setUp();self.addCleanup(f.doCleanups)
        self.store,self.session,self.scope=f.store,f.session,f.scope
        remote=self.remote=transport.ConnectorTests();remote.setUp();self.addCleanup(remote.tearDown)
        # This synthetic baseline was bound with a bare manual paragraph. Use
        # bare managed tables so its opaque region exactly matches that baseline.
        raw=f.values['expected_content'].replace('<figure class="table">','').replace('</figure>','')
        remote.reply.update(note_id='hostNote',blob_id='synthetic-v1',content=raw)
        TriliumConnections(self.store).configure(self.session,self.scope,instance_id='merge-import',endpoint=remote.endpoint,
            credential_ref='secret://synthetic-loopback-only',expected_revision=1,enabled=True,mode='read_write',reason='Synthetic loopback',operation_id='review-loopback')
        self.api=TriliumIdentityIntents(self.store,resolver=lambda _:remote.token,read_enabled=True)
        self.plan=self.preview()

    def preview(self):
        return TriliumIdentityReview(self.store).preview(self.session,self.scope,mapping_id=self.f.mapping,expected_revision=1)

    def stage(self,**changes):
        args=dict(mapping_id=self.f.mapping,expected_revision=1,plan_digest=self.plan['plan_digest'],configuration_revision=2,
            decision_source_id=self.f.f.proof['source_id'],decision_source_revision=1,reason='Synthetic explicit review',operation_id='review-stage')
        args.update(changes)
        return self.api.stage(self.session,self.scope,**args)

    def test_stage_persists_exact_content_and_idempotent_receipt_without_send(self):
        result=self.stage();calls=len(self.remote.calls)
        self.assertEqual(self.stage(),result);self.assertEqual(len(self.remote.calls),calls)
        row=self.store.db.execute('SELECT * FROM trilium_identity_reviews').fetchone()
        self.assertEqual(row['expected_content'],self.remote.reply['content'])
        self.assertEqual(decode(row['target_content']).manual_html,decode(row['expected_content']).manual_html)
        self.assertEqual(decode(row['target_content']).document['entity_id'],self.f.f.ids[1])
        self.assertEqual(row['original_entity_id'],self.f.f.ids[0]);self.assertEqual(row['mapping_id'],self.f.mapping)
        self.assertTrue(all(call[-1]['action']=='observe' for call in self.remote.calls))
        self.assertEqual(self.store.db.execute('SELECT COUNT(*) FROM trilium_identity_review_attempts').fetchone()[0],0)
        self.assertTrue(self.f.sync.get(self.session,self.scope,mapping_id=self.f.mapping)['sync_write_blocked'])
        with closing(PlatformStore(self.store.path)) as reopened:
            read=TriliumIdentityIntents(reopened).get(self.session,self.scope,review_id=result['review_id'])
            self.assertEqual(read['state'],'staged');self.assertEqual(read['content_digest'],result['content_digest'])
            serialized=json.dumps(read)
            for hidden in ('expected_content','target_content','credential_ref','Synthetic manual','synthetic-loopback-only'):
                self.assertNotIn(hidden,serialized)

    def test_duplicate_stage_reuses_existing_intent_and_cancellation_allows_new_stage(self):
        result=self.stage()
        with self.assertRaises(PlatformError) as error:self.stage(operation_id='different-stage')
        self.assertEqual(error.exception.code,'TRILIUM_IDENTITY_REVIEW_EXISTS')
        args=dict(review_id=result['review_id'],expected_content_digest=result['content_digest'],reason='Synthetic cancellation',operation_id='cancel-stage')
        cancelled=self.api.cancel(self.session,self.scope,**args)
        self.assertEqual(cancelled,self.api.cancel(self.session,self.scope,**args))
        with request_authority([self.scope],['read','admin']),self.assertRaises(PlatformError):
            self.api.cancel(self.session,self.scope,**args)
        self.assertEqual(self.api.get(self.session,self.scope,review_id=result['review_id'])['state'],'cancelled')
        next_intent=self.stage(operation_id='replacement-stage')
        self.assertNotEqual(next_intent['review_id'],result['review_id'])

    def test_remote_blob_managed_or_manual_changes_never_stage(self):
        original=dict(self.remote.reply)
        managed=json.loads(json.dumps(self.f.document));managed['entity']['name']='Human edit'
        for changes in ({'blob_id':'new-blob'}, {'content':original['content']+'<p>Human note</p>'},
                {'content':compose(managed,manual_html='<p>Synthetic manual</p>')}):
            self.remote.reply={**original,**changes}
            with self.subTest(changes=list(changes)),self.assertRaises(PlatformError) as error:self.stage()
            self.assertEqual(error.exception.code,'TRILIUM_IDENTITY_REMOTE_CHANGED')
            self.assertEqual(self.store.db.execute('SELECT COUNT(*) FROM trilium_identity_reviews').fetchone()[0],0)

    def test_disabled_host_gate_stale_preview_and_limited_authority_make_no_request(self):
        enabled=self.api;self.api=TriliumIdentityIntents(self.store)
        with self.assertRaises(PlatformError) as error:self.stage()
        self.assertEqual(error.exception.code,'TRILIUM_HOST_READ_DISABLED');self.api=enabled
        with self.assertRaises(PlatformError) as error:self.stage(plan_digest='0'*64)
        self.assertEqual(error.exception.code,'REVISION_CONFLICT')
        with request_authority([self.scope],['read','write']),self.assertRaises(PlatformError):self.stage()
        self.assertEqual(self.remote.calls,[])

    def test_revalidation_after_host_read_rejects_concurrent_local_change(self):
        def respond(payload):
            self.store.revise_entity(self.session,self.scope,self.f.f.ids[1],name='Concurrent correction',description='',
                expected_revision=1,reason='Synthetic concurrent revision',operation_id='concurrent-change')
            return 200,self.remote.reply
        self.remote.respond=respond
        with self.assertRaises(PlatformError) as error:self.stage()
        self.assertEqual(error.exception.code,'REVISION_CONFLICT')
        self.assertEqual(self.store.db.execute('SELECT COUNT(*) FROM trilium_identity_reviews').fetchone()[0],0)

    def test_cancel_requires_exact_digest_and_no_attempt(self):
        result=self.stage()
        args=dict(review_id=result['review_id'],expected_content_digest='0'*64,reason='Synthetic cancel',operation_id='cancel-review')
        with self.assertRaises(PlatformError) as error:self.api.cancel(self.session,self.scope,**args)
        self.assertEqual(error.exception.code,'REVISION_CONFLICT')
        self.f.values['id']=result['review_id'];self.f.attempt()
        args['expected_content_digest']=result['content_digest']
        with self.assertRaises(PlatformError) as error:self.api.cancel(self.session,self.scope,**args)
        self.assertEqual(error.exception.code,'TRILIUM_IDENTITY_REVIEW_NOT_CANCELLABLE')

    def test_atomic_failure_writes_neither_intent_nor_receipt(self):
        original=self.store._command
        def interrupted(session,scope,permission,operation,kind,payload,action):
            def abort():action();raise RuntimeError('Synthetic interruption before commit')
            return original(session,scope,permission,operation,kind,payload,abort)
        with patch.object(self.store,'_command',interrupted),self.assertRaises(RuntimeError):self.stage()
        self.assertEqual(self.store.db.execute('SELECT COUNT(*) FROM trilium_identity_reviews').fetchone()[0],0)
        self.assertIsNone(self.store.db.execute("SELECT 1 FROM operations WHERE operation_id='review-stage'").fetchone())

    def test_unverified_or_retracted_decision_evidence_cannot_authorize_host_read(self):
        source=self.store.record_source(self.session,self.scope,system='manual.identity',external_id='unverified',
            content='Synthetic undecided evidence',operation_id='unverified')
        with self.assertRaises(PlatformError) as error:self.stage(decision_source_id=source['source_id'])
        self.assertEqual(error.exception.code,'IDENTITY_REVIEW_REQUIRED')
        from seraph_platform.trust import EvidenceTrust
        EvidenceTrust(self.store).source_attest(self.session,self.scope,self.f.f.proof['source_id'],source_revision=1,
            expected_attestation_revision=1,status='retracted',origin_family='manual-review',origin_ref='synthetic://retraction',
            reason='Synthetic withdrawn decision',operation_id='withdraw-review-proof')
        with self.assertRaises(PlatformError) as error:self.stage()
        self.assertEqual(error.exception.code,'IDENTITY_REVIEW_REQUIRED');self.assertEqual(self.remote.calls,[])

    def test_operation_reuse_and_cross_scope_reads_fail_without_another_observation(self):
        result=self.stage();calls=len(self.remote.calls)
        with self.assertRaises(PlatformError) as error:self.stage(reason='Different review input')
        self.assertEqual(error.exception.code,'OPERATION_REUSED');self.assertEqual(len(self.remote.calls),calls)
        with self.assertRaises(PlatformError):self.api.get(self.session,self.f.f.f.private,review_id=result['review_id'])
        with request_authority([self.scope],['read']),self.assertRaises(PlatformError):
            self.api.get(self.session,self.scope,review_id=result['review_id'])

    def test_http_tools_use_native_authentication_and_exact_revision_schema(self):
        import hashlib,threading
        from seraph_platform.service import ToolService,Credential,local_server
        from seraph_platform.client import PlatformClient,ClientError
        token='synthetic-review-full-grants-token-123';limited='synthetic-review-read-only-token-123'
        creds=[Credential(hashlib.sha256(value.encode()).hexdigest(),self.session.principal_id,frozenset({self.scope}),
            self.store.clock()+900,permissions=frozenset(rights)) for value,rights in
            ((token,['read','write','accept','admin']),(limited,['read']))]
        service=ToolService(self.store,creds,trilium_resolver=lambda _:self.remote.token,trilium_read_enabled=True)
        descriptor=next(tool for tool in service.descriptors() if tool['name']=='trilium_identity_review_stage')
        for key in ('expected_revision','configuration_revision','decision_source_revision'):
            self.assertEqual(descriptor['inputSchema']['properties'][key]['type'],'integer')
        server=local_server(service);thread=threading.Thread(target=server.serve_forever,kwargs={'poll_interval':.01},daemon=True);thread.start()
        try:
            endpoint=f'http://127.0.0.1:{server.server_port}'
            client=PlatformClient(endpoint,self.scope,'secret://synthetic-review',lambda _:token)
            denied=PlatformClient(endpoint,self.scope,'secret://synthetic-read-only',lambda _:limited)
            args=dict(mapping_id=self.f.mapping,expected_revision=1,plan_digest=self.plan['plan_digest'],configuration_revision=2,
                decision_source_id=self.f.f.proof['source_id'],decision_source_revision=1,reason='Synthetic HTTP review',operation_id='http-review')
            with self.assertRaises(ClientError):denied.call('trilium_identity_review_stage',args)
            self.assertEqual(self.remote.calls,[])
            result=client.call('trilium_identity_review_stage',args)
            self.assertEqual(result['state'],'staged')
            read=client.call('trilium_identity_review_get',{'review_id':result['review_id']})
            self.assertEqual(read['state'],'staged');self.assertNotIn('expected_content',read)
            page=client.call('trilium_identity_review_list',{'mapping_id':self.f.mapping})
            self.assertEqual(page['items'][0]['review_id'],result['review_id'])
            cancelled=client.call('trilium_identity_review_cancel',dict(review_id=result['review_id'],
                expected_content_digest=result['content_digest'],reason='Synthetic HTTP cancellation',operation_id='http-cancel'))
            self.assertEqual(cancelled['state'],'cancelled')
        finally:server.shutdown();thread.join();server.server_close()

    def test_inventory_is_bounded_scoped_and_keeps_cancellation_history(self):
        ids=[]
        for i in range(3):
            result=self.stage(operation_id='inventory-stage-'+str(i));ids.append(result['review_id'])
            self.api.cancel(self.session,self.scope,review_id=result['review_id'],expected_content_digest=result['content_digest'],
                reason='Synthetic inventory history',operation_id='inventory-cancel-'+str(i))
        ids=sorted(ids)  # Fixture clock is fixed; stable ID breaks timestamp ties.
        page=self.api.list(self.session,self.scope,mapping_id=self.f.mapping,limit=2)
        self.assertTrue(page['has_more']);self.assertEqual([row['review_id'] for row in page['items']],ids[:2])
        next_page=self.api.list(self.session,self.scope,mapping_id=self.f.mapping,after=page['cursor'],limit=2)
        self.assertFalse(next_page['has_more']);self.assertEqual([row['review_id'] for row in next_page['items']],ids[2:])
        self.assertTrue(all(row['state']=='cancelled' for row in page['items']+next_page['items']))
        for args in ({'after':'unknown'},{'limit':True},{'limit':101}):
            with self.subTest(args=args),self.assertRaises(PlatformError):self.api.list(self.session,self.scope,mapping_id=self.f.mapping,**args)

    def test_competing_stage_after_observation_keeps_only_one_intent(self):
        winner=[]
        def respond(payload):
            self.remote.respond=None
            winner.append(self.stage(operation_id='competing-stage'))
            return 200,self.remote.reply
        self.remote.respond=respond
        with self.assertRaises(PlatformError) as error:self.stage()
        self.assertEqual(error.exception.code,'TRILIUM_IDENTITY_REVIEW_EXISTS')
        rows=self.store.db.execute('SELECT id FROM trilium_identity_reviews').fetchall()
        self.assertEqual([row[0] for row in rows],[winner[0]['review_id']])
        self.assertIsNone(self.store.db.execute("SELECT 1 FROM operations WHERE operation_id='review-stage'").fetchone())

    def test_host_observation_cannot_run_inside_caller_write_transaction(self):
        with self.store.transaction(),self.assertRaises(PlatformError) as error:self.stage()
        self.assertEqual(error.exception.code,'TRILIUM_IDENTITY_REVIEW_CONTEXT');self.assertEqual(self.remote.calls,[])
