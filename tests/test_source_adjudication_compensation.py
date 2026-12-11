"""Exact consumed-decision attribution, retaining independent roots and history."""
import unittest
from unittest.mock import patch
from seraph_platform import PlatformError
from seraph_platform.core import request_authority
from seraph_platform.source_adjudication_compensation import SourceAdjudicationCompensation
from seraph_platform.evidence_review_commands import EvidenceReviewCommands
from seraph_platform.coalescence_extension_apply import ExtensionApply
from seraph_platform.source_review_adjudication import SourceAdjudication
from seraph_platform.tool_outputs import validate
import test_source_review_adjudication as fixtures
class CompensationTests(unittest.TestCase):
 def setUp(self):
  self.h=fixtures.SourceAdjudicationTests();self.addCleanup(self.h.doCleanups);self.h.setUp();self.h.decide();self.store=self.h.store;self.admin=self.h.admin;self.agent=self.h.agent;self.scope=self.h.scope;self.job=self.h.job;self.api=SourceAdjudicationCompensation(self.store)
 def consume(self,job=None):
  job=job or self.job;review=EvidenceReviewCommands(self.store);p=review.prepare(self.agent,self.scope,extension_id=self.h.h.key,job_id=job);a=review.approve(self.admin,self.scope,extension_id=self.h.h.key,job_id=job,preparation_digest=p['preparation_digest'],reason='Synthetic consumed source approval',operation_id='compensation-approve',confirm_approve=True);return ExtensionApply(self.store).apply(self.admin,self.scope,approval_principal_id=a['approval_principal_id'],approval_operation_id=a['approval_operation_id'],reason='Synthetic source append before compensation review',operation_id='compensation-append',confirm_apply=True)
 def preview(self,actor=None):return self.api.preview(actor or self.agent,self.scope,source_review_job_id=self.job)
 def test_actual_consumed_decision_matches_registration_approval_and_exact_contribution_read_only(self):
  applied=self.consume();before=list(self.store.db.iterdump())
  with request_authority([self.scope],['read']):p=self.preview()
  self.assertEqual(p['contribution_id'],applied['contribution_id']);self.assertFalse(p['actor_is_original_owner']);self.assertFalse(p['executable']);self.assertFalse(p['withdrawal_authorized']);self.assertEqual(p['contributions_withdrawn'],0);self.assertEqual(p['impact']['derived_contributions'],0);self.assertFalse(p['impact']['edges'][0]['edge_active_after']);self.assertEqual(p['targets'][0]['assertion_id'],applied['assertion_id']);validate('evidence_source_adjudication_compensation_preview',p,arguments=dict(scope_id=self.scope,source_review_job_id=self.job));self.assertEqual(before,list(self.store.db.iterdump()));self.assertTrue(self.preview(self.admin)['actor_is_original_owner'])
 def test_duplicate_canonical_intake_does_not_fabricate_an_independent_root(self):
  applied=self.consume();before=self.preview();record=self.store.get_assertion(self.admin,self.scope,applied['assertion_id']);root=next(e for e in record['evidence'] if e['source_id']==self.h.plan['source_id']);value=self.store.create_assertion(self.admin,self.scope,body=record['body'],source_id=root['source_id'],source_revision=root['source_revision'],operation_id='synthetic-duplicate-canonical-source');after=self.preview();self.assertEqual(value['coalescence']['mode'],'existing_support');self.assertEqual(before['cohorts_digest'],after['cohorts_digest']);self.assertEqual(before['preview_digest'],after['preview_digest']);self.assertFalse(after['impact']['edges'][0]['edge_active_after'])
 def test_cross_assertion_parent_cannot_bypass_native_revision_protocol(self):
  from seraph_platform.evidence_inheritance import EvidenceInheritance
  applied=self.consume();before=list(self.store.db.iterdump());api=EvidenceInheritance(self.store)
  # This consumed canonical version already carries cross-assertion lineage.
  # Ordinary identity inheritance must not be used to fabricate another round.
  with self.assertRaises(PlatformError) as error:api.plan(self.admin,self.scope,assertion_id=applied['assertion_id'],from_revision=applied['assertion_revision'])
  self.assertEqual(error.exception.code,'EVIDENCE_COALESCENCE_REVIEW_REQUIRED');p=self.preview();self.assertFalse(p['executable']);self.assertEqual(before,list(self.store.db.iterdump()))
 def test_same_source_different_decision_is_not_misattributed_as_consumption(self):
  h=self.h.h;policy=h.policy.get(self.admin,self.scope);h.policy.configure(self.admin,self.scope,values=policy['values']|dict(append_at=.99),expected_revision=policy['revision'],reason='Synthetic distinct source review binding',operation_id='compensation-new-policy');lease=h.claim();h.report(lease);api=SourceAdjudication(self.store);p=api.preview(self.admin,self.scope,source_review_job_id=lease['job_id']);api.decide(self.admin,self.scope,source_review_job_id=lease['job_id'],expected_digest=p['preview_digest'],verdict='supports',quotes=['The host state is ready.'],reason='Synthetic different decision for same source',operation_id='other-source-decision',confirm_decide=True);applied=self.consume(lease['job_id']);before=list(self.store.db.iterdump())
  with self.assertRaises(PlatformError) as error:self.preview()
  self.assertEqual(error.exception.code,'SOURCE_COMPENSATION_UNPROVEN');self.assertEqual(before,list(self.store.db.iterdump()));right=self.api.preview(self.agent,self.scope,source_review_job_id=lease['job_id']);self.assertEqual(right['contribution_id'],applied['contribution_id'])
 def test_unconsumed_decision_and_wrong_scope_cannot_imply_zero_impact(self):
  before=list(self.store.db.iterdump())
  with self.assertRaises(PlatformError):self.preview()
  with request_authority([],['read']),self.assertRaises(PlatformError):self.preview()
  self.assertEqual(before,list(self.store.db.iterdump()))
 def test_public_read_only_agent_receives_closed_metadata_without_source_observation(self):
  import test_evidence_review_commands as wire
  self.consume();self.agent_permissions=frozenset({'read'});before=list(self.store.db.iterdump())
  with wire.ReviewCommandsTests.wire(self) as call:
   p=call('evidence_source_adjudication_compensation_preview',dict(source_review_job_id=self.job),agent=True);self.assertEqual(p['schema'],'seraph.source-adjudication-compensation-preview/1');self.assertFalse(p['executable']);self.assertNotIn('The host state is ready.',str(p));self.assertNotIn('Synthetic distinct source decision',str(p))
  self.assertEqual(before,list(self.store.db.iterdump()))
 def test_changed_native_source_provenance_cannot_return_partial_attribution(self):
  from seraph_platform.trust import EvidenceTrust
  self.consume();EvidenceTrust(self.store).source_attest(self.admin,self.scope,self.h.plan['source_id'],source_revision=1,expected_attestation_revision=0,status='disputed',origin_family='synthetic.compensation-changed',origin_ref='fixture://compensation-changed',reason='Synthetic disputed source after append',operation_id='compensation-source-disputed');before=list(self.store.db.iterdump())
  with self.assertRaises(PlatformError):self.preview()
  self.assertEqual(before,list(self.store.db.iterdump()))
 def test_accepted_consumed_version_is_identified_without_pausing_or_reassessing_it(self):
  applied=self.consume();old=self.store.db.execute('SELECT revision FROM acceptances WHERE scope_id=? AND assertion_id=?',(self.scope,applied['assertion_id'])).fetchone();self.store.accept(self.admin,self.scope,applied['assertion_id'],assertion_revision=applied['assertion_revision'],expected_assertion_revision=applied['assertion_revision'],expected_acceptance_revision=0 if old is None else old[0],reason='Synthetic explicit L3 acceptance before compensation preview',operation_id='compensation-accepted-version');before=list(self.store.db.iterdump());p=self.preview();target=next(t for t in p['targets'] if (t['assertion_id'],t['assertion_revision'])==(applied['assertion_id'],applied['assertion_revision']));self.assertTrue(target['accepted_version_affected']);self.assertEqual(target['acceptance']['status'],'accepted');self.assertFalse(p['confidence_changed']);self.assertFalse(p['knowledge_accepted']);self.assertEqual(before,list(self.store.db.iterdump()))
