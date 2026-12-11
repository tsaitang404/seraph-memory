"""Core merge preserves adoption records and never clears unresolved remote effects."""
import unittest
from unittest.mock import patch
from seraph_platform import PlatformError
from seraph_platform.entity_merge_core import CoreEntityMerge
from seraph_platform.entity_merge_preview import EntityMergePreview
from seraph_platform.entity_merge_imports import IMPORT_TABLES
from seraph_platform.trust import EvidenceTrust
from seraph_platform.trilium_connector import TriliumConnector
import test_trilium_adoption as fixtures

class AdoptionHistoryMergeTests(unittest.TestCase):
 def setUp(self):
  h=self.h=fixtures.AdoptionTests();h.setUp();self.addCleanup(h.doCleanups)
  self.store=h.store;self.session=h.session;self.scope=h.scope;self.source=h.entity
  self.source_revision=self.store.get_entity(self.session,self.scope,self.source)['current_revision']
  self.target=self.store.create_entity(self.session,self.scope,namespace='adoption-merge',external_key='target',type_key='service',name='Synthetic canonical service',operation_id='adoption-merge-target')['entity_id']
  trust=EvidenceTrust(self.store)
  for entity,version in ((self.source,self.source_revision),(self.target,1)):
   key=self.store.db.execute('SELECT namespace,external_key FROM entity_keys WHERE entity_id=?',(entity,)).fetchone()
   trust.identity_attest(self.session,self.scope,entity,entity_revision=version,expected_attestation_revision=0,status='verified',namespace=key[0],external_key=key[1],reason='Synthetic identity review',operation_id='verify-'+entity)
  self.proof=self.store.record_source(self.session,self.scope,system='manual.identity',external_id='adoption-merge',content='Synthetic same-service identity evidence',operation_id='adoption-proof')
  trust.source_attest(self.session,self.scope,self.proof['source_id'],source_revision=1,expected_attestation_revision=0,status='verified',origin_family='manual-review',origin_ref='synthetic://adoption-merge',reason='Synthetic proof',operation_id='verify-adoption-proof')
  from seraph_platform.promotion import Promotion
  worker=Promotion(self.store)
  for _ in range(50):
   if worker.run_one(self.session,self.scope)['state']=='idle':break
  else:self.fail('Synthetic jobs did not drain')
  self.staged=h.stage();self.api=CoreEntityMerge(self.store)
 def preview(self):return EntityMergePreview(self.store).preview(self.session,self.scope,source_entity_id=self.source,target_entity_id=self.target,expected_source_revision=self.source_revision,expected_target_revision=1)
 def apply(self,plan):return self.api._apply_local(self.session,self.scope,source_id=self.source,target_id=self.target,expected_source_revision=self.source_revision,expected_target_revision=1,plan_digest=plan['plan_digest'],decision_source_id=self.proof['source_id'],decision_source_revision=1,decision='same_real_entity',reason='Synthetic identity correction',operation_id='merge-adoption-history')
 def undo(self):return self.api._compensate_local(self.session,self.scope,original_operation_id='merge-adoption-history',reason='Synthetic undo',operation_id='undo-adoption-history')
 def snapshot(self):return {table:[tuple(row) for row in self.store.db.execute('SELECT * FROM '+table)] for table in IMPORT_TABLES}
 def test_unattempted_adoption_retains_original_rich_text_and_is_fenced(self):
  h=self.h;before=self.snapshot();calls=len(h.remote.calls);self.apply(self.preview())
  self.assertEqual(before,self.snapshot());self.assertEqual(len(h.remote.calls),calls)
  intent=h.host.get(self.session,self.scope,adoption_id=self.staged['adoption_id']);self.assertEqual(intent['expected_content'],h.raw)
  with self.assertRaises(PlatformError) as error:h.send(self.staged['adoption_id'])
  self.assertEqual(error.exception.code,'TRILIUM_IDENTITY_REVIEW_REQUIRED');self.assertEqual(h.changed,0);self.assertEqual(len(h.remote.calls),calls)
  self.undo();self.assertEqual(before,self.snapshot());self.assertEqual(h.changed,0)
 def test_remote_write_without_local_confirmation_blocks_until_native_recovery(self):
  h=self.h;compare=TriliumConnector.compare_replace
  def interrupted(client,**args):compare(client,**args);raise RuntimeError('Synthetic interruption after remote commit')
  with patch.object(TriliumConnector,'compare_replace',interrupted):
   with self.assertRaises(RuntimeError):h.send(self.staged['adoption_id'])
  self.assertEqual(h.changed,1);plan=self.preview();self.assertTrue(plan['sync_interlock']['blocked']);before=self.snapshot();calls=len(h.remote.calls)
  with self.assertRaises(PlatformError) as error:self.apply(plan)
  self.assertEqual(error.exception.code,'SYNC_IDENTITY_IN_FLIGHT');self.assertEqual(before,self.snapshot());self.assertEqual(len(h.remote.calls),calls)
  recovered=h.send(self.staged['adoption_id']);self.assertEqual(recovered['state'],'confirmed');self.assertEqual(h.changed,1)
  before=self.snapshot();calls=len(h.remote.calls);self.apply(self.preview());self.assertEqual(before,self.snapshot());self.assertEqual(len(h.remote.calls),calls)
 def test_confirmed_adoption_and_mapping_stay_exact_through_merge_and_undo(self):
  h=self.h;done=h.send(self.staged['adoption_id']);self.assertEqual(done['state'],'confirmed')
  before=self.snapshot();calls=len(h.remote.calls);self.apply(self.preview());self.assertEqual(before,self.snapshot())
  self.assertEqual(done,h.send(self.staged['adoption_id']));self.assertEqual(len(h.remote.calls),calls)
  self.undo();self.assertEqual(before,self.snapshot());self.assertEqual(len(h.remote.calls),calls);self.assertEqual(h.changed,1)
 def test_later_local_cancellation_is_not_overwritten_by_compensation(self):
  h=self.h;self.apply(self.preview());intent=h.host.get(self.session,self.scope,adoption_id=self.staged['adoption_id'])
  h.host.cancel(self.session,self.scope,adoption_id=self.staged['adoption_id'],expected_content_digest=intent['content_digest'],reason='Synthetic later decision',operation_id='cancel-after-merge')
  before=self.snapshot()
  with self.assertRaises(PlatformError) as error:self.undo()
  self.assertEqual(error.exception.code,'REVISION_CONFLICT');self.assertEqual(before,self.snapshot());self.assertEqual(h.changed,0)

 def test_mismatched_confirmation_cannot_retire_an_attempt(self):
  h=self.h;compare=TriliumConnector.compare_replace
  def interrupted(client,**args):compare(client,**args);raise RuntimeError('Synthetic interrupted confirmation')
  with patch.object(TriliumConnector,'compare_replace',interrupted):
   with self.assertRaises(RuntimeError):h.send(self.staged['adoption_id'])
  # Schema-admissible corrupt metadata: confirmation refers to another entity.
  # Native APIs never create this; integrity inspection must still reject it.
  mapping='synthetic-wrong-confirmation-mapping'
  intent=h.host.get(self.session,self.scope,adoption_id=self.staged['adoption_id'])
  self.store.db.execute('INSERT INTO trilium_sync_maps VALUES (?,?,?,?,?,?,?)',(mapping,self.scope,h.f.batch,'fixture',self.target,'unbound',1))
  self.store.db.execute('INSERT INTO trilium_sync_baselines VALUES (?,?,?,?,?,?,?,?,?)',(mapping,1,self.scope,intent['document_json'],'new-blob','synthetic-hash',self.session.principal_id,'synthetic-corrupt-baseline',self.store.clock()))
  self.store.db.execute('INSERT INTO trilium_adoption_confirmations VALUES (?,?,?,?,?,?,?)',(self.staged['adoption_id'],self.scope,mapping,'new-blob',self.session.principal_id,'synthetic-corrupt-confirmation',self.store.clock()))
  self.assertFalse(self.store.db.execute('PRAGMA foreign_key_check').fetchall());before=self.snapshot();calls=len(h.remote.calls)
  with self.assertRaises(PlatformError) as error:self.preview()
  self.assertEqual(error.exception.code,'MAPPING_INTEGRITY');self.assertEqual(before,self.snapshot());self.assertEqual(len(h.remote.calls),calls)
