"""Historical review objects remain exact after candidate revision/rebinding."""
import unittest
from unittest.mock import patch
from seraph_platform import PlatformError
from seraph_platform.core import request_authority
from seraph_platform.trust import EvidenceTrust
from seraph_platform.assertion_coalescence_decision import FAMILY
from seraph_platform.coalescence_candidate_review import CoalescenceCandidateReview
import test_coalescence_candidate_inspection as fixtures

class CandidateReviewTests(unittest.TestCase):
 def setUp(self):
  self.h=fixtures.CandidateInspectionTests();self.addCleanup(self.h.doCleanups);self.h.setUp();self.store=self.h.store;self.admin=self.h.admin;self.scope=self.h.scope;self.api=CoalescenceCandidateReview(self.store)
 def preview(self):return self.api.preview(self.admin,self.scope,operation_id='native-coalescence-candidate')
 def attest(self,*,status='verified'):
  source=self.h.result['submission_inputs']['decision_source_id']
  return EvidenceTrust(self.store).source_attest(self.admin,self.scope,source,source_revision=1,expected_attestation_revision=1,status=status,origin_family=FAMILY,origin_ref='review://submission',reason='Synthetic changed independent review',operation_id='candidate-review-change')
 def test_original_review_revalidated_against_old_objects_without_new_model_or_writes(self):
  before=self.h.h.h.f.snapshot();value=self.preview();self.assertTrue(value['original_review_revalidated']);self.assertFalse(value['canonical_routing_authorized']);self.assertTrue(value['semantic_revalidation_required']);self.assertFalse(value['source_truth_proven']);self.assertEqual(value['decision_digest'],self.h.result['submission_inputs']['decision_digest']);self.assertEqual(before,self.h.h.h.f.snapshot())
  with self.store.transaction():self.assertEqual(value,self.api.recheck(self.admin,self.scope,operation_id='native-coalescence-candidate',expected_digest=value['review_digest']))
  self.assertEqual(before,self.h.h.h.f.snapshot())
 def test_review_retraction_blocks_even_intact_candidate_history(self):
  self.attest(status='retracted');before=self.h.h.h.f.snapshot()
  with self.assertRaises(PlatformError) as caught:self.preview()
  self.assertEqual(caught.exception.code,'COALESCENCE_REVIEW_REQUIRED');self.assertEqual(before,self.h.h.h.f.snapshot())
 def test_same_status_new_attestation_revision_requires_fresh_submission_review(self):
  self.attest();before=self.h.h.h.f.snapshot()
  with self.assertRaises(PlatformError) as caught:self.preview()
  self.assertEqual(caught.exception.code,'REVISION_CONFLICT');self.assertEqual(before,self.h.h.h.f.snapshot())
 def test_revised_review_source_is_not_silently_used_for_old_candidate(self):
  source=self.h.result['submission_inputs']['decision_source_id'];old=self.store.get_source(self.admin,self.scope,source,1)
  self.store.record_source(self.admin,self.scope,system='manual.knowledge-review',external_id='submission-review',content=old['content']+' ',expected_revision=1,operation_id='candidate-review-source-change');before=self.h.h.h.f.snapshot()
  with self.assertRaises(PlatformError):self.preview()
  self.assertEqual(before,self.h.h.h.f.snapshot())
 def test_native_write_context_permissions_and_old_digest_are_checked(self):
  value=self.preview();args=dict(operation_id='native-coalescence-candidate',expected_digest=value['review_digest']);before=self.h.h.h.f.snapshot()
  with self.assertRaises(PlatformError):self.api.recheck(self.admin,self.scope,**args)
  with self.store.transaction(read_only=True),self.assertRaises(PlatformError):self.api.recheck(self.admin,self.scope,**args)
  for missing in ('write','accept'):
   with self.store.transaction(),request_authority([self.scope],set(('admin','read','write','accept'))-{missing}),self.assertRaises(PlatformError):self.api.recheck(self.admin,self.scope,**args)
  with self.store.transaction(),self.assertRaises(PlatformError) as caught:self.api.recheck(self.admin,self.scope,operation_id='native-coalescence-candidate',expected_digest='0'*64)
  self.assertEqual(caught.exception.code,'REVISION_CONFLICT');self.assertEqual(before,self.h.h.h.f.snapshot())
 def test_retained_review_limits_are_still_enforced(self):
  before=self.h.h.h.f.snapshot()
  with patch('seraph_platform.assertion_coalescence_decision.MAX_VISITS',0),self.assertRaises(PlatformError) as caught:self.preview()
  self.assertEqual(caught.exception.code,'COALESCENCE_REVIEW_LIMIT');self.assertEqual(before,self.h.h.h.f.snapshot())
 def test_fact_provenance_family_change_can_invalidate_review_independence(self):
  trust=EvidenceTrust(self.store);group=self.h.result['submission_inputs']['registration_plan']['registrations'][0];source=group['source_id']
  with self.store.transaction(read_only=True):head=trust._head('source',self.scope,source)
  trust.source_attest(self.admin,self.scope,source,source_revision=group['source_revision'],expected_attestation_revision=head['revision'] if head else 0,status='verified',origin_family=FAMILY,origin_ref='review://synthetic-fact-family',reason='Synthetic changed declared fact provenance',operation_id='candidate-fact-family-change');before=self.h.h.h.f.snapshot()
  with self.assertRaises(PlatformError) as caught:self.preview()
  self.assertEqual(caught.exception.code,'COALESCENCE_REVIEW_NOT_INDEPENDENT');self.assertEqual(before,self.h.h.h.f.snapshot())
