"""Real MCP candidate packets preserve pending review and original acceptance."""
import copy,unittest
from dataclasses import replace
import test_mcp_adjustment_execution as fixtures
import test_adjustment_knowledge_preparation as preparation
from seraph_platform import PlatformError
from seraph_platform.tool_outputs import validate

class KnowledgeCandidateWireTests(unittest.TestCase):
 def setUp(self):
  self.h=fixtures.AdjustmentExecutionWireTests()
  def prepare():
   self.c=preparation.KnowledgePreparationTests();self.c.setUp();self.addCleanup(self.c.doCleanups);self.c.build(**getattr(self,'prepare_options',{}));self.h.h=self.c.h
  self.h.prepare=prepare;self.h.setUp();self.addCleanup(self.h.doCleanups);self.f=self.h.f
 def preview(self):return self.h.rpc('adjustment_knowledge_preview',dict(assessment_job_id=self.c.key))
 def args(self,p):return dict(assessment_job_id=self.c.key,expected_digest=p['input_digest'],operation_id='wire-native-knowledge-candidates')
 def test_three_protocols_preview_candidate_and_exact_historical_retry(self):
  before=self.h.snapshot();values=[self.h.rpc('adjustment_knowledge_preview',dict(assessment_job_id=self.c.key),version=v) for v in ('2025-11-25','2025-06-18','2025-03-26')];self.assertEqual(values,[values[0]]*3);self.assertEqual(before,self.h.snapshot());p=values[0];self.assertEqual(p['state'],'ready_candidate');self.assertTrue(p['independent_review_required']);self.assertFalse(p['automatic_write_authorized']);self.assertNotIn('corrected service',str(p));result=self.h.rpc('adjustment_knowledge_apply',self.args(p));self.assertEqual(result['state'],'candidates_created');self.assertIsNone(result['items'][0]['confidence']);self.assertEqual(result['items'][0]['review_status'],'needs_review');self.assertFalse(result['acceptance_changed']);before=self.h.snapshot();self.assertEqual(self.h.rpc('adjustment_knowledge_apply',self.args(p),version='2025-03-26'),result);self.assertEqual(before,self.h.snapshot())
 def test_forged_results_roll_back_revisions_verification_jobs_and_receipts(self):
  p=self.preview();name='adjustment_knowledge_apply';original,description=self.h.service.tools[name]
  for mutate in (lambda v:v['items'][0]['target'].update(id='wrong-target'),lambda v:v['items'][0].update(confidence=.99),lambda v:v.update(acceptance_changed=True),lambda v:v['items'][0].update(verification_job_id='wrong-work'),lambda v:v.update(state='no_change')):
   before=self.h.snapshot()
   def forged(*a,**kw):value=original(*a,**kw);mutate(value);return value
   self.h.service.tools[name]=(forged,description)
   try:
    result=self.h.raw(name,self.args(p));self.assertTrue(result['isError']);self.assertEqual(result['content'][0]['text'],'OUTPUT_CONTRACT_INVALID');self.assertEqual(before,self.h.snapshot())
   finally:self.h.service.tools[name]=(original,description)
 def test_preview_cannot_approve_or_claim_new_content(self):
  p=self.preview()
  for change in ({'automatic_write_authorized':True},{'candidate_creation_only':False},{'independent_review_required':False},{'scope_id':self.f.private},{'knowledge_changed':True}):
   with self.assertRaises(PlatformError):validate('adjustment_knowledge_preview',{**p,**change},arguments=dict(scope_id=self.f.scope,assessment_job_id=self.c.key))
 def test_wrong_digest_and_write_revocation_never_create_candidates(self):
  p=self.preview();before=self.h.snapshot();self.assertTrue(self.h.raw('adjustment_knowledge_apply',dict(self.args(p),expected_digest='0'*64))['isError']);self.assertEqual(before,self.h.snapshot());self.f.store.set_grants(self.f.admin,self.f.agent.principal_id,self.f.scope,['read','work']);before=self.h.snapshot();self.assertTrue(self.h.raw('adjustment_knowledge_apply',self.args(p))['isError']);self.assertEqual(before,self.h.snapshot())
 def test_native_catalog_groups_and_credential_work_ceiling(self):
  credential=self.h.service.authenticate('Bearer '+self.h.token);rows={r['name']:r for r in self.h.service.native_descriptors(credential,scope_id=self.f.scope)};self.assertTrue(rows['adjustment_knowledge_preview']['annotations']['readOnlyHint']);self.assertFalse(rows['adjustment_knowledge_apply']['annotations']['readOnlyHint']);self.assertEqual(rows['adjustment_knowledge_apply']['inputSchema']['properties']['expected_digest']['pattern'],'^[0-9a-f]{64}$');caps=self.h.rpc('memory_capabilities')
  for group in ('L2','L3'):self.assertIn('adjustment_knowledge_apply',{r['name'] for r in caps['groups'][group]})
  limited=replace(credential,permissions=frozenset({'read','write'}));self.h.service.credentials=(limited,);names={r['name'] for r in self.h.service.native_descriptors(limited,scope_id=self.f.scope)};self.assertNotIn('adjustment_knowledge_preview',names);self.assertNotIn('adjustment_knowledge_apply',names);before=self.h.snapshot();self.assertIn('error',self.h.raw('adjustment_knowledge_preview',dict(assessment_job_id=self.c.key),expected_status=400));self.assertEqual(before,self.h.snapshot())
 def isolated_case(self,**options):
  case=KnowledgeCandidateWireTests();case.prepare_options=options;case.setUp();self.addCleanup(case.doCleanups);return case
 def test_held_and_no_change_candidates_add_no_verification_jobs(self):
  for options,state in ((dict(enabled=False),'held'),(dict(change={}),'no_change')):
   case=self.isolated_case(**options);p=case.preview();before=[tuple(r) for r in case.f.store.db.execute('SELECT * FROM jobs ORDER BY id')];value=case.h.rpc('adjustment_knowledge_apply',case.args(p));self.assertEqual(value['state'],state);self.assertEqual(value['items'],[]);self.assertFalse(value['knowledge_changed']);self.assertEqual(before,[tuple(r) for r in case.f.store.db.execute('SELECT * FROM jobs ORDER BY id')])
 def test_existing_l3_is_retained_with_candidate_only_write_ceiling(self):
  case=self.isolated_case(accepted=True);case.h.service.credentials=tuple(replace(c,permissions=frozenset({'read','write','work'})) for c in case.h.service.credentials);aid=case.c.h.assertions[0];old=case.h.rpc('accepted_get',dict(assertion_id=aid));p=case.preview();value=case.h.rpc('adjustment_knowledge_apply',case.args(p));self.assertFalse(value['acceptance_changed']);saved=case.h.rpc('accepted_get',dict(assertion_id=aid));self.assertEqual(saved['revision'],1);self.assertEqual(saved['body'],old['body']);self.assertEqual(case.h.rpc('assertion_get',dict(assertion_id=aid))['revision'],2)
 def test_duplicate_verification_ids_cannot_describe_two_candidate_effects(self):
  case=self.isolated_case(count=2,all_targets=True);p=case.preview();name='adjustment_knowledge_apply';original,description=case.h.service.tools[name];before=case.h.snapshot()
  def forged(*a,**kw):
   value=original(*a,**kw);value['items'][1]['verification_job_id']=value['items'][0]['verification_job_id'];return value
  case.h.service.tools[name]=(forged,description)
  try:
   value=case.h.raw(name,case.args(p));self.assertTrue(value['isError']);self.assertEqual(value['content'][0]['text'],'OUTPUT_CONTRACT_INVALID');self.assertEqual(before,case.h.snapshot())
  finally:case.h.service.tools[name]=(original,description)

 def test_candidate_history_over_http_requires_only_live_read_and_native_receipt(self):
  from seraph_platform.adjustment_knowledge_tasks import AdjustmentKnowledgeTasks
  tasks=AdjustmentKnowledgeTasks(self.f.store);job=tasks.enqueue(self.f.agent,self.f.scope,assessment_job_id=self.c.key)
  pending=self.h.rpc('adjustment_knowledge_get',dict(job_id=job['id']))
  self.assertEqual(pending['result_state'],'not_saved');self.assertFalse(pending['verification_completion_proven'])
  tasks.run_one(self.f.worker,self.f.scope)
  self.f.store.set_grants(self.f.admin,self.f.agent.principal_id,self.f.scope,['read'])
  before=self.h.snapshot();value=self.h.rpc('adjustment_knowledge_get',dict(job_id=job['id']))
  self.assertEqual(before,self.h.snapshot());self.assertEqual(value['recorded_state'],'candidates_created');self.assertTrue(value['parent_reference_verified']);self.assertFalse(value['acceptance_changed'])
  self.assertEqual(self.h.rpc('adjustment_knowledge_get',dict(job_id=job['id']),version='2025-03-26'),value)
  self.f.store.set_grants(self.f.admin,self.f.agent.principal_id,self.f.scope,[])
  self.assertTrue(self.h.raw('adjustment_knowledge_get',dict(job_id=job['id']))['isError'])
 def test_history_output_cannot_claim_verification_or_another_task(self):
  from seraph_platform.adjustment_knowledge_tasks import AdjustmentKnowledgeTasks
  tasks=AdjustmentKnowledgeTasks(self.f.store);job=tasks.enqueue(self.f.agent,self.f.scope,assessment_job_id=self.c.key);tasks.run_one(self.f.worker,self.f.scope)
  value=self.h.rpc('adjustment_knowledge_get',dict(job_id=job['id']));args=dict(scope_id=self.f.scope,job_id=job['id'])
  for patch in (dict(verification_completion_proven=True),dict(acceptance_changed=True),dict(knowledge_changed=True),dict(parent_reference_verified=False)):
   with self.assertRaises(PlatformError):validate('adjustment_knowledge_get',{**value,**patch},arguments=args)
  with self.assertRaises(PlatformError):validate('adjustment_knowledge_get',value,arguments={**args,'job_id':'different-task'})
 def test_candidate_children_page_is_read_only_scoped_and_never_verified_lineage(self):
  from seraph_platform.adjustment_knowledge_tasks import AdjustmentKnowledgeTasks
  from seraph_platform.queue import JobQueue
  tasks=AdjustmentKnowledgeTasks(self.f.store);real=tasks.enqueue(self.f.agent,self.f.scope,assessment_job_id=self.c.key)
  for n in range(29):
   JobQueue(self.f.store).enqueue(self.f.admin,self.f.scope,kind='knowledge.adjust-revision',dedupe_key='synthetic-parent-page-'+str(n),payload={'schema':'future','assessment_job_id':self.c.key})
  args=dict(parent_assessment_job_id=self.c.key);before=self.h.snapshot()
  values=[self.h.rpc('adjustment_knowledge_children_list',args,version=v) for v in ('2025-11-25','2025-06-18','2025-03-26')]
  self.assertEqual(values,[values[0]]*3);first=values[0];self.assertEqual(len(first['items']),25);self.assertTrue(first['has_more']);self.assertFalse(first['relation_verified']);self.assertFalse(first['current_inputs_checked']);self.assertFalse(first['complete_graph_proven'])
  second=self.h.rpc('adjustment_knowledge_children_list',{**args,'after':first['next_after']});self.assertEqual(len(second['items']),5);self.assertFalse(second['has_more']);self.assertIsNone(second['next_after'])
  ids=[r['id'] for r in first['items']+second['items']];self.assertEqual(ids,sorted(set(ids)));self.assertIn(real['id'],ids);self.assertEqual(before,self.h.snapshot())
  self.assertTrue(self.h.raw('adjustment_knowledge_children_list',{**args,'limit':101})['isError'])
  self.assertTrue(self.h.raw('adjustment_knowledge_children_list',{**args,'scope_id':self.f.private})['isError'])
 def test_candidate_children_output_cannot_claim_verified_relationship(self):
  name='adjustment_knowledge_children_list';original,description=self.h.service.tools[name]
  self.h.service.tools[name]=(lambda *a,**kw:{**original(*a,**kw),'relation_verified':True},description)
  try:
   result=self.h.raw(name,dict(parent_assessment_job_id=self.c.key));self.assertTrue(result['isError']);self.assertEqual(result['content'][0]['text'],'OUTPUT_CONTRACT_INVALID')
  finally:self.h.service.tools[name]=(original,description)
 def test_object_shape_switches_cross_real_http_without_inheriting_review(self):
  for options in (dict(count=2,pin_original=True,change=lambda ids:dict(object_entity_id=ids[-1])),dict(relation=True,pin_original=True,change=dict(object_value={'type':'string','value':'wire-unique-property'}))):
   case=self.isolated_case(**options);p=case.preview();value=case.h.rpc('adjustment_knowledge_apply',case.args(p));self.assertEqual(value['state'],'candidates_created');item=value['items'][0];record=case.h.rpc('assertion_get',dict(assertion_id=item['target']['id']));self.assertEqual(record['revision'],2);self.assertNotEqual('object_value' in record['body'],'object_entity_id' in record['body']);self.assertIsNone(item['confidence']);self.assertEqual(item['review_status'],'needs_review');self.assertFalse(value['acceptance_changed'])
