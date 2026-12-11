"""Read-only merge inventories must not authorize or mutate an identity merge."""
import json,unittest
from seraph_platform.entity_merge_preview import EntityMergePreview
from seraph_platform.core import PlatformError,request_authority
from seraph_platform.service import ToolService
import test_retrieval as fixtures

class MergePreviewTests(unittest.TestCase):
 def setUp(self):
  f=self.f=fixtures.RetrievalTests();f.setUp();self.addCleanup(f.doCleanups)
  self.source=f.store.create_entity(f.admin,f.scope,namespace='source.inventory',external_key='SYNTHETIC_EXTERNAL_KEY',type_key='host',name='SYNTHETIC_ENTITY_NAME',operation_id='merge-source')['entity_id']
  self.target=f.store.create_entity(f.admin,f.scope,namespace='target.inventory',external_key='target',type_key='host',name='Target',operation_id='merge-target')['entity_id']
  self.preview=EntityMergePreview(f.store)
 def read(self,**kw):
  f=self.f
  args=dict(source_entity_id=self.source,target_entity_id=self.target,expected_source_revision=1,expected_target_revision=1)
  args.update(kw);return self.preview.preview(f.admin,f.scope,**args)
 def failure(self,code,call):
  with self.assertRaises(PlatformError) as error:call()
  self.assertEqual(error.exception.code,code)
 def test_stable_inventory_no_writes_and_no_original_content(self):
  f=self.f
  claim,_=f.add('SYNTHETIC_PRIVATE_BODY',subject_id=self.source,predicate='runs_on',object_entity_id=self.target)
  f.store.accept(f.admin,f.scope,claim['assertion_id'],assertion_revision=1,expected_assertion_revision=1,expected_acceptance_revision=0,reason='Synthetic',operation_id='merge-preview-accept')
  before=f.store.db.total_changes;first=self.read();self.assertEqual(first,self.read());self.assertEqual(f.store.db.total_changes,before)
  self.assertFalse(first['execution_available']);self.assertTrue(first['fresh_revalidation_required'])
  self.assertIn('REFERENCE_CATALOG_INCOMPLETE',first['blockers']);self.assertIn('ACCEPTED_KNOWLEDGE_REVIEW_REQUIRED',first['blockers']);self.assertIn('SELF_RELATION_REVIEW_REQUIRED',first['blockers'])
  item=first['assertion_revisions'][0];self.assertTrue(item['current']);self.assertTrue(item['accepted']);self.assertEqual(item['source_roles'],['subject_id']);self.assertEqual(item['target_roles'],['object_entity_id'])
  encoded=json.dumps(first)
  for secret in ('SYNTHETIC_EXTERNAL_KEY','SYNTHETIC_ENTITY_NAME','SYNTHETIC_PRIVATE_BODY'):self.assertNotIn(secret,encoded)
  self.assertTrue(any(row['table']=='entity_revisions' for row in first['typed_references']))
 def test_both_current_and_old_accepted_endpoints_are_listed(self):
  f=self.f;fact,source=f.add('memory old',subject_id=self.source,predicate='value',object_value={'type':'number','value':1})
  f.store.accept(f.admin,f.scope,fact['assertion_id'],assertion_revision=1,expected_assertion_revision=1,expected_acceptance_revision=0,reason='Synthetic',operation_id='merge-old-accept')
  f.store.revise_assertion(f.admin,f.scope,fact['assertion_id'],body={'text':'memory proposed','subject_id':self.source,'predicate':'value','object_value':{'type':'number','value':2}},source_id=source['source_id'],source_revision=1,expected_revision=1,reason='Synthetic',operation_id='merge-current')
  rows=self.read()['assertion_revisions'];self.assertEqual([r['revision'] for r in rows],[1,2]);self.assertTrue(rows[0]['accepted']);self.assertFalse(rows[0]['current']);self.assertTrue(rows[1]['current']);self.assertFalse(rows[1]['accepted'])
 def test_reserved_assertion_identity_collision_requires_review(self):
  f=self.f
  first,_=f.add('memory source',subject_id=self.source,predicate='value',object_value={'type':'number','value':1})
  other,_=f.add('memory target',subject_id=self.target,predicate='value',object_value={'type':'number','value':1})
  result=self.read();self.assertIn('ASSERTION_IDENTITY_COLLISION',result['blockers'])
  self.assertEqual(result['identity_collisions'],[{'assertion_id':first['assertion_id'],'other_assertion_id':other['assertion_id']}])
 def test_different_json_types_are_not_a_collision(self):
  f=self.f
  f.add('memory number',subject_id=self.source,predicate='value',object_value={'type':'json','value':1})
  f.add('memory boolean',subject_id=self.target,predicate='value',object_value={'type':'json','value':True})
  self.assertFalse(self.read()['identity_collisions'])
 def test_limits_reject_partial_empty_and_boolean_budgets(self):
  f=self.f
  for number in range(3):f.add('memory bound '+str(number),subject_id=self.source,predicate='value',object_value={'type':'number','value':number})
  self.failure('MERGE_PREVIEW_LIMIT',lambda:self.read(max_revisions=2))
  for value in (0,True,2001):self.failure('INPUT_INVALID',lambda value=value:self.read(max_revisions=value))
 def test_stale_entity_revision_requires_new_preview(self):
  f=self.f;f.store.revise_entity(f.admin,f.scope,self.source,name='Changed',description='',expected_revision=1,reason='Synthetic',operation_id='merge-stale')
  self.failure('REVISION_CONFLICT',self.read);self.assertEqual(self.read(expected_source_revision=2)['source']['revision'],2)
 def test_nonadmin_delegation_and_cross_scope_do_not_disclose_inventory(self):
  f=self.f
  self.failure('FORBIDDEN',lambda:self.preview.preview(f.agent,f.scope,source_entity_id=self.source,target_entity_id=self.target,expected_source_revision=1,expected_target_revision=1))
  with request_authority([f.scope],['read']):self.failure('INSUFFICIENT_SCOPE',self.read)
  private=f.store.create_scope(f.admin,'Other')
  entity=f.store.create_entity(f.admin,private,namespace='private',external_key='p',type_key='host',name='Private',operation_id='merge-private')['entity_id']
  self.failure('NOT_FOUND',lambda:self.read(target_entity_id=entity))
  self.failure('INPUT_INVALID',lambda:self.read(target_entity_id=self.source))
 def test_tool_schema_and_read_only_service_result(self):
  f=self.f;service=ToolService(f.store,[])
  descriptors={d['name']:d for d in service.descriptors()}
  schema=descriptors['entity_merge_preview']['inputSchema']
  self.assertEqual(schema['properties']['expected_source_revision']['type'],'integer');self.assertEqual(schema['properties']['max_revisions']['maximum'],2000)
  self.assertIn('expected_target_revision',schema['required']);self.assertIn('Administrator-only',descriptors['entity_merge_preview']['description'])
 def test_type_mismatch_is_an_explicit_blocker(self):
  f=self.f;f.store.retype_entity(f.admin,f.scope,self.target,type_key='service',expected_revision=1,reason='Synthetic',operation_id='merge-target-type')
  self.assertIn('ENTITY_TYPE_MISMATCH',self.read(expected_target_revision=2)['blockers'])
 def test_conflicting_strong_keys_are_not_auto_merged(self):
  f=self.f
  other=f.store.create_entity(f.admin,f.scope,namespace='source.inventory',external_key='another-resource',type_key='host',name='Other',operation_id='merge-key-conflict')['entity_id']
  self.assertIn('KEY_NAMESPACE_REVIEW_REQUIRED',self.read(target_entity_id=other)['blockers'])
 def test_projected_source_claims_colliding_after_merge_are_detected(self):
  f=self.f
  first,_=f.add('memory left',subject_id=self.source,predicate='peer',object_entity_id=self.source)
  second,_=f.add('memory right',subject_id=self.source,predicate='peer',object_entity_id=self.target)
  result=self.read();self.assertIn('ASSERTION_IDENTITY_COLLISION',result['blockers'])
  pair=result['identity_collisions'][0];self.assertEqual({pair['assertion_id'],pair['other_assertion_id']},{first['assertion_id'],second['assertion_id']})
 def test_nonobject_revision_cannot_be_reported_as_no_impact(self):
  from seraph_platform.core import identifier
  f=self.f;_,source=f.add('valid unrelated source')
  corrupt=identifier()
  with f.store.transaction():
   f.store.db.execute('INSERT INTO assertions VALUES (?,?,1)',(corrupt,f.scope))
   f.store.db.execute('INSERT INTO assertion_revisions VALUES (?,?,1,?,?,1,?,?,?)',(corrupt,f.scope,'[]',source['source_id'],'Synthetic corruption','merge-corrupt',f.store.clock()))
  self.failure('MAPPING_INTEGRITY',self.read)
 def test_readonly_reader_and_revision_digest_change(self):
  f=self.f;reader=f.store.open_reader();self.addCleanup(reader.close)
  arguments=dict(source_entity_id=self.source,target_entity_id=self.target,expected_source_revision=1,expected_target_revision=1)
  first=EntityMergePreview(reader).preview(f.admin,f.scope,**arguments);self.assertEqual(reader.db.total_changes,0)
  f.add('memory newly linked',subject_id=self.source,predicate='value',object_value={'type':'number','value':8})
  second=EntityMergePreview(reader).preview(f.admin,f.scope,**arguments)
  self.assertNotEqual(first['plan_digest'],second['plan_digest']);self.assertEqual(reader.db.total_changes,0)
 def test_authenticated_http_requires_database_admin_and_token_ceiling(self):
  import hashlib,secrets,threading,http.client
  from seraph_platform.service import Credential,local_server
  f=self.f;tokens=[secrets.token_urlsafe(32) for _ in range(3)]
  credentials=[Credential(hashlib.sha256(token.encode()).hexdigest(),principal,frozenset({f.scope}),f.store.clock()+900,permissions=rights) for token,principal,rights in zip(tokens,(f.admin.principal_id,f.admin.principal_id,f.agent.principal_id),(frozenset({'read','admin'}),frozenset({'read'}),frozenset({'read','admin'})))]
  server=local_server(ToolService(f.store,credentials));thread=threading.Thread(target=server.serve_forever,kwargs={'poll_interval':.01},daemon=True);thread.start()
  try:
   body={'name':'entity_merge_preview','arguments':{'scope_id':f.scope,'source_entity_id':self.source,'target_entity_id':self.target,'expected_source_revision':1,'expected_target_revision':1}}
   before=f.store.db.total_changes
   for index in range(3):
    connection=http.client.HTTPConnection('127.0.0.1',server.server_port,timeout=5)
    try:
     connection.request('POST','/v1/tools/call',body=json.dumps(body),headers={'Authorization':'Bearer '+tokens[index],'Content-Type':'application/json'})
     response=connection.getresponse();value=json.loads(response.read())
     if index==0:self.assertEqual(response.status,200);self.assertFalse(value['result']['execution_available'])
     elif index==1:self.assertEqual(value['error'],'INSUFFICIENT_SCOPE')
     else:self.assertEqual(response.status,403);self.assertEqual(value['error'],'FORBIDDEN')
     self.assertEqual(response.getheader('Cache-Control'),'no-store')
    finally:connection.close()
   self.assertEqual(f.store.db.total_changes,before)
  finally:server.shutdown();thread.join(5);server.server_close()
 def test_existing_trilium_mappings_conflict_without_remote_calls(self):
  from seraph_platform.importer import OfflineImporter
  from seraph_platform.legacy_access import LegacyAccess
  from seraph_platform.trilium_mapping import TriliumMapping
  f=self.f;scope=f.store.create_scope(f.admin,'Merge mapping fixture')
  data={'entities':[{'entity_id':number,'name':'Host '+str(number),'entity_type':'host','noteId':'note-'+str(number)} for number in (1,2)],'facts':[],'relations':[],'fact_entities':[],'note_map':[],
        'notes':[{'noteId':'note-'+str(number),'title':'Host '+str(number),'type':'text','content':'Synthetic','attributes':[{'type':'label','name':'entityId','value':str(number)}]} for number in (1,2)]}
  OfflineImporter(f.store).import_data(f.admin,scope,instance_id='merge-fixture',data=data)
  access=LegacyAccess(f.store);sync=TriliumMapping(f.store);entities=[]
  for number in (1,2):
   entity=access.resolve(f.admin,scope,instance_id='merge-fixture',kind='entity',legacy_id=str(number))['targets'][0]['id'];entities.append(entity)
   document=sync.snapshot(f.admin,scope,entity)['document']
   bound=sync.bind(f.admin,scope,instance_id='merge-fixture',entity_id=entity,note_id='note-'+str(number),note_document=document,manual_html='',remote_revision='synthetic-1',operation_id='merge-map-'+str(number))
   sync.prepare(f.admin,scope,mapping_id=bound['mapping_id'],expected_revision=1,note_document=document,manual_html='',remote_revision='synthetic-1',operation_id='merge-plan-'+str(number))
  before=f.store.db.total_changes
  result=self.preview.preview(f.admin,scope,source_entity_id=entities[0],target_entity_id=entities[1],expected_source_revision=1,expected_target_revision=1)
  self.assertIn('TRILIUM_MAPPING_CONFLICT',result['blockers']);self.assertEqual(result['sync_mapping_counts'],{'source':1,'target':1});self.assertEqual(f.store.db.total_changes,before)
  tables={row['table']:row for row in result['dependent_references']['tables']}
  for table in ('trilium_sync_maps','trilium_sync_baselines','trilium_sync_plans'):
   self.assertEqual(tables[table]['rows'],2)
   self.assertEqual(tables[table]['source_rows'],1);self.assertEqual(tables[table]['target_rows'],1)
 def test_unknown_dependency_requires_explicit_reference_review(self):
  db=self.f.store.db
  db.execute('CREATE TABLE plugin_entity_link(id TEXT PRIMARY KEY,entity_id TEXT REFERENCES entities(id),scope_id TEXT)')
  db.execute('INSERT INTO plugin_entity_link VALUES (?,?,?)',('synthetic-link',self.source,self.f.scope));db.commit()
  before=db.total_changes;result=self.read()
  self.assertIn('UNCLASSIFIED_REFERENCE_REVIEW_REQUIRED',result['blockers'])
  self.assertIn('plugin_entity_link',result['reference_handling']['unclassified_tables'])
  self.assertFalse(result['reference_handling']['execution_available']);self.assertEqual(before,db.total_changes)
 def test_nested_writable_context_is_rejected(self):
  before=self.f.store.db.total_changes
  with self.f.store.transaction():self.failure('MERGE_PREVIEW_CONTEXT',self.read)
  self.assertEqual(self.f.store.db.total_changes,before)
 def test_preview_sql_connection_is_enforced_readonly(self):
  import sqlite3
  from unittest.mock import patch
  f=self.f;f.add('memory current',subject_id=self.source,predicate='value',object_value={'type':'number','value':1})
  before=f.store.db.total_changes;native=f.store._body
  def accidental_write(*args,**kwargs):
   f.store.db.execute('UPDATE entities SET type_key=type_key WHERE id=?',(self.source,))
   return native(*args,**kwargs)
  with patch.object(f.store,'_body',accidental_write),self.assertRaises(sqlite3.OperationalError):self.read()
  self.assertEqual(f.store.db.total_changes,before)
 def test_empty_impact_does_not_approve_merge_or_hide_missing_coverage(self):
  result=self.read();self.assertFalse(result['assertion_revisions']);self.assertFalse(result['execution_available'])
  self.assertIn('MERGE_APPLY_NOT_IMPLEMENTED',result['blockers']);self.assertIn('REFERENCE_CATALOG_INCOMPLETE',result['blockers'])
  for field in ('untyped_payloads','external_plugins'):self.assertFalse(result['coverage'][field])
 def test_key_inventory_limit_is_not_a_partial_key_list(self):
  f=self.f
  with f.store.transaction():
   for number in range(64):f.store.db.execute('INSERT INTO entity_keys VALUES (?,?,?,?)',(f.scope,'alias-fixture-'+str(number),'synthetic-key',self.source))
  self.failure('MERGE_PREVIEW_LIMIT',self.read)
