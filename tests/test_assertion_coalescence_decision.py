"""Explicit manual review binds exact retained records without approving adoption."""
import copy,unittest
from contextlib import closing
from unittest.mock import patch
from seraph_platform import PlatformStore,PlatformError
from seraph_platform.core import encode
from seraph_platform.trust import EvidenceTrust
from seraph_platform.assertion_coalescence_decision import CoalescenceDecision,FAMILY
import test_assertion_coalescence_preparation as fixtures

class CoalescenceDecisionTests(unittest.TestCase):
 def setUp(self):
  self.h=fixtures.CoalescencePreparationTests();self.h.setUp();self.addCleanup(self.h.doCleanups);self.f=self.h.f;self.store=self.f.store;self.api=CoalescenceDecision(self.store);self.document=self.api.template(self.f.f.admin,self.f.f.scope,assertion_id=self.f.a)
 def source(self,document=None,raw=None):
  return self.store.record_source(self.f.f.admin,self.f.f.scope,system='manual.knowledge-review',external_id='coalescence-review',content=raw if raw is not None else encode(document or self.document),operation_id='review-source')['source_id']
 def attest(self,sid,*,status='verified',family=FAMILY,parents=None,expected=0):
  return EvidenceTrust(self.store).source_attest(self.f.f.admin,self.f.f.scope,sid,source_revision=1,expected_attestation_revision=expected,status=status,origin_family=family,origin_ref='review://knowledge-equivalence',parents=parents,reason='Synthetic explicit independent knowledge review',operation_id='review-attest-'+sid+'-'+str(expected))
 def verify(self,sid,**changes):
  args=dict(assertion_id=self.f.a,decision_source_id=sid,decision_source_revision=1);args.update(changes)
  return self.api.verify(self.f.f.admin,self.f.f.scope,**args)
 def test_template_and_verification_are_read_only_no_approval_or_source_creation(self):
  before=self.f.snapshot();self.assertEqual(self.document,self.api.template(self.f.f.admin,self.f.f.scope,assertion_id=self.f.b));self.assertEqual(before,self.f.snapshot());sid=self.source();self.attest(sid);before=self.f.snapshot();proof=self.verify(sid);self.assertTrue(proof['declared_provenance_disjoint']);self.assertTrue(proof['explicit_document_verified']);self.assertFalse(proof['coalescence_authorized']);self.assertFalse(proof['source_truth_proven']);self.assertEqual(before,self.f.snapshot())
  with closing(PlatformStore(self.store.path,clock=self.store.clock)) as store:self.assertEqual(proof,CoalescenceDecision(store).verify(self.f.f.admin,self.f.f.scope,assertion_id=self.f.a,decision_source_id=sid,decision_source_revision=1))
 def test_source_and_attestation_creation_do_not_make_exact_document_circular(self):
  sid=self.source();self.attest(sid);self.assertEqual(self.document,self.api.template(self.f.f.admin,self.f.f.scope,assertion_id=self.f.a));self.assertEqual(self.verify(sid)['source_id'],sid)
 def test_unverified_wrong_family_or_retracted_source_cannot_authorize_review(self):
  sid=self.source()
  with self.assertRaises(PlatformError):self.verify(sid)
  self.attest(sid,family='synthetic-fact-evidence')
  with self.assertRaises(PlatformError):self.verify(sid)
  self.attest(sid,status='retracted',expected=1)
  with self.assertRaises(PlatformError):self.verify(sid)
 def test_review_derived_from_fact_source_is_not_independent(self):
  sid=self.source();self.attest(sid,parents=[dict(source_id=self.f.h.evidence['source_id'],source_revision=1)])
  with self.assertRaises(PlatformError) as caught:self.verify(sid)
  self.assertEqual(caught.exception.code,'COALESCENCE_REVIEW_NOT_INDEPENDENT')
 def test_fact_provenance_family_cannot_be_relabelled_as_independent_review(self):
  self.attest(self.f.h.evidence['source_id']);self.document=self.api.template(self.f.f.admin,self.f.f.scope,assertion_id=self.f.a);sid=self.source();self.attest(sid)
  with self.assertRaises(PlatformError) as caught:self.verify(sid)
  self.assertEqual(caught.exception.code,'COALESCENCE_REVIEW_NOT_INDEPENDENT')
 def test_changed_document_missing_member_and_approval_fields_are_rejected(self):
  value=copy.deepcopy(self.document);value['members'].pop();value['coalescence_authorized']=True;sid=self.source(value);self.attest(sid)
  with self.assertRaises(PlatformError):self.verify(sid)
 def test_native_knowledge_hold_prevents_using_prior_document(self):
  sid=self.source();self.attest(sid);self.h.lock()
  with self.assertRaises(PlatformError) as caught:self.verify(sid)
  self.assertEqual(caught.exception.code,'COALESCENCE_REVIEW_HELD')
 def test_source_revision_and_attestation_change_are_bound(self):
  sid=self.source();self.attest(sid);before=self.verify(sid);self.attest(sid,expected=1);after=self.verify(sid);self.assertNotEqual(before['input_digest'],after['input_digest']);self.store.record_source(self.f.f.admin,self.f.f.scope,system='manual.knowledge-review',external_id='coalescence-review',content=encode(self.document)+' ',expected_revision=1,operation_id='review-revision')
  with self.assertRaises(PlatformError):self.verify(sid)
 def test_document_budget_and_provenance_budget_refuse_without_writes(self):
  sid=self.source();self.attest(sid);before=self.f.snapshot()
  for name in ('MAX_DOCUMENT_BYTES','MAX_SOURCES','MAX_VISITS','MAX_MEMBERS'):
   with self.subTest(budget=name),patch('seraph_platform.assertion_coalescence_decision.'+name,0),self.assertRaises(PlatformError):self.verify(sid)
  self.assertEqual(before,self.f.snapshot())
 def test_duplicate_json_and_credential_like_documents_do_not_get_parsed_as_review(self):
  sid=self.source(raw='{"schema":1,"schema":2,"password":"synthetic-private"}');self.attest(sid)
  with self.assertRaises(PlatformError) as caught:self.verify(sid)
  self.assertEqual(caught.exception.code,'COALESCENCE_REVIEW_INVALID')
 def test_exact_ids_scope_and_independent_snapshot_required(self):
  sid=self.source();self.attest(sid)
  with self.assertRaises(PlatformError):self.verify(sid,assertion_id=' '+self.f.a)
  with self.store.transaction(),self.assertRaises(PlatformError):self.verify(sid)
  with self.assertRaises(PlatformError):self.api.template(self.f.f.agent,self.f.f.scope,assertion_id=self.f.a)

 def test_declared_summary_provenance_cannot_be_relabelled_as_manual_review(self):
  from seraph_platform.core import digest
  from seraph_platform.cache_lineage import SYSTEM
  sid=self.source();self.attest(sid);parent=self.store.record_source(self.f.f.admin,self.f.f.scope,system='synthetic.summary-origin',external_id='review-parent',content='Synthetic model summary origin',operation_id='review-summary-parent')['source_id']
  self.store.record_source(self.f.f.admin,self.f.f.scope,system=SYSTEM,external_id=digest([sid,1]),content=encode(dict(parent_source_id=parent,parent_source_revision=1,kind='summary')),operation_id='review-declared-summary-lineage')
  self.assertTrue(EvidenceTrust(self.store).lineage(self.f.f.scope,sid,1)['derived'])
  with self.assertRaises(PlatformError) as caught:self.verify(sid)
  self.assertEqual(caught.exception.code,'COALESCENCE_REVIEW_REQUIRED')

 def test_fact_source_attestation_change_invalidates_exact_review_document(self):
  sid=self.source();self.attest(sid);self.attest(self.f.h.evidence['source_id'],family='synthetic-independent-factual-origin')
  with self.assertRaises(PlatformError) as caught:self.verify(sid)
  self.assertEqual(caught.exception.code,'COALESCENCE_REVIEW_REQUIRED')
 def test_duplicate_json_without_credential_markers_is_rejected(self):
  sid=self.source(raw='{"schema":"old","schema":"seraph.knowledge-coalescence-decision/1"}');self.attest(sid)
  with self.assertRaises(PlatformError) as caught:self.verify(sid)
  self.assertEqual(caught.exception.code,'COALESCENCE_REVIEW_INVALID')
 def test_native_write_snapshot_recheck_requires_live_write_and_accept(self):
  from seraph_platform.core import request_authority
  sid=self.source();self.attest(sid);proof=self.verify(sid);args=dict(assertion_id=self.f.a,decision_source_id=sid,decision_source_revision=1,expected_digest=proof['input_digest']);before=self.f.snapshot()
  with self.assertRaises(PlatformError):self.api.recheck(self.f.f.admin,self.f.f.scope,**args)
  with self.store.transaction(read_only=True),self.assertRaises(PlatformError):self.api.recheck(self.f.f.admin,self.f.f.scope,**args)
  with self.store.transaction():self.assertEqual(self.api.recheck(self.f.f.admin,self.f.f.scope,**args),proof)
  with self.store.transaction(),request_authority([self.f.f.scope],['admin','read','write']),self.assertRaises(PlatformError) as caught:self.api.recheck(self.f.f.admin,self.f.f.scope,**args)
  self.assertEqual(caught.exception.code,'INSUFFICIENT_SCOPE');self.assertEqual(before,self.f.snapshot())
 def test_later_review_attestation_cannot_reuse_old_commit_proof(self):
  sid=self.source();self.attest(sid);proof=self.verify(sid);self.attest(sid,expected=1);before=self.f.snapshot()
  with self.store.transaction(),self.assertRaises(PlatformError) as caught:self.api.recheck(self.f.f.admin,self.f.f.scope,assertion_id=self.f.a,decision_source_id=sid,decision_source_revision=1,expected_digest=proof['input_digest'])
  self.assertEqual(caught.exception.code,'REVISION_CONFLICT');self.assertEqual(before,self.f.snapshot())
 def test_review_size_is_checked_before_fetching_source_body(self):
  sid=self.source(raw='x'*65537);self.attest(sid)
  with patch.object(self.store,'get_source',side_effect=AssertionError('Oversized decision body must not be loaded')),self.assertRaises(PlatformError) as caught:self.verify(sid)
  self.assertEqual(caught.exception.code,'COALESCENCE_REVIEW_LIMIT')
