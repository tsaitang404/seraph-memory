"""Native settings and confidence delegation do not turn model advice into scores."""
import unittest
from contextlib import closing
from unittest.mock import patch
from seraph_platform import PlatformStore,PlatformError
from seraph_platform.evidence_append_policy import EvidenceAppendPolicy,DEFAULTS,SYSTEM
from seraph_platform.automatic_evidence_append import AutomaticEvidenceAppend
from seraph_platform.review import KnowledgeReview
from seraph_platform.coalescence_candidate_semantics import CoalescenceCandidateSemantics
from seraph_platform.coalescence_adoption_states import CoalescenceAdoptionStates
from seraph_platform.coalescence_extension_tasks import ExtensionAssessmentTasks
from seraph_platform.trust import EvidenceTrust
import test_evidence_review_inbox as fixtures

class AutomaticEvidenceTests(unittest.TestCase):
 def setUp(self):
  self.h=fixtures.InboxTests();self.addCleanup(self.h.doCleanups);self.h.setUp();self.store=self.h.store;self.admin=self.h.admin;self.agent=self.h.agent;self.scope=self.h.scope;self.key=self.h.key;self.policy=EvidenceAppendPolicy(self.store);self.api=AutomaticEvidenceAppend(self.store)
 def configure(self,expected_revision=0,**values):return self.policy.configure(self.admin,self.scope,values=DEFAULTS|dict(enabled=True)|values,expected_revision=expected_revision,reason='Synthetic delegation settings',operation_id='auto-policy-'+str(expected_revision))
 def ready(self,confidence=.95,verify_source=True):
  value=self.h.get();aid=value['assertion_id'];record=self.store.get_assertion(self.admin,self.scope,aid);review=KnowledgeReview(self.store);old=review.get(self.admin,self.scope,aid);review.assess(self.admin,self.scope,aid,assertion_revision=record['revision'],expected_review_revision=old['review_revision'],status='verified',confidence=confidence,evidence=record['evidence'],reason='Synthetic preexisting native confidence',operation_id='auto-native-confidence')
  adoption=self.store.db.execute('SELECT candidate_operation_id FROM coalescence_adoptions WHERE id=?',(value['adoption_id'],)).fetchone()[0];semantic=CoalescenceCandidateSemantics(self.store).preview(self.admin,self.scope,operation_id=adoption);CoalescenceAdoptionStates(self.store).set(self.admin,self.scope,adoption_id=value['adoption_id'],expected_revision=0,state='active',semantic_digest=semantic['semantic_digest'],reason='Synthetic updated native confidence baseline',operation_id='auto-confidence-refresh',confirm_state=True)
  if verify_source:EvidenceTrust(self.store).source_attest(self.admin,self.scope,value['source_id'],source_revision=1,expected_attestation_revision=0,status='verified',origin_family='synthetic.auto-source',origin_ref='fixture://auto-source',reason='Synthetic verified source',operation_id='auto-source-attestation')
  tasks=ExtensionAssessmentTasks(self.store,transport=self.h.h.h.transport);job=tasks.enqueue(self.agent,self.scope,extension_id=self.key);tasks.run_one(self.admin,self.scope,job_id=job['id'])
 def preview(self):return self.api.preview(self.agent,self.scope,extension_id=self.key)
 def test_default_disabled_and_unknown_native_confidence_return_agent_hold(self):
  before=self.h.h.snapshot();value=self.preview();self.assertFalse(value['eligible']);self.assertIn('POLICY_DISABLED',value['reasons']);self.assertTrue(value['agent_confirmation_required']);self.assertEqual(before,self.h.h.snapshot())
 def test_policy_cas_history_reopen_and_metadata_never_counts_as_evidence(self):
  first=self.configure();before=self.h.h.snapshot();self.assertEqual(first,self.configure());self.assertEqual(before,self.h.h.snapshot());self.assertTrue(EvidenceTrust(self.store).lineage(self.scope,first['source_id'],1)['invalid_ancestor'])
  self.configure(1,enabled=False)
  with closing(PlatformStore(self.store.path,clock=self.store.clock)) as other:self.assertTrue(EvidenceAppendPolicy(other).get(self.agent,self.scope,policy_revision=1)['values']['enabled']);self.assertFalse(EvidenceAppendPolicy(other).get(self.agent,self.scope)['values']['enabled'])
 def test_policy_rejects_invalid_threshold_order_nonfinite_boolean_and_unprivileged_configuration(self):
  before=self.h.h.snapshot()
  for change in (dict(append_at=True),dict(confirm_below=float('nan')),dict(confirm_below=.99,append_at=.8)):
   with self.subTest(change=change),self.assertRaises(PlatformError):self.configure(**change)
  with self.assertRaises(PlatformError):self.policy.configure(self.agent,self.scope,values=DEFAULTS,expected_revision=0,reason='Synthetic no privilege',operation_id='auto-unprivileged')
  self.assertEqual(before,self.h.h.snapshot())
 def test_delegated_apply_uses_native_confidence_and_does_not_raise_score_or_promote(self):
  self.ready();self.configure();decision=self.preview();self.assertTrue(decision['eligible'],decision['reasons']);aid=decision['assertion_id'];before=KnowledgeReview(self.store).get(self.agent,self.scope,aid);result=self.api.apply(self.admin,self.scope,extension_id=self.key,expected_digest=decision['input_digest'],operation_id='auto-apply');self.assertTrue(result['policy_delegated']);self.assertEqual(self.h.get()['state'],'active_support');self.assertEqual(before,KnowledgeReview(self.store).get(self.agent,self.scope,aid));snapshot=self.h.h.snapshot();self.assertEqual(result,self.api.apply(self.admin,self.scope,extension_id=self.key,expected_digest=decision['input_digest'],operation_id='auto-apply'));self.assertEqual(snapshot,self.h.h.snapshot())
 def test_below_confirmation_threshold_is_agent_hold_not_automatic_confidence_write(self):
  self.ready(.8);self.configure(confirm_below=.85);before=self.h.h.snapshot();decision=self.preview();self.assertFalse(decision['eligible']);self.assertTrue(decision['agent_confirmation_required']);self.assertIn('AGENT_CONFIRMATION_REQUIRED',decision['reasons']);self.assertEqual(before,self.h.h.snapshot())
 def test_policy_changed_since_preview_rejects_and_late_apply_failure_rolls_back_approval(self):
  self.ready();self.configure();decision=self.preview();self.configure(1,enabled=False);before=self.h.h.snapshot()
  with self.assertRaises(PlatformError):self.api.apply(self.admin,self.scope,extension_id=self.key,expected_digest=decision['input_digest'],operation_id='auto-stale')
  self.assertEqual(before,self.h.h.snapshot());self.configure(2);decision=self.preview();before=self.h.h.snapshot()
  with patch('seraph_platform.automatic_evidence_append.ExtensionApply.apply',side_effect=RuntimeError('synthetic late append failure')),self.assertRaises(RuntimeError):self.api.apply(self.admin,self.scope,extension_id=self.key,expected_digest=decision['input_digest'],operation_id='auto-late-failure')
  self.assertEqual(before,self.h.h.snapshot())
 def test_supporting_model_with_unverified_source_is_not_automatic_approval(self):
  self.ready(verify_source=False);self.configure();decision=self.preview();self.assertFalse(decision['eligible']);self.assertIn('SOURCE_UNVERIFIED',decision['reasons']);before=self.h.h.snapshot()
  with self.assertRaises(PlatformError):self.api.apply(self.admin,self.scope,extension_id=self.key,expected_digest=decision['input_digest'],operation_id='auto-unverified-source')
  self.assertEqual(before,self.h.h.snapshot())
 def test_auto_append_cannot_upgrade_read_only_transaction_or_borrow_admin(self):
  self.ready();self.configure();decision=self.preview();before=self.h.h.snapshot()
  with self.store.transaction(read_only=True),self.assertRaises(PlatformError):self.api.apply(self.admin,self.scope,extension_id=self.key,expected_digest=decision['input_digest'],operation_id='auto-readonly')
  with self.assertRaises(PlatformError):self.api.apply(self.agent,self.scope,extension_id=self.key,expected_digest=decision['input_digest'],operation_id='auto-agent')
  self.assertEqual(before,self.h.h.snapshot())
 def test_policy_source_without_native_configuration_receipt_is_rejected(self):
  from seraph_platform.core import encode,digest
  doc=dict(schema='seraph.evidence-append-policy/1',scope_id=self.scope,values=DEFAULTS|dict(enabled=True),reason='Synthetic unsupported source',operation_id='missing-policy-command',configured_by=self.admin.principal_id);self.store.record_source(self.admin,self.scope,system=SYSTEM,external_id=self.scope,content=encode(doc),operation_id='evidence-append-policy-source:'+digest('missing-policy-command'));before=self.h.h.snapshot()
  with self.assertRaises(PlatformError):self.policy.get(self.agent,self.scope)
  self.assertEqual(before,self.h.h.snapshot())
