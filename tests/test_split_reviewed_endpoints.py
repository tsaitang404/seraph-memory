"""Explicit fixed-source decisions bind native split candidates and compensation."""
import unittest
from unittest.mock import patch
from seraph_platform import PlatformError
from seraph_platform.core import digest,encode
from seraph_platform.trust import EvidenceTrust
from seraph_platform.interpretation_decision import inspect
import test_split_fixed_counterpart as fixtures

class ReviewedSplitEndpointTests(unittest.TestCase):
 def setUp(self):
  self.h=h=fixtures.SplitFixedCounterpartTests();self.addCleanup(h.doCleanups);h.setUp()
  self.store=h.store;self.f=h.f;self.refs=[];self.serial=0
  row=self.store.get_assertion(self.f.admin,self.f.scope,h.aid)
  with self.store.transaction():h.meanings._capture_in_transaction(self.f.admin,self.f.scope,assertion_id=h.aid,assertion_revision=2,expected_body_fingerprint=digest(row['body']),basis_digest='synthetic-reviewed-split',operation_id='reviewed-split-capture')
 def source(self,document):
  self.serial+=1;name='reviewed-split:'+str(self.serial)
  row=self.store.record_source(self.f.admin,self.f.scope,system='manual.split',external_id=name,content=encode(document),operation_id=name)
  EvidenceTrust(self.store).source_attest(self.f.admin,self.f.scope,row['source_id'],source_revision=1,expected_attestation_revision=0,status='verified',origin_family='manual',origin_ref='synthetic://'+name,reason='Synthetic independently checked decision',operation_id=name+':attest')
  return row['source_id']
 def args(self):return {**self.h.args(),'endpoint_reviews':self.refs}
 def preview(self):return self.h.api.preview(self.f.admin,self.f.scope,**self.args())
 def prepare(self):
  self.h.reviews=[];self.refs=[]
  for r in self.preview()['fixed_endpoint_reviews']['items']:
   sid=self.source(r['review_template']);self.refs.append(dict(assertion_id=r['assertion_id'],assertion_revision=r['assertion_revision'],source_id=sid,source_revision=1,fields=r['fields']))
  for t in self.preview()['target_support_reviews']['review_templates']:
   sid=self.source(t);self.h.reviews.append(dict(assertion_id=t['assertion_id'],decision_source_id=sid,decision_source_revision=1))
  self.h.h.drain();return self.preview()
 def apply(self,plan,**kw):
  args=dict(**self.args(),plan_digest=plan['plan_digest'],reason='Synthetic reviewed fixed endpoint split',operation_id='reviewed-public-split',confirm_split=True);args.update(kw)
  return self.h.api.apply(self.f.admin,self.f.scope,**args)
 def undo_plan(self):return self.h.api.compensation_preview(self.f.admin,self.f.scope,original_operation_id='reviewed-public-split')
 def undo(self,plan):return self.h.api.compensate(self.f.admin,self.f.scope,original_operation_id='reviewed-public-split',plan_digest=plan['plan_digest'],reason='Synthetic reviewed split undo',operation_id='reviewed-public-undo',confirm_compensation=True)
 def snapshot(self):
  return {table:[tuple(r) for r in self.store.db.execute('SELECT * FROM '+table)] for table in ('assertions','assertion_revisions','assertion_interpretations','assertion_keys','operations','outbox','acceptances','review_heads','review_revisions','jobs','evidence_contributions')}
 def test_public_reviewed_split_binding_exact_replay_history_and_compensation(self):
  old=self.h.meaning(2);plan=self.prepare();self.assertTrue(plan['execution_available'],plan['blockers'])
  applied=self.apply(plan);self.assertEqual(applied,self.apply(plan));self.assertEqual(self.h.api.get(self.f.admin,self.f.scope,operation_id='reviewed-public-split')['record'],applied)
  current=self.h.meaning(3);self.assertFalse(current['endpoints']['subject_id']['pinned']);self.assertEqual(current['endpoints']['subject_id']['interpreted_entity_id'],self.h.h.h.ids[1])
  self.assertTrue(inspect(self.store,self.f.admin,self.f.scope,self.h.aid,3)['native_binding_verified']);self.assertEqual(self.h.meaning(2),old)
  self.h.h.drain();undo=self.undo_plan();self.assertTrue(undo['execution_available'],undo['blockers']);result=self.undo(undo);self.assertEqual(result,self.undo(undo))
  self.assertEqual(self.h.meaning(4)['endpoints'],old['endpoints']);self.assertEqual(self.store.db.execute('SELECT accepted_revision FROM acceptances WHERE assertion_id=?',(self.h.aid,)).fetchone()[0],2)
  self.assertFalse(self.store.db.execute('PRAGMA foreign_key_check').fetchall())
 def test_missing_endpoint_reference_cannot_be_replaced_by_ordinary_split_support(self):
  plan=self.prepare();self.refs=[]
  with self.assertRaises(PlatformError):self.preview()
  before=self.snapshot()
  with self.assertRaises(PlatformError):self.apply(plan)
  self.assertEqual(before,self.snapshot())
 def test_revoked_endpoint_decision_prevents_old_plan_writes(self):
  plan=self.prepare();sid=self.refs[0]['source_id']
  EvidenceTrust(self.store).source_attest(self.f.admin,self.f.scope,sid,source_revision=1,expected_attestation_revision=1,status='retracted',origin_family='manual',origin_ref='synthetic://revoked',reason='Synthetic revoked endpoint decision',operation_id='revoke-reviewed-split')
  before=self.snapshot()
  with self.assertRaises(PlatformError) as error:self.apply(plan)
  self.assertEqual(error.exception.code,'INTERPRETATION_REVIEW_REQUIRED');self.assertEqual(before,self.snapshot())
 def test_wrong_fields_duplicate_and_unrelated_endpoint_refs_are_rejected(self):
  self.prepare();original=self.refs
  for refs,code in ((original+original,'INPUT_INVALID'),([{**original[0],'fields':['object_entity_id']}],'INTERPRETATION_REVIEW_REQUIRED'),([{**original[0],'assertion_id':self.h.h.h.claim['assertion_id']}],'INTERPRETATION_REVIEW_REQUIRED')):
   self.refs=refs
   with self.assertRaises(PlatformError) as error:self.preview()
   self.assertEqual(error.exception.code,code)
  self.refs=original
 def test_late_public_failure_rolls_back_review_bindings_and_all_children(self):
  plan=self.prepare();before=self.snapshot();native=self.store._event
  def event(*args,**kw):
   if args[1]=='entity_split_command':raise RuntimeError('Synthetic reviewed split event failure')
   return native(*args,**kw)
  with patch.object(self.store,'_event',side_effect=event),self.assertRaises(RuntimeError):self.apply(plan)
  self.assertEqual(before,self.snapshot())
 def test_endpoint_source_change_after_split_blocks_compensation(self):
  plan=self.prepare();self.apply(plan);self.h.h.drain();self.assertTrue(self.undo_plan()['execution_available'])
  sid=self.refs[0]['source_id'];EvidenceTrust(self.store).source_attest(self.f.admin,self.f.scope,sid,source_revision=1,expected_attestation_revision=1,status='retracted',origin_family='manual',origin_ref='synthetic://later-revoked',reason='Synthetic later decision withdrawal',operation_id='withdraw-split-decision')
  self.assertFalse(self.undo_plan()['execution_available'])
 def test_missing_native_endpoint_binding_receipt_is_not_a_valid_compensation_basis(self):
  plan=self.prepare();self.apply(plan);self.h.h.drain()
  binding=self.store.db.execute("SELECT operation_id FROM operations WHERE operation_id LIKE 'endpoint-review-binding:%'").fetchone()
  self.assertIsNotNone(binding)
  self.store.db.execute('DROP TRIGGER immutable_operations_update')
  self.store.db.execute("UPDATE operations SET result_json='{}' WHERE operation_id=?",(binding[0],))
  with self.assertRaises(PlatformError):self.h.api.get(self.f.admin,self.f.scope,operation_id='reviewed-public-split')
  with self.assertRaises(PlatformError):self.undo_plan()
 def test_admin_read_ceiling_can_verify_but_cannot_execute_fixed_split(self):
  self.prepare();from seraph_platform.core import request_authority
  with request_authority([self.f.scope],{'read','admin'}):
   before=self.snapshot();plan=self.preview();self.assertTrue(plan['execution_available']);self.assertEqual(before,self.snapshot())
   with self.assertRaises(PlatformError):self.apply(plan)
   self.assertEqual(before,self.snapshot())
 def test_verified_reattestation_invalidates_an_earlier_fixed_split_plan(self):
  plan=self.prepare();sid=self.refs[0]['source_id']
  EvidenceTrust(self.store).source_attest(self.f.admin,self.f.scope,sid,source_revision=1,expected_attestation_revision=1,status='verified',origin_family='manual',origin_ref='synthetic://review-renewed',reason='Synthetic refreshed review',operation_id='renew-split-review')
  self.h.h.drain();before=self.snapshot()
  with self.assertRaises(PlatformError):self.apply(plan)
  self.assertEqual(before,self.snapshot())
 def test_collision_blocks_even_a_complete_fixed_endpoint_review(self):
  self.prepare();row=self.store.get_assertion(self.f.admin,self.f.scope,self.h.aid)
  self.store.create_assertion(self.f.admin,self.f.scope,body={**row['body'],'subject_id':self.h.h.h.ids[1]},source_id=self.h.ref['source_id'],source_revision=1,operation_id='reviewed-split-key-owner')
  plan=self.preview();self.assertFalse(plan['execution_available']);self.assertIn('SPLIT_ASSERTION_IDENTITY_COLLISION',plan['blockers'])
  before=self.snapshot()
  with self.assertRaises(PlatformError):self.apply(plan)
  self.assertEqual(before,self.snapshot())
 def test_real_http_mcp_fixed_endpoint_refs_reach_native_binding_and_history(self):
  import hashlib,http.client,json,secrets,threading
  from seraph_platform.service import ToolService,Credential,local_server
  self.prepare();token=secrets.token_urlsafe(32)
  credential=Credential(hashlib.sha256(token.encode()).hexdigest(),self.f.admin.principal_id,frozenset({self.f.scope}),self.store.clock()+60,permissions=frozenset({'admin','read','write','accept'}))
  service=ToolService(self.store,[credential]);descriptors={r['name']:r['inputSchema'] for r in service.descriptors()}
  for name in ('entity_split_preview','entity_split_apply'):
   schema=descriptors[name]['properties']['endpoint_reviews'];self.assertEqual(schema['maxItems'],1000);self.assertFalse(schema['items']['additionalProperties'])
  server=local_server(service);thread=threading.Thread(target=server.serve_forever,kwargs={'poll_interval':.01},daemon=True);thread.start()
  def call(name,arguments):
   connection=http.client.HTTPConnection('127.0.0.1',server.server_port,timeout=10)
   try:
    connection.request('POST','/mcp',body=json.dumps(dict(jsonrpc='2.0',id=1,method='tools/call',params=dict(name=name,arguments=dict(scope_id=self.f.scope,**arguments)))),headers={'Authorization':'Bearer '+token,'Content-Type':'application/json','Accept':'application/json, text/event-stream'})
    response=connection.getresponse();self.assertEqual(response.status,200);value=json.loads(response.read())['result'];self.assertFalse(value.get('isError'),value);return json.loads(value['content'][0]['text'])
   finally:connection.close()
  try:
   plan=call('entity_split_preview',self.args());self.assertTrue(plan['execution_available'])
   args=dict(**self.args(),plan_digest=plan['plan_digest'],reason='Synthetic HTTP fixed split',operation_id='http-reviewed-split',confirm_split=True)
   result=call('entity_split_apply',args);self.assertEqual(result,call('entity_split_apply',args));self.assertEqual(call('entity_split_get',dict(operation_id='http-reviewed-split'))['record'],result)
   self.assertEqual(result['request']['endpoint_reviews'],self.refs);self.assertTrue(inspect(self.store,self.f.admin,self.f.scope,self.h.aid,3)['native_binding_verified'])
   self.h.h.drain();undo=call('entity_split_compensation_preview',dict(original_operation_id='http-reviewed-split'));self.assertTrue(undo['execution_available'])
   result=call('entity_split_compensate',dict(original_operation_id='http-reviewed-split',plan_digest=undo['plan_digest'],reason='Synthetic HTTP restore',operation_id='http-reviewed-undo',confirm_compensation=True));self.assertTrue(result['compensation_applied'])
  finally:server.shutdown();thread.join();server.server_close()
 def test_withdrawn_endpoint_review_stops_l2_l3_recall_even_after_manual_acceptance(self):
  from seraph_platform.review import KnowledgeReview
  from seraph_platform.retrieval import Retrieval
  plan=self.prepare();self.apply(plan);review=KnowledgeReview(self.store);record=self.store.get_assertion(self.f.admin,self.f.scope,self.h.aid)
  review.assess(self.f.admin,self.f.scope,self.h.aid,assertion_revision=3,expected_review_revision=review.get(self.f.admin,self.f.scope,self.h.aid)['review_revision'],status='verified',confidence=.99,evidence=record['evidence'],reason='Synthetic later human check',operation_id='reviewed-split-manual-check')
  acceptance=self.store.db.execute('SELECT revision FROM acceptances WHERE assertion_id=?',(self.h.aid,)).fetchone()[0]
  self.store.accept(self.f.admin,self.f.scope,self.h.aid,assertion_revision=3,expected_assertion_revision=3,expected_acceptance_revision=acceptance,reason='Synthetic later human acceptance',operation_id='reviewed-split-manual-accept')
  api=Retrieval(self.store)
  for layer in ('L2','L3'):self.assertIn(self.h.aid,[r['assertion_id'] for r in api.search(self.f.admin,self.f.scope,query='counterpart',layer=layer)['items']])
  EvidenceTrust(self.store).source_attest(self.f.admin,self.f.scope,self.refs[0]['source_id'],source_revision=1,expected_attestation_revision=1,status='disputed',origin_family='manual',origin_ref='synthetic://withdraw-after-accept',reason='Synthetic later withdrawal',operation_id='reviewed-split-withdraw-after-accept')
  before=self.store.db.total_changes
  for layer in ('L2','L3'):self.assertNotIn(self.h.aid,[r['assertion_id'] for r in api.search(self.f.admin,self.f.scope,query='counterpart',layer=layer)['items']])
  self.assertEqual(before,self.store.db.total_changes);self.assertEqual(review.get(self.f.admin,self.f.scope,self.h.aid)['confidence'],.99)
  self.assertEqual(self.store.db.execute('SELECT accepted_revision FROM acceptances WHERE assertion_id=?',(self.h.aid,)).fetchone()[0],3)

 def test_two_changed_fixed_assertions_require_distinct_exact_reviews(self):
  aid=self.h.h.h.claim['assertion_id'];row=self.store.get_assertion(self.f.admin,self.f.scope,aid)
  with self.store.transaction():self.h.meanings._capture_in_transaction(self.f.admin,self.f.scope,assertion_id=aid,assertion_revision=1,expected_body_fingerprint=digest(row['body']),basis_digest='synthetic-second-fixed-source',operation_id='reviewed-split-second-fixed')
  plan=self.prepare();self.assertEqual(len(self.refs),2);self.assertTrue(plan['execution_available'])
  refs=self.refs;self.refs=refs[:1];before=self.snapshot()
  with self.assertRaises(PlatformError):self.apply(plan)
  self.assertEqual(before,self.snapshot());self.refs=refs
  result=self.apply(plan);self.assertEqual(result['assertions_revised'],2)
  for ref in refs:self.assertTrue(inspect(self.store,self.f.admin,self.f.scope,ref['assertion_id'],ref['assertion_revision']+1)['native_binding_verified'])
