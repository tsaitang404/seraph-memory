from test_schema_fixture import without_forgetting_schema
"""Type corrections preserve identity, historical reads and accepted boundaries."""
from concurrent.futures import ThreadPoolExecutor
from contextlib import closing
import sqlite3
import hashlib
import threading
import unittest
from unittest.mock import patch
from seraph_platform import PlatformStore,PlatformError
from seraph_platform.maintenance import ScopeMaintenance
from seraph_platform.trust import EvidenceTrust
from seraph_platform.service import Credential,ToolService,local_server
from seraph_platform.client import PlatformClient
import test_platform_core as fixtures


class EntityTypeTests(unittest.TestCase):
    def setUp(self):
        self.f=fixtures.PlatformCase();self.f.setUp();self.addCleanup(self.f.doCleanups)
        self.store,self.owner,self.scope=self.f.store,self.f.admin,self.f.scope
        self.entity=self.f.entity(type_key='unknown')['entity_id']

    def change(self,**changes):
        args=dict(type_key='host',expected_revision=1,reason='Verified fixture type',operation_id='retype')
        args.update(changes)
        return self.store.retype_entity(self.f.agent,self.scope,self.entity,**args)

    def test_identity_history_replay_and_subsequent_content_edit(self):
        keys=[tuple(row) for row in self.store.db.execute('SELECT * FROM entity_keys')]
        first=self.change();self.assertEqual(first,self.change())
        self.assertEqual(first,dict(entity_id=self.entity,revision=2,changed=True))
        self.assertEqual(self.store.get_entity(self.owner,self.scope,self.entity,1)['type_key'],'unknown')
        self.assertEqual(self.store.get_entity(self.owner,self.scope,self.entity)['type_key'],'host')
        self.store.revise_entity(self.owner,self.scope,self.entity,name='New name',description='Retained body',
            expected_revision=2,reason='Display change',operation_id='rename')
        self.assertEqual(self.store.get_entity(self.owner,self.scope,self.entity,3)['type_key'],'host')
        self.change(expected_revision=3,type_key='resource',operation_id='second')
        self.assertEqual(self.store.get_entity(self.owner,self.scope,self.entity,3)['type_key'],'host')
        self.assertEqual(self.store.get_entity(self.owner,self.scope,self.entity)['type_key'],'resource')
        self.assertEqual(keys,[tuple(row) for row in self.store.db.execute('SELECT * FROM entity_keys')])
        self.assertEqual(self.store.db.execute('SELECT COUNT(*) FROM entities').fetchone()[0],1)
        with self.assertRaises(PlatformError):self.change(type_key='other')
        self.store.close();reopened=self.f.open_store()
        self.assertEqual(reopened.get_entity(self.owner,self.scope,self.entity)['type_key'],'resource')

    def test_noop_stale_and_immutable_history(self):
        self.assertFalse(self.change(type_key='unknown')['changed'])
        self.change(operation_id='change')
        with self.assertRaises(PlatformError) as caught:self.change(operation_id='stale')
        self.assertEqual(caught.exception.code,'REVISION_CONFLICT')
        for sql in ('UPDATE entity_type_revisions SET type_key="x"','DELETE FROM entity_type_revisions'):
            with self.assertRaises(sqlite3.IntegrityError):self.store.db.execute(sql)

    def test_accepted_relations_require_accept_permission_and_keep_endpoints(self):
        other=self.f.entity(external_key='other')['entity_id']
        assertion=self.f.assertion(body=dict(text='Host connects',subject_id=self.entity,
            predicate='connects',object_entity_id=other))['assertion_id']
        self.store.accept(self.owner,self.scope,assertion,assertion_revision=1,expected_assertion_revision=1,
            expected_acceptance_revision=0,reason='Fixture acceptance',operation_id='accept')
        before=self.f.counts()
        with self.assertRaises(PlatformError):self.change()
        self.assertEqual(before,self.f.counts())
        self.store.retype_entity(self.owner,self.scope,self.entity,type_key='host',expected_revision=1,
            reason='Approved correction',operation_id='owner-change')
        body=self.store.get_assertion(self.owner,self.scope,assertion)['body']
        self.assertEqual((body['subject_id'],body['object_entity_id']),(self.entity,other))

    def test_identity_verification_does_not_silently_follow_type_change(self):
        trust=EvidenceTrust(self.store)
        trust.identity_attest(self.owner,self.scope,self.entity,entity_revision=1,
            expected_attestation_revision=0,status='verified',namespace='fixture.v1',external_key='host-1',
            reason='Fixture proof',operation_id='attest')
        self.assertEqual(trust.identity_get(self.owner,self.scope,self.entity)['status'],'verified')
        self.change()
        self.assertEqual(trust.identity_get(self.owner,self.scope,self.entity)['status'],'unverified')

    def test_failure_rolls_back_content_type_head_receipts_and_events(self):
        before=self.f.counts();original=self.store._event
        def event(*args,**kwargs):
            if args[4]=='entity.type_changed':raise RuntimeError('Fixture failure')
            return original(*args,**kwargs)
        with patch.object(self.store,'_event',side_effect=event):
            with self.assertRaises(RuntimeError):self.change()
        self.assertEqual(before,self.f.counts())
        self.assertEqual(self.store.get_entity(self.owner,self.scope,self.entity)['current_revision'],1)
        self.assertEqual(self.store.db.execute('SELECT COUNT(*) FROM entity_type_revisions').fetchone()[0],1)
        self.assertTrue(self.change()['changed'])

    def test_freeze_revoked_grants_and_other_scope_reject(self):
        with self.assertRaises(PlatformError):
            self.store.retype_entity(self.f.agent,self.f.private,self.entity,type_key='host',
                expected_revision=1,reason='Wrong scope',operation_id='wrong')
        ScopeMaintenance(self.store).configure(self.owner,self.scope,frozen=True,expected_revision=0,
            reason='Fixture freeze',operation_id='freeze')
        with self.assertRaises(PlatformError) as caught:self.change()
        self.assertEqual(caught.exception.code,'SCOPE_FROZEN')
        ScopeMaintenance(self.store).configure(self.owner,self.scope,frozen=False,expected_revision=1,
            reason='Fixture resume',operation_id='resume')
        self.change();self.store.set_grants(self.owner,self.f.agent.principal_id,self.scope,[])
        with self.assertRaises(PlatformError):self.change()

    def test_two_connections_cannot_both_edit_same_entity_revision(self):
        other=self.f.open_store();barrier=threading.Barrier(2)
        def change(store,key):
            barrier.wait()
            try:return store.retype_entity(self.f.agent,self.scope,self.entity,type_key=key,
                expected_revision=1,reason='Concurrent correction',operation_id=key)['changed']
            except PlatformError as exc:return exc.code
        with ThreadPoolExecutor(max_workers=2) as pool:
            left=pool.submit(change,self.store,'host');right=pool.submit(change,other,'resource')
            self.assertCountEqual([left.result(),right.result()],[True,'REVISION_CONFLICT'])

    def test_authenticated_tool_schema_and_historical_type_reads(self):
        token='synthetic-entity-type-token-123456789'
        credential=Credential(hashlib.sha256(token.encode()).hexdigest(),self.f.agent.principal_id,
            frozenset({self.scope}),self.store.clock()+3600)
        server=local_server(ToolService(self.store,[credential]))
        thread=threading.Thread(target=server.serve_forever,kwargs={'poll_interval':.01},daemon=True);thread.start()
        try:
            client=PlatformClient(f'http://127.0.0.1:{server.server_port}',self.scope,'secret://fixture',lambda _:token)
            descriptor=next(tool for tool in client.tools()['tools'] if tool['name']=='entity_retype')
            self.assertIn('expected_revision',descriptor['inputSchema']['required'])
            self.assertIn('reason',descriptor['inputSchema']['required'])
            result=client.call('entity_retype',dict(entity_id=self.entity,type_key='host',
                expected_revision=1,reason='Fixture HTTP correction',operation_id='http-type'))
            self.assertTrue(result['changed'])
            old=client.call('entity_get',dict(entity_id=self.entity,entity_revision=1))
            current=client.call('entity_get',dict(entity_id=self.entity))
            self.assertEqual((old['type_key'],current['type_key']),('unknown','host'))
        finally:server.shutdown();thread.join(5);server.server_close()

    def test_migration_from_schema24_retains_prior_revisions_and_type(self):
        self.store.revise_entity(self.owner,self.scope,self.entity,name='Renamed',description='',
            expected_revision=1,reason='Fixture rename',operation_id='rename')
        self.store.close()
        with closing(sqlite3.connect(self.f.path)) as db:
            db.execute('DROP TABLE trilium_adoption_cancellations');db.execute('DROP TABLE trilium_adoption_confirmations');db.execute('DROP TABLE trilium_adoption_attempts');db.execute('DROP TABLE trilium_adoptions')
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
            db.execute('DROP TABLE legacy_http_heads');db.execute('DROP TABLE legacy_http_revisions')
            db.execute("DELETE FROM platform_meta WHERE key='migration_28_digest'")
            db.execute('DROP TABLE migration_review_resolutions')
            db.execute("DELETE FROM platform_meta WHERE key='migration_27_digest'")
            db.execute('DROP TABLE migration_review_holds')
            db.execute("DELETE FROM platform_meta WHERE key='migration_26_digest'")
            db.execute('DROP TABLE entity_type_revisions')
            db.execute("DELETE FROM platform_meta WHERE key='migration_25_digest'")
            db.execute("UPDATE platform_meta SET value='24' WHERE key='schema_version'")
            db.commit()
        reopened=self.f.open_store()
        for version in (1,2):
            self.assertEqual(reopened.get_entity(self.owner,self.scope,self.entity,version)['type_key'],'unknown')
        self.assertEqual(reopened.get_entity(self.owner,self.scope,self.entity)['name'],'Renamed')
        self.assertEqual(reopened.db.execute('PRAGMA foreign_key_check').fetchall(),[])
