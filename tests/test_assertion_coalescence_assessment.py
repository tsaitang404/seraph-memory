"""Synthetic semantic observations never authorize native evidence coalescence."""
import copy,json,unittest
from unittest.mock import patch
from seraph_platform import PlatformError
from seraph_platform.models import ModelConfiguration
from seraph_platform.assertion_coalescence_assessment import CoalescenceAssessment,validate
from test_model_transport import configuration
import test_assertion_coalescence_preparation as fixtures

class CoalescenceAssessmentTests(unittest.TestCase):
 def setUp(self):
  self.h=fixtures.CoalescencePreparationTests();self.h.setUp();self.addCleanup(self.h.doCleanups);self.f=self.h.f;self.store=self.f.store
  ModelConfiguration(self.store).configure(self.f.f.admin,self.f.f.scope,values=configuration(),expected_revision=0,reason='Synthetic comparison model configuration',operation_id='coalescence-fixture-model')
  self.receipt=self.h.prepare(preview_digest=self.h.preview()['plan_digest']);self.calls=[];self.hook=None;outer=self
  class Transport:
   def language(self,config,*,instructions,content):
    outer.assertFalse(outer.store.db.in_transaction);context=json.loads(content);outer.calls.append(context)
    if outer.hook:outer.hook()
    return json.dumps(outer.response(context))
  self.api=CoalescenceAssessment(self.store,transport=Transport())
 def response(self,context):
  by_id={s['assertion_id']:s for s in context['statements']};canonical=context['canonical_id']
  return dict(schema='seraph.coalescence-assessment-response/1',assessments=[dict(assertion_id=aid,verdict='equivalent',evidence_ids=sorted(set(by_id[aid]['evidence_ids']+by_id[canonical]['evidence_ids'])),reason='Synthetic comparison observation only') for aid in sorted(set(by_id)-{canonical})])
 def assess(self):return self.api.assess(self.f.f.admin,self.f.f.scope,preparation_operation_id=self.receipt['operation_id'])
 def test_separate_request_is_read_only_and_omits_prior_confidence(self):
  before=self.f.snapshot();result=self.assess();self.assertTrue(result['all_equivalent']);self.assertFalse(result['coalescence_authorized']);self.assertFalse(result['evidence_adopted']);self.assertEqual(before,self.f.snapshot());self.assertEqual(len(self.calls),1);raw=json.dumps(self.calls[0]);self.assertNotIn('confidence',raw);self.assertNotIn('accepted_revision',raw);self.assertNotIn('Synthetic exact input preparation',raw)
  self.assertEqual({s['body']['subject_id'] for s in self.calls[0]['statements']},{self.f.h.ids[1]})
 def test_stale_before_call_does_not_contact_model(self):
  self.h.lock()
  with self.assertRaises(PlatformError) as caught:self.assess()
  self.assertEqual(caught.exception.code,'REVISION_CONFLICT');self.assertEqual(self.calls,[])
 def test_concurrent_lock_refuses_returned_model_verdict(self):
  self.hook=self.h.lock
  with self.assertRaises(PlatformError) as caught:self.assess()
  self.assertEqual(caught.exception.code,'REVISION_CONFLICT');self.assertEqual(len(self.calls),1)
 def test_model_revision_change_refuses_returned_verdict(self):
  self.hook=lambda:ModelConfiguration(self.store).configure(self.f.f.admin,self.f.f.scope,values=configuration(),expected_revision=1,reason='Synthetic changed model',operation_id='coalescence-model-race')
  with self.assertRaises(PlatformError) as caught:self.assess()
  self.assertEqual(caught.exception.code,'REVISION_CONFLICT');self.assertEqual(len(self.calls),1)
 def test_disabled_transport_and_outer_transaction_remain_closed(self):
  with self.store.transaction(),self.assertRaises(PlatformError):self.assess()
  self.api=CoalescenceAssessment(self.store)
  with self.assertRaises(PlatformError) as caught:self.assess()
  self.assertEqual(caught.exception.code,'MODEL_DISABLED')
 def test_response_is_closed_exact_and_citations_cover_both_statements(self):
  self.assess();context=self.calls[0];good=self.response(context)
  mutations=[lambda v:v.update(approved=True),lambda v:v['assessments'].clear(),lambda v:v['assessments'].append(copy.deepcopy(v['assessments'][0])),lambda v:v['assessments'][0].update(assertion_id=context['canonical_id']),lambda v:v['assessments'][0].update(verdict='approved'),lambda v:v['assessments'][0].update(confidence=1),lambda v:v['assessments'][0].update(evidence_ids=[]),lambda v:v['assessments'][0].update(evidence_ids=['invented']),lambda v:v['assessments'][0].update(reason='password=synthetic-private')]
  for mutation in mutations:
   value=copy.deepcopy(good);mutation(value)
   with self.assertRaises(PlatformError):validate(json.dumps(value),context)
  for raw in ('{"schema":1,"schema":2}','{"schema":NaN}','x'*65537):
   with self.assertRaises(PlatformError):validate(raw,context)
  value=copy.deepcopy(good);value['assessments'][0]['evidence_ids']=context['statements'][0]['evidence_ids']
  with self.assertRaises(PlatformError):validate(json.dumps(value),context)
 def test_uncertain_different_and_conflicting_are_observations(self):
  self.assess();context=self.calls[0]
  for verdict in ('different','conflicting','uncertain'):
   value=self.response(context);value['assessments'][0]['verdict']=verdict
   if verdict=='uncertain':value['assessments'][0]['evidence_ids']=[]
   result=validate(json.dumps(value),context);self.assertEqual(result[0]['verdict'],verdict);self.assertFalse(result[0]['coalescence_authorized'])
 def test_invalid_model_response_never_writes_knowledge_or_receipts(self):
  class Invalid:
   def language(self,*args,**kwargs):return '{"schema":"seraph.coalescence-assessment-response/1","assessments":[]}'
  self.api=CoalescenceAssessment(self.store,transport=Invalid());before=self.f.snapshot()
  with self.assertRaises(PlatformError) as caught:self.assess()
  self.assertEqual(caught.exception.code,'COALESCENCE_ASSESSMENT_INVALID');self.assertEqual(before,self.f.snapshot())
 def add_source(self,content):
  source=self.store.record_source(self.f.f.admin,self.f.f.scope,system='synthetic.assessment',external_id='bounded-support',content=content,operation_id='assessment-extra-source')
  from seraph_platform.evidence_contributions import EvidenceContributions
  def effect():
   self.store.db.execute('INSERT INTO assertion_evidence VALUES (?,?,?,?,?)',(self.f.a,1,self.f.f.scope,source['source_id'],1));EvidenceContributions(self.store)._record(self.f.f.admin,self.f.f.scope,self.f.a,1,source['source_id'],1,operation_id='assessment-source-fixture',kind='assertion.create',edge_added=True);return dict(assertion_id=self.f.a,revision=1)
  self.store._command(self.f.f.admin,self.f.f.scope,'write','assessment-source-fixture','assertion.create',{},effect)
  self.receipt=self.h.prepare(preview_digest=self.h.preview()['plan_digest'],operation_id='bounded-source-preparation')
 def test_credential_like_source_is_held_before_model(self):
  self.add_source('password=synthetic-private')
  with self.assertRaises(PlatformError) as caught:self.assess()
  self.assertEqual(caught.exception.code,'COALESCENCE_ASSESSMENT_PRIVATE_INPUT');self.assertEqual(self.calls,[])
 def test_complete_source_and_context_budgets_reject_without_partial_request(self):
  self.add_source('Synthetic support '*1100)
  with self.assertRaises(PlatformError) as caught:self.assess()
  self.assertEqual(caught.exception.code,'COALESCENCE_ASSESSMENT_INPUT_LIMIT');self.assertEqual(self.calls,[])

 def test_queue_housekeeping_during_comparison_preserves_exact_context(self):
  from seraph_platform.queue import JobQueue
  self.hook=lambda:JobQueue(self.store).enqueue(self.f.f.admin,self.f.f.scope,kind='synthetic.comparison-housekeeping',dedupe_key='comparison-housekeeping',payload={})
  result=self.assess();self.assertTrue(result['all_equivalent']);self.assertFalse(result['coalescence_authorized']);self.assertEqual(len(self.calls),1)
 def test_administrator_revocation_is_rechecked_after_model(self):
  def revoke():
   with self.store.transaction():self.store.db.execute('UPDATE principals SET admin=0 WHERE id=?',(self.f.f.admin.principal_id,))
  self.hook=revoke
  with self.assertRaises(PlatformError):self.assess()
  self.assertEqual(len(self.calls),1)
