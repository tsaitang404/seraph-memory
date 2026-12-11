"""Actual alias release/undo with two preserved native note bindings."""
import unittest
from unittest.mock import patch
from seraph_platform import PlatformError
from seraph_platform.core import encode,digest
from seraph_platform.entity_split_identity import SplitIdentityPreview
from seraph_platform.entity_split_alias_release import AliasPartitionRelease
from seraph_platform.entity_split_alias_commands import EntitySplitAliasCommands
from seraph_platform.entity_split_knowledge_prepare import SplitKnowledgePreparation
from seraph_platform.split_preparation_checkpoint import PreparationCompensation
from seraph_platform.trilium_sync_pause import TriliumSyncPause,_state
from seraph_platform.trust import EvidenceTrust
from seraph_platform.promotion import Promotion
import test_alias_partition_notes as fixtures


class MappedAliasExecutionTests(unittest.TestCase):
    def setUp(self):
        self.h=fixtures.AliasNotePlanTests();self.h.setUp();self.addCleanup(self.h.doCleanups)
        self.s=self.h.h.store;self.f=self.h.f;self.api=AliasPartitionRelease(self.s)
        self.args=dict(self.h.args,preserve_notes=True)
        raw=SplitIdentityPreview(self.s).preview(self.f.admin,self.f.scope,**self.args)
        self.args['knowledge_dispositions']=[dict(assertion_id=r['assertion_id'],assertion_revision=r['revision'],
            expected_body_fingerprint=r['body_fingerprint'],expected_acceptance_revision=r['acceptance_head_revision'] or 0,
            action='preserve_current_interpretation') for r in raw['historical_impact']['revisions'] if r['canonical_interpretation_changes']]
        raw=SplitIdentityPreview(self.s).preview(self.f.admin,self.f.scope,**self.args)
        src=self.s.record_source(self.f.admin,self.f.scope,system='synthetic',external_id='notes-review',
            content=encode(raw['identity_review']['review_template']),operation_id='notes-review')
        EvidenceTrust(self.s).source_attest(self.f.admin,self.f.scope,src['source_id'],source_revision=1,
            expected_attestation_revision=0,status='verified',origin_family='synthetic-independent',origin_ref='synthetic://notes-review',
            reason='Synthetic complete preserved-note partition',operation_id='notes-attest')
        self.args.update(decision_source_id=src['source_id'],decision_source_revision=1)
        for _ in range(50):
            if Promotion(self.s).run_one(self.f.admin,self.f.scope)['state']=='idle':break
        else:self.fail('Synthetic pending tasks did not drain')

    def plan(self):return self.api.preview(self.f.admin,self.f.scope,**self.args)
    def release(self,plan=None):return self.api._release_local(self.f.admin,self.f.scope,arguments=self.args,
        plan_digest=(plan or self.plan())['plan_digest'],reason='Synthetic original notes retained',operation_id='mapped-alias-release',confirm_release=True)
    def undo_plan(self):return self.api._compensation_preview(self.f.admin,self.f.scope,original_operation_id='mapped-alias-release')
    def undo(self,plan=None):return self.api._compensate_local(self.f.admin,self.f.scope,original_operation_id='mapped-alias-release',
        plan_digest=(plan or self.undo_plan())['plan_digest'],reason='Synthetic topology restoration',operation_id='mapped-alias-undo',confirm_compensation=True)
    def snapshot(self):return {r[0]:[tuple(row) for row in self.s.db.execute('SELECT * FROM "'+r[0]+'"')]
        for r in self.s.db.execute("SELECT name FROM sqlite_master WHERE type='table' AND name NOT LIKE 'sqlite_%'").fetchall()}

    def test_actual_release_and_undo_preserve_original_notes_knowledge_and_pauses(self):
        before=self.snapshot();plan=self.plan();self.assertTrue(plan['internal_release_available'],plan['blockers'])
        self.assertTrue(plan['note_obligations']['execution_supported'])
        result=self.release(plan);self.assertEqual(result['compensation_checkpoint']['schema'],'seraph.alias-partition-checkpoint/3')
        notes=result['compensation_checkpoint']['current_knowledge']['mapped_notes'];self.assertEqual(len(notes),2)
        self.assertEqual(result,self.api._get(self.f.admin,self.f.scope,operation_id='mapped-alias-release'))
        self.assertTrue(self.undo_plan()['execution_available']);self.assertTrue(self.undo()['original_topology_restored'])
        after=self.snapshot()
        for name in ('trilium_notes','trilium_sync_maps','trilium_sync_baselines','entity_keys','assertion_revisions','review_revisions','acceptances'):
            self.assertEqual(before[name],after[name],name)
        with self.s.transaction(read_only=True):
            for note in notes:self.assertTrue(_state(self.s,self.f.scope,note['note']['mapping_id'])['paused'])
        self.assertFalse(self.s.db.execute('PRAGMA foreign_key_check').fetchall())

    def test_exact_retry_creates_no_additional_pause_or_child(self):
        plan=self.plan();result=self.release(plan);before=self.snapshot()
        self.assertEqual(result,self.release(plan));self.assertEqual(before,self.snapshot())

    def test_second_note_failure_rolls_back_preparation_pauses_edges_and_parent(self):
        plan=self.plan();before=self.snapshot();native=TriliumSyncPause.set;calls=[]
        def fail_second(api,*args,**kwargs):
            calls.append(kwargs['mapping_id'])
            if len(calls)==2:raise RuntimeError('Synthetic second alias-note pause failure')
            return native(api,*args,**kwargs)
        with patch.object(TriliumSyncPause,'set',fail_second),self.assertRaises(RuntimeError):self.release(plan)
        self.assertEqual(len(calls),2);self.assertEqual(before,self.snapshot())

    def test_late_parent_checkpoint_failure_rolls_back_everything(self):
        plan=self.plan();before=self.snapshot()
        with patch('seraph_platform.alias_partition_checkpoint.capture',side_effect=RuntimeError('Synthetic late checkpoint failure')),self.assertRaises(RuntimeError):self.release(plan)
        self.assertEqual(before,self.snapshot())

    def test_late_undo_verification_failure_preserves_released_edges_and_pauses(self):
        from seraph_platform.alias_partition_compensation import AliasPartitionCompensation
        self.release();plan=self.undo_plan();before=self.snapshot()
        with patch.object(AliasPartitionCompensation,'_verify_restored',side_effect=RuntimeError('Synthetic late undo failure')),self.assertRaises(RuntimeError):self.undo(plan)
        self.assertEqual(before,self.snapshot())

    def test_missing_native_note_proof_cannot_become_valid_historical_readback(self):
        receipt=self.release();checkpoint=receipt['compensation_checkpoint'];current=checkpoint['current_knowledge']
        current['mapped_notes'].pop()
        current['fingerprint']=digest({k:v for k,v in current.items() if k!='fingerprint'})
        checkpoint['fingerprint']=digest({k:v for k,v in checkpoint.items() if k!='fingerprint'})
        sql=self.s.db.execute("SELECT sql FROM sqlite_master WHERE name='immutable_operations_update'").fetchone()[0]
        self.s.db.execute('DROP TRIGGER immutable_operations_update')
        self.s.db.execute('UPDATE operations SET result_json=? WHERE operation_id=? AND principal_id=?',
            (encode(receipt),'mapped-alias-release',self.f.admin.principal_id))
        self.s.db.execute(sql);before=self.snapshot()
        with self.assertRaises(PlatformError):self.api._get(self.f.admin,self.f.scope,operation_id='mapped-alias-release')
        self.assertEqual(before,self.snapshot())

    def test_manual_resume_blocks_old_undo_but_preserves_historical_receipt(self):
        receipt=self.release();plan=self.undo_plan();note=receipt['compensation_checkpoint']['current_knowledge']['mapped_notes'][0]
        TriliumSyncPause(self.s).set(self.f.admin,self.f.scope,mapping_id=note['note']['mapping_id'],expected_mapping_revision=1,
            expected_pause_revision=note['pause_revision'],paused=False,reason='Synthetic manual resume',operation_id='manual-resume',confirm_change=True)
        self.assertFalse(self.undo_plan()['execution_available']);before=self.snapshot()
        with self.assertRaises(PlatformError):self.undo(plan)
        self.assertEqual(before,self.snapshot());self.assertEqual(receipt,self.api._get(self.f.admin,self.f.scope,operation_id='mapped-alias-release'))

    def test_release_and_repause_cannot_revalidate_old_undo(self):
        receipt=self.release();note=receipt['compensation_checkpoint']['current_knowledge']['mapped_notes'][0]
        for paused,version,operation in ((False,1,'manual-release'),(True,2,'manual-repause')):
            TriliumSyncPause(self.s).set(self.f.admin,self.f.scope,mapping_id=note['note']['mapping_id'],expected_mapping_revision=1,
                expected_pause_revision=version,paused=paused,reason='Synthetic later transition',operation_id=operation,confirm_change=True)
        self.assertFalse(self.undo_plan()['execution_available'])

    def test_deferred_preparation_cannot_execute_as_an_independent_command(self):
        plan=self.plan();before=self.snapshot()
        with self.assertRaises(PlatformError):SplitKnowledgePreparation(self.s)._prepare_local(self.f.admin,self.f.scope,
            arguments=self.args,plan_digest=plan['preparation_plan_digest'],reason='Synthetic forbidden orphan preparation',
            operation_id='orphan-preparation',confirm_prepare=True,allow_preserved_notes=True)
        self.assertEqual(before,self.snapshot())

    def test_child_compensation_cannot_bypass_parent_note_and_alias_protection(self):
        receipt=self.release();before=self.snapshot()
        with self.assertRaises(PlatformError):PreparationCompensation(self.s).preview(self.f.admin,self.f.scope,
            original_operation_id=receipt['knowledge_preparation_operation_id'])
        self.assertEqual(before,self.snapshot())

    def test_public_apply_readback_retry_and_undo_keep_pauses(self):
        public=EntitySplitAliasCommands(self.s);plan=public.preview(self.f.admin,self.f.scope,**self.args)
        call=dict(self.args,plan_digest=plan['plan_digest'],reason='Synthetic public preserved notes',operation_id='public-mapped-alias',confirm_release=True)
        result=public.apply(self.f.admin,self.f.scope,**call);self.assertEqual(result['notes_preserved'],2)
        before=self.snapshot();self.assertEqual(result,public.apply(self.f.admin,self.f.scope,**call));self.assertEqual(before,self.snapshot())
        self.assertEqual(result,public.get(self.f.admin,self.f.scope,operation_id='public-mapped-alias')['record'])
        undo=public.compensation_preview(self.f.admin,self.f.scope,original_operation_id='public-mapped-alias')
        self.assertTrue(undo['execution_available'])
        restored=public.compensate(self.f.admin,self.f.scope,original_operation_id='public-mapped-alias',plan_digest=undo['plan_digest'],
            reason='Synthetic public restoration',operation_id='public-mapped-undo',confirm_compensation=True)
        self.assertEqual(restored['notes_preserved'],2);self.assertFalse(restored['synchronization_resumed'])
        with self.s.transaction(read_only=True):
            for note in plan['note_obligations']['notes']:self.assertTrue(_state(self.s,self.f.scope,note['mapping_id'])['paused'])

    def test_tool_dispatch_exposes_explicit_boolean_and_native_note_count(self):
        from seraph_platform.service import ToolService,Credential
        service=ToolService(self.s,[])
        descriptors={row['name']:row for row in service.descriptors()}
        for name in ('entity_split_alias_preview','entity_split_alias_apply'):
            self.assertEqual(descriptors[name]['inputSchema']['properties']['preserve_notes']['type'],'boolean')
        credential=Credential('0'*64,self.f.admin.principal_id,frozenset({self.f.scope}),self.s.clock()+60,
            permissions=frozenset({'admin','read','write','accept'}))
        plan=service.call(credential,'entity_split_alias_preview',dict(scope_id=self.f.scope,**self.args))
        result=service.call(credential,'entity_split_alias_apply',dict(scope_id=self.f.scope,**self.args,
            plan_digest=plan['plan_digest'],reason='Synthetic tool note preservation',operation_id='tool-mapped-alias',confirm_release=True))
        self.assertEqual(result['notes_preserved'],2)
        self.assertFalse(result['synchronization_resumed'])

    def test_second_identity_only_partition_reuses_existing_pauses(self):
        self.release();self.undo()
        args={k:v for k,v in self.args.items() if k in ('source_entity_id','expected_source_revision','targets','preserve_notes')}
        raw=SplitIdentityPreview(self.s).preview(self.f.admin,self.f.scope,**args)
        args['decisions']=[dict(entity_id=m['entity_id'],expected_entity_revision=m['entity_revision'],
            expected_redirect_revision=m['redirect_revision'],expected_keys_fingerprint=m['key_inventory_fingerprint'],
            action='release_alias' if m['entity_id']==self.h.h.ids[0] else 'retain_redirect_edge') for m in raw['members']]
        args['knowledge_dispositions']=[]
        raw=SplitIdentityPreview(self.s).preview(self.f.admin,self.f.scope,**args)
        self.assertEqual(raw['knowledge_disposition']['plans'],[])
        src=self.s.record_source(self.f.admin,self.f.scope,system='synthetic',external_id='again-review',
            content=encode(raw['identity_review']['review_template']),operation_id='again-review')
        EvidenceTrust(self.s).source_attest(self.f.admin,self.f.scope,src['source_id'],source_revision=1,
            expected_attestation_revision=0,status='verified',origin_family='synthetic-independent',origin_ref='synthetic://again-review',
            reason='Synthetic reviewed identity-only preserved notes',operation_id='again-attest')
        args.update(decision_source_id=src['source_id'],decision_source_revision=1)
        for _ in range(50):
            if Promotion(self.s).run_one(self.f.admin,self.f.scope)['state']=='idle':break
        plan=self.api.preview(self.f.admin,self.f.scope,**args);self.assertTrue(plan['identity_only'])
        self.assertTrue(plan['internal_release_available'],plan['blockers'])
        pauses=self.s.db.execute("SELECT count(*) FROM outbox WHERE aggregate_type='trilium_sync_pause'").fetchone()[0]
        result=self.api._release_local(self.f.admin,self.f.scope,arguments=args,plan_digest=plan['plan_digest'],
            reason='Synthetic second identity-only partition',operation_id='second-mapped-release',confirm_release=True)
        self.assertEqual(result['preserved_versions'],0)
        self.assertEqual(pauses,self.s.db.execute("SELECT count(*) FROM outbox WHERE aggregate_type='trilium_sync_pause'").fetchone()[0])
        self.assertEqual(result,self.api._get(self.f.admin,self.f.scope,operation_id='second-mapped-release'))
