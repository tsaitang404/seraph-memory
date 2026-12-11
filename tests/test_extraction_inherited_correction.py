"""An old linked proposal can review exact inherited contribution impact."""
import unittest
from unittest.mock import patch
from seraph_platform import PlatformError
from seraph_platform.evidence_producers import EvidenceProducers
from seraph_platform.evidence_propagation import EvidencePropagation
from seraph_platform.identity_evidence_revision import revise_candidate
import test_evidence_producers as fixtures

class InheritedLinkCorrectionTests(unittest.TestCase):
 def setUp(self):
  h=self.h=fixtures.ProducerTests();h.setUp();self.addCleanup(h.doCleanups);self.f=h.f
  self.job,self.target,self.source,args=h.held();self.f.extraction.review_resolve(self.f.admin,self.f.scope,**args)
  self.binding=EvidenceProducers(self.f.store).link(self.f.scope,self.job['id'],0,1)
 def inherit(self):
  f=self.f;record=f.store.get_assertion(f.admin,f.scope,self.target['assertion_id'])
  with f.store.transaction():revise_candidate(f.store,f.admin,f.scope,assertion_id=self.target['assertion_id'],body=record['body'],evidence=record['evidence'],expected_revision=1,reason='Synthetic canonical projection',revision_operation_id='linked-child',attachment_operation_prefix='linked-extra:',registration_operation_id='linked-inheritance')
 def plan(self):return self.f.extraction.review_link_correction_preview(self.f.admin,self.f.scope,job_id=self.job['id'],ordinal=0)
 def test_read_only_handoff_binds_exact_saved_producer_and_never_reopens(self):
  self.inherit();f=self.f;before=f.store.db.total_changes;plan=self.plan()
  self.assertEqual(f.store.db.total_changes,before);self.assertIn('TARGET_REVISION_CHANGED',plan['blockers'])
  handoff=plan['inheritance_review'];self.assertEqual(handoff['contribution_id'],self.binding['contribution_id'])
  self.assertEqual(handoff['decision_revision'],1);self.assertEqual(handoff['original_revision'],1)
  self.assertEqual(handoff['scope_id'],f.scope);self.assertEqual(handoff['source_id'],self.source['source_id'])
  self.assertEqual(handoff['status'],'verified');self.assertGreater(handoff['derived_contributions'],0)
  self.assertFalse(handoff['withdrawal_authorized']);self.assertFalse(handoff['proposal_reopened'])
  with self.assertRaises(PlatformError) as error:f.extraction.review_link_correction(f.admin,f.scope,job_id=self.job['id'],ordinal=0,preview_digest=plan['preview_digest'],reason='Synthetic',operation_id='old-pause-blocked',confirm_pause=True)
  self.assertEqual(error.exception.code,'REVIEW_REQUIRED')
 def test_complete_new_withdrawal_keeps_old_decision_and_independent_support(self):
  self.inherit();f=self.f;handoff=self.plan()['inheritance_review'];api=EvidencePropagation(f.store)
  decision=f.extraction._decision(f.scope,self.job['id'],0)
  plan=api.preview(f.admin,f.scope,contribution_id=handoff['contribution_id']);self.assertTrue(plan['executable'])
  api.apply(f.admin,f.scope,contribution_id=handoff['contribution_id'],preview_digest=plan['preview_digest'],reason='Synthetic mistaken original contribution',operation_id='propagate-linked-root',confirm_withdraw=True)
  self.assertEqual(f.extraction._decision(f.scope,self.job['id'],0),decision)
  self.assertNotIn('inheritance_review',self.plan())
  current=f.store.get_assertion(f.admin,f.scope,self.target['assertion_id']);self.assertEqual(current['revision'],2)
  self.assertEqual(current['evidence'],[dict(source_id=f.source['source_id'],source_revision=1)])
 def test_independent_new_revision_does_not_invent_inherited_review(self):
  f=self.f;f.store.revise_assertion(f.admin,f.scope,self.target['assertion_id'],body={'text':'Synthetic independent new fact'},source_id=f.source['source_id'],source_revision=1,expected_revision=1,reason='Synthetic independent edit',operation_id='independent-link-target')
  self.assertNotIn('inheritance_review',self.plan())
 def test_unproven_inheritance_has_no_actionable_handoff(self):
  self.inherit()
  with patch('seraph_platform.evidence_inheritance.MAX_ROWS',2):plan=self.plan()
  self.assertEqual(plan['inheritance_review']['status'],'unproven');self.assertEqual(plan['inheritance_review']['reason_code'],'EVIDENCE_INHERITANCE_LIMIT')
  self.assertNotIn('impact_digest',plan['inheritance_review'])
