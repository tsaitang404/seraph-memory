"""Semantic and fused deduplication preserve coverage and each record's score."""
import unittest
from seraph_platform import PlatformError
from seraph_platform.core import request_authority
from seraph_platform.vectors import VectorIndex
from seraph_platform.tool_outputs import validate
import test_coalescence_adoptions as fixtures

class CoalescenceVectorRoutingTests(unittest.TestCase):
 def setUp(self):
  self.h=fixtures.CoalescenceAdoptionTests();self.addCleanup(self.h.doCleanups);self.h.setUp();self.store=self.h.store;self.admin=self.h.admin;self.scope=self.h.scope;self.agent=self.h.h.h.h.h.h.f.f.agent;self.target=self.h.semantic['assertion_id'];self.members=self.h.h.h.h.result['submission_inputs']['registration_plan']['members'];self.calls=[];outer=self
  class Transport:
   def embedding(self,values,*,texts):
    outer.assertFalse(outer.store.db.in_transaction);outer.calls.extend(texts);return [[0.,1.] if text.startswith('Synthetic duplicate') else [1.,0.] for text in texts]
  self.index=VectorIndex(self.store,transport=Transport())
 def setup_adoption(self,*,canonical_indexed=True,adopt_before_vectors=False):
  if adopt_before_vectors:self.adoption=self.h.adopt()
  for member in self.members:
   target=member['assertion_id']==self.target
   if target and not canonical_indexed:continue
   version=2 if target else member['assertion_revision']
   self.index.build(self.admin,self.scope,member['assertion_id'],expected_assertion_revision=version,assertion_revision=version,expected_model_revision=1,operation_id='coalesced-vector-'+member['assertion_id'])
  if not adopt_before_vectors:
   self.h.semantic=self.h.h.preview();self.adoption=self.h.adopt()
  self.alias=next(m['assertion_id'] for m in self.adoption['members'] if m['assertion_id']!=self.target)
 def snapshot(self):return list(self.store.db.iterdump())
 def test_semantic_dedup_after_indexing_preserves_canonical_cosine_and_coverage(self):
  self.setup_adoption();before=self.snapshot()
  with request_authority([self.scope],['read']):value=self.index.search(self.agent,self.scope,query='state')
  self.assertEqual(value['total'],1);self.assertEqual(value['eligible'],2);self.assertEqual(value['unindexed'],0);self.assertEqual(value['coalesced'],1);self.assertEqual(value['items'][0]['assertion_id'],self.target);self.assertEqual(value['items'][0]['score'],0.);self.assertIsNone(value['items'][0]['confidence']);validate('memory_semantic_search',value,arguments=dict(scope_id=self.scope,query='state'));self.assertEqual(before,self.snapshot())
 def test_unindexed_canonical_does_not_hide_indexed_alias(self):
  self.setup_adoption(canonical_indexed=False);before=self.snapshot();value=self.index.search(self.agent,self.scope,query='state');self.assertEqual(value['total'],1);self.assertEqual(value['unindexed'],1);self.assertNotIn('coalesced',value);self.assertEqual(value['items'][0]['assertion_id'],self.alias);self.assertEqual(value['items'][0]['score'],1.);validate('memory_semantic_search',value);self.assertEqual(before,self.snapshot())
 def test_hybrid_union_dedup_does_not_transfer_alias_semantic_score(self):
  self.setup_adoption(canonical_indexed=False);before=self.snapshot();value=self.index.hybrid_search(self.agent,self.scope,query='state',use_semantic=True);self.assertEqual(value['total'],1);self.assertEqual(value['coalesced'],1);record=value['items'][0];self.assertEqual(record['assertion_id'],self.target);self.assertEqual(set(record['retrieval']),{'lexical'});self.assertEqual(record['score'],1/61);self.assertEqual(value['semantic_total'],1);self.assertEqual(value['unindexed'],1);validate('memory_hybrid_search',value,arguments=dict(scope_id=self.scope,query='state',use_semantic=True));self.assertEqual(before,self.snapshot())
 def test_confidence_filtered_canonical_does_not_hide_alias_vector(self):
  self.setup_adoption();value=self.index.search(self.agent,self.scope,query='state',min_confidence=.9);self.assertEqual([r['assertion_id'] for r in value['items']],[self.alias]);self.assertNotIn('coalesced',value);validate('memory_semantic_search',value)
 def test_retracted_adoption_review_restores_separate_semantic_results(self):
  self.setup_adoption();self.h.h.h.attest(status='retracted');before=self.snapshot();value=self.index.search(self.agent,self.scope,query='state');self.assertEqual(value['total'],2);self.assertNotIn('coalesced',value);self.assertEqual(before,self.snapshot())
 def test_coverage_contract_does_not_hide_omissions_as_unindexed_vectors(self):
  from copy import deepcopy
  self.setup_adoption();value=self.index.search(self.agent,self.scope,query='state')
  for changes in (dict(unindexed=1),dict(coalesced=2),dict(coalesced=0)):
   bad=deepcopy(value);bad.update(changes)
   with self.assertRaises(PlatformError):validate('memory_semantic_search',bad)
  hybrid=self.index.hybrid_search(self.agent,self.scope,query='state',use_semantic=True);bad=deepcopy(hybrid);bad['coalesced']=10
  with self.assertRaises(PlatformError):validate('memory_hybrid_search',bad,arguments=dict(scope_id=self.scope,query='state',use_semantic=True))
 def test_three_authenticated_mcp_versions_preserve_semantic_and_hybrid_contracts(self):
  import hashlib,secrets,threading,http.client,json
  from seraph_platform.service import Credential,ToolService,local_server
  from seraph_platform.mcp import VERSIONS
  self.setup_adoption();token=secrets.token_urlsafe(32);credential=Credential(hashlib.sha256(token.encode()).hexdigest(),self.agent.principal_id,frozenset({self.scope}),self.store.clock()+60,permissions=frozenset({'read'}));server=local_server(ToolService(self.store,[credential],model_transport=self.index.transport));thread=threading.Thread(target=server.serve_forever,kwargs={'poll_interval':.01},daemon=True);thread.start();before=self.snapshot()
  try:
   for version in VERSIONS:
    for name in ('memory_semantic_search','memory_hybrid_search'):
     args=dict(scope_id=self.scope,query='state')
     if name=='memory_hybrid_search':args['use_semantic']=True
     connection=http.client.HTTPConnection('127.0.0.1',server.server_port,timeout=5)
     try:
      connection.request('POST','/mcp',json.dumps({'jsonrpc':'2.0','id':'coalescence-vector-read','method':'tools/call','params':{'name':name,'arguments':args}}),{'Authorization':'Bearer '+token,'Content-Type':'application/json','Accept':'application/json, text/event-stream','MCP-Protocol-Version':version});response=connection.getresponse();result=json.loads(response.read())['result'];self.assertEqual(response.status,200);self.assertFalse(result['isError'],result.get('content'));value=json.loads(result['content'][0]['text']);self.assertEqual(value['total'],1);self.assertEqual(value['coalesced'],1);self.assertEqual(value['items'][0]['assertion_id'],self.target);validate(name,value,arguments=args)
     finally:connection.close()
  finally:server.shutdown();server.server_close();thread.join(2)
  self.assertEqual(before,self.snapshot())

 def test_vector_indexing_after_adoption_preserves_route_but_full_retention_sees_cache_change(self):
  from seraph_platform.identity_fact_retention import checkpoint,routing_checkpoint
  from seraph_platform.coalescence_routing import CoalescenceRouting
  ids=sorted(m['assertion_id'] for m in self.members)
  with self.store.transaction(read_only=True):full_before=checkpoint(self.store,self.scope,ids);routing_before=routing_checkpoint(self.store,self.scope,ids)
  self.setup_adoption(adopt_before_vectors=True)
  with self.store.transaction(read_only=True):self.assertNotEqual(full_before,checkpoint(self.store,self.scope,ids));self.assertEqual(routing_before,routing_checkpoint(self.store,self.scope,ids))
  route=CoalescenceRouting(self.store).resolve(self.agent,self.scope,assertion_id=self.alias);self.assertTrue(route['routing_verified']);value=self.index.search(self.agent,self.scope,query='state');self.assertEqual(value['coalesced'],1);self.assertEqual(value['total'],1)
