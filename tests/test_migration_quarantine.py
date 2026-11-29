"""Deferred review keeps evidence but gates identity, recall, extraction and sync."""
import copy
import hashlib
import sqlite3
import threading
import unittest
from seraph_platform import PlatformError,PlatformStore
from seraph_platform.importer import OfflineImporter
from seraph_platform.migration_quarantine import MigrationQuarantine
from seraph_platform.retrieval import Retrieval
from seraph_platform.extraction import Extraction
from seraph_platform.trust import EvidenceTrust
from seraph_platform.legacy_access import LegacyAccess
from seraph_platform.service import Credential,ToolService,local_server
from seraph_platform.client import PlatformClient
import test_decision_executor as fixtures


class QuarantineTests(unittest.TestCase):
    def setUp(self):
        self.f=fixtures.ExecutorTests();self.f.setUp();self.addCleanup(self.f.doCleanups)
        self.store,self.owner,self.scope=self.f.store,self.f.session,self.f.scope
        self.quarantine=MigrationQuarantine(self.store)
        self.source=self.store.db.execute('SELECT source_id FROM trilium_notes').fetchone()[0]

    def apply(self,**changes):
        args=dict(reviewer='User policy',reason='Retain unresolved items for later review',
            evidence_ref='user:deferred-review-policy',operation_id='quarantine')
        args.update(changes)
        return self.quarantine.apply(self.owner,self.f.batch,self.f.report,**args)

    def test_preserves_raw_rows_identity_and_replays_after_restart(self):
        before={table:[tuple(row) for row in self.store.db.execute('SELECT * FROM '+table)]
            for table in ('import_items','legacy_refs','trilium_notes','trilium_bindings','entities')}
        first=self.apply();self.assertEqual(first,self.apply())
        self.assertEqual((first['held'],first['added']),(1,1));self.assertEqual(first['entities_created'],0)
        for table,rows in before.items():self.assertEqual(rows,[tuple(row) for row in self.store.db.execute('SELECT * FROM '+table)])
        page=self.quarantine.list(self.owner,self.scope,instance_id='fixture')
        self.assertEqual(page['total'],1);self.assertEqual(page['items'][0]['source_id'],self.source)
        self.assertIsNone(page['next_after'])
        with self.assertRaises(sqlite3.IntegrityError):self.store.db.execute('DELETE FROM migration_review_holds')
        reopened=PlatformStore(self.f.path)
        try:self.assertEqual(MigrationQuarantine(reopened).list(self.owner,self.scope,instance_id='fixture'),page)
        finally:reopened.close()

    def test_current_and_accepted_recall_and_direct_acceptance_are_blocked(self):
        fact=self.store.create_assertion(self.owner,self.scope,body={'text':'Quarantined note fact'},
            source_id=self.source,source_revision=1,operation_id='fact')['assertion_id']
        self.store.accept(self.owner,self.scope,fact,assertion_revision=1,expected_assertion_revision=1,
            expected_acceptance_revision=0,reason='Before hold',operation_id='accept')
        self.apply()
        for layer in ('L2','L3'):
            self.assertEqual(Retrieval(self.store).search(self.owner,self.scope,query='Quarantined',layer=layer)['total'],0)
        with self.assertRaises(PlatformError) as caught:
            self.store.accept(self.owner,self.scope,fact,assertion_revision=1,expected_assertion_revision=1,
                expected_acceptance_revision=1,reason='Cannot bypass',operation_id='accept-again')
        self.assertEqual(caught.exception.code,'MIGRATION_REVIEW_REQUIRED')
        self.assertTrue(self.store.get_source(self.owner,self.scope,self.source,1)['content'])

    def test_derived_lineage_and_extraction_do_not_bypass_hold(self):
        derived=self.store.record_source(self.owner,self.scope,system='fixture.derived',external_id='child',
            content='Derived note fact',operation_id='derived')['source_id']
        EvidenceTrust(self.store).source_attest(self.owner,self.scope,derived,source_revision=1,
            expected_attestation_revision=0,status='verified',origin_family='fixture',origin_ref='fixture:derived',
            parents=[{'source_id':self.source,'source_revision':1}],reason='Fixture lineage',operation_id='parents')
        self.apply()
        self.assertTrue(EvidenceTrust(self.store).lineage(self.scope,derived,1)['invalid_ancestor'])
        with self.assertRaises(PlatformError) as caught:
            Extraction(self.store)._usable_source(self.scope,derived,1)
        self.assertEqual(caught.exception.code,'SOURCE_REVIEW_REQUIRED')

    def test_binding_overlay_is_suppressed_and_new_binding_refused(self):
        self.f.apply();before=self.store.db.execute('SELECT COUNT(*) FROM entities').fetchone()[0]
        self.apply()
        binding=LegacyAccess(self.store).note_targets(self.owner,self.scope,instance_id='fixture',note_id='unbound')
        self.assertEqual(binding['disposition'],'quarantined');self.assertEqual(binding['entity_ids'],[])
        with self.assertRaises(PlatformError) as caught:
            self.f.apply(expected_heads={'note:unbound':self.f.executor._head(self.f.batch,'note:unbound')['id']},operation_id='bind-again')
        self.assertEqual(caught.exception.code,'MIGRATION_REVIEW_REQUIRED')
        self.assertEqual(before,self.store.db.execute('SELECT COUNT(*) FROM entities').fetchone()[0])

    def test_independent_note_registration_is_blocked_even_with_create_flag(self):
        import test_note_registration as registration
        f=registration.RegistrationTests();f.setUp();self.addCleanup(f.doCleanups)
        MigrationQuarantine(f.store).apply(f.session,f.batch,f.report,reviewer='User',reason='Defer identity review',
            evidence_ref='user:policy',operation_id='hold')
        with self.assertRaises(PlatformError) as caught:f.register()
        self.assertEqual(caught.exception.code,'MIGRATION_REVIEW_REQUIRED')
        self.assertEqual(f.store.db.execute('SELECT COUNT(*) FROM entities').fetchone()[0],0)

    def test_existing_sync_mapping_cannot_prepare_after_hold(self):
        import test_trilium_mapping as mapping
        f=mapping.TriliumMappingTests();f.setUp();self.addCleanup(f.doCleanups)
        MigrationQuarantine(f.store).apply(f.session,f.batch,f.report,reviewer='User',reason='Defer sync review',
            evidence_ref='user:policy',operation_id='hold')
        with self.assertRaises(PlatformError) as caught:f.prepare()
        self.assertEqual(caught.exception.code,'TRILIUM_MAPPING_STALE')

    def test_bad_evidence_rolls_back_entire_set_and_changed_sources_reject(self):
        original=copy.deepcopy(self.f.report)
        self.f.report['identity_candidates'].append({'review_id':'note:zz-missing','note_id':'zz-missing',
            'source':{'ledger_ordinal':999,'note_record_sha256':'bad'}})
        with self.assertRaises(PlatformError):self.apply()
        self.assertEqual(self.store.db.execute('SELECT COUNT(*) FROM migration_review_holds').fetchone()[0],0)
        self.f.report=original
        # A changed original source cannot reuse its snapshot hold evidence.
        source=self.store.db.execute('SELECT system,external_id FROM sources WHERE id=?',(self.source,)).fetchone()
        self.store.record_source(self.owner,self.scope,system=source['system'],external_id=source['external_id'],
            content='Changed note source',expected_revision=1,operation_id='change-source')
        with self.assertRaises(PlatformError) as caught:self.apply()
        self.assertEqual(caught.exception.code,'DECISION_SOURCE_CHANGED')

    def test_nonadmin_and_revoked_scope_cannot_apply_or_replay(self):
        self.apply()
        self.store.db.execute('UPDATE principals SET admin=0 WHERE id=?',(self.owner.principal_id,))
        with self.assertRaises(PlatformError):self.apply()

    def test_invalid_reference_without_runtime_source_is_retained_and_held(self):
        scope=self.store.create_scope(self.owner,'Broken reference fixture')
        batch=OfflineImporter(self.store).import_data(self.owner,scope,instance_id='broken',data={
            'entities':[{'entity_id':1,'name':'Known','entity_type':'host'}],
            'facts':[],'relations':[{'relation_id':1,'source_entity':1,'target_entity':999,'relation':'uses'}]})['batch_id']
        item=self.store.db.execute("SELECT * FROM import_items WHERE batch_id=? AND status='review'",(batch,)).fetchone()
        report={'audit':{'instance':'broken'},'identity_candidates':[],'invalid_references':[{
            'review_id':'invalid:relation:1','kind':'relation','legacy_id':'1','ledger_ordinal':item['ordinal'],
            'record_sha256':item['record_digest'],'reason':item['reason_code']}]}
        result=self.quarantine.apply(self.owner,batch,report,reviewer='User',reason='Defer broken reference',
            evidence_ref='user:policy',operation_id='invalid-hold')
        self.assertEqual(result['held'],1)
        held=self.quarantine.list(self.owner,scope,instance_id='broken')['items'][0]
        self.assertIsNone(held['source_id'])
        self.assertEqual(held['record_digest'],item['record_digest'])
        self.assertEqual(self.store.db.execute("SELECT status FROM import_items WHERE batch_id=? AND kind='relation'",(batch,)).fetchone()[0],'review')

    def test_previously_queued_remote_write_is_blocked_before_network(self):
        import test_trilium_push_queue as queue
        f=queue.PushQueueTests();f.setUp();self.addCleanup(f.doCleanups)
        f.enqueue();mapping=f.fixture.base.f
        MigrationQuarantine(f.store).apply(f.session,mapping.batch,mapping.report,reviewer='User',
            reason='Defer before queued write',evidence_ref='user:policy',operation_id='hold')
        calls=len(f.fixture.remote.calls)
        done=f.lane.process_one(f.session,f.scope)
        self.assertEqual(done['state'],'failed');self.assertEqual(done['error_code'],'TRILIUM_MAPPING_STALE')
        self.assertEqual(calls,len(f.fixture.remote.calls));self.assertEqual(f.fixture.writes(),0)

    def test_authenticated_read_only_review_listing(self):
        self.apply();token='synthetic-quarantine-token-123456789'
        credential=Credential(hashlib.sha256(token.encode()).hexdigest(),self.owner.principal_id,
            frozenset({self.scope}),self.store.clock()+3600)
        server=local_server(ToolService(self.store,[credential]))
        thread=threading.Thread(target=server.serve_forever,kwargs={'poll_interval':.01},daemon=True);thread.start()
        try:
            client=PlatformClient(f'http://127.0.0.1:{server.server_port}',self.scope,'secret://fixture',lambda _:token)
            before=self.store.db.total_changes
            listed=client.call('migration_quarantine_list',{'instance_id':'fixture'})
            self.assertEqual(listed['total'],1);self.assertFalse(listed['automatic_release'])
            self.assertEqual(before,self.store.db.total_changes)
            self.assertEqual(client.call('migration_quarantine_list',{'instance_id':'fixture','after':'z'})['items'],[])
        finally:server.shutdown();thread.join(5);server.server_close()

    def test_active_remote_lease_blocks_declaring_quarantine_established(self):
        import test_trilium_push_queue as queue
        f=queue.PushQueueTests();f.setUp();self.addCleanup(f.doCleanups)
        f.enqueue();mapping=f.fixture.base.f
        f.lane.queue.claim(f.session,f.scope,kinds=['trilium.push/1'],lease_seconds=60)
        with self.assertRaises(PlatformError) as caught:
            MigrationQuarantine(f.store).apply(f.session,mapping.batch,mapping.report,reviewer='User',
                reason='Cannot race active delivery',evidence_ref='user:policy',operation_id='hold')
        self.assertEqual(caught.exception.code,'SCOPE_REMOTE_NOT_QUIET')
        self.assertEqual(f.store.db.execute('SELECT COUNT(*) FROM migration_review_holds').fetchone()[0],0)
