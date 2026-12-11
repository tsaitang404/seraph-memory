"""Historical decisions remain original decisions, never new identity approval."""
import unittest
from unittest.mock import patch
from seraph_platform import PlatformError
from seraph_platform.extraction_review_retention import review_history_contract
import test_extraction_review_resolution as fixtures
import test_extraction_linked_reopen as linked


class ReviewRetentionTests(unittest.TestCase):
 def setUp(self):
  self.h=fixtures.ExtractionResolutionTests();self.h.setUp();self.addCleanup(self.h.doCleanups);self.f=self.h.f
 def inspect(self,scope=None):
  with self.f.store.transaction(read_only=True):return review_history_contract(self.f.store,scope or self.f.scope)
 def dismiss(self,op='dismiss'):
  self.h.resolve(self.h.plan(action='dismiss'),op)
 def test_no_decision_does_not_claim_pending_report_validation(self):
  result=self.inspect();self.assertTrue(result['complete']);self.assertEqual(result['validated_decisions'],0)
  self.assertFalse(result['identity_mutation_admitted'])
 def test_dismiss_reopen_dismiss_preserves_all_generations_read_only(self):
  self.dismiss();f=self.f;plan=f.extraction.review_reopen_preview(f.admin,f.scope,job_id=self.h.job['id'],ordinal=0)
  f.extraction.review_reopen(f.admin,f.scope,job_id=self.h.job['id'],ordinal=0,preview_digest=plan['preview_digest'],reason='Synthetic re-review',operation_id='reopen',confirm_reopen=True)
  self.dismiss('dismiss-again');before=f.store.db.total_changes;result=self.inspect()
  self.assertTrue(result['complete'],result);self.assertEqual(result['validated_decisions'],3)
  self.assertEqual(result,self.inspect());self.assertEqual(before,f.store.db.total_changes)
  self.assertFalse(result['identity_approval_transferred'])
 def test_missing_native_receipt_never_passes(self):
  self.dismiss();db=self.f.store.db
  # The validator reads native receipts; intercept only that read, not history.
  original=db.execute
  class Cursor:
   def fetchone(self):return None
  class Proxy:
   in_transaction=True
   def execute(self,sql,args=()):
    if sql.startswith('SELECT length(CAST(result_json AS BLOB)) FROM operations'):return Cursor()
    return original(sql,args)
  with patch.object(self.f.store,'db',Proxy()):result=review_history_contract(self.f.store,self.f.scope)
  self.assertFalse(result['complete']);self.assertEqual(result['reason_codes'],['EXTRACTION_REVIEW_UNPROVEN'])
 def test_source_changed_after_review_keeps_original_history(self):
  self.dismiss();before=self.inspect();f=self.f
  f.store.record_source(f.admin,f.scope,system='L1',external_id='file',content='Synthetic later content.',expected_revision=1,operation_id='later-source')
  self.assertEqual(self.inspect(),before)
 def test_scope_and_complete_budgets(self):
  self.dismiss();self.assertEqual(self.inspect('synthetic-other-scope')['validated_decisions'],0)
  for name,value in [('MAX_ROWS',0),('MAX_BYTES',1)]:
   with patch('seraph_platform.extraction_review_retention.'+name,value):result=self.inspect()
   self.assertFalse(result['complete']);self.assertIsNone(result['validated_decisions']);self.assertIsNone(result['history_fingerprint'])
   self.assertEqual(result['reason_codes'],['EXTRACTION_RETENTION_LIMIT'])
 def test_snapshot_required(self):
  with self.assertRaises(PlatformError):review_history_contract(self.f.store,self.f.scope)
 def test_missing_saved_proposal_blocks_history_retention(self):
  self.dismiss()
  with self.f.store.transaction():self.f.store.db.execute("UPDATE jobs SET result_json=? WHERE id=?",('{"review":[]}',self.h.job['id']))
  result=self.inspect();self.assertFalse(result['complete']);self.assertIsNone(result['history_fingerprint'])
  self.assertEqual(result['reason_codes'],['EXTRACTION_REVIEW_UNPROVEN'])
 def test_schema_guard_must_be_exact(self):
  self.dismiss()
  with self.f.store.transaction():self.f.store.db.execute('DROP TRIGGER extraction_review_event_transition')
  result=self.inspect();self.assertFalse(result['complete']);self.assertEqual(result['reason_codes'],['EXTRACTION_SCHEMA_UNREVIEWED'])


class LinkedReviewRetentionTests(unittest.TestCase):
 def test_link_withdraw_reopen_relink_keeps_exact_old_receipts(self):
  h=linked.LinkedReopenTests();h.setUp();self.addCleanup(h.doCleanups);f=h.f
  def inspect():
   with f.store.transaction(read_only=True):return review_history_contract(f.store,f.scope)
  self.assertTrue(inspect()['complete'],inspect())
  h.withdraw(True);h.reopen();result=inspect()
  self.assertTrue(result['complete'],result);self.assertEqual(result['validated_decisions'],2)
  job=h.h.job['id'];key=h.h.target['assertion_id'];plan=f.extraction.review_preview(f.admin,f.scope,job_id=job,ordinal=0,action='link_existing',assertion_id=key)
  f.extraction.review_resolve(f.admin,f.scope,job_id=job,ordinal=0,action='link_existing',assertion_id=key,preview_digest=plan['preview_digest'],reason='Synthetic fresh decision',operation_id='new-link')
  result=inspect();self.assertTrue(result['complete'],result);self.assertEqual(result['validated_decisions'],3)
