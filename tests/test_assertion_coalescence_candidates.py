"""Actual atomic candidate writes preserve original evidence and historical L3."""
import unittest
from unittest.mock import patch
from seraph_platform import PlatformError,PlatformStore
from seraph_platform.core import request_authority
from seraph_platform.assertion_coalescence_candidates import CoalescenceCandidates
from seraph_platform.evidence_inheritance import EvidenceInheritance
from seraph_platform.evidence_contributions import EvidenceContributions
from contextlib import closing
import test_assertion_coalescence_submission as fixtures

class CoalescenceCandidateTests(unittest.TestCase):
 def setUp(self):
  self.h=fixtures.CoalescenceSubmissionTests();self.addCleanup(self.h.doCleanups);self.h.setUp();self.h.process();self.store=self.h.store;self.admin=self.h.admin;self.scope=self.h.scope;self.api=CoalescenceCandidates(self.store);self.inputs=self.h.preview()
 def args(self):return self.h.args()|dict(submission_digest=self.inputs['input_digest'],reason='Synthetic explicit L2 candidate',operation_id='native-coalescence-candidate',confirm_candidate=True)
 def create(self,**changes):return self.api.create(self.admin,self.scope,**(self.args()|changes))
 def rows(self,table):return [tuple(r) for r in self.store.db.execute('SELECT * FROM '+table)]
 def test_real_candidate_is_atomic_retains_originals_and_does_not_accept_or_transfer(self):
  tables=('acceptances','acceptance_history','assertion_keys');before={t:self.rows(t) for t in tables};originals=self.rows('evidence_contributions');result=self.create();self.assertTrue(result['candidate_created']);self.assertFalse(result['identity_rebinding_required']);self.assertFalse(result['knowledge_accepted']);self.assertFalse(result['canonical_routing_adopted']);self.assertEqual(result['revision'],2)
  for table in tables:self.assertEqual(before[table],self.rows(table))
  self.assertEqual(originals,self.rows('evidence_contributions')[:len(originals)]);record=self.store.get_assertion(self.admin,self.scope,result['assertion_id'],2);self.assertEqual(len(record['evidence']),3)
  for child in result['contribution_ids']:self.assertEqual(EvidenceInheritance(self.store).inspect(self.admin,self.scope,contribution_id=child)['derivation_kind'],'coalescence')
  metadata=EvidenceContributions(self.store).get(self.admin,self.scope,result['assertion_id'],assertion_revision=2);self.assertEqual(metadata['inheritance_summary']['verified_items'],3)
  with closing(PlatformStore(self.store.path,clock=self.store.clock)) as other:self.assertEqual(other.get_assertion(self.admin,self.scope,result['assertion_id'],2)['body'],record['body'])
 def test_exact_retry_returns_original_without_rechecking_stale_preparation_or_duplication(self):
  result=self.create();before=self.h.f.snapshot();self.assertEqual(result,self.create());self.assertEqual(before,self.h.f.snapshot())
  with self.assertRaises(PlatformError) as caught:self.create(reason='Synthetic changed intent')
  self.assertEqual(caught.exception.code,'OPERATION_REUSED');self.assertEqual(before,self.h.f.snapshot())
 def test_final_event_failure_rolls_back_candidate_subcommands_seals_and_indexes(self):
  before=self.h.f.snapshot()
  original=self.store._event
  def broken(*args):
   if args[4]=='assertion.coalescence_candidate':raise RuntimeError('Synthetic late candidate failure')
   return original(*args)
  with patch.object(self.store,'_event',side_effect=broken),self.assertRaises(RuntimeError):self.create()
  self.assertEqual(before,self.h.f.snapshot());self.assertTrue(self.create()['candidate_created'])
 def test_registration_failure_rolls_back_all_native_revision_and_contribution_commands(self):
  original=EvidenceContributions._record;calls=[]
  def broken(api,*args,**kwargs):
   original(api,*args,**kwargs);calls.append(1)
   if len(calls)==2:raise RuntimeError('Synthetic second-cohort failure')
  before=self.h.f.snapshot()
  with patch.object(EvidenceContributions,'_record',broken),self.assertRaises(RuntimeError):self.create()
  self.assertEqual(before,self.h.f.snapshot());self.assertTrue(self.create()['candidate_created'])
 def test_no_confirmation_or_wrong_digest_never_creates_candidate(self):
  for changes in (dict(confirm_candidate=False),dict(submission_digest='0'*64)):
   before=self.h.f.snapshot()
   with self.assertRaises(PlatformError):self.create(**changes)
   self.assertEqual(before,self.h.f.snapshot())
 def test_retry_checks_current_authority_before_returning_old_receipt(self):
  self.create();before=self.h.f.snapshot()
  for missing in ('read','work','write','accept'):
   with request_authority([self.scope],set(('admin','read','work','write','accept'))-{missing}),self.assertRaises(PlatformError):self.create()
  self.assertEqual(before,self.h.f.snapshot())

 def test_stale_prerequisites_cannot_create_candidate_from_old_preview(self):
  self.h.h.h.h.lock();before=self.h.f.snapshot()
  with self.assertRaises(PlatformError):self.create()
  self.assertEqual(before,self.h.f.snapshot())
 def test_receipt_retains_exact_submission_inputs_for_later_audit(self):
  from seraph_platform.core import digest
  result=self.create();self.assertEqual(result['submission_inputs'],self.inputs)
  value=dict(result['submission_inputs']);self.assertEqual(value.pop('input_digest'),digest(value));self.assertEqual(result['submission_digest'],self.inputs['input_digest'])

 def test_component_is_rebound_atomically_with_old_link_history_retained(self):
  from seraph_platform.assertion_identity_links import AssertionIdentityLinks
  before=self.rows('assertion_identity_link_revisions');result=self.create();rows=self.rows('assertion_identity_link_revisions');self.assertEqual(rows[:len(before)],before);self.assertEqual(len(rows),len(before)+2);self.assertEqual(len(result['identity_rebinding']),1)
  links=AssertionIdentityLinks(self.store)
  for member in self.inputs['registration_plan']['members']:
   value=links.resolve(self.admin,self.scope,assertion_id=member['assertion_id']);self.assertEqual(value['canonical_id'],result['assertion_id']);self.assertEqual(value['canonical_revision'],result['revision'])
  component=links.component(self.admin,self.scope,assertion_id=result['assertion_id']);self.assertEqual(len(component['members']),2);self.assertFalse(component['ingestion_adoption_ready'])
 def test_activation_failure_rolls_back_release_and_whole_candidate(self):
  from seraph_platform.assertion_identity_links import AssertionIdentityLinks
  original=AssertionIdentityLinks._append_local
  def broken(api,*args,**kwargs):
   result=original(api,*args,**kwargs)
   if kwargs['state']=='active':raise RuntimeError('Synthetic failure after link activation')
   return result
  before=self.h.f.snapshot()
  with patch.object(AssertionIdentityLinks,'_append_local',broken),self.assertRaises(RuntimeError):self.create()
  self.assertEqual(before,self.h.f.snapshot());self.assertFalse(self.create()['identity_rebinding_required'])
 def test_multihop_component_rebinds_only_changed_inbound_edge(self):
  from seraph_platform.core import encode
  from seraph_platform.assertion_identity_links import AssertionIdentityLinks
  from seraph_platform.entity_redirects import EntityRedirects
  from seraph_platform.assertion_coalescence_decision import CoalescenceDecision,FAMILY
  from seraph_platform.trust import EvidenceTrust
  entity=self.store.create_entity(self.admin,self.scope,namespace='coalescence-chain',external_key='third',type_key='host',name='Synthetic third chain endpoint',operation_id='chain-third-entity')['entity_id']
  old_target=self.inputs['registration_plan']['target_assertion_id'];body=self.store.get_assertion(self.admin,self.scope,old_target)['body'];source=self.h.f.h.proof['source_id']
  third=self.store.create_assertion(self.admin,self.scope,body=dict(body,subject_id=entity),source_id=source,source_revision=1,operation_id='chain-third-assertion')['assertion_id']
  with self.store.transaction():EntityRedirects(self.store)._append_in_transaction(self.admin,self.scope,source_id=entity,target_id=body['subject_id'],state='active',expected_redirect_revision=0,expected_source_revision=1,expected_target_revision=1,reason='Synthetic existing chain identity',operation_id='chain-third-redirect')
  links=AssertionIdentityLinks(self.store)
  with self.store.transaction(read_only=True):identity=links._identity(self.scope,old_target,1,[0,0,0],{})
  links._append_local(self.admin,self.scope,source_id=old_target,target_id=third,state='active',expected_link_revision=0,expected_source_revision=1,expected_target_revision=1,identity_digest=identity,reason='Synthetic chain canonical association',operation_id='chain-third-link')
  document=CoalescenceDecision(self.store).template(self.admin,self.scope,assertion_id=self.h.f.a)
  self.store.record_source(self.admin,self.scope,system='manual.knowledge-review',external_id='submission-review',content=encode(document),expected_revision=1,operation_id='chain-review-revision')
  EvidenceTrust(self.store).source_attest(self.admin,self.scope,self.h.source,source_revision=2,expected_attestation_revision=1,status='verified',origin_family=FAMILY,origin_ref='review://submission',reason='Synthetic expanded chain review',operation_id='chain-review-attestation')
  preparer=self.h.h.h.h;self.h.h.h.receipt=preparer.prepare(preview_digest=preparer.preview()['plan_digest'],operation_id='chain-preparation');self.h.job=self.h.h.enqueue();self.h.process();self.inputs=self.h.preview(decision_source_revision=2)
  before={row['source_id']:row['revision'] for row in self.store.db.execute('SELECT * FROM assertion_identity_link_heads')};result=self.create(decision_source_revision=2);self.assertEqual(result['assertion_id'],third);self.assertEqual(len(result['identity_rebinding']),1);self.assertEqual(result['identity_rebinding'][0]['source_id'],old_target)
  after={row['source_id']:row['revision'] for row in self.store.db.execute('SELECT * FROM assertion_identity_link_heads')};self.assertEqual(after[self.h.f.a],before[self.h.f.a]);self.assertEqual(after[old_target],before[old_target]+2)
  for member in self.inputs['registration_plan']['members']:self.assertEqual(links.resolve(self.admin,self.scope,assertion_id=member['assertion_id'])['canonical_id'],third)
  self.assertEqual(len(links.component(self.admin,self.scope,assertion_id=third)['members']),3)
