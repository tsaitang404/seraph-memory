"""Verification context binds visible current heads without claiming truth or a lease."""
import copy,unittest
import test_mcp_verification_task_output as fixtures
import test_mcp_record_output as wire
from seraph_platform import PlatformError
from seraph_platform.tool_outputs import validate,metadata

class VerificationContextOutputTests(unittest.TestCase):
 def setUp(self):
  self.h=fixtures.VerificationTaskOutputTests();self.h.setUp();self.addCleanup(self.h.doCleanups);self.f=self.h.f;self.job=self.h.job;self.key=self.h.key
 def rpc(self,job=None,**kw):return self.h.h.rpc('verification_context',dict(job_id=job or self.job),**kw)
 def invalid(self,value,args=None):
  with self.assertRaises(PlatformError) as error:validate('verification_context',value,arguments=args)
  self.assertEqual(error.exception.code,'OUTPUT_CONTRACT_INVALID')
 def feedback(self,key,revision=1):
  return self.h.h.rpc('knowledge_feedback',dict(assertion_id=key,assertion_revision=revision,kind='wrong',reason='Synthetic verification',operation_id='context-feedback-'+key))['verification_job_id']
 def test_current_snapshot_is_readonly_and_identical_in_modern_and_legacy_protocols(self):
  before=self.f.store.db.total_changes;first=self.rpc();self.assertEqual(first,self.rpc(version='2025-03-26'))
  self.assertTrue(first['task_versions_current']);self.assertFalse(first['verified_contradiction']);self.assertTrue(first['context_binding_complete'])
  self.assertEqual(first['assertion']['assertion_id'],self.key);self.assertEqual(first['review']['status'],'needs_review')
  self.assertEqual(self.f.store.db.total_changes,before);self.assertTrue(metadata('verification_context')['annotations']['readOnlyHint'])
 def test_stale_task_returns_current_knowledge_and_marks_versions_not_current(self):
  self.f.store.revise_assertion(self.f.owner,self.f.scope,self.key,body=dict(text='New current claim'),source_id=self.h.source,source_revision=1,expected_revision=1,reason='Synthetic change',operation_id='context-output-revise')
  before=self.f.store.db.total_changes;value=self.rpc();self.assertFalse(value['task_versions_current'])
  self.assertEqual(value['assertion']['revision'],2);self.assertEqual(value['assertion']['body']['text'],'New current claim')
  self.assertEqual(value['review']['assertion_revision'],2);self.assertEqual(self.f.store.db.total_changes,before)
 def structured(self,label,polarity='positive',value='yes'):
  entity=self.h.h.entity
  return self.f.store.create_assertion(self.f.owner,self.f.scope,body=dict(text=label,subject_id=entity,predicate='enabled',object_value=dict(type='string',value=value),polarity=polarity),source_id=self.h.source,source_revision=1,operation_id='context-claim-'+label)['assertion_id']
 def test_structural_counterpart_is_exact_version_and_never_verified_contradiction(self):
  other=self.structured('Synthetic opposite','negative')
  self.f.store.accept(self.f.owner,self.f.scope,other,assertion_revision=1,expected_assertion_revision=1,expected_acceptance_revision=0,reason='Synthetic manual acceptance',operation_id='context-output-accept')
  key=self.structured('Synthetic positive');value=self.rpc(self.feedback(key))
  self.assertEqual(len(value['counterparts']),1);self.assertEqual(value['counterparts'][0]['record']['assertion_id'],other)
  self.assertEqual(value['counterparts'][0]['reason'],'opposite_polarity_same_structured_claim');self.assertTrue(value['counterpart_snapshot_complete'])
  self.assertFalse(value['structural_conflicts']['verified_contradiction']);self.assertFalse(value['verified_contradiction'])
  bad=copy.deepcopy(value);bad['counterparts'][0]['record']['revision']=2;self.invalid(bad)
 def test_more_than_twenty_counterparts_are_visible_but_explicitly_incomplete(self):
  for i in range(21):
   other=self.structured('Synthetic distinct value '+str(i),value=str(i))
   self.f.store.accept(self.f.owner,self.f.scope,other,assertion_revision=1,expected_assertion_revision=1,expected_acceptance_revision=0,reason='Synthetic counterpart',operation_id='context-many-accept-'+str(i))
  from seraph_platform.predicate_policy import PredicatePolicy
  PredicatePolicy(self.f.store).configure(self.f.owner,self.f.scope,values={'predicates':{'enabled':'single'}},expected_revision=0,reason='Explicit synthetic cardinality',operation_id='context-many-single')
  key=self.structured('Synthetic many-counterpart target');value=self.rpc(self.feedback(key))
  self.assertEqual(value['structural_conflicts']['conflicting_counterpart_count'],21)
  self.assertTrue(value['structural_conflicts']['truncated']);self.assertEqual(len(value['counterparts']),20)
  self.assertFalse(value['counterpart_snapshot_complete'])
 def test_source_binding_budget_is_explicit_without_dropping_visible_evidence(self):
  for i in range(98):
   source=self.f.store.record_source(self.f.owner,self.f.scope,system='context-budget',external_id=str(i),content='Synthetic extra source '+str(i),operation_id='context-budget-source-'+str(i))
   self.f.store.create_assertion(self.f.owner,self.f.scope,body=dict(text='Synthetic verification claim'),source_id=source['source_id'],source_revision=1,operation_id='context-budget-evidence-'+str(i))
  before=self.f.store.db.total_changes;value=self.rpc()
  self.assertEqual(len(value['assertion']['evidence']),99);self.assertFalse(value['context_binding_complete'])
  self.assertFalse(value['task_versions_current']);self.assertEqual(self.f.store.db.total_changes,before)
 def test_identity_redirect_annotations_preserve_original_body_and_do_not_transfer_trust(self):
  from seraph_platform.entity_redirects import EntityRedirects
  old=self.h.h.entity;target=self.f.store.create_entity(self.f.owner,self.f.scope,namespace='synthetic-context',external_key='target',type_key='host',name='Synthetic target',operation_id='context-target')['entity_id']
  key=self.structured('Synthetic redirected claim')
  with self.f.store.transaction():EntityRedirects(self.f.store)._append_in_transaction(self.f.owner,self.f.scope,source_id=old,target_id=target,state='active',expected_redirect_revision=0,expected_source_revision=1,expected_target_revision=1,reason='Synthetic alias',operation_id='context-redirect')
  value=self.rpc(self.feedback(key));record=value['assertion'];self.assertEqual(record['body']['subject_id'],old)
  self.assertEqual(record['entity_resolution']['endpoints']['subject_id']['canonical_id'],target)
  self.assertFalse(record['entity_resolution']['identity_verification_transferred'])
  bad=copy.deepcopy(value);bad['assertion']['entity_resolution']['endpoints']['subject_id']['original_id']=target;self.invalid(bad)
 def test_pinned_interpretation_is_preserved_in_actual_native_context(self):
  import test_interpretation_decision as fixture
  from seraph_platform.verification import Verification
  from seraph_platform.review import KnowledgeReview
  h=fixture.InterpretationDecisionTests();h.setUp();self.addCleanup(h.doCleanups);h.apply(h.source())
  current=h.store.get_assertion(h.f.admin,h.f.scope,h.aid)
  job=KnowledgeReview(h.store).feedback(h.f.admin,h.f.scope,h.aid,assertion_revision=current['revision'],kind='wrong',reason='Synthetic pinned check',operation_id='context-pinned-feedback')['verification_job_id']
  before=h.store.db.total_changes;value=Verification(h.store).context(h.f.admin,h.f.scope,job)
  validate('verification_context',value,arguments=dict(scope_id=h.f.scope,job_id=job))
  self.assertIn('identity_interpretation',value['assertion']);self.assertFalse(value['assertion']['identity_interpretation']['grants_acceptance'])
  self.assertEqual(h.store.db.total_changes,before)
 def test_bad_current_review_completeness_digest_and_scope_are_rejected(self):
  value=self.rpc();args=dict(scope_id=self.f.scope,job_id=self.job)
  for field,new in (('context_digest','bad'),('verified_contradiction',True),('context_binding_complete',False),('counterpart_snapshot_complete',False)):
   bad=copy.deepcopy(value);bad[field]=new;self.invalid(bad,args)
  bad=copy.deepcopy(value);bad['review']['assertion_revision']=2;self.invalid(bad,args)
  bad=copy.deepcopy(value);bad['assertion']['scope_id']='wrong';self.invalid(bad,args)
  self.invalid(value,dict(scope_id=self.f.scope,job_id='wrong-task'))
 def test_wire_contract_failure_returns_no_partial_context(self):
  original,description=self.f.service.tools['verification_context']
  self.f.service.tools['verification_context']=(lambda *a,**kw:dict(original(*a,**kw),verified_contradiction=True),description)
  try:
   result=wire.RecordOutputTests.raw(self,'verification_context',dict(job_id=self.job));self.assertTrue(result['isError']);self.assertNotIn('structuredContent',result)
   self.assertEqual(result['content'][0]['text'],'OUTPUT_CONTRACT_INVALID')
  finally:self.f.service.tools['verification_context']=(original,description)
 def test_revoked_read_permission_does_not_return_context_or_change_task(self):
  self.f.store.set_grants(self.f.owner,self.f.agent.principal_id,self.f.scope,[]);before=self.f.store.db.total_changes
  self.assertTrue(wire.RecordOutputTests.raw(self,'verification_context',dict(job_id=self.job))['isError']);self.assertEqual(self.f.store.db.total_changes,before)
