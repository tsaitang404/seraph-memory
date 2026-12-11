"""Task audit reads preserve legacy unbound state, evidence generations and expired leases."""
import copy,unittest
import test_mcp_knowledge_output as fixtures
import test_mcp_record_output as wire
from seraph_platform import PlatformError
from seraph_platform.tool_outputs import validate,metadata

class VerificationTaskOutputTests(unittest.TestCase):
 def setUp(self):
  self.h=fixtures.KnowledgeOutputTests();self.h.setUp();self.addCleanup(self.h.doCleanups);self.f=self.h.f
  self.key,self.source=self.h.fact('Synthetic verification claim')
  self.f.store.set_grants(self.f.owner,self.f.agent.principal_id,self.f.scope,['read','write','work'])
  value=self.h.rpc('knowledge_feedback',dict(assertion_id=self.key,assertion_revision=1,kind='wrong',reason='Synthetic check',operation_id='task-output-feedback'))
  self.job=value['verification_job_id']
 def rpc(self,name='verification_get',job=None,**kw):return self.h.rpc(name,dict(job_id=job or self.job),**kw)
 def invalid(self,name,value,args=None):
  with self.assertRaises(PlatformError) as error:validate(name,value,arguments=args)
  self.assertEqual(error.exception.code,'OUTPUT_CONTRACT_INVALID')
 def test_current_bound_task_keeps_payload_and_bindings_without_writes(self):
  before=self.f.store.db.total_changes
  job=self.rpc();status=self.rpc('verification_evidence_status')
  self.assertEqual(status['job'],job);self.assertTrue(status['read_only'])
  self.assertEqual(status['evidence_binding']['bound_epoch'],job['payload']['evidence_epoch'])
  self.assertEqual(status['endpoint_review_binding']['bound_digest'],job['payload']['endpoint_review_digest'])
  self.assertEqual(status['endpoint_review_binding']['current_digest'],status['endpoint_review_binding']['bound_digest'])
  self.assertEqual(self.f.store.db.total_changes,before)
  for name in ('verification_get','verification_evidence_status'):self.assertTrue(metadata(name)['annotations']['readOnlyHint'])
 def test_legacy_task_stays_unbound_and_typed_payload_survives_both_protocol_forms(self):
  payload={'assertion_id':self.key,'assertion_revision':1,'review_revision':1,'data':{'$ref':'https://untrusted.invalid/data-only','nested':[None,False,{'值':3.25}]}}
  with self.f.store.transaction():legacy=self.f.service.verification.queue._enqueue(self.f.scope,kind='knowledge.verify',dedupe_key='legacy-task-output',payload=payload,input_versions=[])
  before=self.f.store.db.total_changes
  for protocol in ('2025-11-25','2025-03-26'):
   value=self.rpc('verification_evidence_status',legacy['id'],version=protocol)
   self.assertIsNone(value['evidence_binding']);self.assertIsNone(value['endpoint_review_binding']);self.assertEqual(value['job']['payload'],payload)
  self.assertEqual(self.f.store.db.total_changes,before)
 def test_evidence_attachment_keeps_stale_bound_task_distinct_from_new_current_task(self):
  old=self.rpc('verification_evidence_status')
  extra=self.f.store.record_source(self.f.owner,self.f.scope,system='synthetic-task-output',external_id='extra',content='Additional evidence',operation_id='task-output-extra-source')
  self.f.store.create_assertion(self.f.owner,self.f.scope,body=dict(text='Synthetic verification claim'),source_id=extra['source_id'],source_revision=1,operation_id='task-output-extra-evidence')
  value=self.rpc('verification_evidence_status');self.assertEqual(value['job']['state'],'superseded')
  self.assertEqual(value['evidence_binding']['bound_epoch'],old['evidence_binding']['bound_epoch'])
  self.assertGreater(value['evidence_binding']['current_epoch'],value['evidence_binding']['bound_epoch'])
 def test_expired_running_lease_is_still_a_stored_running_snapshot_not_an_execution_claim(self):
  queue=self.f.service.verification.queue;lease=queue.claim(self.f.agent,self.f.scope,kinds=['knowledge.verify'],job_id=self.job,lease_seconds=1)
  self.assertIsNotNone(lease);self.f.now+=2;before=self.f.store.db.total_changes
  value=self.rpc();self.assertEqual(value['state'],'running');self.assertLess(value['lease_until'],self.f.now)
  self.assertEqual(self.f.store.db.total_changes,before)
 def test_completed_synthetic_task_preserves_typed_result_without_approval_claim(self):
  queue=self.f.service.verification.queue;lease=queue.claim(self.f.agent,self.f.scope,kinds=['knowledge.verify'],job_id=self.job)
  result={'synthetic':[None,True,{'value':2.5}]};queue.complete(self.f.agent,self.f.scope,self.job,lease['fencing_token'],result=result)
  value=self.rpc();self.assertEqual(value['state'],'succeeded');self.assertEqual(value['result'],result)
  self.assertEqual(self.f.store.db.execute('SELECT count(*) FROM acceptances').fetchone()[0],0)
 def test_inconsistent_lease_binding_scope_or_generation_fails_closed(self):
  value=self.rpc('verification_evidence_status')
  for mutate in ('binding','absent','scope','lease','fence'):
   bad=copy.deepcopy(value)
   if mutate=='binding':bad['evidence_binding']['bound_epoch']+=1
   elif mutate=='absent':bad['endpoint_review_binding']=None
   elif mutate=='scope':bad['job']['scope_id']='wrong-scope'
   elif mutate=='lease':bad['job']['state']='running'
   else:bad['job']['attempts']=1
   self.invalid('verification_evidence_status',bad,dict(scope_id=self.f.scope,job_id=self.job))
  original,description=self.f.service.tools['verification_evidence_status']
  self.f.service.tools['verification_evidence_status']=(lambda *a,**kw:dict(original(*a,**kw),read_only=False),description)
  try:
   result=wire.RecordOutputTests.raw(self,'verification_evidence_status',dict(job_id=self.job));self.assertTrue(result['isError']);self.assertNotIn('structuredContent',result)
  finally:self.f.service.tools['verification_evidence_status']=(original,description)
 def test_wrong_job_kind_and_revoked_read_never_return_task_data(self):
  with self.f.store.transaction():other=self.f.service.verification.queue._enqueue(self.f.scope,kind='synthetic.other',dedupe_key='other-task-output',payload={},input_versions=[])
  before=self.f.store.db.total_changes;self.assertTrue(wire.RecordOutputTests.raw(self,'verification_get',dict(job_id=other['id']))['isError']);self.assertEqual(self.f.store.db.total_changes,before)
  self.f.store.set_grants(self.f.owner,self.f.agent.principal_id,self.f.scope,[]);before=self.f.store.db.total_changes
  for name in ('verification_get','verification_evidence_status'):self.assertTrue(wire.RecordOutputTests.raw(self,name,dict(job_id=self.job))['isError'])
  self.assertEqual(self.f.store.db.total_changes,before)
