"""Synthetic leased adjustment proposals persist without editing knowledge."""
import json,unittest
import test_adjustment_planner as fixtures
from seraph_platform import PlatformStore,PlatformError
from seraph_platform.adjustment_tasks import AdjustmentTasks,KIND
from seraph_platform.trust import EvidenceTrust

class AdjustmentTaskTests(unittest.TestCase):
 def setUp(self):
  self.h=fixtures.AdjustmentPlannerTests();self.h.setUp();self.addCleanup(self.h.doCleanups);self.f=self.h.f
  self.transport=self.h.planner.transport;self.api=AdjustmentTasks(self.f.store,transport=self.transport)
 def args(self):return dict(entity_ids=[self.h.entity],assertion_ids=[],evidence_spans=[dict(source_id=self.h.source['source_id'],source_revision=1,start=0,end=21)],model_revision=1)
 def enqueue(self,**kw):
  args=self.args();args.update(kw);return self.api.enqueue(self.f.agent,self.f.scope,**args)
 def process(self,**kwargs):return self.api.run_one(self.f.agent,self.f.scope,**kwargs)
 def test_deduplicated_job_and_result_survive_reopen_without_recalling_model(self):
  queued=self.enqueue();self.assertEqual(queued,self.enqueue());self.assertEqual(self.h.calls,[])
  f=self.f;path=f.store.path;f.store.close();f.store=PlatformStore(path,clock=f.clock);self.addCleanup(f.store.close);self.api=AdjustmentTasks(f.store,transport=self.transport)
  completed=self.process();self.assertEqual(completed['id'],queued['id']);self.assertEqual(completed['state'],'succeeded');self.assertEqual(len(self.h.calls),1)
  self.assertTrue(completed['result']['proposal_only']);self.assertFalse(completed['result']['knowledge_changed'])
  self.assertEqual(self.enqueue()['id'],queued['id']);self.assertEqual(self.process(),dict(state='idle'));self.assertEqual(len(self.h.calls),1)
  self.assertEqual(f.store.get_entity(f.admin,f.scope,self.h.entity)['current_revision'],1)
 def test_changed_target_before_claim_supersedes_without_provider_call(self):
  job=self.enqueue();f=self.f
  f.store.revise_entity(f.admin,f.scope,self.h.entity,name='New name',description='',expected_revision=1,reason='Synthetic edit',operation_id='queued-target-edit')
  self.assertEqual(self.process(),dict(state='idle'));self.assertEqual(self.api.get(f.agent,f.scope,job['id'])['state'],'superseded');self.assertEqual(self.h.calls,[])
 def test_new_attestation_head_before_claim_supersedes_original_job(self):
  job=self.enqueue();f=self.f
  EvidenceTrust(f.store).source_attest(f.admin,f.scope,self.h.source['source_id'],source_revision=1,expected_attestation_revision=0,status='verified',origin_family='fixture',origin_ref='witness',reason='Synthetic new proof',operation_id='queued-source-proof')
  self.assertEqual(self.process(),dict(state='idle'));self.assertEqual(self.api.get(f.agent,f.scope,job['id'])['state'],'superseded');self.assertEqual(self.h.calls,[])
 def test_concurrent_target_change_supersedes_after_model_without_applying_patch(self):
  self.enqueue();f=self.f
  self.h.hook=lambda:f.store.revise_entity(f.admin,f.scope,self.h.entity,name='Concurrent',description='',expected_revision=1,reason='Synthetic edit',operation_id='running-target-edit')
  result=self.process();self.assertEqual(result['state'],'superseded');self.assertIsNone(result['result']);self.assertEqual(len(self.h.calls),1)
  self.assertEqual(f.store.get_entity(f.admin,f.scope,self.h.entity)['description'],'')
 def test_transient_failures_use_existing_bounded_attempt_budget_and_safe_codes(self):
  outer=self
  class Broken:
   def language(self,*args,**kwargs):outer.h.calls.append('failed');raise RuntimeError('private model body must not be persisted')
  self.api=AdjustmentTasks(self.f.store,transport=Broken());job=self.enqueue()
  for attempt in range(1,4):
   result=self.process();self.assertEqual(result['attempts'],attempt);self.assertEqual(result['error_code'],'ADJUSTMENT_MODEL_ERROR')
   self.assertEqual(result['state'],'failed' if attempt==3 else 'retry_wait');self.f.clock.now+=100
  self.assertEqual(self.process(),dict(state='idle'));self.assertEqual(self.enqueue()['id'],job['id']);self.assertEqual(len(self.h.calls),3)
  self.assertNotIn('private model body',json.dumps(result))
 def test_malformed_model_output_fails_without_business_changes_or_unbounded_retry(self):
  class Broken:
   def language(self,*args,**kwargs):return '{invalid'
  self.api=AdjustmentTasks(self.f.store,transport=Broken());self.enqueue();f=self.f
  before=[tuple(r) for r in f.store.db.execute('SELECT * FROM entity_revisions')]
  result=self.process();self.assertEqual(result['state'],'failed');self.assertEqual(result['error_code'],'ADJUSTMENT_PROPOSAL_INVALID')
  self.assertEqual([tuple(r) for r in f.store.db.execute('SELECT * FROM entity_revisions')],before)
 def test_expired_or_cancelled_generation_cannot_store_model_result(self):
  for mode in ('expired','cancelled'):
   with self.subTest(mode=mode):
    # Each subcase uses a new original input revision, not a duplicate task.
    job=self.enqueue();f=self.f
    self.h.hook=(lambda:setattr(f.clock,'now',f.clock.now+601)) if mode=='expired' else (lambda:self.api.queue.cancel(f.agent,f.scope,job['id']))
    with self.assertRaises(PlatformError) as error:self.process()
    self.assertEqual(error.exception.code,'STALE_LEASE');self.assertIsNone(self.api.get(f.agent,f.scope,job['id'])['result'])
    self.h.hook=None
    if mode=='expired':
     self.api.queue.cancel(f.agent,f.scope,job['id']);f.store.revise_entity(f.admin,f.scope,self.h.entity,name='Second input',description='',expected_revision=1,reason='New synthetic inputs',operation_id='cancelled-case-input')
 def test_expired_lease_can_be_reclaimed_but_old_generation_cannot_complete(self):
  job=self.enqueue();f=self.f;old=self.api.queue.claim(f.agent,f.scope,kinds=[KIND],lease_seconds=1);f.clock.now+=2
  done=self.process();self.assertEqual(done['state'],'succeeded');self.assertEqual(done['id'],job['id']);self.assertEqual(done['attempts'],2)
  with self.assertRaises(PlatformError):self.api.queue.complete(f.agent,f.scope,job['id'],old['fencing_token'],result=done['result'])
 def test_unbound_generic_job_is_not_adopted_or_sent_to_model(self):
  f=self.f;job=self.api.queue.enqueue(f.agent,f.scope,kind=KIND,dedupe_key='unbound-adjustment',payload={},input_versions=[])
  self.assertEqual(job['state'],'superseded');self.assertEqual(self.process(),dict(state='idle'));self.assertEqual(self.h.calls,[])
 def test_default_network_disabled_is_terminal_and_does_not_modify_entity(self):
  self.api=AdjustmentTasks(self.f.store);self.enqueue();done=self.process()
  self.assertEqual(done['state'],'failed');self.assertEqual(done['error_code'],'MODEL_DISABLED');self.assertEqual(done['attempts'],1)
  self.assertEqual(self.f.store.get_entity(self.f.admin,self.f.scope,self.h.entity)['current_revision'],1)

 def test_no_change_result_is_durable_without_new_knowledge_revision(self):
  f=self.f
  class Unchanged:
   def language(self,*args,**kwargs):
    request=json.loads(kwargs['content']);target=request['targets'][0]
    return json.dumps(dict(schema='seraph.adjustment-proposal/1',changes=[dict(target={k:target[k] for k in ('kind','id','revision')},patch={'name':'Host','description':''},evidence_ids=[],reason='Exact unchanged fields',confidence=1)]))
  self.api=AdjustmentTasks(f.store,transport=Unchanged());job=self.enqueue()
  before=[tuple(r) for r in f.store.db.execute('SELECT * FROM entity_revisions')];events=[tuple(r) for r in f.store.db.execute('SELECT * FROM outbox')]
  done=self.process();self.assertEqual(done['state'],'succeeded');self.assertEqual(self.api.get(f.agent,f.scope,job['id'])['result']['proposal']['changes'][0]['state'],'no_change')
  self.assertEqual([tuple(r) for r in f.store.db.execute('SELECT * FROM entity_revisions')],before);self.assertEqual([tuple(r) for r in f.store.db.execute("SELECT * FROM outbox WHERE event_type!='knowledge.adjustment_planned'")],events);self.assertEqual(f.store.db.execute("SELECT COUNT(*) FROM outbox WHERE event_type='knowledge.adjustment_planned' AND aggregate_type='job' AND aggregate_id=?",(job['id'],)).fetchone()[0],1)
 def test_new_review_head_and_incomplete_version_list_cannot_run_old_plan(self):
  from seraph_platform.review import KnowledgeReview
  f=self.f;assertion=f.store.create_assertion(f.admin,f.scope,body={'text':'A host runs a service.'},source_id=self.h.source['source_id'],source_revision=1,operation_id='queued-review-assertion')
  job=self.enqueue(assertion_ids=[assertion['assertion_id']])
  KnowledgeReview(f.store).feedback(f.agent,f.scope,assertion['assertion_id'],assertion_revision=1,kind='wrong',reason='Synthetic new feedback',operation_id='queued-review-feedback')
  self.assertEqual(self.process(),dict(state='idle'));self.assertEqual(self.api.get(f.agent,f.scope,job['id'])['state'],'superseded');self.assertEqual(self.h.calls,[])
  fresh=self.enqueue();unbound=self.api.queue.enqueue(f.agent,f.scope,kind=KIND,dedupe_key='missing-adjustment-versions',payload=fresh['payload'],input_versions=[])
  self.assertEqual(unbound['state'],'superseded')
 def test_recipe_change_invalidates_queued_job_without_model_call(self):
  from unittest.mock import patch
  job=self.enqueue()
  with patch('seraph_platform.adjustment_tasks.RECIPE','next-explicit-recipe'):
   self.assertEqual(self.process(),dict(state='idle'))
  self.assertEqual(self.api.get(self.f.agent,self.f.scope,job['id'])['state'],'superseded');self.assertEqual(self.h.calls,[])

 def test_evidence_order_does_not_create_duplicate_jobs(self):
  first=dict(source_id=self.h.source['source_id'],source_revision=1,start=0,end=6);second={**first,'start':7,'end':21}
  a=self.enqueue(evidence_spans=[first,second]);b=self.enqueue(evidence_spans=[second,first])
  self.assertEqual(a['id'],b['id']);self.assertEqual(self.h.calls,[])
 def test_malformed_head_boolean_cannot_be_adopted_as_native_revision(self):
  import copy
  from seraph_platform.adjustment_tasks import inputs_current
  f=self.f;assertion=f.store.create_assertion(f.admin,f.scope,body={'text':'A host runs a service.'},source_id=self.h.source['source_id'],source_revision=1,operation_id='malformed-head-assertion')
  job=self.enqueue(assertion_ids=[assertion['assertion_id']]);payload=copy.deepcopy(job['payload']);payload['assertion_heads'][0]['assertion_revision']=True
  with f.store.transaction(read_only=True):self.assertFalse(inputs_current(f.store,f.scope,payload,job['input_versions']))
 def test_source_revision_outside_sqlite_range_is_rejected_before_enqueue(self):
  f=self.f;before=list(f.store.db.iterdump())
  with self.assertRaises(PlatformError):self.enqueue(evidence_spans=[dict(source_id=self.h.source['source_id'],source_revision=2**63,start=0,end=21)])
  self.assertEqual(list(f.store.db.iterdump()),before);self.assertEqual(self.h.calls,[])

 def test_old_l1_parent_stop_between_model_read_and_completion_supersedes_plan(self):
  from unittest.mock import patch
  from seraph_platform.trust import EvidenceTrust
  from seraph_platform.source_blocks import blocked
  f=self.f
  parent=f.store.record_source(f.admin,f.scope,system='memory.l1/1',external_id='late-parent',content='A host runs a service.',operation_id='late-parent-original')
  child=f.store.record_source(f.admin,f.scope,system='fixture-copy',external_id='late-child',content='A host runs a service.',operation_id='late-child-original')
  EvidenceTrust(f.store).source_attest(f.admin,f.scope,child['source_id'],source_revision=1,expected_attestation_revision=0,status='verified',origin_family='fixture',origin_ref='late-child',parents=[dict(source_id=parent['source_id'],source_revision=1)],reason='Synthetic original lineage',operation_id='late-child-parent')
  f.store.record_source(f.admin,f.scope,system='memory.l1/1',external_id='late-parent',content='New working memory content.',expected_revision=1,operation_id='late-parent-new')
  self.enqueue(evidence_spans=[dict(source_id=child['source_id'],source_revision=1,start=0,end=21)])
  late={'stopped':False};native_complete=self.api.queue.complete
  def observe_stop(store,scope,sid,version):return blocked(store,scope,sid,version) or (late['stopped'] and sid==parent['source_id'] and version==1)
  def complete(*args,**kwargs):late['stopped']=True;return native_complete(*args,**kwargs)
  with patch('seraph_platform.source_blocks.blocked',side_effect=observe_stop),patch.object(self.api.queue,'complete',side_effect=complete):done=self.process()
  self.assertEqual(done['state'],'superseded');self.assertIsNone(done['result']);self.assertEqual(len(self.h.calls),1)
