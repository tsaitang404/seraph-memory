"""Exact body/ownership review is required before any canonical evidence append."""
import unittest
from seraph_platform import PlatformError
from seraph_platform.core import request_authority
from seraph_platform.coalescence_ingestion_plan import CoalescenceIngestionPlan
import test_coalescence_adoptions as fixtures

class IngestionPlanTests(unittest.TestCase):
 def setUp(self):
  self.h=fixtures.CoalescenceAdoptionTests();self.addCleanup(self.h.doCleanups);self.h.setUp();self.adoption=self.h.adopt();self.store=self.h.store;self.admin=self.h.admin;self.scope=self.h.scope;self.agent=self.h.h.h.h.h.h.f.f.agent;self.api=CoalescenceIngestionPlan(self.store);self.target=self.adoption['canonical_id'];self.record=self.store.get_assertion(self.admin,self.scope,self.target);self.args=dict(body=self.record['body'],source_id=self.record['source_id'],source_revision=self.record['source_revision'])
 def preview(self,**changes):return self.api.preview(self.agent,self.scope,**(self.args|changes))
 def snapshot(self):return list(self.store.db.iterdump())
 def test_read_preview_binds_complete_owners_reviewed_body_and_existing_support(self):
  before=self.snapshot();value=self.preview();self.assertEqual(value['canonical_id'],self.target);self.assertEqual(len(value['retained_owner_ids']),2);self.assertEqual(value['evidence_mode'],'existing_support');self.assertFalse(value['executable']);self.assertFalse(value['evidence_appended']);self.assertEqual(before,self.snapshot())
 def test_unseen_text_with_same_structured_key_cannot_borrow_review(self):
  before=self.snapshot()
  with self.assertRaises(PlatformError) as caught:self.preview(body=dict(self.args['body'],text='Synthetic contradictory new meaning'))
  self.assertEqual(caught.exception.code,'COALESCENCE_INGESTION_MEANING_REVIEW_REQUIRED');self.assertEqual(before,self.snapshot())
 def test_writer_capture_is_read_only_validation_and_restores_native_write_mode(self):
  self.store.set_grants(self.admin,self.agent.principal_id,self.scope,['read','write']);before=self.snapshot();expected=self.preview()
  with self.store.transaction(),request_authority([self.scope],['read','write']):
   guard=self.api.capture(self.agent,self.scope,**self.args);self.assertFalse(self.store.db.execute('PRAGMA query_only').fetchone()[0]);self.assertEqual(guard.check(self.store,self.agent,self.scope),expected);self.assertEqual(before,self.snapshot())
  with self.store.transaction(),self.assertRaises(PlatformError):guard.check(self.store,self.agent,self.scope)
 def test_missing_write_and_nonowning_context_cannot_capture(self):
  before=self.snapshot()
  with self.assertRaises(PlatformError):self.api.capture(self.agent,self.scope,**self.args)
  with self.store.transaction(read_only=True),self.assertRaises(PlatformError):self.api.capture(self.agent,self.scope,**self.args)
  with self.store.transaction(),self.assertRaises(PlatformError):self.api.capture(self.agent,self.scope,**self.args)
  self.assertEqual(before,self.snapshot())
 def test_failed_validation_restores_write_mode_and_rolls_back_without_side_effect(self):
  self.store.set_grants(self.admin,self.agent.principal_id,self.scope,['read','write']);before=self.snapshot()
  with self.store.transaction():
   with self.assertRaises(PlatformError):self.api.capture(self.agent,self.scope,**(self.args|dict(body=dict(self.args['body'],text='Synthetic unseen body'))))
   self.assertFalse(self.store.db.execute('PRAGMA query_only').fetchone()[0]);self.assertEqual(before,self.snapshot())
 def test_any_write_invalidates_guard_even_if_routing_ids_still_look_equal(self):
  self.store.set_grants(self.admin,self.agent.principal_id,self.scope,['read','write'])
  with self.store.transaction():
   guard=self.api.capture(self.agent,self.scope,**self.args);self.store.db.execute('UPDATE principals SET name=name WHERE id=?',(self.agent.principal_id,))
   with self.assertRaises(PlatformError):guard.check(self.store,self.agent,self.scope)
 def test_new_support_is_explicitly_held_for_extension_protocol(self):
  source=self.store.record_source(self.admin,self.scope,system='synthetic.new-evidence',external_id='new',content='Synthetic new independent support',operation_id='ingestion-plan-new-source')['source_id'];before=self.snapshot();value=self.preview(source_id=source,source_revision=1);self.assertEqual(value['evidence_mode'],'new_support_requires_extension');self.assertTrue(value['evidence_extension_required']);self.assertFalse(value['executable']);self.assertEqual(before,self.snapshot())

 def test_read_transaction_cannot_be_disguised_by_manually_disabling_query_only(self):
  self.store.set_grants(self.admin,self.agent.principal_id,self.scope,['read','write']);before=self.snapshot()
  with self.store.transaction(read_only=True):
   self.store.db.execute('PRAGMA query_only=OFF')
   try:
    with self.assertRaises(PlatformError) as caught:self.api.capture(self.agent,self.scope,**self.args)
    self.assertEqual(caught.exception.code,'COALESCENCE_INGESTION_CONTEXT')
   finally:self.store.db.execute('PRAGMA query_only=ON')
  self.assertEqual(before,self.snapshot())
 def test_owning_writer_retains_sqlite_lock_through_validation_and_guard_check(self):
  import sqlite3
  from contextlib import closing
  self.store.set_grants(self.admin,self.agent.principal_id,self.scope,['read','write']);before=self.snapshot()
  with self.store.transaction():
   guard=self.api.capture(self.agent,self.scope,**self.args)
   with closing(sqlite3.connect(self.store.path,timeout=0)) as other:
    with self.assertRaises(sqlite3.OperationalError):other.execute('UPDATE principals SET name=name WHERE id=?',(self.agent.principal_id,))
   self.assertEqual(guard.check(self.store,self.agent,self.scope)['canonical_id'],self.target)
  self.assertEqual(before,self.snapshot())
 def test_previously_reviewed_alias_body_is_a_known_variant_after_endpoint_normalization(self):
  alias=next(m for m in self.adoption['members'] if m['assertion_id']!=self.target);body=self.store.get_assertion(self.agent,self.scope,alias['assertion_id'],alias['assertion_revision'])['body'];before=self.snapshot();value=self.preview(body=body);self.assertEqual(value['canonical_id'],self.target);self.assertIn(alias,value['matched_reviewed_variants']);self.assertEqual(before,self.snapshot())
