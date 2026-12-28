"""Native post-review sync admission, invalidation and loopback delivery."""
import copy,unittest
from contextlib import closing
from unittest.mock import patch
from seraph_platform import PlatformStore,PlatformError
from seraph_platform.core import request_authority
from seraph_platform.trilium_sync_identity import TriliumSyncIdentity,admission
from seraph_platform.trilium_mapping import TriliumMapping
from seraph_platform.trilium_intents import TriliumWriteIntents
from seraph_platform.trilium_delivery import TriliumPushDelivery
from seraph_platform.trilium_connections import TriliumConnections
from seraph_platform.trilium_html import decode,rewrite
from seraph_platform.trust import EvidenceTrust
from seraph_platform.decision_executor import DecisionExecutor
import test_trilium_identity_delivery as fixtures
import test_entity_merge_imports as imports


class SyncAdmissionTests(unittest.TestCase):
    def setUp(self):
        native=imports.ImportedMergeTests.bind_sync_note
        owner=self
        def bind(imported,index,**kwargs):
            sync,document,mapping=native(imported,index,**kwargs)
            f=imported.f
            owner.old_plan=sync.prepare(f.admin,f.scope,mapping_id=mapping,expected_revision=1,note_document=document,
                manual_html='<p>Synthetic manual</p>',remote_revision='synthetic-v1',operation_id='native-before-merge-plan')['plan_id']
            return sync,document,mapping
        h=self.h=fixtures.IdentityDeliveryTests()
        self.addCleanup(h.doCleanups)
        with patch.object(imports.ImportedMergeTests,'bind_sync_note',bind):h.setUp()
        self.store,self.session,self.scope,self.mapping=h.store,h.session,h.scope,h.mapping
        self.root,self.alias=h.merged.ids[1],h.merged.ids[0]
        self.api=TriliumSyncIdentity(self.store);self.sync=TriliumMapping(self.store)

    def status(self):return self.api.get(self.session,self.scope,mapping_id=self.mapping)
    def ready(self):
        self.h.send();value=self.status();self.assertTrue(value['resume_eligible']);return value

    def test_mapping_inventory_is_readonly_scoped_and_uses_current_entity_revision(self):
        before=self.store.db.total_changes;calls=len(self.h.remote.calls)
        page=self.api.list(self.session,self.scope,limit=1)
        self.assertEqual(page['items'][0]['mapping_id'],self.mapping);self.assertEqual(page['items'][0]['name'],'Source host')
        self.assertNotIn('content',page['items'][0]);self.assertFalse(page['has_more'])
        self.assertEqual(self.api.list(self.session,self.scope,instance_id='other-instance')['items'],[])
        self.assertEqual(self.api.list(self.session,self.scope,after=self.mapping)['items'],[])
        self.assertEqual(before,self.store.db.total_changes);self.assertEqual(calls,len(self.h.remote.calls))
        for limit in (True,0,101):
            with self.assertRaises(PlatformError):self.api.list(self.session,self.scope,limit=limit)
        self.ready();self.assertEqual(self.api.list(self.session,self.scope)['items'][0]['name'],'Target host')

    def test_only_current_native_confirmation_enables_existing_mapping_and_survives_reopen(self):
        self.assertFalse(self.status()['resume_eligible']);value=self.ready();before=self.store.db.total_changes
        self.assertEqual(value['admission']['approved_mappings'][0]['mapping_id'],self.mapping)
        self.assertFalse(value['authorization_granted']);self.assertFalse(value['remote_observation_performed'])
        self.assertFalse(self.sync.get(self.session,self.scope,mapping_id=self.mapping)['sync_write_blocked'])
        self.assertFalse(self.sync.snapshot(self.session,self.scope,self.root)['sync_write_blocked'])
        self.assertTrue(self.sync.snapshot(self.session,self.scope,self.alias)['sync_write_blocked'])
        self.assertEqual(before,self.store.db.total_changes)
        with closing(PlatformStore(self.store.path)) as store:
            self.assertTrue(TriliumSyncIdentity(store).get(self.session,self.scope,mapping_id=self.mapping)['resume_eligible'])

    def test_pre_merge_plan_never_revives_but_fresh_ack_keeps_admission(self):
        self.ready()
        with self.assertRaises(PlatformError) as error:
            self.sync.acknowledge(self.session,self.scope,plan_id=self.old_plan,expected_revision=2,operation_id='old-plan-after-review')
        self.assertEqual(error.exception.code,'REVISION_CONFLICT')
        remote=self.h.remote.reply
        plan=self.sync.prepare_html(self.session,self.scope,mapping_id=self.mapping,expected_revision=2,
            raw_content=remote['content'],remote_revision=remote['blob_id'],operation_id='fresh-after-review')
        self.assertEqual(plan['plan']['status'],'unchanged')
        result=self.sync.acknowledge(self.session,self.scope,plan_id=plan['plan_id'],expected_revision=2,operation_id='fresh-after-review-ack')
        self.assertEqual(result['revision'],3);self.assertTrue(self.status()['resume_eligible'])

    def test_connection_change_invalidates_admission_and_requires_new_explicit_review(self):
        self.ready();registry=TriliumConnections(self.store)
        registry.configure(self.session,self.scope,instance_id='merge-import',endpoint=self.h.remote.endpoint,
            credential_ref='secret://synthetic-loopback-only',expected_revision=2,enabled=True,mode='read_write',
            reason='Synthetic revised connection',operation_id='connection-revision')
        value=self.status();self.assertFalse(value['resume_eligible']);self.assertIn('CONNECTION_CHANGED',value['reasons'])
        from seraph_platform.trilium_identity_review import TriliumIdentityReview
        plan=TriliumIdentityReview(self.store).preview(self.session,self.scope,mapping_id=self.mapping,expected_revision=2)
        staged=self.h.h.api.stage(self.session,self.scope,mapping_id=self.mapping,expected_revision=2,plan_digest=plan['plan_digest'],
            configuration_revision=3,decision_source_id=self.h.merged.proof['source_id'],decision_source_revision=1,
            reason='Synthetic renewed review',operation_id='renew-review')
        # The unchanged canonical template needs a fresh read, not another CAS.
        count=self.h.changed
        result=self.h.api.confirm(self.session,self.scope,review_id=staged['review_id'],expected_content_digest=staged['content_digest'],operation_id='renew-confirm')
        self.assertEqual(result['mapping_revision'],3);self.assertEqual(self.h.changed,count)
        self.assertTrue(self.status()['resume_eligible'])

    def test_retracted_decision_evidence_stops_new_native_plans(self):
        self.ready();proof=self.h.merged.proof['source_id']
        EvidenceTrust(self.store).source_attest(self.session,self.scope,proof,source_revision=1,expected_attestation_revision=1,
            status='retracted',origin_family='manual-review',origin_ref='synthetic://retracted-sync',reason='Synthetic revoked evidence',operation_id='revoke-sync-proof')
        value=self.status();self.assertFalse(value['resume_eligible']);self.assertIn('DECISION_EVIDENCE_UNAVAILABLE',value['reasons'])
        before=len(self.h.remote.calls)
        with self.assertRaises(PlatformError) as error:
            self.sync.prepare_html(self.session,self.scope,mapping_id=self.mapping,expected_revision=2,
                raw_content=self.h.remote.reply['content'],remote_revision='confirmed-blob',operation_id='revoked-plan')
        self.assertEqual(error.exception.code,'TRILIUM_IDENTITY_REVIEW_REQUIRED');self.assertEqual(len(self.h.remote.calls),before)

    def test_entity_edit_and_new_identity_attestation_do_not_silently_reuse_old_review(self):
        self.ready()
        self.store.revise_entity(self.session,self.scope,self.root,name='Corrected host',description='',expected_revision=1,
            reason='Synthetic entity edit',operation_id='edit-reviewed-root')
        value=self.status();self.assertFalse(value['resume_eligible']);self.assertIn('COMPONENT_REVIEW_STALE',value['reasons'])
        key=self.store.db.execute('SELECT namespace,external_key FROM entity_keys WHERE entity_id=?',(self.root,)).fetchone()
        EvidenceTrust(self.store).identity_attest(self.session,self.scope,self.root,entity_revision=2,expected_attestation_revision=1,
            status='verified',namespace=key[0],external_key=key[1],reason='Synthetic new attestation',operation_id='attest-new-root')
        value=self.status();self.assertFalse(value['resume_eligible']);self.assertIn('COMPONENT_REVIEW_STALE',value['reasons'])

    def test_note_decision_change_is_not_hidden_by_historical_confirmation(self):
        self.ready();event=self.store.db.execute("SELECT event_id FROM migration_decision_heads WHERE review_id='note:hostNote'").fetchone()[0]
        executor=DecisionExecutor(self.store)
        executor.compensate(self.session,self.h.merged.batch,'note:hostNote',expected_head=event,
            reason='Synthetic binding compensation',operation_id='undo-note-review')
        value=self.status();self.assertFalse(value['resume_eligible']);self.assertIn('NOTE_BINDING_CHANGED',value['reasons'])

    def test_new_acceptance_of_original_alias_endpoint_requires_review(self):
        self.ready();relation=self.h.merged.resolve('relation',8)['targets'][0]['id']
        current=self.store.get_assertion(self.session,self.scope,relation)['revision']
        self.store.accept(self.session,self.scope,relation,assertion_revision=1,expected_assertion_revision=current,
            expected_acceptance_revision=0,reason='Synthetic explicit historical acceptance',operation_id='accept-alias-after-review')
        value=self.status();self.assertFalse(value['resume_eligible']);self.assertIn('ACCEPTED_ENDPOINT_REVIEW_REQUIRED',value['reasons'])

    def test_current_identity_normal_push_does_not_deadlock_its_own_confirmation(self):
        self.ready();source=self.store.record_source(self.session,self.scope,system='manual',external_id='new-canonical',
            content='Synthetic new canonical knowledge',operation_id='new-canonical-source')
        claim=self.store.create_assertion(self.session,self.scope,body={'text':'Synthetic new canonical knowledge','subject_id':self.root,
            'predicate':'state','object_value':{'type':'string','value':'up'}},
            source_id=source['source_id'],source_revision=1,operation_id='new-canonical-claim')
        self.store.accept(self.session,self.scope,claim['assertion_id'],assertion_revision=1,expected_assertion_revision=1,
            expected_acceptance_revision=0,reason='Synthetic manual L3 choice',operation_id='accept-canonical-claim')
        self.assertTrue(self.status()['resume_eligible'])
        remote=self.h.remote.reply
        prepared=self.sync.prepare_html(self.session,self.scope,mapping_id=self.mapping,expected_revision=2,
            raw_content=remote['content'],remote_revision=remote['blob_id'],operation_id='normal-push-plan')
        self.assertTrue(prepared['plan']['push_required'])
        staged=TriliumWriteIntents(self.store).stage(self.session,self.scope,plan_id=prepared['plan_id'],configuration_revision=2,
            reason='Synthetic normal push',operation_id='normal-push-intent')
        result=TriliumPushDelivery(self.store,resolver=lambda _:self.h.remote.token,enabled=True).send(self.session,self.scope,
            intent_id=staged['intent_id'],operation_id='normal-delivery')
        self.assertEqual(result['state'],'confirmed');self.assertTrue(self.status()['resume_eligible'])
        self.assertEqual(self.h.changed,2)
        # A later authenticated note edit follows the existing pull path.
        changed=copy.deepcopy(decode(remote['content']).document)
        changed['assertions'][claim['assertion_id']]['body']['text']='Synthetic human correction'
        remote.update(content=rewrite(remote['content'],changed),blob_id='human-corrected-blob')
        current=self.sync.get(self.session,self.scope,mapping_id=self.mapping)
        pull=self.sync.prepare_html(self.session,self.scope,mapping_id=self.mapping,expected_revision=current['revision'],
            raw_content=remote['content'],remote_revision=remote['blob_id'],operation_id='normal-pull-plan')
        from seraph_platform.trilium_tools import TriliumTools
        applied=TriliumTools(self.store,resolver=lambda _:self.h.remote.token,read_enabled=True).apply_pull(self.session,self.scope,
            plan_id=pull['plan_id'],configuration_revision=2,expected_revision=current['revision'],
            reason='Synthetic authenticated human correction',operation_id='normal-pull')
        self.assertTrue(applied['applied']);self.assertTrue(self.status()['resume_eligible'])
        self.assertEqual(self.store.get_assertion(self.session,self.scope,claim['assertion_id'])['body']['text'],'Synthetic human correction')

    def test_read_only_status_respects_scope_and_does_not_grant_write(self):
        self.ready();before=self.store.db.total_changes;calls=len(self.h.remote.calls)
        with request_authority([self.scope],['read']):self.assertTrue(self.status()['resume_eligible'])
        with request_authority([self.scope],['read']),self.assertRaises(PlatformError):
            self.sync.acknowledge(self.session,self.scope,plan_id=self.old_plan,expected_revision=2,operation_id='reader-ack')
        with self.assertRaises(PlatformError):self.api.get(self.session,self.h.h.f.f.f.private,mapping_id=self.mapping)
        self.assertEqual(before,self.store.db.total_changes);self.assertEqual(calls,len(self.h.remote.calls))

    def test_full_inventory_limits_never_report_partial_admission(self):
        self.ready()
        with self.store.transaction(read_only=True),self.assertRaises(PlatformError) as error:
            admission(self.store,self.session,self.scope,self.root,[self.alias,self.root],max_mappings=0)
        self.assertEqual(error.exception.code,'TRILIUM_IDENTITY_REVIEW_LIMIT')
        with self.store.transaction(read_only=True),self.assertRaises(PlatformError) as error:
            admission(self.store,self.session,self.scope,self.root,[self.alias,self.root],max_reviews=0)
        self.assertEqual(error.exception.code,'TRILIUM_IDENTITY_REVIEW_LIMIT')

    def test_existing_native_worker_is_woken_after_review_and_can_ack_fresh_plan(self):
        from seraph_platform.plugin_worker import NativePluginWorker
        from seraph_platform.plugins import PluginRegistry
        worker=NativePluginWorker(self.store,resolver=lambda _:self.h.remote.token)
        worker._priority(self.session,self.scope,'graph')
        self.ready()
        self.assertEqual(worker._priority(self.session,self.scope,'graph'),[self.mapping])
        PluginRegistry(self.store).configure(self.session,self.scope,plugin_id='trilium',enabled=True,
            grants=['notes.read','notes.write','graph.sync'],config=dict(instance_id='merge-import',endpoint=self.h.remote.endpoint,
            credential_ref='secret://synthetic-loopback-only'),expected_revision=0,reason='Synthetic existing destination',operation_id='resume-plugin')
        calls=len(self.h.remote.calls);writes=self.h.changed
        result=worker.graphs(self.session,self.scope)
        self.assertEqual(result['checked'][0]['state'],'unchanged');self.assertGreater(len(self.h.remote.calls),calls)
        self.assertEqual(writes,self.h.changed);self.assertTrue(self.status()['resume_eligible'])

    def test_invalid_review_event_never_advances_native_worker_cursor(self):
        from seraph_platform.plugin_worker import NativePluginWorker
        worker=NativePluginWorker(self.store,resolver=lambda _:self.h.remote.token)
        worker._priority(self.session,self.scope,'graph');cursor=worker._state(self.session,self.scope,'graph_signal_cursor',None)
        with self.store.transaction():self.store._event(self.scope,'trilium_mapping',self.mapping,2,'trilium.identity_review_confirmed','missing-confirmation')
        with self.assertRaises(PlatformError) as error:worker._priority(self.session,self.scope,'graph')
        self.assertEqual(error.exception.code,'MAPPING_INTEGRITY');self.assertEqual(worker._state(self.session,self.scope,'graph_signal_cursor',None),cursor)

    def test_confirmation_row_without_native_receipt_never_unlocks(self):
        # Synthetic retained rows satisfy the SQL constraints but were never a
        # native confirmation command. Do not disable immutable receipt guards.
        fixture=self.h.h.f
        with self.store.transaction():
            fixture.record(configuration_revision=2);fixture.attempt()
            self.store.db.execute('UPDATE trilium_sync_maps SET entity_id=?,revision=2 WHERE id=?',(self.root,self.mapping))
            self.store.db.execute('INSERT INTO trilium_sync_baselines VALUES (?,?,?,?,?,?,?,?,?)',
                (self.mapping,2,self.scope,fixture.values['document_json'],'new-blob',fixture.values['manual_hash'],
                 self.session.principal_id,'synthetic-retained-baseline',self.store.clock()))
            fixture.confirm()
        value=self.status();self.assertFalse(value['resume_eligible']);self.assertIn('NATIVE_CONFIRMATION_REQUIRED',value['reasons'])
        self.assertTrue(self.h.interlock()['blocked'])
        from seraph_platform.plugin_worker import NativePluginWorker
        worker=NativePluginWorker(self.store,resolver=lambda _:self.h.remote.token)
        worker._priority(self.session,self.scope,'graph');cursor=worker._state(self.session,self.scope,'graph_signal_cursor',None)
        with self.store.transaction():self.store._event(self.scope,'trilium_mapping',self.mapping,2,'trilium.identity_review_confirmed','confirm-review')
        with self.assertRaises(PlatformError) as error:worker._priority(self.session,self.scope,'graph')
        self.assertEqual(error.exception.code,'MAPPING_INTEGRITY');self.assertEqual(worker._state(self.session,self.scope,'graph_signal_cursor',None),cursor)

    def test_release_to_singleton_invalidates_review_instead_of_bypassing_the_fence(self):
        self.ready()
        from seraph_platform.entity_redirects import EntityRedirects
        with self.store.transaction():
            EntityRedirects(self.store)._append_in_transaction(self.session,self.scope,source_id=self.alias,target_id=None,
                state='released',expected_redirect_revision=1,expected_source_revision=1,expected_target_revision=None,
                reason='Synthetic component release',operation_id='release-reviewed-component')
        value=self.status();self.assertEqual(value['component_size'],1);self.assertFalse(value['resume_eligible'])
        self.assertIn('COMPONENT_REVIEW_STALE',value['reasons'])
        from seraph_platform.trilium_identity_review import TriliumIdentityReview
        plan=TriliumIdentityReview(self.store).preview(self.session,self.scope,mapping_id=self.mapping,expected_revision=2)
        self.assertNotIn('IDENTITY_REVIEW_NOT_REQUIRED',plan['blockers'])
        staged=self.h.h.api.stage(self.session,self.scope,mapping_id=self.mapping,expected_revision=2,plan_digest=plan['plan_digest'],
            configuration_revision=2,decision_source_id=self.h.merged.proof['source_id'],decision_source_revision=1,
            reason='Synthetic explicit review after release',operation_id='post-release-review')
        self.h.api.confirm(self.session,self.scope,review_id=staged['review_id'],expected_content_digest=staged['content_digest'],operation_id='post-release-confirm')
        self.assertTrue(self.status()['resume_eligible'])

    def test_latest_review_evidence_is_required_without_fallback_to_older_approval(self):
        self.ready();proof=self.store.record_source(self.session,self.scope,system='manual.identity',external_id='renewed-independent',
            content='Synthetic renewed independent identity decision',operation_id='renewed-proof')
        trust=EvidenceTrust(self.store)
        trust.source_attest(self.session,self.scope,proof['source_id'],source_revision=1,expected_attestation_revision=0,status='verified',
            origin_family='manual-review',origin_ref='synthetic://renewed-proof',reason='Synthetic renewed proof',operation_id='renewed-proof-attested')
        from seraph_platform.trilium_identity_review import TriliumIdentityReview
        plan=TriliumIdentityReview(self.store).preview(self.session,self.scope,mapping_id=self.mapping,expected_revision=2)
        staged=self.h.h.api.stage(self.session,self.scope,mapping_id=self.mapping,expected_revision=2,plan_digest=plan['plan_digest'],
            configuration_revision=2,decision_source_id=proof['source_id'],decision_source_revision=1,reason='Synthetic renewed evidence',operation_id='latest-evidence-stage')
        self.h.api.confirm(self.session,self.scope,review_id=staged['review_id'],expected_content_digest=staged['content_digest'],operation_id='latest-evidence-confirm')
        self.assertTrue(self.status()['resume_eligible'])
        trust.source_attest(self.session,self.scope,proof['source_id'],source_revision=1,expected_attestation_revision=1,status='retracted',
            origin_family='manual-review',origin_ref='synthetic://renewed-proof',reason='Synthetic revoked latest evidence',operation_id='revoke-latest-proof')
        self.assertEqual(trust.source_get(self.session,self.scope,self.h.merged.proof['source_id'])['status'],'verified')
        value=self.status();self.assertFalse(value['resume_eligible']);self.assertIn('DECISION_EVIDENCE_UNAVAILABLE',value['reasons'])

    def test_authenticated_readonly_http_status_has_no_write_or_remote_effect(self):
        import hashlib,threading
        from seraph_platform.service import ToolService,Credential,local_server
        from seraph_platform.client import PlatformClient,ClientError
        self.ready();token='synthetic-sync-admission-read-only-token-123'
        credential=Credential(hashlib.sha256(token.encode()).hexdigest(),self.session.principal_id,frozenset({self.scope}),
            self.store.clock()+900,permissions=frozenset({'read'}))
        service=ToolService(self.store,[credential]);server=local_server(service)
        thread=threading.Thread(target=server.serve_forever,kwargs={'poll_interval':.01},daemon=True);thread.start()
        try:
            client=PlatformClient(f'http://127.0.0.1:{server.server_port}',self.scope,'secret://synthetic-status',lambda _:token)
            descriptor=next(tool for tool in client.tools()['tools'] if tool['name']=='trilium_sync_identity_status')
            self.assertEqual(descriptor['inputSchema']['properties']['mapping_id']['type'],'string')
            before=self.store.db.total_changes;calls=len(self.h.remote.calls)
            value=client.call('trilium_sync_identity_status',{'mapping_id':self.mapping})
            self.assertTrue(value['resume_eligible']);self.assertFalse(value['authorization_granted'])
            serialized=__import__('json').dumps(value)
            for hidden in ('credential_ref','synthetic-loopback-only','Synthetic manual','Source host'):
                self.assertNotIn(hidden,serialized)
            with self.assertRaises(ClientError):client.call('trilium_identity_review_send',self.h.args('read-only-send'))
            self.assertEqual(self.store.db.total_changes,before);self.assertEqual(len(self.h.remote.calls),calls)
        finally:server.shutdown();thread.join();server.server_close()

    def test_evidence_revoked_at_delivery_barrier_prevents_post_review_cas(self):
        self.ready();source=self.store.record_source(self.session,self.scope,system='manual',external_id='barrier-source',
            content='Synthetic barrier fact',operation_id='barrier-source')
        claim=self.store.create_assertion(self.session,self.scope,body={'text':'Synthetic barrier fact','subject_id':self.root,
            'predicate':'state','object_value':{'type':'string','value':'ready'}},source_id=source['source_id'],source_revision=1,operation_id='barrier-claim')
        self.store.accept(self.session,self.scope,claim['assertion_id'],assertion_revision=1,expected_assertion_revision=1,
            expected_acceptance_revision=0,reason='Synthetic explicit acceptance',operation_id='barrier-accept')
        prepared=self.sync.prepare_html(self.session,self.scope,mapping_id=self.mapping,expected_revision=2,
            raw_content=self.h.remote.reply['content'],remote_revision=self.h.remote.reply['blob_id'],operation_id='barrier-plan')
        staged=TriliumWriteIntents(self.store).stage(self.session,self.scope,plan_id=prepared['plan_id'],configuration_revision=2,
            reason='Synthetic barrier delivery',operation_id='barrier-intent')
        native=self.h.respond
        def respond(payload):
            result=native(payload)
            if payload['action']=='capabilities':
                EvidenceTrust(self.store).source_attest(self.session,self.scope,self.h.merged.proof['source_id'],source_revision=1,
                    expected_attestation_revision=1,status='retracted',origin_family='manual-review',origin_ref='synthetic://barrier-revoked',
                    reason='Synthetic concurrent evidence revocation',operation_id='barrier-revoke')
            return result
        self.h.remote.respond=respond;before=self.h.changed
        with self.assertRaises(PlatformError) as error:
            TriliumPushDelivery(self.store,resolver=lambda _:self.h.remote.token,enabled=True).send(self.session,self.scope,
                intent_id=staged['intent_id'],operation_id='barrier-send')
        self.assertEqual(error.exception.code,'TRILIUM_IDENTITY_REVIEW_REQUIRED');self.assertEqual(self.h.changed,before)
        self.assertFalse(self.status()['resume_eligible'])


class CompetingNotesAdmissionTests(unittest.TestCase):
    def test_existing_competing_notes_remain_held_without_implicit_selection(self):
        import test_trilium_identity_review as review_fixtures
        from seraph_platform.entity_redirects import EntityRedirects
        from seraph_platform.trilium_identity_review import TriliumIdentityReview
        from seraph_platform.trilium_identity_intents import TriliumIdentityIntents
        case=review_fixtures.IdentityReviewTests();self.addCleanup(case.doCleanups);case.setUp()
        f=case.f;store=case.store;session=case.session;scope=case.scope
        f.undo();sync,document,target_mapping=f.bind_sync_note(1)
        with store.transaction():
            EntityRedirects(store)._append_in_transaction(session,scope,source_id=f.ids[0],target_id=f.ids[1],
                state='active',expected_redirect_revision=2,expected_source_revision=1,expected_target_revision=1,
                reason='Synthetic existing competing notes',operation_id='competing-notes-identity')
        before=store.db.total_changes
        value=TriliumSyncIdentity(store).get(session,scope,mapping_id=target_mapping)
        self.assertFalse(value['resume_eligible']);self.assertIn('MULTIPLE_NOTES_REQUIRE_SELECTION',value['reasons'])
        self.assertIn('NOTE_REVIEW_MISSING',value['reasons']);self.assertEqual(value['admission']['mappings_checked'],2)
        self.assertEqual(store.db.total_changes,before)
        plan=TriliumIdentityReview(store).preview(session,scope,mapping_id=target_mapping,expected_revision=1)
        calls=[];api=TriliumIdentityIntents(store,resolver=lambda ref:calls.append(ref),read_enabled=True)
        with self.assertRaises(PlatformError) as error:
            api.stage(session,scope,mapping_id=target_mapping,expected_revision=1,plan_digest=plan['plan_digest'],
                configuration_revision=1,decision_source_id=f.proof['source_id'],decision_source_revision=1,
                reason='Synthetic forbidden implicit note choice',operation_id='competing-note-stage')
        self.assertEqual(error.exception.code,'IDENTITY_REVIEW_REQUIRED');self.assertEqual(calls,[])
        self.assertEqual(store.db.execute('SELECT COUNT(*) FROM trilium_identity_reviews').fetchone()[0],0)
