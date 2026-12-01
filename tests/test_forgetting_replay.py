import copy
import json
from pathlib import Path
import unittest
from unittest.mock import patch
import test_knowledge_views as fixtures
from seraph_platform import PlatformStore,PlatformError
from seraph_platform.core import digest
from seraph_platform.maintenance import ScopeMaintenance
from seraph_platform.frozen_export import FrozenExport,DB
from seraph_platform.frozen_restore import FrozenRestore
from seraph_platform.forgetting_requests import ForgettingRequests
from seraph_platform.forgetting_stop import ForgettingStop
from seraph_platform.forgetting_replay import ForgettingReplay


class ForgettingReplayTests(unittest.TestCase):
    def setUp(self):
        self.f=fixtures.KnowledgeViewsTests();self.f.setUp();self.addCleanup(self.f.tearDown)
        f=self.f;epochs={}
        for scope in (f.scope,f.private):
            ScopeMaintenance(f.store).configure(f.owner,scope,frozen=True,expected_revision=0,reason='Fictional restore fixture',operation_id='freeze-'+scope);epochs[scope]=1
        folder=Path(f.temp.name)/'old-export'
        FrozenExport(f.store).create(f.owner,output_dir=folder,expected_maintenance_revisions=epochs,export_id='pre-stop')
        requests=ForgettingRequests(f.store);review=requests.plans.preview(f.owner,f.scope,source_id=f.source['source_id'])
        request=requests.record(f.owner,f.scope,review=review,reason='Fictional intent',operation_id='intent',confirm_record_only=True)
        self.key=request['receipt']['request_id']
        self.intent_export=Path(f.temp.name)/'intent-export'
        FrozenExport(f.store).create(f.owner,output_dir=self.intent_export,expected_maintenance_revisions=epochs,export_id='pre-stop-after-intent')
        ForgettingStop(requests).apply(f.owner,f.scope,request_id=self.key,expected_revision=1,review=review,reason='Fictional local stop',operation_id='stop',confirm_local_stop=True)
        self.exporter=ForgettingReplay(requests);self.capsule=self.exporter.export(f.owner,f.scope,request_id=self.key)
        target=Path(f.temp.name)/'restored'
        FrozenRestore().restore(bundle=folder,output_dir=target,restore_id='pre-stop',confirm_restore=True)
        self.store=PlatformStore(target/DB);self.addCleanup(self.store.close)
        self.requests=ForgettingRequests(self.store);self.api=ForgettingReplay(self.requests)
    def preview(self,**kw):
        args=dict(journal=self.capsule['journal'],expected_journal_digest=self.capsule['journal_digest']);args.update(kw)
        return self.api.preview(self.f.owner,self.f.scope,**args)
    def apply(self,review=None,**kw):
        args=dict(journal=self.capsule['journal'],expected_journal_digest=self.capsule['journal_digest'],review=review or self.preview(),reason='Replay fictional local stop only',operation_id='replay',confirm_local_replay=True);args.update(kw)
        return self.api.apply(self.f.owner,self.f.scope,**args)
    def test_replay_old_frozen_backup_reuses_ids_and_restores_suppression(self):
        f=self.f
        self.assertEqual(self.store.get_source(f.owner,f.scope,f.source['source_id'],1)['content'],'Original independently supplied evidence')
        self.assertEqual(self.store.db.execute('SELECT count(*) FROM forgetting_requests').fetchone()[0],0)
        review=self.preview();self.assertTrue(review['ready']);result=self.apply(review)
        self.assertEqual(result['receipt']['request_id'],self.key);self.assertTrue(result['current_scope_frozen'])
        self.assertTrue(result['current']['local_source_use_blocked']);self.assertFalse(result['receipt']['physical_deletion_performed'])
        with self.assertRaises(PlatformError):self.store.get_source(f.owner,f.scope,f.source['source_id'],1)
        self.assertTrue(self.store.get_assertion(f.owner,f.scope,f.claim)['content_suppressed'])
        self.assertEqual(self.apply(review),result)
        current=self.api.export(f.owner,f.scope,request_id=self.key)
        self.assertEqual(current,self.capsule)
        self.assertEqual(self.store.db.execute('PRAGMA foreign_key_check').fetchall(),[])
    def test_repeated_export_is_read_only_deterministic_and_does_not_include_source_body(self):
        before=self.f.store.db.total_changes
        self.assertEqual(self.exporter.export(self.f.owner,self.f.scope,request_id=self.key),self.capsule)
        self.assertEqual(self.f.store.db.total_changes,before)
        self.assertNotIn(self.f.body['text'],str(self.capsule));self.assertNotIn('Original independently supplied evidence',str(self.capsule))
    def test_digest_and_signed_review_tamper_are_rejected(self):
        changed=copy.deepcopy(self.capsule['journal']);changed['stop']['reason']='Changed'
        with self.assertRaises(PlatformError):self.preview(journal=changed)
        review=self.preview();review['ready']=False
        with self.assertRaises(PlatformError):self.apply(review)
        self.assertEqual(self.store.db.execute('SELECT count(*) FROM forgetting_requests').fetchone()[0],0)
    def test_unfrozen_scope_is_not_replayed_or_implicitly_refrozen(self):
        ScopeMaintenance(self.store).configure(self.f.owner,self.f.scope,frozen=False,expected_revision=1,reason='Fictional unfreeze',operation_id='unfreeze')
        review=self.preview();self.assertFalse(review['ready']);self.assertIn('SCOPE_NOT_FROZEN',review['state']['blockers'])
        with self.assertRaises(PlatformError):self.apply(review)
        self.assertFalse(ScopeMaintenance(self.store)._read(self.f.scope)['frozen'])
    def test_changed_frozen_epoch_invalidates_old_review(self):
        review=self.preview()
        for value,revision in ((False,1),(True,2)):
            ScopeMaintenance(self.store).configure(self.f.owner,self.f.scope,frozen=value,expected_revision=revision,reason='Fictional maintenance',operation_id='maintenance-'+str(revision))
        with self.assertRaises(PlatformError):self.apply(review)
    def test_missing_target_is_blocked_without_partial_import(self):
        import uuid
        journal=copy.deepcopy(self.capsule['journal']);missing=str(uuid.uuid4());journal['targets'].append({'source_id':missing,'source_revision':1})
        snapshot=json.loads(journal['request']['snapshot_json']);snapshot['targets']=journal['targets']
        snapshot['lineage']['nodes'].append({'source_id':missing,'source_revision':1,'depth':1})
        snapshot['lineage']['edges'].append({'parent_source_id':journal['request']['source_id'],'parent_source_revision':1,'child_source_id':missing,'child_source_revision':1,'kind':'attestation'})
        from seraph_platform.core import encode
        journal['request']['snapshot_json']=encode(snapshot);journal['request']['snapshot_digest']=digest(snapshot)
        receipt=json.loads(journal['stop']['receipt_json']);receipt['source_revisions']=2;journal['stop']['receipt_json']=encode(receipt)
        review=self.preview(journal=journal,expected_journal_digest=digest(journal))
        self.assertFalse(review['ready']);self.assertIn('TARGETS_UNAVAILABLE',review['state']['blockers'])
        with self.assertRaises(PlatformError):self.apply(review,journal=journal,expected_journal_digest=digest(journal))
        self.assertEqual(self.store.db.execute('SELECT count(*) FROM forgetting_requests').fetchone()[0],0)
    def test_failure_rolls_back_import_blocks_and_operation(self):
        review=self.preview()
        with patch('seraph_platform.forgetting_replay.fence_jobs',side_effect=RuntimeError('Synthetic failure')):
            with self.assertRaises(RuntimeError):self.apply(review)
        for table in ('forgetting_requests','forgetting_request_targets','forgetting_request_revisions','forgetting_local_stops','forgetting_source_blocks'):
            self.assertEqual(self.store.db.execute('SELECT count(*) FROM '+table).fetchone()[0],0)
        self.assertFalse(self.store.db.execute("SELECT 1 FROM operations WHERE operation_id='replay'").fetchone())
    def test_confirmation_scope_and_permission_are_required(self):
        with self.assertRaises(PlatformError):self.apply(confirm_local_replay=False)
        with self.assertRaises(PlatformError):self.api.preview(self.f.agent,self.f.scope,journal=self.capsule['journal'],expected_journal_digest=self.capsule['journal_digest'])
        with self.assertRaises(PlatformError):self.api.preview(self.f.owner,self.f.private,journal=self.capsule['journal'],expected_journal_digest=self.capsule['journal_digest'])

    def test_existing_original_intent_is_reused_without_replacement(self):
        target=Path(self.f.temp.name)/'intent-restored'
        FrozenRestore().restore(bundle=self.intent_export,output_dir=target,restore_id='intent-existing',confirm_restore=True)
        store=PlatformStore(target/DB);self.addCleanup(store.close)
        api=ForgettingReplay(ForgettingRequests(store));journal=self.capsule['journal'];pin=self.capsule['journal_digest']
        review=api.preview(self.f.owner,self.f.scope,journal=journal,expected_journal_digest=pin)
        self.assertTrue(review['ready']);self.assertTrue(review['state']['request_present']);self.assertFalse(review['state']['stop_present'])
        api.apply(self.f.owner,self.f.scope,journal=journal,expected_journal_digest=pin,review=review,reason='Reuse original fictional intent',operation_id='replay',confirm_local_replay=True)
        self.assertEqual(store.db.execute('SELECT count(*) FROM forgetting_requests').fetchone()[0],1)
        self.assertEqual(store.db.execute('SELECT id FROM forgetting_requests').fetchone()[0],self.key)
    def test_divergent_cancelled_intent_is_not_overwritten(self):
        target=Path(self.f.temp.name)/'cancelled-restored'
        FrozenRestore().restore(bundle=self.intent_export,output_dir=target,restore_id='intent-cancelled',confirm_restore=True)
        store=PlatformStore(target/DB);self.addCleanup(store.close);requests=ForgettingRequests(store);api=ForgettingReplay(requests)
        requests.cancel(self.f.owner,self.f.scope,request_id=self.key,expected_revision=1,reason='Different fictional history',operation_id='cancel')
        review=api.preview(self.f.owner,self.f.scope,journal=self.capsule['journal'],expected_journal_digest=self.capsule['journal_digest'])
        self.assertFalse(review['ready']);self.assertIn('REQUEST_CONFLICT',review['state']['blockers'])
        self.assertEqual(requests.get(self.f.owner,self.f.scope,request_id=self.key)['state'],'cancelled')
    def test_unaccounted_current_descendant_prevents_partial_replay(self):
        from seraph_platform.trust import EvidenceTrust
        f=self.f
        ScopeMaintenance(self.store).configure(f.owner,f.scope,frozen=False,expected_revision=1,reason='Fictional divergent branch',operation_id='unfreeze')
        source=self.store.record_source(f.owner,f.scope,system='fixture',external_id='derived',content='Fictional derived source',operation_id='derived')
        EvidenceTrust(self.store).source_attest(f.owner,f.scope,source['source_id'],source_revision=1,expected_attestation_revision=0,status='verified',origin_family='fixture',origin_ref='derived',reason='Fictional explicit parent',operation_id='attest-derived',parents=[{'source_id':f.source['source_id'],'source_revision':1}])
        ScopeMaintenance(self.store).configure(f.owner,f.scope,frozen=True,expected_revision=2,reason='Freeze divergent branch',operation_id='refreeze')
        review=self.preview();self.assertFalse(review['ready']);self.assertIn('UNACCOUNTED_CURRENT_DESCENDANTS',review['state']['blockers'])
        with self.assertRaises(PlatformError):self.apply(review)
        self.assertEqual(self.store.db.execute('SELECT count(*) FROM forgetting_source_blocks').fetchone()[0],0)
    def test_even_repinned_payload_cannot_add_body_fields_to_metadata_snapshot(self):
        from seraph_platform.core import encode
        journal=copy.deepcopy(self.capsule['journal']);snapshot=json.loads(journal['request']['snapshot_json']);snapshot['body']='Fictional private body'
        journal['request']['snapshot_json']=encode(snapshot);journal['request']['snapshot_digest']=digest(snapshot)
        with self.assertRaises(PlatformError):self.preview(journal=journal,expected_journal_digest=digest(journal))
    def test_current_identical_stop_is_a_no_replacement_replay(self):
        self.apply();review=self.preview();self.assertTrue(review['ready']);self.assertTrue(review['state']['stop_present'])
        count=self.store.db.execute('SELECT count(*) FROM forgetting_source_blocks').fetchone()[0]
        result=self.apply(review,operation_id='repeat-check')
        self.assertTrue(result['receipt']['already_present'])
        self.assertEqual(self.store.db.execute('SELECT count(*) FROM forgetting_source_blocks').fetchone()[0],count)

    def test_workspace_and_original_principal_mismatch_are_blockers(self):
        import uuid
        journal=copy.deepcopy(self.capsule['journal']);journal['workspace_id']=str(uuid.uuid4())
        review=self.preview(journal=journal,expected_journal_digest=digest(journal));self.assertIn('WORKSPACE_MISMATCH',review['state']['blockers'])
        journal=copy.deepcopy(self.capsule['journal']);principal=str(uuid.uuid4())
        journal['request']['principal_id']=principal;journal['history'][0]['principal_id']=principal
        review=self.preview(journal=journal,expected_journal_digest=digest(journal));self.assertIn('PRINCIPAL_UNAVAILABLE',review['state']['blockers'])
    def test_noncanonical_nested_json_cannot_hide_duplicate_fields(self):
        journal=copy.deepcopy(self.capsule['journal']);text=journal['request']['snapshot_json']
        journal['request']['snapshot_json']='{"scope_id":"hidden-private-value",'+text[1:]
        with self.assertRaises(PlatformError):self.preview(journal=journal,expected_journal_digest=digest(journal))
    def test_replay_review_expires_and_new_process_requires_fresh_review(self):
        review=self.preview();original=self.store.clock
        try:
            self.store.clock=lambda:review['expires_at']
            with self.assertRaises(PlatformError):self.apply(review)
        finally:self.store.clock=original
        self.api=ForgettingReplay(ForgettingRequests(self.store))
        with self.assertRaises(PlatformError):self.apply(review)
        self.assertTrue(self.apply()['current_scope_frozen'])
    def test_agent_schema_uses_replay_review_and_integer_free_journal_object(self):
        from seraph_platform.service import ToolService
        tools={t['name']:t for t in ToolService(self.store,[]).descriptors()}
        schema=tools['forgetting_stop_replay_apply']['inputSchema']['properties']
        self.assertEqual(schema['journal']['type'],'object');self.assertEqual(schema['review']['type'],'object')
        self.assertIn('forgetting_stop_replay_preview',schema['review']['description'])
        self.assertEqual(schema['confirm_local_replay']['type'],'boolean')

    def test_sqlite_integer_overflow_is_rejected_before_replay_queries(self):
        from seraph_platform.core import encode
        journal=copy.deepcopy(self.capsule['journal']);version=2**80
        journal['targets'][0]['source_revision']=version
        snapshot=json.loads(journal['request']['snapshot_json']);snapshot['targets'][0]['source_revision']=version
        snapshot['lineage']['nodes'][0]['source_revision']=version
        journal['request']['snapshot_json']=encode(snapshot);journal['request']['snapshot_digest']=digest(snapshot)
        with self.assertRaises(PlatformError):self.preview(journal=journal,expected_journal_digest=digest(journal))

    def test_extra_existing_block_is_conflict_not_silent_repair(self):
        f=self.f
        ScopeMaintenance(self.store).configure(f.owner,f.scope,frozen=False,expected_revision=1,reason='Fictional unrelated source',operation_id='unfreeze')
        extra=self.store.record_source(f.owner,f.scope,system='fixture',external_id='extra',content='Fictional unrelated evidence',operation_id='extra')
        ScopeMaintenance(self.store).configure(f.owner,f.scope,frozen=True,expected_revision=2,reason='Fictional freeze',operation_id='refreeze')
        self.apply()
        # A deliberately inconsistent old fixture must not be treated as a complete stop.
        self.store.db.execute('INSERT INTO forgetting_source_blocks VALUES (?,?,?,?)',(f.scope,extra['source_id'],1,self.key))
        review=self.preview();self.assertFalse(review['ready']);self.assertIn('PARTIAL_STOP_CONFLICT',review['state']['blockers'])
        with self.assertRaises(PlatformError):self.apply(review,operation_id='do-not-repair')
