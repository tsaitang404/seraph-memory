"""Native evidence append and routing refresh commit together or not at all."""
import unittest
from unittest.mock import patch
from seraph_platform import PlatformError
from seraph_platform.coalescence_extension_apply import ExtensionApply
from seraph_platform.coalescence_routing import CoalescenceRouting
import test_coalescence_extension_decisions as fixtures

class ExtensionApplyTests(unittest.TestCase):
 def setUp(self):
  self.h=fixtures.ExtensionDecisionsTests();self.addCleanup(self.h.doCleanups);self.h.setUp();self.approval=self.h.approve();self.store=self.h.store;self.admin=self.h.admin;self.agent=self.h.agent;self.scope=self.h.scope;self.api=ExtensionApply(self.store);self.args=dict(approval_principal_id=self.admin.principal_id,approval_operation_id=self.h.args['operation_id'],reason='Synthetic approved source append',operation_id='synthetic-extension-apply',confirm_apply=True)
 def apply(self,**changes):return self.api.apply(self.admin,self.scope,**(self.args|changes))
 def test_native_append_refreshes_existing_adoption_and_retains_alias_route(self):
  value=self.apply();self.assertTrue(value['evidence_appended']);self.assertTrue(value['routing_revalidated']);self.assertFalse(value['knowledge_accepted']);self.assertEqual(value['adoption_id'],self.approval['preparation']['adoption_id']);self.assertEqual(value['assertion_id'],self.approval['preparation']['binding']['assertion_id'])
  alias=next(a for a in self.approval['preparation']['retained_member_ids'] if a!=value['assertion_id']);route=CoalescenceRouting(self.store).resolve(self.agent,self.scope,assertion_id=alias);self.assertTrue(route['routing_verified']);self.assertEqual(route['canonical_id'],value['assertion_id'])
 def test_exact_retry_does_not_duplicate_evidence(self):
  value=self.apply();before=self.h.h.snapshot();self.assertEqual(self.apply(),value);self.assertEqual(before,self.h.h.snapshot())
 def test_late_refresh_failure_rolls_back_native_edge_contribution_and_all_receipts(self):
  before=self.h.h.snapshot()
  with patch('seraph_platform.coalescence_extension_apply.CoalescenceAdoptionStates.set',side_effect=RuntimeError('synthetic refresh failure')),self.assertRaises(RuntimeError):self.apply()
  self.assertEqual(before,self.h.h.snapshot())
 def test_explicit_confirmation_and_stale_approval_are_required(self):
  before=self.h.h.snapshot()
  with self.assertRaises(PlatformError):self.apply(confirm_apply=False)
  self.assertEqual(before,self.h.h.snapshot())
 def test_append_keeps_original_scores_acceptance_keys_and_revision_history(self):
  tables=('assertions','assertion_revisions','assertion_keys','review_revisions','review_heads','acceptances','acceptance_history','coalescence_adoptions','coalescence_adoption_members')
  before={t:[tuple(r) for r in self.store.db.execute('SELECT * FROM '+t)] for t in tables};value=self.apply()
  for table,rows in before.items():self.assertEqual(rows,[tuple(r) for r in self.store.db.execute('SELECT * FROM '+table)])
  contribution=self.store.db.execute('SELECT source_id,source_revision,origin_kind,edge_added FROM evidence_contributions WHERE id=?',(value['contribution_id'],)).fetchone();self.assertEqual(contribution['source_id'],self.approval['preparation']['binding']['source_id']);self.assertEqual(contribution['origin_kind'],'assertion.create');self.assertEqual(contribution['edge_added'],1)
 def test_final_route_readback_failure_rolls_back_every_write(self):
  before=self.h.h.snapshot();from seraph_platform.coalescence_ingestion_plan import CoalescenceIngestionPlan
  native=CoalescenceIngestionPlan.capture
  def refuse_post(api,*args,**kwargs):
   value=native(api,*args,**kwargs)
   if value.plan['evidence_mode']=='existing_support':raise RuntimeError('synthetic post-route failure')
   return value
  with patch.object(CoalescenceIngestionPlan,'capture',refuse_post),self.assertRaises(RuntimeError):self.apply()
  self.assertEqual(before,self.h.h.snapshot())
 def test_source_stop_after_apply_invalidates_routing_without_deleting_history(self):
  from seraph_platform.forgetting_requests import ForgettingRequests
  from seraph_platform.forgetting_stop import ForgettingStop
  value=self.apply();sid=self.approval['preparation']['binding']['source_id'];requests=ForgettingRequests(self.store);review=requests.plans.preview(self.admin,self.scope,source_id=sid);request=requests.record(self.admin,self.scope,review=review,reason='Synthetic appended source stop',operation_id='applied-stop-request',confirm_record_only=True);ForgettingStop(requests).apply(self.admin,self.scope,request_id=request['receipt']['request_id'],expected_revision=1,review=review,reason='Synthetic local appended source stop',operation_id='applied-source-stop',confirm_local_stop=True)
  alias=next(a for a in self.approval['preparation']['retained_member_ids'] if a!=value['assertion_id']);self.assertFalse(CoalescenceRouting(self.store).resolve(self.agent,self.scope,assertion_id=alias)['routing_verified']);self.assertIsNotNone(self.store.db.execute('SELECT id FROM evidence_contributions WHERE id=?',(value['contribution_id'],)).fetchone())
 def test_declared_provenance_change_after_apply_invalidates_old_extension_proof(self):
  from seraph_platform.trust import EvidenceTrust
  value=self.apply();sid=self.approval['preparation']['binding']['source_id'];EvidenceTrust(self.store).source_attest(self.admin,self.scope,sid,source_revision=1,expected_attestation_revision=0,status='verified',origin_family='synthetic.changed-after-append',origin_ref='fixture://changed-append',reason='Synthetic changed origin',operation_id='applied-source-attest')
  alias=next(a for a in self.approval['preparation']['retained_member_ids'] if a!=value['assertion_id']);self.assertFalse(CoalescenceRouting(self.store).resolve(self.agent,self.scope,assertion_id=alias)['routing_verified'])
 def test_reopen_retains_native_route_without_model_call(self):
  from contextlib import closing
  from seraph_platform import PlatformStore
  value=self.apply();alias=next(a for a in self.approval['preparation']['retained_member_ids'] if a!=value['assertion_id'])
  with closing(PlatformStore(self.store.path,clock=self.store.clock)) as other:self.assertTrue(CoalescenceRouting(other).resolve(self.agent,self.scope,assertion_id=alias)['routing_verified'])
 def test_continuous_approved_sources_reuse_same_knowledge_and_adoption(self):
  import json
  from seraph_platform.coalescence_evidence_extensions import CoalescenceEvidenceExtensions
  from seraph_platform.coalescence_extension_tasks import ExtensionAssessmentTasks
  from seraph_platform.coalescence_extension_preparation import ExtensionPreparation
  from seraph_platform.coalescence_extension_decisions import ExtensionDecisions
  first=self.apply();source=self.store.record_source(self.admin,self.scope,system='synthetic.continuous-append',external_id='second',content='The host state is ready. It is reachable.',operation_id='continuous-second-source')['source_id'];body=json.loads(self.store.db.execute('SELECT request_json FROM coalescence_evidence_extensions WHERE id=?',(self.approval['preparation']['extension_id'],)).fetchone()[0])['body'];entry=CoalescenceEvidenceExtensions(self.store).record(self.agent,self.scope,body=body,source_id=source,source_revision=1,reason='Synthetic second source',operation_id='continuous-second-pending');transport=self.h.h.h.h.transport;tasks=ExtensionAssessmentTasks(self.store,transport=transport);job=tasks.enqueue(self.agent,self.scope,extension_id=entry['extension_id']);tasks.run_one(self.admin,self.scope,job_id=job['id']);prepared=ExtensionPreparation(self.store).preview(self.agent,self.scope,extension_id=entry['extension_id'],job_id=job['id']);ExtensionDecisions(self.store).approve(self.admin,self.scope,extension_id=entry['extension_id'],job_id=job['id'],preparation_digest=prepared['preparation_digest'],reason='Synthetic second support approval',operation_id='continuous-second-approval',confirm_approve=True);second=self.apply(approval_operation_id='continuous-second-approval',operation_id='continuous-second-apply')
  self.assertEqual(first['assertion_id'],second['assertion_id']);self.assertEqual(first['adoption_id'],second['adoption_id']);self.assertEqual(second['adoption_state_revision'],2);self.assertNotEqual(first['contribution_id'],second['contribution_id'])
 def test_unregistered_extra_edge_is_not_exempted_from_original_candidate_contract(self):
  value=self.apply();source=self.store.record_source(self.admin,self.scope,system='synthetic.unregistered-extra',external_id='third',content='Unreviewed source',operation_id='unregistered-extra-source')['source_id']
  with self.store.transaction():self.store.db.execute('INSERT INTO assertion_evidence VALUES (?,?,?,?,?)',(value['assertion_id'],value['assertion_revision'],self.scope,source,1))
  alias=next(a for a in self.approval['preparation']['retained_member_ids'] if a!=value['assertion_id']);self.assertFalse(CoalescenceRouting(self.store).resolve(self.agent,self.scope,assertion_id=alias)['routing_verified'])
 def test_actual_lexical_retrieval_keeps_canonical_result_and_approved_new_evidence(self):
  from seraph_platform.retrieval import Retrieval
  from seraph_platform.core import request_authority
  value=self.apply();alias=next(a for a in self.approval['preparation']['retained_member_ids'] if a!=value['assertion_id'])
  with request_authority([self.scope],['read']):result=Retrieval(self.store).search(self.agent,self.scope,query='state')
  ids=[r['assertion_id'] for r in result['items']];self.assertIn(value['assertion_id'],ids);self.assertNotIn(alias,ids);record=self.store.get_assertion(self.agent,self.scope,value['assertion_id']);self.assertIn(dict(source_id=self.approval['preparation']['binding']['source_id'],source_revision=1),record['evidence'])
 def test_same_declared_origin_with_new_attestation_revision_still_requires_new_proof(self):
  from seraph_platform.trust import EvidenceTrust
  from seraph_platform.coalescence_extension_preparation import ExtensionPreparation
  from seraph_platform.coalescence_extension_decisions import ExtensionDecisions
  sid=self.approval['preparation']['binding']['source_id'];trust=EvidenceTrust(self.store);trust.source_attest(self.admin,self.scope,sid,source_revision=1,expected_attestation_revision=0,status='verified',origin_family='synthetic.stable-append',origin_ref='fixture://stable-append',reason='First declaration',operation_id='append-first-declaration');prepared=ExtensionPreparation(self.store).preview(self.agent,self.scope,extension_id=self.approval['preparation']['extension_id'],job_id=self.approval['preparation']['assessment_job_id']);ExtensionDecisions(self.store).approve(self.admin,self.scope,extension_id=prepared['extension_id'],job_id=prepared['assessment_job_id'],preparation_digest=prepared['preparation_digest'],reason='Synthetic newly declared source approval',operation_id='append-redeclared-approval',confirm_approve=True);value=self.apply(approval_operation_id='append-redeclared-approval');trust.source_attest(self.admin,self.scope,sid,source_revision=1,expected_attestation_revision=1,status='verified',origin_family='synthetic.stable-append',origin_ref='fixture://stable-append',reason='Second declaration',operation_id='append-second-declaration');alias=next(a for a in prepared['retained_member_ids'] if a!=value['assertion_id']);self.assertFalse(CoalescenceRouting(self.store).resolve(self.agent,self.scope,assertion_id=alias)['routing_verified'])
 def test_history_budget_failure_after_append_rolls_back_without_partial_support(self):
  before=self.h.h.snapshot()
  with patch('seraph_platform.coalescence_extension_inventory.MAX_APPLICATIONS',0),self.assertRaises(PlatformError):self.apply()
  self.assertEqual(before,self.h.h.snapshot())
 def test_actual_execution_permissions_and_request_ceiling_are_enforced(self):
  from seraph_platform.core import request_authority
  before=self.h.h.snapshot()
  with self.assertRaises(PlatformError):self.api.apply(self.agent,self.scope,**self.args)
  with request_authority([self.scope],['read']),self.assertRaises(PlatformError):self.apply()
  self.assertEqual(before,self.h.h.snapshot())
 def test_another_principals_unrelated_operation_with_same_id_cannot_poison_append_lookup(self):
  value=self.apply();self.store.record_source(self.agent,self.scope,system='synthetic.unrelated-operation',external_id='same-operation-name',content='Unrelated source without an evidence edge',operation_id=value['registration_operation_id']);alias=next(a for a in self.approval['preparation']['retained_member_ids'] if a!=value['assertion_id']);self.assertTrue(CoalescenceRouting(self.store).resolve(self.agent,self.scope,assertion_id=alias)['routing_verified'])
 def test_actual_read_only_mcp_search_after_append_for_all_protocol_versions(self):
  import hashlib,http.client,json,secrets,threading
  from seraph_platform.service import Credential,ToolService,local_server
  from seraph_platform.mcp import VERSIONS
  value=self.apply();alias=next(a for a in self.approval['preparation']['retained_member_ids'] if a!=value['assertion_id']);token=secrets.token_urlsafe(32);credential=Credential(hashlib.sha256(token.encode()).hexdigest(),self.agent.principal_id,frozenset({self.scope}),self.store.clock()+60,permissions=frozenset({'read'}));server=local_server(ToolService(self.store,[credential]));thread=threading.Thread(target=server.serve_forever,kwargs={'poll_interval':.01},daemon=True);thread.start();before=self.h.h.snapshot()
  try:
   for version in VERSIONS:
    connection=http.client.HTTPConnection('127.0.0.1',server.server_port,timeout=10)
    try:
     connection.request('POST','/mcp',json.dumps({'jsonrpc':'2.0','id':'append-read','method':'tools/call','params':{'name':'memory_search','arguments':{'scope_id':self.scope,'query':'state'}}}),{'Authorization':'Bearer '+token,'Content-Type':'application/json','Accept':'application/json, text/event-stream','MCP-Protocol-Version':version});response=connection.getresponse();result=json.loads(response.read());self.assertEqual(response.status,200);self.assertFalse(result['result']['isError'],result['result'].get('content'));items=json.loads(result['result']['content'][0]['text'])['items'];ids=[r['assertion_id'] for r in items];self.assertIn(value['assertion_id'],ids);self.assertNotIn(alias,ids)
    finally:connection.close()
  finally:server.shutdown();server.server_close();thread.join(2)
  self.assertEqual(before,self.h.h.snapshot())
