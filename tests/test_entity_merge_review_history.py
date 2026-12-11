"""Later identity corrections retain settled note-review history verbatim."""
import unittest
from unittest.mock import patch
from seraph_platform import PlatformError
from seraph_platform.trust import EvidenceTrust
from seraph_platform.entity_merge_core import CoreEntityMerge
from seraph_platform.entity_merge_preview import EntityMergePreview
from seraph_platform.trilium_review_retention import review_reference_contract
from seraph_platform.trilium_sync_identity import TriliumSyncIdentity
import test_trilium_identity_delivery as fixtures

class ReviewRetentionTests(unittest.TestCase):
 def setUp(self):
  h=self.h=fixtures.IdentityDeliveryTests();h.setUp();self.addCleanup(h.doCleanups)
  self.store,self.session,self.scope=h.store,h.session,h.scope
 def contract(self):
  with self.store.transaction(read_only=True):return review_reference_contract(self.store,self.scope)
 def history(self):
  return {table:[tuple(row) for row in self.store.db.execute('SELECT * FROM '+table)] for table in (
   'trilium_identity_reviews','trilium_identity_review_attempts','trilium_identity_review_observations',
   'trilium_identity_review_confirmations','trilium_identity_review_cancellations')}
 def later_merge(self):
  entity=self.store.create_entity(self.session,self.scope,namespace='hostname',external_key='synthetic-next-host',type_key='host',name='Next host',operation_id='next-host')['entity_id']
  EvidenceTrust(self.store).identity_attest(self.session,self.scope,entity,entity_revision=1,expected_attestation_revision=0,status='verified',namespace='hostname',external_key='synthetic-next-host',reason='Synthetic next host verification',operation_id='next-host-verified')
  self.store.db.execute("UPDATE jobs SET state='cancelled' WHERE scope_id=?",(self.scope,))
  source=self.h.merged.ids[1]
  plan=EntityMergePreview(self.store).preview(self.session,self.scope,source_entity_id=source,target_entity_id=entity,expected_source_revision=1,expected_target_revision=1)
  return CoreEntityMerge(self.store)._apply_local(self.session,self.scope,source_id=source,target_id=entity,
   expected_source_revision=1,expected_target_revision=1,plan_digest=plan['plan_digest'],decision_source_id=self.h.merged.proof['source_id'],
   decision_source_revision=1,decision='same_real_entity',reason='Synthetic later correction',operation_id='later-merge')
 def cancel(self):
  return self.h.h.api.cancel(self.session,self.scope,review_id=self.h.staged['review_id'],expected_content_digest=self.h.staged['content_digest'],reason='Synthetic cancel before later correction',operation_id='cancel-before-merge')
 def test_staged_history_blocks_later_merge_without_writes_or_network(self):
  self.assertIn('REVIEW_NOT_SETTLED',self.contract()['reason_codes'])
  calls=len(self.h.remote.calls)
  with self.store.transaction(),self.assertRaises(PlatformError) as error:CoreEntityMerge(self.store)._check_scope(self.scope)
  self.assertEqual(error.exception.code,'MERGE_SCOPE_UNSUPPORTED');self.assertEqual(len(self.h.remote.calls),calls)
 def test_native_cancelled_history_survives_later_merge_and_compensation(self):
  self.cancel();self.assertTrue(self.contract()['supported']);before=self.history();calls=len(self.h.remote.calls)
  self.later_merge();self.assertEqual(self.history(),before)
  CoreEntityMerge(self.store)._compensate_local(self.session,self.scope,original_operation_id='later-merge',reason='Synthetic later compensation',operation_id='later-undo')
  self.assertEqual(self.history(),before);self.assertEqual(len(self.h.remote.calls),calls)
 def test_native_confirmed_history_is_retained_and_does_not_approve_new_identity(self):
  self.h.send();self.assertTrue(self.contract()['supported']);before=self.history();calls=len(self.h.remote.calls)
  self.assertTrue(TriliumSyncIdentity(self.store).get(self.session,self.scope,mapping_id=self.h.mapping)['resume_eligible'])
  self.later_merge();self.assertEqual(self.history(),before)
  status=TriliumSyncIdentity(self.store).get(self.session,self.scope,mapping_id=self.h.mapping)
  self.assertFalse(status['resume_eligible']);self.assertEqual(len(self.h.remote.calls),calls)
  CoreEntityMerge(self.store)._compensate_local(self.session,self.scope,original_operation_id='later-merge',reason='Synthetic compensation after confirmed history',operation_id='confirmed-later-undo')
  self.assertEqual(self.history(),before);self.assertFalse(TriliumSyncIdentity(self.store).get(self.session,self.scope,mapping_id=self.h.mapping)['resume_eligible'])
  self.assertEqual(len(self.h.remote.calls),calls)
 def test_uncertain_attempt_cannot_be_retained_as_settled_even_after_remote_write(self):
  from seraph_platform.trilium_connector import TriliumConnector
  original=TriliumConnector.compare_replace
  def crash(client,**kwargs):original(client,**kwargs);raise RuntimeError('Synthetic lost response')
  with patch.object(TriliumConnector,'compare_replace',crash),self.assertRaises(RuntimeError):self.h.send()
  self.assertEqual(self.h.changed,1);value=self.contract();self.assertFalse(value['supported'])
  self.assertIn('REVIEW_REMOTE_EFFECT_UNRESOLVED',value['reason_codes'])
  before=self.history();calls=len(self.h.remote.calls)
  with self.store.transaction(),self.assertRaises(PlatformError):CoreEntityMerge(self.store)._check_scope(self.scope)
  self.assertEqual(self.history(),before);self.assertEqual(len(self.h.remote.calls),calls)
 def test_sql_cancellation_without_native_receipt_is_not_settlement_authority(self):
  self.store.db.execute('INSERT INTO trilium_identity_review_cancellations VALUES (?,?,?,?,?,?)',
   (self.h.staged['review_id'],self.scope,'Synthetic unreceipted cancellation',self.session.principal_id,'raw-cancel',self.store.clock()))
  value=self.contract();self.assertFalse(value['supported']);self.assertIn('REVIEW_NATIVE_CANCELLATION_REQUIRED',value['reason_codes'])
 def test_oversized_history_fails_before_loading_complete_rich_text(self):
  row=dict(self.store.db.execute('SELECT * FROM trilium_identity_reviews').fetchone())
  row.update(id='oversized-synthetic-review',operation_id='oversized-synthetic-stage',expected_content='x'*(8*1024*1024+1))
  self.store.db.execute('INSERT INTO trilium_identity_reviews ('+','.join(row)+') VALUES ('+','.join(':'+key for key in row)+')',row)
  with self.assertRaises(PlatformError) as error:self.contract()
  self.assertEqual(error.exception.code,'MERGE_PREVIEW_LIMIT')
