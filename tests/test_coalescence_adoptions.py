"""Persistent native routing intent is atomic, immutable and separate from L3."""
import sqlite3,unittest
from unittest.mock import patch
from contextlib import closing
from seraph_platform import PlatformStore,PlatformError
from seraph_platform.core import request_authority
from seraph_platform.coalescence_adoptions import CoalescenceAdoptions
import test_coalescence_candidate_semantics as fixtures

class CoalescenceAdoptionTests(unittest.TestCase):
 def setUp(self):
  self.h=fixtures.CandidateSemanticsTests();self.addCleanup(self.h.doCleanups);self.h.setUp();self.store=self.h.store;self.admin=self.h.admin;self.scope=self.h.scope;self.api=CoalescenceAdoptions(self.store);self.semantic=self.h.preview()
 def args(self):return dict(candidate_operation_id='native-coalescence-candidate',semantic_digest=self.semantic['semantic_digest'],reason='Synthetic explicit routing intent',operation_id='native-coalescence-adoption',confirm_adopt=True)
 def adopt(self,**changes):return self.api.adopt(self.admin,self.scope,**(self.args()|changes))
 def test_persistent_intent_is_current_after_reopen_without_l3_or_score_transfer(self):
  before={t:[tuple(r) for r in self.store.db.execute('SELECT * FROM '+t)] for t in ('acceptances','acceptance_history','review_revisions','review_heads','assertion_keys')};value=self.adopt();self.assertEqual(len(value['members']),2);self.assertTrue(value['routing_intent_recorded']);self.assertFalse(value['knowledge_accepted'])
  for table,rows in before.items():self.assertEqual(rows,[tuple(r) for r in self.store.db.execute('SELECT * FROM '+table)])
  snapshot=self.h.snapshot();state=self.api.inspect(self.admin,self.scope,adoption_id=value['id']);self.assertTrue(state['inputs_current']);self.assertTrue(state['routing_consumers_enabled']);self.assertTrue(state['l2_retrieval_enabled']);self.assertFalse(state['ingestion_enabled']);self.assertFalse(state['l3_routing_enabled']);self.assertEqual(snapshot,self.h.snapshot())
  with closing(PlatformStore(self.store.path,clock=self.store.clock)) as other:self.assertEqual(state,CoalescenceAdoptions(other).inspect(self.admin,self.scope,adoption_id=value['id']))
 def test_precise_retry_does_not_duplicate_and_new_operation_reuses_existing_intent(self):
  value=self.adopt();before=self.h.snapshot();self.assertEqual(value,self.adopt());self.assertEqual(before,self.h.snapshot())
  with self.assertRaises(PlatformError) as caught:self.adopt(operation_id='other-adoption')
  self.assertEqual(caught.exception.code,'COALESCENCE_ALREADY_ADOPTED');self.assertEqual(before,self.h.snapshot())
 def test_failure_after_ledger_insert_rolls_back_ledger_members_receipt_and_tracking(self):
  before=self.h.snapshot()
  with patch.object(self.store,'_event',side_effect=RuntimeError('Synthetic adoption final event failure')),self.assertRaises(RuntimeError):self.adopt()
  self.assertEqual(before,self.h.snapshot());self.assertTrue(self.adopt()['routing_intent_recorded'])
 def test_tables_reject_mutation_delete_and_replace(self):
  self.adopt()
  for table in ('coalescence_adoptions','coalescence_adoption_members'):
   for sql in ('UPDATE '+table+' SET scope_id=scope_id','DELETE FROM '+table,'INSERT OR REPLACE INTO '+table+' SELECT * FROM '+table):
    before=self.h.snapshot()
    with self.store.transaction(),self.assertRaises(sqlite3.IntegrityError):self.store.db.execute(sql)
    self.assertEqual(before,self.h.snapshot())
 def test_confirmation_current_permissions_and_semantic_digest_are_required(self):
  for changes in (dict(confirm_adopt=False),dict(semantic_digest='0'*64)):
   before=self.h.snapshot()
   with self.assertRaises(PlatformError):self.adopt(**changes)
   self.assertEqual(before,self.h.snapshot())
  self.adopt();before=self.h.snapshot()
  with request_authority([self.scope],['admin','read','write','accept']),self.assertRaises(PlatformError):self.adopt()
  self.assertEqual(before,self.h.snapshot())
 def test_review_retraction_invalidates_routing_intent_but_preserves_history(self):
  value=self.adopt();self.h.h.attest(status='retracted');before=self.h.snapshot()
  with self.assertRaises(PlatformError):self.api.inspect(self.admin,self.scope,adoption_id=value['id'])
  self.assertEqual(before,self.h.snapshot());self.assertEqual(self.store.db.execute('SELECT count(*) FROM coalescence_adoptions').fetchone()[0],1)
