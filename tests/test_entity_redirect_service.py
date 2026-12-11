"""Actual authenticated HTTP/MCP calls on synthetic Core65 storage."""
import json,unittest
import test_platform_service as httpfixtures
import test_mcp as mcpfixtures
from seraph_platform.service import Credential

class RedirectServiceTests(unittest.TestCase):
 def setUp(self):
  f=self.f=httpfixtures.ServiceTests();f.setUp();self.addCleanup(f.doCleanups);self.ids=[]
  for n in range(3):self.ids.append(f.store.create_entity(f.owner,f.scope,namespace='redirect-http',external_key=str(n),type_key='host',name='PRIVATE_SYNTHETIC_NAME',operation_id='redirect-http-'+str(n))['entity_id'])
  source=f.store.record_source(f.owner,f.scope,system='fixture',external_id='old-graph',content='Synthetic',operation_id='old-graph-source')
  self.old_claim=f.store.create_assertion(f.owner,f.scope,body={'text':'Synthetic original relation','subject_id':self.ids[0],'predicate':'uses','object_entity_id':self.ids[2]},source_id=source['source_id'],source_revision=1,operation_id='old-graph-claim')['assertion_id']
  self.activate(self.ids[0],self.ids[1]);self.activate(self.ids[1],self.ids[2])
 def activate(self,a,b):
  f=self.f
  with f.store.transaction():
   f.store.db.execute('INSERT INTO entity_redirect_revisions VALUES (?,?,1,?,?,?,?,?)',(a,f.scope,b,'active','Synthetic','http-edge-'+a,0))
   f.store.db.execute('INSERT INTO entity_redirect_heads VALUES (?,?,1)',(a,f.scope))
 def call(self,**kw):return self.f.call('entity_resolve',entity_id=self.ids[0],**kw)
 def test_authenticated_http_readonly_and_exact_historical_identity(self):
  f=self.f;before=f.store.db.total_changes;status,value=self.call()
  self.assertEqual(status,200);result=value['result'];self.assertEqual(result['canonical_id'],self.ids[2]);self.assertEqual(len(result['path']),2)
  self.assertNotIn('PRIVATE_SYNTHETIC_NAME',json.dumps(result));self.assertFalse(result['identity_verification_transferred'])
  status,original=f.call('entity_get',entity_id=self.ids[0]);self.assertEqual(status,200);self.assertEqual(original['result']['entity_id'],self.ids[0])
  self.assertEqual(before,f.store.db.total_changes)
 def test_mcp_descriptor_and_actual_call(self):
  f=self.f;rpc=lambda message:mcpfixtures.MCPTests.rpc(f,message)
  tools=[];cursor=None
  while True:
   page=rpc({'jsonrpc':'2.0','id':'list','method':'tools/list','params':{} if cursor is None else {'cursor':cursor}})[1]['result']
   tools+=page['tools'];cursor=page.get('nextCursor')
   if cursor is None:break
  descriptor=next(t for t in tools if t['name']=='entity_resolve')
  self.assertEqual(set(descriptor['inputSchema']['properties']),{'scope_id','entity_id'})
  self.assertIn('entity_id',descriptor['inputSchema']['required']);self.assertFalse(descriptor['inputSchema']['additionalProperties'])
  before=f.store.db.total_changes
  status,value=rpc({'jsonrpc':'2.0','id':'resolve','method':'tools/call','params':{'name':'entity_resolve','arguments':{'scope_id':f.scope,'entity_id':self.ids[0]}}})
  self.assertEqual(status,200);self.assertFalse(value['result']['isError']);self.assertEqual(json.loads(value['result']['content'][0]['text'])['canonical_id'],self.ids[2]);self.assertEqual(before,f.store.db.total_changes)
 def test_agent_capabilities_exposes_identity_contract_without_write_authority(self):
  status,value=self.f.call('memory_capabilities')
  self.assertEqual(status,200)
  names=[tool['name'] for tool in value['result']['groups']['identity']]
  self.assertIn('entity_resolve',names);self.assertNotIn('entity_merge_preview',names)
  self.assertFalse(value['result']['tool_visibility_grants_permission'])
 def test_live_revocation_private_scope_and_identity_injection(self):
  f=self.f
  self.assertEqual(self.call(scope_id=f.private)[0],404)
  self.assertEqual(self.call(principal_id=f.owner.principal_id)[0],400)
  f.store.set_grants(f.owner,f.agent.principal_id,f.scope,[])
  self.assertEqual(self.call(),(404,{'error':'NOT_FOUND'}))
 def test_delegated_ceiling_is_checked_without_admin_requirement(self):
  f=self.f
  credential=Credential('0'*64,f.owner.principal_id,frozenset({f.scope}),f.now+100,frozenset({'read'}))
  self.assertEqual(f.service.call(credential,'entity_resolve',{'scope_id':f.scope,'entity_id':self.ids[0]})['canonical_id'],self.ids[2])
  denied=Credential('0'*64,f.owner.principal_id,frozenset({f.scope}),f.now+100,frozenset({'write'}))
  from seraph_platform import PlatformError
  with self.assertRaises(PlatformError) as error:f.service.call(denied,'entity_resolve',{'scope_id':f.scope,'entity_id':self.ids[0]})
  self.assertEqual(error.exception.code,'INSUFFICIENT_SCOPE')
 def test_agent_registration_and_lookup_reuse_canonical_over_http(self):
  f=self.f;before=f.store.db.execute('SELECT COUNT(*) FROM entities').fetchone()[0]
  status,value=f.request({'name':'entity_create','arguments':{'scope_id':f.scope,'namespace':'redirect-http','external_key':'0','type_key':'host','name':'New name','operation_id':'http-canonical-register'}})
  self.assertEqual(status,200);self.assertEqual(value['result']['entity_id'],self.ids[2])
  status,value=f.call('entity_identity_lookup',namespace='redirect-http',external_key='0')
  self.assertEqual(status,200);self.assertEqual(value['result']['items'][0]['entity_id'],self.ids[2])
  self.assertEqual(before,f.store.db.execute('SELECT COUNT(*) FROM entities').fetchone()[0])
 def test_assertion_ingestion_uses_canonical_endpoints_over_http(self):
  f=self.f
  status,value=f.call('source_record',system='fixture',external_id='canonical-http',content='Synthetic',operation_id='canonical-http-source');self.assertEqual(status,200)
  source=value['result']['source_id']
  body={'text':'Synthetic','subject_id':self.ids[0],'predicate':'state','object_value':{'type':'string','value':'ready'}}
  status,first=f.call('assertion_create',body=body,source_id=source,source_revision=1,operation_id='canonical-http-claim');self.assertEqual(status,200)
  canonical=dict(body,subject_id=self.ids[2])
  status,second=f.call('assertion_create',body=canonical,source_id=source,source_revision=1,operation_id='canonical-http-repeat');self.assertEqual(status,200);self.assertEqual(first['result'],second['result'])
  result=f.store.get_assertion(f.owner,f.scope,first['result']['assertion_id'])
  self.assertEqual(result['body']['subject_id'],self.ids[2])
 def test_release_is_observed_on_next_call_without_stale_path(self):
  f=self.f;self.assertEqual(self.call()[1]['result']['canonical_id'],self.ids[2])
  with f.store.transaction():
   f.store.db.execute('INSERT INTO entity_redirect_revisions VALUES (?,?,2,NULL,?,?,?,?)',(self.ids[0],f.scope,'released','Synthetic','http-release',0))
   f.store.db.execute('UPDATE entity_redirect_heads SET revision=2 WHERE source_id=?',(self.ids[0],))
  result=self.call()[1]['result'];self.assertEqual(result['canonical_id'],self.ids[0]);self.assertEqual(result['path'][0]['revision'],2)

 def test_graph_http_projects_nodes_without_rewriting_original_relation(self):
  f=self.f;before=f.store.db.total_changes;status,value=f.call('knowledge_graph')
  self.assertEqual(status,200);result=value['result'];self.assertEqual([n['id'] for n in result['nodes']],[self.ids[2]])
  edge=next(e for e in result['edges'] if e['assertion_id']==self.old_claim)
  self.assertEqual(edge['subject'],self.ids[2]);self.assertEqual(edge['original_subject'],self.ids[0]);self.assertTrue(edge['canonical_self_relation'])
  self.assertEqual(edge['confirmation_scope'],'original_assertion_revision');self.assertEqual(edge['layer'],'L2');self.assertEqual(before,f.store.db.total_changes)

 def test_lexical_search_http_keeps_original_body_and_exposes_fresh_canonical_path(self):
  f=self.f;before=f.store.db.total_changes;status,value=f.call('memory_search',query='original')
  self.assertEqual(status,200);item=next(i for i in value['result']['items'] if i['assertion_id']==self.old_claim)
  self.assertEqual(item['body']['subject_id'],self.ids[0]);self.assertTrue(item['requires_identity_review'])
  self.assertEqual(item['entity_resolution']['endpoints']['subject_id']['canonical_id'],self.ids[2]);self.assertEqual(before,f.store.db.total_changes)

 def test_context_http_preserves_identity_review_for_recalled_candidate(self):
  f=self.f;before=f.store.db.total_changes;status,value=f.call('memory_context_build',task='original',include_l2=True)
  self.assertEqual(status,200);item=next(i for i in value['result']['items'] if i.get('ref',{}).get('assertion_id')==self.old_claim)
  self.assertEqual(item['content'],'Synthetic original relation');self.assertTrue(item['requires_identity_review']);self.assertTrue(item['needs_verification'])
  self.assertEqual(item['entity_resolution']['endpoints']['subject_id']['canonical_id'],self.ids[2]);self.assertFalse(value['result']['model_called']);self.assertEqual(before,f.store.db.total_changes)
