"""Ordinary read-only agents use live routing without borrowed work authority."""
import unittest
from unittest.mock import patch
from seraph_platform import PlatformError
from seraph_platform.core import request_authority
from seraph_platform.coalescence_routing import CoalescenceRouting
from seraph_platform.coalescence_read_proof import issue,actor
from seraph_platform.retrieval import Retrieval
import test_coalescence_adoptions as fixtures

class CoalescenceRoutingTests(unittest.TestCase):
 def setUp(self):
  self.h=fixtures.CoalescenceAdoptionTests();self.addCleanup(self.h.doCleanups);self.h.setUp();self.value=self.h.adopt();self.store=self.h.store;self.admin=self.h.admin;self.scope=self.h.scope;self.api=CoalescenceRouting(self.store);self.agent=self.h.h.h.h.h.h.f.f.agent;self.alias=next(m['assertion_id'] for m in self.value['members'] if m['assertion_id']!=self.value['canonical_id'])
 def resolve(self):return self.api.resolve(self.agent,self.scope,assertion_id=self.alias)
 def snapshot(self):return list(self.store.db.iterdump())
 def test_read_only_agent_routes_with_actual_session_and_no_extra_permissions(self):
  before=self.snapshot();original=self.store._admin
  def no_agent_admin(session):
   if session.principal_id==self.agent.principal_id:raise AssertionError('Never request admin as the reader')
   return original(session)
  with request_authority([self.scope],['read']),patch.object(self.store,'_admin',side_effect=no_agent_admin):value=self.resolve()
  self.assertTrue(value['routing_verified']);self.assertEqual(value['canonical_id'],self.value['canonical_id']);self.assertFalse(value['confidence_transferred']);self.assertEqual(before,self.snapshot())
 def test_l2_search_deduplicates_only_when_canonical_record_independently_matches(self):
  before=self.snapshot()
  with request_authority([self.scope],['read']):items=Retrieval(self.store).search(self.agent,self.scope,query='state')['items']
  ids=[r['assertion_id'] for r in items];self.assertIn(self.value['canonical_id'],ids);self.assertNotIn(self.alias,ids);canonical=next(r for r in items if r['assertion_id']==self.value['canonical_id']);self.assertIsNone(canonical['confidence']);self.assertEqual(canonical['coalescence']['omitted_alias_ids'],[self.alias]);self.assertEqual(before,self.snapshot())
 def test_confidence_or_text_filter_does_not_promote_an_ineligible_representative(self):
  for args in (dict(query='state',min_confidence=.9),dict(query='original')):
   items=Retrieval(self.store).search(self.agent,self.scope,**args)['items'];ids=[r['assertion_id'] for r in items];self.assertIn(self.alias,ids);self.assertNotIn(self.value['canonical_id'],ids)
 def test_review_retraction_disables_route_without_erasing_originals(self):
  self.h.h.h.attest(status='retracted');before=self.snapshot();value=self.resolve();self.assertFalse(value['routing_verified']);self.assertIn('COALESCENCE_REVIEW_REQUIRED',value['reason_codes']);self.assertEqual(before,self.snapshot())
 def test_disabled_adopter_cannot_supply_agent_routing_authority(self):
  with self.store.transaction():self.store.db.execute('UPDATE principals SET disabled=1 WHERE id=?',(self.admin.principal_id,))
  before=self.snapshot();value=self.resolve();self.assertFalse(value['routing_verified']);self.assertIn('COALESCENCE_READ_ACTOR_UNAVAILABLE',value['reason_codes']);self.assertEqual(before,self.snapshot())
 def test_proof_cannot_escape_snapshot_caller_scope_or_authorize_write(self):
  with self.store.transaction(read_only=True):proof=issue(self.store,self.agent,self.scope,self.value['id']);self.assertEqual(actor(self.store,self.agent,self.scope,proof)['id'],self.admin.principal_id)
  with self.store.transaction(read_only=True),self.assertRaises(PlatformError):actor(self.store,self.agent,self.scope,proof)
  with self.store.transaction(),self.assertRaises(PlatformError):issue(self.store,self.agent,self.scope,self.value['id'])
  with self.store.transaction(read_only=True),self.assertRaises(PlatformError):actor(self.store,self.agent,self.scope,{})
 def test_missing_caller_scope_is_not_converted_into_a_route(self):
  with request_authority([],['read']),self.assertRaises(PlatformError):self.resolve()

 def test_public_maintenance_task_api_stays_denied_to_reader_after_routing(self):
  from seraph_platform.queue import JobQueue
  self.assertTrue(self.resolve()['routing_verified']);before=self.snapshot()
  with request_authority([self.scope],['read']),self.assertRaises(PlatformError):JobQueue(self.store).get(self.agent,self.scope,self.h.h.inputs['assessment_job_id'])
  self.assertEqual(before,self.snapshot())
 def test_read_proof_cannot_authorize_preparation_write_or_another_adoption(self):
  from seraph_platform.assertion_coalescence_preparation import AssertionCoalescencePreparation
  from seraph_platform.coalescence_adoptions import CoalescenceAdoptions
  before=self.snapshot()
  with self.store.transaction(read_only=True):
   proof=issue(self.store,self.agent,self.scope,self.value['id'])
   with self.assertRaises(PlatformError):AssertionCoalescencePreparation(self.store)._authority(self.agent,self.scope,True,_read_proof=proof)
   with self.assertRaises(PlatformError):CoalescenceAdoptions(self.store)._native(self.agent,self.scope,'other-adoption',_read_proof=proof)
   with self.assertRaises(PlatformError):CoalescenceAdoptions(self.store)._native(self.agent,self.scope,self.value['id'],_read_proof={})
  self.assertEqual(before,self.snapshot())
 def test_three_authenticated_mcp_versions_return_deduplicated_read_only_results(self):
  import hashlib,secrets,threading,http.client,json
  from seraph_platform.service import Credential,ToolService,local_server
  from seraph_platform.mcp import VERSIONS
  token=secrets.token_urlsafe(32);credential=Credential(hashlib.sha256(token.encode()).hexdigest(),self.agent.principal_id,frozenset({self.scope}),self.store.clock()+60,permissions=frozenset({'read'}));server=local_server(ToolService(self.store,[credential]));thread=threading.Thread(target=server.serve_forever,kwargs={'poll_interval':.01},daemon=True);thread.start();before=self.snapshot()
  try:
   for version in VERSIONS:
    connection=http.client.HTTPConnection('127.0.0.1',server.server_port,timeout=5)
    try:
     connection.request('POST','/mcp',json.dumps({'jsonrpc':'2.0','id':'coalescence-read','method':'tools/call','params':{'name':'memory_search','arguments':{'scope_id':self.scope,'query':'state'}}}),{'Authorization':'Bearer '+token,'Content-Type':'application/json','Accept':'application/json, text/event-stream','MCP-Protocol-Version':version});response=connection.getresponse();value=json.loads(response.read());self.assertEqual(response.status,200);self.assertFalse(value['result']['isError'],value['result'].get('content'));items=json.loads(value['result']['content'][0]['text'])['items'];ids=[row['assertion_id'] for row in items];self.assertIn(self.value['canonical_id'],ids);self.assertNotIn(self.alias,ids)
    finally:connection.close()
  finally:server.shutdown();server.server_close();thread.join(2)
  self.assertEqual(before,self.snapshot())

 def test_output_contract_rejects_false_support_or_self_alias_metadata(self):
  from copy import deepcopy
  from seraph_platform.tool_outputs import validate
  result=Retrieval(self.store).search(self.agent,self.scope,query='state');validate('memory_search',result,arguments=dict(scope_id=self.scope,query='state'))
  row=next(r for r in result['items'] if 'coalescence' in r)
  for change in (dict(omitted_alias_ids=[row['assertion_id']]),dict(omitted_alias_ids=[self.alias,self.alias]),dict(independent_support_created=True)):
   changed=deepcopy(result);item=next(r for r in changed['items'] if 'coalescence' in r);item['coalescence'].update(change)
   with self.assertRaises(PlatformError):validate('memory_search',changed,arguments=dict(scope_id=self.scope,query='state'))
 def test_coverage_uses_native_routing_once_for_the_visible_eligible_set(self):
  from seraph_platform.observability_quality import recall_coverage
  ids={row[0] for row in self.store.db.execute('SELECT id FROM assertions WHERE scope_id=?',(self.scope,))}
  sources={(row[0],row[1]) for row in self.store.db.execute('SELECT source_id,revision FROM source_revisions WHERE scope_id=?',(self.scope,))}
  before=self.snapshot()
  with self.store.transaction(read_only=True):
   native=Retrieval(self.store)._eligible(self.agent,self.scope,'L2',None)
   routed=self.api.filter_l2(self.agent,self.scope,native)
   self.assertIn(self.alias,{row['assertion_id'] for row in native})
   self.assertNotIn(self.alias,{row['assertion_id'] for row in routed})
   metric=recall_coverage(self.store,self.agent,self.scope,ids,sources)['layers']['L2']
   self.assertEqual(metric['numerator'],len(routed))
   self.assertEqual(metric['excluded_reasons']['coalesced_alias'],1)
   self.assertEqual(sum(metric['excluded_reasons'].values()),metric['excluded'])
   # A representative outside the permitted cohort cannot suppress an alias.
   alias_only=recall_coverage(self.store,self.agent,self.scope,{self.alias},sources)['layers']['L2']
   self.assertEqual(alias_only['numerator'],1)
   self.assertEqual(alias_only['excluded_reasons']['coalesced_alias'],0)
  self.h.h.h.attest(status='retracted')
  with self.store.transaction(read_only=True):
   metric=recall_coverage(self.store,self.agent,self.scope,ids,sources)['layers']['L2']
   native=Retrieval(self.store)._eligible(self.agent,self.scope,'L2',None)
   self.assertEqual(metric['numerator'],len(native))
   self.assertEqual(metric['excluded_reasons']['coalesced_alias'],0)

 def test_recorded_rank_applies_routing_in_a_real_read_snapshot(self):
  import json
  from seraph_platform.recall_observations import record
  ids={row[0] for row in self.store.db.execute('SELECT id FROM assertions WHERE scope_id=?',(self.scope,))}
  def run(visible, operation):
   # Isolate source-cohort discovery, keeping real ranking, native routing,
   # command authorization and persistent sample recording.
   with patch('seraph_platform.recall_observations._cohort',return_value=visible):
    saved=record(self.store,self.admin,self.scope,kind='online',samples=[{'query':'state'}],
        operation_id=operation,k=100)
   return json.loads(self.store.db.execute('SELECT ranked_ids_json FROM recall_observation_samples WHERE run_id=?',(saved['run_id'],)).fetchone()[0])
  ranked=run(ids,'observed-native-ranking')
  self.assertIn(self.value['canonical_id'],ranked)
  self.assertNotIn(self.alias,ranked)
  self.assertEqual(run({self.alias},'observed-alias-only'),[self.alias])
