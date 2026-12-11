"""Read-only full component impacts; existing execution gates stay closed."""
import json,unittest
from unittest.mock import patch
from seraph_platform import PlatformError
from seraph_platform.core import encode
from seraph_platform.entity_redirects import EntityRedirects
from seraph_platform.entity_merge_preview import EntityMergePreview
import test_retrieval as fixtures

class MergeComponentTests(unittest.TestCase):
 def setUp(self):
  f=self.f=fixtures.RetrievalTests();f.setUp();self.addCleanup(f.doCleanups);self.ids=[]
  for n in range(4):self.ids.append(f.store.create_entity(f.admin,f.scope,namespace='component',external_key=str(n),type_key='host',name='SYNTHETIC_ALIAS_NAME',operation_id='component-'+str(n))['entity_id'])
 def link(self,source,target):
  f=self.f
  with f.store.transaction():EntityRedirects(f.store)._append_in_transaction(f.admin,f.scope,source_id=source,target_id=target,state='active',expected_redirect_revision=0,expected_source_revision=1,expected_target_revision=1,reason='Synthetic seeded identity',operation_id='link-'+source)
 def preview(self,source=None,target=None,**kw):
  f=self.f
  return EntityMergePreview(f.store).preview(f.admin,f.scope,source_entity_id=source or self.ids[0],target_entity_id=target or self.ids[2],expected_source_revision=1,expected_target_revision=1,**kw)
 def claim(self,subject,value=1):return self.f.add('SYNTHETIC_PRIVATE_BODY',subject_id=subject,predicate='value',object_value={'type':'number','value':value})
 def rejected(self,code,call):
  with self.assertRaises(PlatformError) as error:call()
  self.assertEqual(error.exception.code,code)
 def test_alias_assertions_and_fk_descendants_are_in_complete_inventory(self):
  f=self.f;claim,_=self.claim(self.ids[1]);self.link(self.ids[1],self.ids[0]);self.link(self.ids[3],self.ids[2])
  f.store.db.execute('CREATE TABLE alias_refs(id TEXT PRIMARY KEY,entity_id TEXT REFERENCES entities(id),scope_id TEXT)')
  f.store.db.execute('INSERT INTO alias_refs VALUES (?,?,?)',('alias-ref',self.ids[1],f.scope));before=f.store.db.total_changes
  result=self.preview();self.assertEqual(result['identity_components']['distinct_entities'],4);self.assertTrue(result['identity_components']['disjoint'])
  source_ids={item['entity_id'] for item in result['identity_components']['source']['members']};self.assertEqual(source_ids,set(self.ids[:2]))
  item=next(item for item in result['assertion_revisions'] if item['assertion_id']==claim['assertion_id']);self.assertEqual(item['source_roles'],[]);self.assertEqual(item['component_source_roles'],['subject_id'])
  table=next(item for item in result['dependent_references']['tables'] if item['table']=='alias_refs');self.assertEqual(table['source_rows'],1);self.assertEqual(table['target_rows'],0)
  typed=next(item for item in result['typed_references'] if item['table']=='entity_revisions');self.assertEqual(typed['source_rows'],2);self.assertEqual(typed['target_rows'],2)
  self.assertFalse(result['execution_available']);self.assertEqual(before,f.store.db.total_changes)
  self.assertNotIn('SYNTHETIC_ALIAS_NAME',json.dumps(result));self.assertNotIn('SYNTHETIC_PRIVATE_BODY',json.dumps(result))
 def test_accepted_alias_endpoint_is_marked_for_review(self):
  claim,_=self.claim(self.ids[1]);f=self.f
  f.store.accept(f.admin,f.scope,claim['assertion_id'],assertion_revision=1,expected_assertion_revision=1,expected_acceptance_revision=0,reason='Synthetic',operation_id='accept-alias')
  self.link(self.ids[1],self.ids[0]);result=self.preview();self.assertIn('ACCEPTED_KNOWLEDGE_REVIEW_REQUIRED',result['blockers'])
  self.assertTrue(result['assertion_revisions'][0]['accepted'])
 def test_historical_reserved_key_collision_across_aliases_is_not_missed(self):
  f=self.f;first,source=self.claim(self.ids[1],1)
  f.store.revise_assertion(f.admin,f.scope,first['assertion_id'],body={'text':'SYNTHETIC_PRIVATE_BODY','subject_id':self.ids[1],'predicate':'value','object_value':{'type':'number','value':2}},source_id=source['source_id'],source_revision=1,expected_revision=1,reason='Synthetic revision',operation_id='alias-history-revise')
  second,_=self.claim(self.ids[3],1);self.link(self.ids[1],self.ids[0]);self.link(self.ids[3],self.ids[0])
  result=self.preview();self.assertIn('ASSERTION_IDENTITY_COLLISION',result['blockers'])
  pairs={frozenset((row['assertion_id'],row['other_assertion_id'])) for row in result['identity_collisions']};self.assertIn(frozenset((first['assertion_id'],second['assertion_id'])),pairs)
  self.assertEqual(result['projected_reserved_keys']['reserved_keys'],3);self.assertEqual(result['projected_reserved_keys']['projected_keys'],2)
 def test_component_metadata_changes_invalidate_plan_without_plain_key_output(self):
  self.link(self.ids[1],self.ids[0]);before=self.preview()
  self.f.store.db.execute('INSERT INTO entity_keys VALUES (?,?,?,?)',(self.f.scope,'extra-component','SYNTHETIC_PRIVATE_KEY',self.ids[1]))
  after=self.preview();self.assertNotEqual(before['plan_digest'],after['plan_digest']);self.assertNotIn('SYNTHETIC_PRIVATE_KEY',json.dumps(after))
 def test_same_component_and_noncanonical_selection_are_explicit_blockers(self):
  self.link(self.ids[1],self.ids[0]);result=self.preview(source=self.ids[1],target=self.ids[0])
  self.assertFalse(result['identity_components']['disjoint']);self.assertIn('SAME_CANONICAL_IDENTITY',result['blockers']);self.assertIn('CANONICAL_ENDPOINT_REQUIRED',result['blockers'])
 def test_alias_budget_and_revision_budget_never_return_partial_inventory(self):
  self.claim(self.ids[1],1);self.claim(self.ids[3],2);self.link(self.ids[1],self.ids[0]);self.link(self.ids[3],self.ids[2])
  self.rejected('MERGE_PREVIEW_LIMIT',lambda:self.preview(max_revisions=1))
  with patch('seraph_platform.assertion_identity.ALIAS_LIMIT',1):self.rejected('MERGE_PREVIEW_LIMIT',self.preview)
 def test_key_budget_applies_to_old_alias_members_not_only_roots(self):
  self.link(self.ids[1],self.ids[0])
  with self.f.store.transaction():
   for n in range(64):self.f.store.db.execute('INSERT INTO entity_keys VALUES (?,?,?,?)',(self.f.scope,'alias-extra',str(n),self.ids[1]))
  self.rejected('MERGE_PREVIEW_LIMIT',self.preview)
 def test_schema_admissible_but_invalid_reserved_identity_is_refused(self):
  claim,_=self.claim(self.ids[1]);self.link(self.ids[1],self.ids[0])
  row=self.f.store.db.execute('SELECT identity_key FROM assertion_keys WHERE assertion_id=?',(claim['assertion_id'],)).fetchone();key=json.loads(row[0]);key['object_value']={'type':'number','value':True}
  self.f.store.db.execute('INSERT INTO assertion_keys VALUES (?,?,?)',(self.f.scope,encode(key),claim['assertion_id']))
  self.rejected('MAPPING_INTEGRITY',self.preview)

 def test_target_alias_self_relation_is_in_complete_projection_review(self):
  f=self.f
  claim,_=f.add('Synthetic target relation',subject_id=self.ids[2],predicate='uses',object_entity_id=self.ids[3])
  self.link(self.ids[3],self.ids[2]);result=self.preview()
  self.assertIn('SELF_RELATION_REVIEW_REQUIRED',result['blockers'])
  item=next(item for item in result['assertion_revisions'] if item['assertion_id']==claim['assertion_id'])
  self.assertEqual(item['source_roles'],[]);self.assertEqual(item['projection_roles'],['object_entity_id'])

 def test_target_alias_accepted_version_requires_projection_review(self):
  f=self.f;claim,_=self.claim(self.ids[3])
  f.store.accept(f.admin,f.scope,claim['assertion_id'],assertion_revision=1,expected_assertion_revision=1,expected_acceptance_revision=0,reason='Synthetic target acceptance',operation_id='accept-target-alias')
  self.link(self.ids[3],self.ids[2]);result=self.preview()
  self.assertIn('ACCEPTED_KNOWLEDGE_REVIEW_REQUIRED',result['blockers'])

 def test_target_root_unchanged_version_needs_no_projection_review(self):
  f=self.f;claim,_=self.claim(self.ids[2])
  f.store.accept(f.admin,f.scope,claim['assertion_id'],assertion_revision=1,expected_assertion_revision=1,expected_acceptance_revision=0,reason='Synthetic root acceptance',operation_id='accept-target-root')
  self.link(self.ids[3],self.ids[2]);result=self.preview()
  self.assertNotIn('ACCEPTED_KNOWLEDGE_REVIEW_REQUIRED',result['blockers'])
  self.assertEqual(result['assertion_revisions'][0]['projection_roles'],[])

class ImportedAliasComponentTests(unittest.TestCase):
 def test_imported_alias_note_mapping_is_counted_under_its_canonical_component(self):
  import test_trilium_mapping as fixtures
  f=fixtures.TriliumMappingTests();f.setUp();self.addCleanup(f.doCleanups)
  original=f.store.get_entity(f.session,f.scope,f.entity);roots=[]
  for key in ('root','target'):
   roots.append(f.store.create_entity(f.session,f.scope,namespace='component-sync',external_key=key,type_key=original['type_key'],name='Synthetic',operation_id='component-sync-'+key)['entity_id'])
  with f.store.transaction():EntityRedirects(f.store)._append_in_transaction(f.session,f.scope,source_id=f.entity,target_id=roots[0],state='active',expected_redirect_revision=0,expected_source_revision=original['current_revision'],expected_target_revision=1,reason='Synthetic imported alias',operation_id='component-imported-link')
  before=f.store.db.total_changes
  result=EntityMergePreview(f.store).preview(f.session,f.scope,source_entity_id=roots[0],target_entity_id=roots[1],expected_source_revision=1,expected_target_revision=1)
  self.assertEqual(result['sync_mapping_counts'],{'source':1,'target':0})
  mapping=next(row for row in result['dependent_references']['tables'] if row['table']=='trilium_sync_maps');self.assertEqual(mapping['source_rows'],1)
  self.assertTrue(any(row['table']=='legacy_refs' and row['source_rows'] for row in result['dependent_references']['tables']))
  self.assertEqual(before,f.store.db.total_changes);self.assertFalse(result['execution_available'])
