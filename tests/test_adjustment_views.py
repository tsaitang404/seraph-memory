"""Read-only historical proposals remain data and respect exact source stops."""
import json,unittest
import test_adjustment_tasks as fixtures
from seraph_platform import PlatformError
from seraph_platform.adjustment_views import AdjustmentViews
from seraph_platform.adjustment_tasks import KIND
from seraph_platform.tool_outputs import validate

class AdjustmentViewTests(unittest.TestCase):
 def setUp(self):
  self.h=fixtures.AdjustmentTaskTests();self.h.setUp();self.addCleanup(self.h.doCleanups);self.f=self.h.f;self.views=AdjustmentViews(self.f.store)
 def complete(self,**kw):
  job=self.h.enqueue(**kw);done=self.h.process();self.assertEqual(done['state'],'succeeded');return job['id']
 def get(self,key):return self.views.get(self.f.agent,self.f.scope,key)
 def stop(self,source_id):
  from seraph_platform.forgetting_requests import ForgettingRequests
  from seraph_platform.forgetting_stop import ForgettingStop
  f=self.f;requests=ForgettingRequests(f.store);review=requests.plans.preview(f.admin,f.scope,source_id=source_id)
  record=requests.record(f.admin,f.scope,review=review,reason='Synthetic stop intent',operation_id='view-stop-record',confirm_record_only=True)
  return ForgettingStop(requests).apply(f.admin,f.scope,request_id=record['receipt']['request_id'],expected_revision=1,review=review,reason='Synthetic source stop',operation_id='view-stop-apply',confirm_local_stop=True)
 def test_available_plan_and_metadata_are_read_only_without_work_permission(self):
  key=self.complete();f=self.f;f.store.set_grants(f.admin,f.agent.principal_id,f.scope,['read']);before=list(f.store.db.iterdump());calls=len(self.h.h.calls)
  value=self.get(key);validate('adjustment_task_get',value,arguments=dict(scope_id=f.scope,job_id=key))
  self.assertEqual(value['plan_state'],'available');self.assertEqual(value['current_inputs']['state'],'current');self.assertFalse(value['automatic_write_authorized']);self.assertFalse(value['plan']['knowledge_changed'])
  listing=self.views.list(f.agent,f.scope);validate('adjustment_task_list',listing,arguments=dict(scope_id=f.scope));self.assertEqual(listing['items'][0]['id'],key)
  self.assertNotIn('completion_digest',str(listing));self.assertNotIn('A host runs a service.',str(listing));self.assertNotIn('confidence_hint',str(listing));self.assertNotIn('manifest',str(value));self.assertNotIn('instructions',str(value))
  self.assertEqual(list(f.store.db.iterdump()),before);self.assertEqual(len(self.h.h.calls),calls)
 def test_stale_target_keeps_readable_original_plan_without_current_authorization(self):
  key=self.complete();f=self.f;original=self.get(key)['plan']
  f.store.revise_entity(f.admin,f.scope,self.h.h.entity,name='Changed entity',description='A new human description',expected_revision=1,reason='Synthetic edit',operation_id='view-entity-change')
  value=self.get(key);self.assertEqual(value['current_inputs']['state'],'stale');self.assertEqual(value['plan_state'],'available');self.assertEqual(value['plan'],original);self.assertFalse(value['automatic_write_authorized'])
 def test_direct_source_stop_suppresses_plan_but_keeps_original_storage(self):
  key=self.complete();f=self.f;saved=self.h.api.get(f.admin,f.scope,key)['result'];self.stop(self.h.h.source['source_id']);before=list(f.store.db.iterdump())
  value=self.get(key);self.assertEqual(value['plan_state'],'suppressed');self.assertEqual(value['detail_reason'],'SOURCE_STOPPED');self.assertIsNone(value['plan_digest']);self.assertNotIn('completion_digest',value['task']);self.assertIsNone(value['plan']);self.assertEqual(value['evidence'],[])
  self.assertNotIn('A host runs a service.',str(value));self.assertEqual(self.h.api.get(f.admin,f.scope,key)['result'],saved);self.assertEqual(list(f.store.db.iterdump()),before)
 def test_stopped_ancestry_is_checked_using_native_source_version_dependencies(self):
  from seraph_platform.trust import EvidenceTrust
  f=self.f;parent=self.h.h.source;child=f.store.record_source(f.admin,f.scope,system='fixture-copy',external_id='derived-view',content='A host runs a service.',operation_id='view-derived-source')
  EvidenceTrust(f.store).source_attest(f.admin,f.scope,child['source_id'],source_revision=1,expected_attestation_revision=0,status='verified',origin_family='fixture',origin_ref='derived',parents=[dict(source_id=parent['source_id'],source_revision=1)],reason='Synthetic ancestry',operation_id='view-derived-proof')
  key=self.complete(evidence_spans=[dict(source_id=child['source_id'],source_revision=1,start=0,end=21)]);self.stop(parent['source_id'])
  value=self.get(key);self.assertEqual(value['plan_state'],'suppressed');self.assertIsNone(value['plan'])
 def test_later_unblocked_source_version_is_not_hidden_by_old_version_stop(self):
  f=self.f;source=self.h.h.source;self.stop(source['source_id'])
  fresh=f.store.record_source(f.admin,f.scope,system='fixture',external_id='one',content='A fresh observation.',expected_revision=1,operation_id='view-fresh-source')
  key=self.complete(evidence_spans=[dict(source_id=fresh['source_id'],source_revision=2,start=0,end=20)])
  self.assertEqual(self.get(key)['plan_state'],'available')
 def test_pagination_target_and_state_filters_never_return_proposal_bodies(self):
  first=self.complete();f=self.f
  f.store.revise_entity(f.admin,f.scope,self.h.h.entity,name='New input',description='',expected_revision=1,reason='Synthetic next task',operation_id='view-next-input');second=self.h.enqueue()['id']
  page=self.views.list(f.agent,f.scope,limit=1);self.assertTrue(page['has_more']);tail=self.views.list(f.agent,f.scope,after=page['next_after'],limit=1)
  self.assertEqual({page['items'][0]['id'],tail['items'][0]['id']},{first,second});self.assertFalse(tail['has_more'])
  filtered=self.views.list(f.agent,f.scope,state='succeeded',target_kind='entity',target_id=self.h.h.entity);self.assertEqual([r['id'] for r in filtered['items']],[first]);self.assertNotIn('proposal',filtered['items'][0]);self.assertFalse(filtered['current_inputs_checked'])
 def test_queued_and_legacy_records_are_distinct_from_missing_or_approved(self):
  queued=self.h.enqueue();self.assertEqual(self.get(queued['id'])['plan_state'],'not_saved')
  legacy=self.h.api.queue.enqueue(self.f.agent,self.f.scope,kind=KIND,dedupe_key='view-legacy',payload={'schema':'seraph.adjustment-task/1'},input_versions=[])
  view=self.get(legacy['id']);self.assertEqual(view['plan_state'],'unsupported');self.assertEqual(view['task']['format'],'seraph.adjustment-task/1');self.assertFalse(view['automatic_write_authorized'])
  with self.assertRaises(PlatformError):self.get('missing-task')
 def test_cross_scope_and_invalid_filters_are_rejected(self):
  key=self.complete();f=self.f
  with self.assertRaises(PlatformError):self.views.get(f.agent,f.private,key)
  with self.assertRaises(PlatformError):self.views.list(f.agent,f.scope,target_kind='entity')
  with self.assertRaises(PlatformError):self.views.list(f.agent,f.scope,limit=101)
 def test_oversized_unbound_payload_is_reported_as_unavailable_without_echo(self):
  job=self.h.api.queue.enqueue(self.f.agent,self.f.scope,kind=KIND,dedupe_key='view-budget',payload={'schema':'unsupported','private':'x'*270000},input_versions=[])
  value=self.get(job['id']);self.assertEqual(value['plan_state'],'unavailable');self.assertEqual(value['detail_reason'],'RECORD_BUDGET');self.assertNotIn('x'*100,str(value));self.assertFalse(value['automatic_write_authorized'])
 def test_corrupt_result_read_is_not_returned_or_written_back(self):
  key=self.complete();f=self.f;native=f.store.db;before=list(native.iterdump())
  class Cursor:
   def __init__(self,cur):self.cur=cur
   def fetchone(self):
    row=dict(self.cur.fetchone());plan=json.loads(row['result_json']);plan['proposal']['changes'][0]['reason']='Tampered report';row['result_json']=json.dumps(plan);return row
  class ReadInjection:
   def __getattr__(self,name):return getattr(native,name)
   def execute(self,sql,*args,**kwargs):
    cur=native.execute(sql,*args,**kwargs)
    return Cursor(cur) if 'AS budget_exceeded FROM jobs WHERE' in sql else cur
  f.store.db=ReadInjection()
  try:value=self.get(key)
  finally:f.store.db=native
  self.assertEqual(value['plan_state'],'unavailable');self.assertEqual(value['detail_reason'],'PLAN_INTEGRITY');self.assertIsNone(value['plan']);self.assertEqual(list(native.iterdump()),before)

 def test_corrupt_and_oversized_payloads_do_not_block_lists_or_target_filter(self):
  good=self.complete();f=self.f
  broken=self.h.api.queue.enqueue(f.agent,f.scope,kind=KIND,dedupe_key='view-malformed-history',payload={'schema':'unsupported'},input_versions=[])
  huge=self.h.api.queue.enqueue(f.agent,f.scope,kind=KIND,dedupe_key='view-large-history',payload={'schema':'unsupported','private':'x'*270000,'targets':[{'kind':'entity','id':self.h.h.entity}]},input_versions=[])
  f.store.db.execute('UPDATE jobs SET payload_json=? WHERE id=?',('{broken',broken['id']))
  before=list(f.store.db.iterdump());calls=len(self.h.h.calls)
  page=self.views.list(f.agent,f.scope)
  self.assertEqual({x['id'] for x in page['items']},{good,broken['id'],huge['id']})
  for item in page['items']:
   if item['id']!=good:self.assertIsNone(item['format'])
  filtered=self.views.list(f.agent,f.scope,target_kind='entity',target_id=self.h.h.entity)
  self.assertEqual([x['id'] for x in filtered['items']],[good])
  value=self.get(broken['id']);self.assertEqual(value['plan_state'],'unavailable');self.assertIsNone(value['plan'])
  self.assertEqual(list(f.store.db.iterdump()),before);self.assertEqual(len(self.h.h.calls),calls)
