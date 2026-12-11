"""Direct mixed adjustment MCP calls preserve exact previews and native retries."""
import copy,unittest,json,http.client
from dataclasses import replace
import test_mcp_adjustment_knowledge as fixtures
from seraph_platform import PlatformError
from seraph_platform.tool_outputs import validate
from seraph_platform.review import KnowledgeReview


class MixedAdjustmentWireTests(unittest.TestCase):
 def setUp(self):
  self.h=fixtures.KnowledgeCandidateWireTests();self.h.prepare_options=dict(entity_patch=dict(description='This host runs a service.',add_tags=['production'],add_aliases=['Display host']),entity_meaning='equivalent',**getattr(self,'options',{}));self.h.setUp();self.addCleanup(self.h.doCleanups);self.f=self.h.f;self.wire=self.h.h
 def preview(self):return self.wire.rpc('adjustment_knowledge_preview',dict(assessment_job_id=self.h.c.key))
 def args(self,p,operation='wire-mixed-adjustment'):return dict(assessment_job_id=self.h.c.key,expected_digest=p['input_digest'],operation_id=operation)
 def packet(self,name,args):
  connection=http.client.HTTPConnection('127.0.0.1',self.wire.server.server_port,timeout=10)
  try:
   payload=dict(jsonrpc='2.0',id='mixed-fault',method='tools/call',params=dict(name=name,arguments=dict(scope_id=self.f.scope,**args)))
   connection.request('POST','/mcp',json.dumps(payload),{'Authorization':'Bearer '+self.wire.token,'Content-Type':'application/json','Accept':'application/json, text/event-stream','MCP-Protocol-Version':'2025-11-25'})
   response=connection.getresponse();return response.status,json.loads(response.read())
  finally:connection.close()
 def case(self,**options):
  c=MixedAdjustmentWireTests();c.options=options;c.setUp();self.addCleanup(c.doCleanups);return c

 def test_three_protocols_preview_actual_atomic_commit_and_exact_retry(self):
  before=self.wire.snapshot();packets=[self.wire.rpc('adjustment_knowledge_preview',dict(assessment_job_id=self.h.c.key),version=v) for v in ('2025-11-25','2025-06-18','2025-03-26')];self.assertEqual(packets,[packets[0]]*3);self.assertEqual(before,self.wire.snapshot());p=packets[0]
  self.assertEqual(p['schema'],'seraph.adjustment-mixed-preparation/1');self.assertEqual(p['state'],'ready');self.assertFalse(p['automatic_write_authorized']);self.assertFalse(p['knowledge_changed']);self.assertNotIn('Display host',str(p))
  result=self.wire.rpc('adjustment_knowledge_apply',self.args(p));self.assertEqual(result['schema'],'seraph.adjustment-mixed-result/1');self.assertEqual(result['state'],'completed');self.assertTrue(result['entity_revisions_changed']);self.assertTrue(result['labels_changed']);self.assertTrue(result['aliases_changed']);self.assertTrue(result['candidate_revisions_created']);self.assertFalse(result['acceptance_changed']);self.assertFalse(result['confidence_transferred']);self.assertIsNone(result['candidate_items'][0]['confidence']);self.assertEqual(len(result['entity_items']),1)
  before=self.wire.snapshot();self.assertEqual(self.wire.rpc('adjustment_knowledge_apply',self.args(p),version='2025-03-26'),result);self.assertEqual(before,self.wire.snapshot());self.assertEqual(self.h.c.transport.calls,2)

 def test_old_held_preview_digest_cannot_authorize_new_mixed_effects(self):
  old=self.wire.service.knowledge_adjustment.legacy.preview(self.f.agent,self.f.scope,assessment_job_id=self.h.c.key);self.assertEqual(old['state'],'held');before=self.wire.snapshot();packet=self.wire.raw('adjustment_knowledge_apply',self.args(old));self.assertTrue(packet['isError']);self.assertEqual(packet['content'][0]['text'],'REVISION_CONFLICT');self.assertEqual(before,self.wire.snapshot())
  current=self.preview();self.assertNotEqual(current['input_digest'],old['input_digest']);self.assertTrue(self.wire.rpc('adjustment_knowledge_apply',self.args(current))['candidate_revisions_created'])

 def test_legacy_completed_hold_replays_as_legacy_after_upgrade_and_input_change(self):
  legacy=self.wire.service.knowledge_adjustment.legacy;p=legacy.preview(self.f.agent,self.f.scope,assessment_job_id=self.h.c.key);args=self.args(p,'wire-original-legacy-hold');old=legacy.apply(self.f.agent,self.f.scope,**args);self.assertEqual(old['state'],'held')
  self.f.source(external_id='mixed-replay-later-source',content='Later original inventory',operation_id='mixed-replay-later-source');before=self.wire.snapshot();self.assertEqual(self.wire.rpc('adjustment_knowledge_apply',args),old);self.assertEqual(before,self.wire.snapshot());self.assertEqual(old['schema'],'seraph.adjustment-knowledge-result/1')

 def test_operation_id_cannot_be_reused_for_a_different_versioned_input(self):
  p=self.preview();self.wire.rpc('adjustment_knowledge_apply',self.args(p));before=self.wire.snapshot();packet=self.wire.raw('adjustment_knowledge_apply',dict(self.args(p),expected_digest='0'*64));self.assertTrue(packet['isError']);self.assertEqual(packet['content'][0]['text'],'OPERATION_REUSED');self.assertEqual(before,self.wire.snapshot())

 def test_bad_native_result_rolls_back_entity_sources_candidates_jobs_and_root_receipt(self):
  p=self.preview();name='adjustment_knowledge_apply';original,description=self.wire.service.tools[name]
  for mutate in (lambda v:v['entity_items'][0]['target'].update(id='wrong-target'),lambda v:v.update(entity_metadata_changed=False),lambda v:v.update(labels_changed=False),lambda v:v['candidate_items'][0].update(verification_job_id='wrong-verification'),lambda v:v.update(acceptance_changed=True)):
   before=self.wire.snapshot()
   def forged(*a,**kw):
    v=copy.deepcopy(original(*a,**kw));mutate(v);return v
   self.wire.service.tools[name]=(forged,description)
   try:
    packet=self.wire.raw(name,self.args(p));self.assertTrue(packet['isError']);self.assertEqual(packet['content'][0]['text'],'OUTPUT_CONTRACT_INVALID');self.assertEqual(before,self.wire.snapshot())
   finally:self.wire.service.tools[name]=(original,description)
  self.assertTrue(self.wire.rpc(name,self.args(p))['candidate_revisions_created'])

 def test_preview_forgery_cannot_claim_authority_or_hide_a_held_change(self):
  p=self.preview();args=dict(scope_id=self.f.scope,assessment_job_id=self.h.c.key)
  for mutate in (lambda v:v.update(scope_id=self.f.private),lambda v:v.update(automatic_write_authorized=True),lambda v:v.update(knowledge_changed=True),lambda v:v['items'][0].update(state='held',reason='MANUAL_LOCK'),lambda v:v['items'][0].update(change_index=19),lambda v:v['items'][0].update(reason='unknown-reason')):
   v=copy.deepcopy(p);mutate(v)
   with self.assertRaises(PlatformError):validate('adjustment_knowledge_preview',v,arguments=args)

 def test_held_mixed_preview_and_commit_never_apply_an_eligible_half(self):
  c=self.case(enabled=False);p=c.preview();self.assertEqual(p['schema'],'seraph.adjustment-mixed-preparation/1');self.assertEqual(p['state'],'held');entity=c.f.store.get_entity(c.f.agent,c.f.scope,c.h.c.h.entities[0]);result=c.wire.rpc('adjustment_knowledge_apply',c.args(p));self.assertEqual(result['state'],'held');self.assertEqual(result['entity_items'],[]);self.assertEqual(result['candidate_items'],[]);self.assertFalse(result['knowledge_changed']);self.assertEqual(c.f.store.get_entity(c.f.agent,c.f.scope,c.h.c.h.entities[0]),entity)

 def test_actual_native_candidate_failure_rolls_back_already_applied_metadata(self):
  from unittest.mock import patch
  p=self.preview();before=self.wire.snapshot();native=KnowledgeReview.feedback
  def fail_after(api,*a,**kw):native(api,*a,**kw);raise RuntimeError('Synthetic mixed candidate request failure')
  with patch.object(KnowledgeReview,'feedback',new=fail_after):status,packet=self.packet('adjustment_knowledge_apply',self.args(p))
  self.assertEqual(status,200);self.assertEqual(packet['error']['code'],-32603);self.assertEqual(packet['error']['message'],'Internal error');self.assertNotIn('Synthetic mixed candidate request failure',str(packet))
  self.assertEqual(before,self.wire.snapshot())

 def test_live_write_revocation_and_cross_scope_never_apply_either_half(self):
  p=self.preview();before=self.wire.snapshot();self.assertTrue(self.wire.raw('adjustment_knowledge_apply',dict(self.args(p),scope_id=self.f.private))['isError']);self.assertEqual(before,self.wire.snapshot());self.f.store.set_grants(self.f.admin,self.f.agent.principal_id,self.f.scope,['read','work']);before=self.wire.snapshot();self.assertTrue(self.wire.raw('adjustment_knowledge_apply',self.args(p))['isError']);self.assertEqual(before,self.wire.snapshot())

 def test_l3_entity_mutation_keeps_existing_accept_ceiling_and_old_acceptance(self):
  c=self.case(accepted=True);c.wire.service.credentials=tuple(replace(t,permissions=frozenset({'read','write','work'})) for t in c.wire.service.credentials);p=c.preview();before=c.wire.snapshot();self.assertIn('error',c.wire.raw('adjustment_knowledge_apply',c.args(p),expected_status=400));self.assertEqual(before,c.wire.snapshot())
  c.f.store.set_grants(c.f.admin,c.f.agent.principal_id,c.f.scope,['read','write','work','accept']);p=c.preview();before=c.wire.snapshot();self.assertIn('error',c.wire.raw('adjustment_knowledge_apply',c.args(p),expected_status=400));self.assertEqual(before,c.wire.snapshot())
  c.wire.service.credentials=tuple(replace(t,permissions=frozenset({'read','write','work','accept'})) for t in c.wire.service.credentials);before=[tuple(r) for r in c.f.store.db.execute('SELECT * FROM acceptances')];v=c.wire.rpc('adjustment_knowledge_apply',c.args(p));self.assertFalse(v['acceptance_changed']);self.assertEqual(before,[tuple(r) for r in c.f.store.db.execute('SELECT * FROM acceptances')])

 def test_catalog_reuses_names_with_both_result_versions_and_same_work_permission(self):
  cred=self.wire.service.authenticate('Bearer '+self.wire.token);rows={r['name']:r for r in self.wire.service.native_descriptors(cred,scope_id=self.f.scope)}
  self.assertEqual(len(rows['adjustment_knowledge_apply']['outputSchema']['anyOf']),2);self.assertEqual(len(rows['adjustment_knowledge_preview']['outputSchema']['anyOf']),2)
  self.wire.service.credentials=tuple(replace(t,permissions=frozenset({'read','write'})) for t in self.wire.service.credentials);cred=self.wire.service.authenticate('Bearer '+self.wire.token);names={r['name'] for r in self.wire.service.native_descriptors(cred,scope_id=self.f.scope)};self.assertNotIn('adjustment_knowledge_apply',names);self.assertNotIn('adjustment_knowledge_preview',names)
