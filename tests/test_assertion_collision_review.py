"""Key-qualified collision groups never infer permission or merge ownership."""
import json,unittest
from unittest.mock import patch
from seraph_platform import PlatformError
from seraph_platform.entity_merge_commands import EntityMergeCommands
import test_entity_merge_core as fixtures


class CollisionReviewTests(unittest.TestCase):
 def setUp(self):
  self.h=fixtures.CoreMergeTests();self.h.setUp();self.addCleanup(self.h.doCleanups);self.f=self.h.f;self.api=EntityMergeCommands(self.f.store)
 def add(self,**fields):
  body=dict(text='SYNTHETIC_PRIVATE_COLLISION_TEXT',subject_id=self.h.ids[1],predicate='state',object_value={'type':'string','value':'ready'});body.update(fields)
  return self.f.store.create_assertion(self.f.admin,self.f.scope,body=body,source_id=self.h.proof['source_id'],source_revision=1,operation_id='collision-'+str(self.f.store.db.total_changes))['assertion_id']
 def preview(self,session=None):
  return self.api.preview(session or self.f.admin,self.f.scope,source_entity_id=self.h.ids[0],target_entity_id=self.h.ids[1],expected_source_revision=1,expected_target_revision=1)
 def test_current_structured_match_has_exact_existing_owner_but_no_authority(self):
  other=self.add();before=list(self.f.store.db.iterdump());value=self.preview();review=value['collision_resolution_review'];self.assertTrue(review['complete']);self.assertEqual(review['group_count'],1);group=review['groups'][0];self.assertEqual(group['existing_registered_key_owner'],other);self.assertEqual({r['assertion_id'] for r in group['owners']},{self.h.claim['assertion_id'],other});self.assertTrue(group['current_structured_identity_matches']);self.assertEqual(group['state'],'requires_native_coalescence');self.assertFalse(review['automatic_resolution_authorized']);self.assertFalse(review['text_equivalence_proven']);self.assertFalse(value['execution_available']);self.assertEqual(before,list(self.f.store.db.iterdump()));self.assertNotIn('SYNTHETIC_PRIVATE_COLLISION_TEXT',json.dumps(review))
 def test_historical_owner_is_not_current_equivalence(self):
  other=self.add();record=self.f.store.get_assertion(self.f.admin,self.f.scope,other);body=dict(record['body'],object_value={'type':'string','value':'changed'})
  self.f.store.revise_assertion(self.f.admin,self.f.scope,other,body=body,source_id=self.h.proof['source_id'],source_revision=1,expected_revision=1,reason='Synthetic later real-world state',operation_id='collision-current-change')
  group=self.preview()['collision_resolution_review']['groups'][0];self.assertFalse(group['current_structured_identity_matches']);self.assertIn('CURRENT_KEY_DIFFERS_FROM_COLLIDING_HISTORY',group['reason_codes']);self.assertEqual(group['state'],'requires_independent_reconciliation')
 def test_same_reserved_key_with_different_kind_is_not_equivalent(self):
  self.add(kind='hypothesis');group=self.preview()['collision_resolution_review']['groups'][0];self.assertFalse(group['current_structured_identity_matches']);self.assertIn('CURRENT_KIND_OR_TIME_DIFFERS',group['reason_codes'])
 def test_same_reserved_key_with_different_time_is_not_equivalent(self):
  self.add(valid_from='2026-01-01T00:00:00Z');group=self.preview()['collision_resolution_review']['groups'][0];self.assertFalse(group['current_structured_identity_matches']);self.assertIn('CURRENT_KIND_OR_TIME_DIFFERS',group['reason_codes'])
 def test_storage_change_invalidates_review_without_changing_collision_pairs(self):
  other=self.add();old=self.preview();self.f.store.create_assertion(self.f.admin,self.f.scope,body=self.f.store.get_assertion(self.f.admin,self.f.scope,other)['body'],source_id=self.h.evidence['source_id'],source_revision=1,operation_id='collision-more-evidence');new=self.preview();self.assertEqual(old['identity_collisions'],new['identity_collisions']);self.assertNotEqual(old['collision_resolution_review']['input_digest'],new['collision_resolution_review']['input_digest']);self.assertNotEqual(old['plan_digest'],new['plan_digest'])
 def test_no_collision_keeps_original_plan_shape(self):self.assertNotIn('collision_resolution_review',self.preview())
 def test_nonadmin_cannot_observe_known_collision(self):
  self.add()
  with self.assertRaises(PlatformError):self.preview(self.f.agent)

 def test_overlapping_historical_keys_are_separate_groups_not_a_transitive_union(self):
  first=self.h.claim['assertion_id'];ready=self.add();record=self.f.store.get_assertion(self.f.admin,self.f.scope,first)
  self.f.store.revise_assertion(self.f.admin,self.f.scope,first,body=dict(record['body'],object_value={'type':'string','value':'other'}),source_id=self.h.evidence['source_id'],source_revision=1,expected_revision=1,reason='Synthetic changed observation',operation_id='overlap-current-change');other=self.add(object_value={'type':'string','value':'other'})
  groups=self.preview()['collision_resolution_review']['groups'];self.assertEqual(len(groups),2);self.assertEqual({frozenset(r['assertion_id'] for r in g['owners']) for g in groups},{frozenset([first,ready]),frozenset([first,other])})
  for group in groups:self.assertIn('OWNER_PARTICIPATES_IN_MULTIPLE_COLLISION_KEYS',group['reason_codes']);self.assertEqual(group['state'],'requires_independent_reconciliation');self.assertEqual(len(group['related_group_key_digests']),1)
 def test_incomplete_storage_budget_is_unknown_not_an_empty_group(self):
  self.add()
  with patch('seraph_platform.assertion_collision_review.checkpoint',side_effect=PlatformError('MERGE_PREVIEW_LIMIT','Synthetic bounded storage refusal')):value=self.preview()
  review=value['collision_resolution_review'];self.assertFalse(review['complete']);self.assertIsNone(review['group_count']);self.assertIsNone(review['input_digest']);self.assertEqual(review['groups'],[]);self.assertFalse(value['execution_available']);self.assertIn('ASSERTION_IDENTITY_COLLISION',value['blockers'])
 def test_fixed_current_meaning_requires_review_even_with_matching_structure(self):
  from seraph_platform.assertion_interpretation import AssertionInterpretation
  from seraph_platform.core import digest
  aid=self.add();body=self.f.store.get_assertion(self.f.admin,self.f.scope,aid)['body']
  with self.f.store.transaction():AssertionInterpretation(self.f.store)._capture_in_transaction(self.f.admin,self.f.scope,assertion_id=aid,assertion_revision=1,expected_body_fingerprint=digest(body),basis_digest='synthetic-collision-pin',operation_id='collision-pin')
  group=self.preview()['collision_resolution_review']['groups'][0];self.assertIn('FIXED_ENDPOINT_REVIEW_REQUIRED',group['reason_codes']);self.assertEqual(group['state'],'requires_independent_reconciliation')
 def test_complete_alias_component_contributes_an_additional_owner(self):
  from seraph_platform.entity_redirects import EntityRedirects
  alias=self.f.store.create_entity(self.f.admin,self.f.scope,namespace='collision',external_key='alias',type_key='host',name='Synthetic alias',operation_id='collision-alias')['entity_id'];extra=self.add(subject_id=alias);other=self.add()
  with self.f.store.transaction():EntityRedirects(self.f.store)._append_in_transaction(self.f.admin,self.f.scope,source_id=alias,target_id=self.h.ids[0],state='active',expected_redirect_revision=0,expected_source_revision=1,expected_target_revision=1,reason='Synthetic earlier identity',operation_id='collision-alias-link')
  review=self.preview()['collision_resolution_review'];self.assertTrue(review['complete']);self.assertEqual({r['assertion_id'] for r in review['groups'][0]['owners']},{extra,other,self.h.claim['assertion_id']})
 def test_forged_plan_digest_and_writer_context_cannot_produce_a_review(self):
  from seraph_platform.assertion_collision_review import review
  self.add();raw=self.h.preview()
  with self.f.store.transaction(read_only=True),self.assertRaises(PlatformError) as caught:review(self.f.store,self.f.admin,self.f.scope,dict(raw,plan_digest='0'*64))
  self.assertEqual(caught.exception.code,'REVISION_CONFLICT')
  with self.f.store.transaction(),self.assertRaises(PlatformError) as caught:review(self.f.store,self.f.admin,self.f.scope,raw)
  self.assertEqual(caught.exception.code,'MERGE_PREVIEW_CONTEXT')

 def test_three_real_mcp_protocols_return_same_read_only_collision_review(self):
  import hashlib,secrets,threading,http.client
  from seraph_platform.service import ToolService,Credential,local_server
  self.add();token=secrets.token_urlsafe(32);credential=Credential(hashlib.sha256(token.encode()).hexdigest(),self.f.admin.principal_id,frozenset({self.f.scope}),self.f.store.clock()+60,permissions=frozenset({'read','admin'}));server=local_server(ToolService(self.f.store,[credential]));thread=threading.Thread(target=server.serve_forever,kwargs={'poll_interval':.01},daemon=True);thread.start();before=list(self.f.store.db.iterdump());values=[]
  try:
   for version in ['2025-11-25','2025-06-18','2025-03-26']:
    connection=http.client.HTTPConnection('127.0.0.1',server.server_port,timeout=5)
    try:
     arguments=dict(scope_id=self.f.scope,source_entity_id=self.h.ids[0],target_entity_id=self.h.ids[1],expected_source_revision=1,expected_target_revision=1);packet=dict(jsonrpc='2.0',id='collision-review',method='tools/call',params=dict(name='entity_merge_preview',arguments=arguments))
     connection.request('POST','/mcp',json.dumps(packet),{'Authorization':'Bearer '+token,'Content-Type':'application/json','Accept':'application/json, text/event-stream','MCP-Protocol-Version':version});response=connection.getresponse();self.assertEqual(response.status,200);value=json.loads(response.read())['result'];self.assertFalse(value['isError']);values.append(json.loads(value['content'][0]['text']))
    finally:connection.close()
   self.assertEqual(values,[values[0]]*3);self.assertTrue(values[0]['collision_resolution_review']['complete']);self.assertFalse(values[0]['execution_available']);self.assertEqual(before,list(self.f.store.db.iterdump()))
  finally:server.shutdown();thread.join(5);server.server_close()

 def test_protected_current_record_does_not_expose_body_digests_or_evidence_counts(self):
  other=self.add();native=self.f.store.get_assertion
  def suppressed(session,scope,aid,*args,**kwargs):
   value=native(session,scope,aid,*args,**kwargs)
   if aid==other:value=dict(value,body={'kind':'fact','text':'[来源已停止使用]'},content_suppressed=True)
   return value
  with patch.object(self.f.store,'get_assertion',suppressed):group=self.preview()['collision_resolution_review']['groups'][0]
  row=next(v for v in group['owners'] if v['assertion_id']==other);self.assertTrue(row['protected']);self.assertIsNone(row['projected_body_digest']);self.assertIsNone(row['kind_time_digest']);self.assertIsNone(row['evidence_count']);self.assertIn('CURRENT_RECORD_PROTECTED',group['reason_codes']);self.assertEqual(group['state'],'requires_independent_reconciliation')
