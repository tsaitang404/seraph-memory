"""Default reviewed-event planning, bounded catch-up and real pipeline integration."""
import json,unittest
from unittest.mock import patch
import test_adjustment_tasks as fixtures
from seraph_platform import PlatformError,PlatformStore
from seraph_platform.adjustment_scheduler import AdjustmentScheduler,SCAN,CONSUMER
from seraph_platform.adjustment_policy import AdjustmentPolicy,DEFAULTS
from seraph_platform.adjustment_tasks import KIND
from seraph_platform.review import KnowledgeReview
from seraph_platform.worker import PipelineWorker
from seraph_platform.trust import EvidenceTrust

class AdjustmentSchedulerTests(unittest.TestCase):
 def setUp(self):
  self.h=fixtures.AdjustmentTaskTests();self.h.setUp();self.addCleanup(self.h.doCleanups);self.f=self.h.f;self.scheduler=AdjustmentScheduler(self.f.store,transport=self.h.transport)
 def claim(self,text='A host runs a service.',predicate='runs',source=None,reviewed=True):
  f=self.f;source=source or self.h.h.source
  body=dict(text=text,subject_id=self.h.h.entity,predicate=predicate,object_value=dict(type='string',value='service'))
  result=f.store.create_assertion(f.admin,f.scope,body=body,source_id=source['source_id'],source_revision=source['revision'],operation_id='scheduler-claim-'+predicate)
  if reviewed:KnowledgeReview(f.store).assess(f.admin,f.scope,result['assertion_id'],assertion_revision=result['revision'],expected_review_revision=0,status='verified',confidence=.99,evidence=[dict(source_id=source['source_id'],source_revision=source['revision'])],reason='Synthetic independent review',operation_id='scheduler-review-'+predicate)
  return result
 def dispatch(self,**kw):return self.scheduler.dispatch(self.f.agent,self.f.scope,**kw)
 def jobs(self,kind=KIND):return self.f.store.db.execute('SELECT id,state FROM jobs WHERE kind=? ORDER BY id',(kind,)).fetchall()
 def configure(self,enabled,expected=0):return AdjustmentPolicy(self.f.store).configure(self.f.admin,self.f.scope,values=dict(DEFAULTS,enabled=enabled),expected_revision=expected,reason='Synthetic scheduling policy',operation_id='scheduler-policy-'+str(expected))
 def test_reviewed_event_queues_one_plan_and_repeated_dispatch_does_not_repeat_model_work(self):
  fact=self.claim();before=self.f.store.get_assertion(self.f.admin,self.f.scope,fact['assertion_id']);report=self.dispatch()
  self.assertTrue(any(item.get('assertion_id')==fact['assertion_id'] and item['state']=='task' for item in report['items']));self.assertEqual(len(self.jobs()),1)
  self.scheduler.scan_one(self.f.agent,self.f.scope);done=self.scheduler.tasks.run_one(self.f.agent,self.f.scope)
  self.assertEqual(done['state'],'succeeded');self.assertFalse(done['result']['knowledge_changed']);self.assertEqual(self.dispatch()['items'],[])
  self.assertEqual(len(self.jobs()),1);self.assertEqual(len(self.h.h.calls),1);self.assertEqual(self.f.store.get_assertion(self.f.admin,self.f.scope,fact['assertion_id']),before)
 def test_unassessed_and_ambiguous_unbound_quotes_are_held_without_model(self):
  first=self.claim(reviewed=False);second=self.claim(text='A paraphrase absent from source.',predicate='paraphrased')
  report=self.dispatch();reasons={i.get('assertion_id'):i.get('reason') for i in report['items']}
  self.assertEqual(reasons[first['assertion_id']],'CURRENT_REVIEW_REQUIRED');self.assertEqual(reasons[second['assertion_id']],'EXACT_UNAMBIGUOUS_EVIDENCE_REQUIRED');self.assertEqual(self.jobs(),[]);self.assertEqual(self.h.h.calls,[])
 def test_disabled_event_cursor_is_caught_up_by_reenable_scan(self):
  self.configure(False);self.claim();report=self.dispatch();self.assertFalse(report['enabled']);self.assertEqual(self.jobs(),[])
  self.configure(True,expected=1);report=self.dispatch();self.assertTrue(any(i['state']=='scan' for i in report['items']))
  scan=self.scheduler.scan_one(self.f.agent,self.f.scope,limit=1);self.assertEqual(scan['state'],'succeeded');self.assertEqual(len(self.jobs()),1)
 def test_scan_pages_reopen_and_duplicate_selection_preserve_ids(self):
  self.claim(predicate='first');self.claim(predicate='second');self.dispatch();self.assertEqual(len(self.jobs()),2)
  first=self.scheduler.scan_one(self.f.agent,self.f.scope,limit=1);self.assertIsNotNone(first['result']['next_job_id']);self.assertEqual(len(self.jobs()),2)
  f=self.f;other=PlatformStore(f.store.path,clock=f.clock)
  try:
   scheduler=AdjustmentScheduler(other,transport=self.h.transport);second=scheduler.scan_one(f.agent,f.scope,limit=1);self.assertEqual(second['state'],'succeeded');self.assertIsNone(second['result']['next_job_id'])
  finally:other.close()
  self.assertEqual(len(self.jobs()),2);self.assertEqual(self.h.h.calls,[])
 def test_pending_root_scan_coalesces_source_attestation_bursts(self):
  self.claim();self.dispatch();root=self.jobs(SCAN)[0]['id'];f=self.f;trust=EvidenceTrust(f.store)
  for version in (0,1):
   trust.source_attest(f.admin,f.scope,self.h.h.source['source_id'],source_revision=1,expected_attestation_revision=version,status='verified',origin_family='fixture',origin_ref='scheduler-origin',reason='Synthetic source review',operation_id='scheduler-source-review-'+str(version));self.dispatch()
  roots=self.jobs(SCAN);self.assertEqual(len(roots),1);self.assertEqual(roots[0]['id'],root);self.assertEqual(self.h.h.calls,[])
 def test_native_extraction_coordinates_allow_repeated_quote_without_guessing(self):
  from seraph_platform.extraction import Extraction
  f=self.f;source=f.store.record_source(f.admin,f.scope,system='fixture',external_id='repeated',content='Repeated fact.\nRepeated fact.',operation_id='scheduler-repeated-source')
  class Extract:
   def language(self,*args,**kwargs):
    request=json.loads(kwargs['content']);segment=request['segments'][1]
    return json.dumps(dict(schema='seraph.extraction/1',facts=[dict(body={'text':'Repeated fact.'},evidence={'segment_id':segment['id'],'quote':'Repeated fact.'})]))
  extraction=Extraction(f.store,transport=Extract());extraction.enqueue(f.agent,f.scope,source_id=source['source_id'],source_revision=1,model_revision=1)
  done=extraction.run_one(f.agent,f.scope);item=done['result']['ingested'][0];key=item['assertion_id']
  KnowledgeReview(f.store).assess(f.admin,f.scope,key,assertion_revision=1,expected_review_revision=0,status='verified',confidence=.99,evidence=[dict(source_id=source['source_id'],source_revision=1)],reason='Synthetic repeated evidence review',operation_id='scheduler-repeat-review')
  self.dispatch();job=self.scheduler.tasks.get(f.agent,f.scope,self.jobs()[0]['id']);self.assertEqual(job['payload']['arguments']['evidence_spans'][0]['start'],15);self.assertEqual(self.h.h.calls,[])
 def test_pinned_meaning_observation_is_held_without_live_reinterpretation(self):
  from seraph_platform.assertion_interpretation import AssertionInterpretation
  self.claim();read=AssertionInterpretation._interpret_in_snapshot
  def pinned(this,*args,**kwargs):
   value=read(this,*args,**kwargs)
   for endpoint in value['endpoints'].values():endpoint['pinned']=True
   return value
  with patch.object(AssertionInterpretation,'_interpret_in_snapshot',pinned):report=self.dispatch()
  self.assertIn('IDENTITY_MEANING_REVIEW_REQUIRED',{i.get('reason') for i in report['items']});self.assertEqual(self.jobs(),[])
 def test_cursor_and_enqueues_roll_back_together_on_selection_failure(self):
  self.claim();before=list(self.f.store.db.iterdump());native=self.scheduler._select
  def broken(*args,**kwargs):native(*args,**kwargs);raise RuntimeError('Synthetic selection interruption')
  with patch.object(self.scheduler,'_select',side_effect=broken),self.assertRaises(RuntimeError):self.dispatch()
  self.assertEqual(list(self.f.store.db.iterdump()),before);self.dispatch();self.assertEqual(len(self.jobs()),1)
 def test_real_pipeline_step_runs_default_planner_without_applying_proposal(self):
  fact=self.claim();f=self.f;base=self.h.transport
  class Transport:
   def language(self,*args,**kwargs):
    request=json.loads(kwargs['content'])
    if request['schema']=='seraph.adjustment-assessment-context/1':return json.dumps(dict(schema='seraph.adjustment-assessment-response/2',assessments=[dict(change_index=i,verdict='uncertain',meaning='uncertain',evidence_ids=[],reason='Synthetic assessment requires further evidence.') for i in range(len(request['changes']))]))
    return base.language(*args,**kwargs)
   def embedding(self,values,*,texts):return [[1.,0.] for _ in texts]
  worker=PipelineWorker(f.store,transport=Transport(),refresh_resident_summary=False)
  before=[tuple(r) for r in f.store.db.execute('SELECT * FROM entity_revisions')];result=worker.step(f.agent,f.scope)
  self.assertNotIn('A host runs a service.',json.dumps(result['adjustment']));self.assertNotIn('payload',result['adjustment']);self.assertNotIn('result',result['adjustment']);self.assertFalse(result['adjustment']['knowledge_changed'])
  self.assertEqual(result['assessment']['state'],'succeeded');self.assertFalse(result['assessment']['automatic_write_authorized']);self.assertEqual(result['adjustment']['state'],'succeeded');self.assertEqual(len(self.h.h.calls),1);self.assertEqual([tuple(r) for r in f.store.db.execute('SELECT * FROM entity_revisions')],before)
  self.assertEqual(f.store.get_assertion(f.admin,f.scope,fact['assertion_id'])['current_revision'],1);self.assertEqual(f.store.db.execute('SELECT COUNT(*) FROM acceptances').fetchone()[0],0)
 def test_current_authority_and_disabled_policy_guard_existing_scan(self):
  self.claim();self.dispatch();self.configure(False);self.assertEqual(self.scheduler.scan_one(self.f.agent,self.f.scope),dict(state='idle'));self.assertEqual(self.jobs(SCAN)[0]['state'],'superseded')
  self.f.store.set_grants(self.f.admin,self.f.agent.principal_id,self.f.scope,['read']);before=list(self.f.store.db.iterdump())
  with self.assertRaises(PlatformError):self.dispatch()
  self.assertEqual(list(self.f.store.db.iterdump()),before)

 def test_identity_meaning_change_without_body_edit_invalidates_existing_plan(self):
  from seraph_platform.assertion_interpretation import AssertionInterpretation
  self.claim();self.dispatch();job=self.jobs()[0]['id'];read=AssertionInterpretation._interpret_in_snapshot
  def changed(this,*args,**kwargs):
   value=read(this,*args,**kwargs)
   for endpoint in value['endpoints'].values():endpoint['pinned']=True
   return value
  with patch.object(AssertionInterpretation,'_interpret_in_snapshot',changed):self.assertEqual(self.scheduler.tasks.run_one(self.f.agent,self.f.scope),dict(state='idle'))
  self.assertEqual(self.scheduler.tasks.get(self.f.agent,self.f.scope,job)['state'],'superseded');self.assertEqual(self.h.h.calls,[])
 def test_unbound_scan_payload_cannot_bypass_exact_model_version_type(self):
  from seraph_platform.adjustment_scheduler import scan_current
  self.claim();self.dispatch();job=self.scheduler.queue.get(self.f.agent,self.f.scope,self.jobs(SCAN)[0]['id'])
  payload=dict(job['payload'],model_revision=True)
  with self.f.store.transaction(read_only=True):self.assertFalse(scan_current(self.f.store,self.f.scope,payload,job['input_versions']))

 def test_withdrawn_original_span_is_not_reused_while_other_source_support_remains(self):
  from seraph_platform.extraction import Extraction
  from seraph_platform.evidence_withdrawals import EvidenceWithdrawals
  f=self.f;source=self.h.h.source;quote='A host runs a service.'
  class Extract:
   def language(self,*args,**kwargs):
    request=json.loads(kwargs['content']);return json.dumps(dict(schema='seraph.extraction/1',facts=[dict(body={'text':quote},evidence={'segment_id':request['segments'][0]['id'],'quote':quote})]))
  extraction=Extraction(f.store,transport=Extract());original=extraction.enqueue(f.agent,f.scope,source_id=source['source_id'],source_revision=1,model_revision=1);done=extraction.run_one(f.agent,f.scope);key=done['result']['ingested'][0]['assertion_id']
  f.store.create_assertion(f.admin,f.scope,body={'text':quote},source_id=source['source_id'],source_revision=1,operation_id='scheduler-independent-co-support')
  contribution=f.store.db.execute('SELECT contribution_id FROM evidence_producer_bindings WHERE scope_id=? AND job_id=?',(f.scope,original['id'])).fetchone()[0]
  api=EvidenceWithdrawals(f.store);preview=api.preview(f.admin,f.scope,contribution_id=contribution)
  api.apply(f.admin,f.scope,contribution_id=contribution,preview_digest=preview['preview_digest'],reason='Synthetic withdrawn original producer',operation_id='scheduler-withdraw-original',confirm_withdraw=True)
  current=KnowledgeReview(f.store).get(f.admin,f.scope,key)
  KnowledgeReview(f.store).assess(f.admin,f.scope,key,assertion_revision=1,expected_review_revision=current['review_revision'],status='verified',confidence=.99,evidence=[dict(source_id=source['source_id'],source_revision=1)],reason='Synthetic retained other support',operation_id='scheduler-reviewed-co-support')
  self.assertTrue(f.store.get_assertion(f.admin,f.scope,key)['evidence'])
  report=self.dispatch();self.assertEqual(self.jobs(),[]);self.assertIn('EXACT_UNAMBIGUOUS_EVIDENCE_REQUIRED',{i.get('reason') for i in report['items']});self.assertEqual(self.h.h.calls,[])

 def test_scan_failure_rolls_back_children_but_keeps_committed_attempt_for_recovery(self):
  self.configure(False);self.claim();self.dispatch();self.configure(True,expected=1);self.dispatch();root=self.jobs(SCAN)[0]['id'];native=self.scheduler._select
  def broken(*args,**kwargs):native(*args,**kwargs);raise RuntimeError('Synthetic scan interruption after child enqueue')
  with patch.object(self.scheduler,'_select',side_effect=broken),self.assertRaises(RuntimeError):self.scheduler.scan_one(self.f.agent,self.f.scope)
  saved=self.scheduler.queue.get(self.f.agent,self.f.scope,root);self.assertEqual((saved['state'],saved['attempts']),('running',1));self.assertEqual(self.jobs(),[]);self.assertIsNone(saved['result'])
  self.f.clock.now+=601;done=self.scheduler.scan_one(self.f.agent,self.f.scope)
  self.assertEqual((done['state'],done['attempts']),('succeeded',2));self.assertEqual(len(self.jobs()),1);self.assertEqual(self.h.h.calls,[])
