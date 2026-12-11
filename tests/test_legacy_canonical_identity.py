"""Actual Hermes alias -> authenticated loopback -> native redirect guards."""
import unittest
import test_legacy_entity_tools as fixtures

class LegacyCanonicalTests(unittest.TestCase):
 def setUp(self):
  h=self.h=fixtures.LegacyEntityToolTests();h.setUp();self.addCleanup(h.doCleanups)
  self.original=h.read();self.source=self.original['native_entity_id'];self.store=h.store
  self.target=self.store.create_entity(h.owner,h.scope,namespace='fixture-canonical',external_key='target',type_key='service',name='Canonical service',operation_id='legacy-canonical-target')['entity_id']
 def redirect(self):
  h=self.h
  with self.store.transaction():
   self.store.db.execute('INSERT INTO entity_redirect_revisions VALUES (?,?,1,?,?,?,?,?)',(self.source,h.scope,self.target,'active','Synthetic','legacy-redirect',0))
   self.store.db.execute('INSERT INTO entity_redirect_heads VALUES (?,?,1)',(self.source,h.scope))
 def test_hermes_read_preserves_original_id_and_adds_canonical_metadata(self):
  self.redirect();before=self.store.db.total_changes;result=self.h.read()
  self.assertEqual(result['native_entity_id'],self.source);self.assertEqual(result['canonical_entity_id'],self.target)
  self.assertEqual(result['entity_revision'],self.original['entity_revision']);self.assertTrue(result['requires_identity_review']);self.assertTrue(result['legacy_edit_blocked']);self.assertFalse(result['entity_resolution']['identity_verification_transferred']);self.assertEqual(before,self.store.db.total_changes)
 def test_previously_read_revision_cannot_modify_redirected_source_or_target(self):
  self.redirect();before=self.store.db.total_changes;result=self.h.change(tool_call_id='stale-source-edit')
  self.assertEqual(result['error'],'CLIENT_REMOTE_ERROR');self.assertEqual(before,self.store.db.total_changes)
  self.assertEqual(self.store.get_entity(self.h.owner,self.h.scope,self.source)['type_key'],self.original['entity_type']);self.assertEqual(self.store.get_entity(self.h.owner,self.h.scope,self.target)['type_key'],'service')
 def test_fresh_read_still_requires_explicit_identity_review_before_retype(self):
  self.redirect();self.h.read();result=self.h.change(tool_call_id='fresh-redirect-edit')
  self.assertEqual(result['error'],'CLIENT_REMOTE_ERROR')
 def test_legacy_resolve_preserves_import_mapping_and_original_revision(self):
  self.redirect();result=self.h.client.call('legacy_resolve',dict(instance_id='fixture',kind='entity',legacy_id='1'))
  target=result['targets'][0];self.assertEqual(target['id'],self.source);self.assertEqual(target['canonical_id'],self.target);self.assertTrue(result['identity_only']);self.assertFalse(result['retrieval_approved'])
  self.assertEqual(self.store.db.execute("SELECT entity_id FROM legacy_refs WHERE kind='entity' AND legacy_id='1'").fetchone()[0],self.source)
 def test_release_removes_redirect_warning_without_rewriting_import(self):
  self.redirect()
  with self.store.transaction():
   self.store.db.execute('INSERT INTO entity_redirect_revisions VALUES (?,?,2,NULL,?,?,?,?)',(self.source,self.h.scope,'released','Synthetic','legacy-release',0))
   self.store.db.execute('UPDATE entity_redirect_heads SET revision=2 WHERE source_id=?',(self.source,))
  result=self.h.read();self.assertEqual(result,self.original)
 def test_completed_pre_redirect_operation_replays_original_receipt(self):
  saved=self.h.change(tool_call_id='completed-before-redirect');self.assertTrue(saved['updated']);self.redirect()
  before=self.store.db.total_changes;self.assertEqual(self.h.change(tool_call_id='completed-before-redirect'),saved);self.assertEqual(before,self.store.db.total_changes)

 def test_native_retype_reports_identity_review_without_any_write(self):
  from seraph_platform import PlatformError
  self.redirect();before=self.store.db.total_changes
  with self.assertRaises(PlatformError) as error:
   self.h.entities.retype(self.h.agent,self.h.scope,instance_id='fixture',entity_id=1,entity_type='resource',expected_revision=self.original['entity_revision'],reason='Synthetic',operation_id='native-redirect-edit')
  self.assertEqual(error.exception.code,'CANONICAL_IDENTITY_REVIEW_REQUIRED');self.assertEqual(before,self.store.db.total_changes)

 def test_hermes_fact_list_adds_link_review_without_changing_content_or_versions(self):
  original=self.h.f.read();self.redirect();before=self.store.db.total_changes;result=self.h.f.read()
  first=result['facts'][0];old=original['facts'][0]
  self.assertTrue(first['requires_identity_review']);review=first['entity_identity_reviews'][0]
  self.assertEqual(review['requested_id'],self.source);self.assertEqual(review['canonical_id'],self.target)
  self.assertFalse(review['identity_verification_transferred'])
  for key in old:self.assertEqual(first[key],old[key])
  self.assertEqual(len(result['facts']),len(original['facts']));self.assertEqual(before,self.store.db.total_changes)

 def test_relation_resolve_preserves_assertion_id_and_marks_canonical_endpoint(self):
  from seraph_platform.importer import OfflineImporter
  scope=self.store.create_scope(self.h.owner,'Synthetic relation scope')
  OfflineImporter(self.store).import_data(self.h.owner,scope,instance_id='relations',data={
   'entities':[{'entity_id':1,'name':'Left','entity_type':'service'},{'entity_id':2,'name':'Right','entity_type':'service'}],
   'facts':[], 'relations':[{'relation_id':3,'source_entity':1,'target_entity':2,'relation':'uses'}]})
  from seraph_platform.legacy_access import LegacyAccess
  from seraph_platform.entity_redirects import EntityRedirects
  access=LegacyAccess(self.store);original=access.resolve(self.h.owner,scope,instance_id='relations',kind='relation',legacy_id='3')
  left=access.resolve(self.h.owner,scope,instance_id='relations',kind='entity',legacy_id='1')['targets'][0]['id']
  right=access.resolve(self.h.owner,scope,instance_id='relations',kind='entity',legacy_id='2')['targets'][0]['id']
  with self.store.transaction():
   EntityRedirects(self.store)._append_in_transaction(self.h.owner,scope,source_id=left,target_id=right,state='active',expected_redirect_revision=0,expected_source_revision=1,expected_target_revision=1,reason='Synthetic relation identity',operation_id='relation-identity')
  before=self.store.db.total_changes;result=access.resolve(self.h.owner,scope,instance_id='relations',kind='relation',legacy_id='3');item=result['targets'][0]
  for key,value in original['targets'][0].items():self.assertEqual(item[key],value)
  self.assertEqual(item['entity_resolution']['endpoints']['subject_id']['canonical_id'],right)
  self.assertFalse(item['entity_resolution']['assertion_body_rewritten']);self.assertFalse(result['retrieval_approved']);self.assertEqual(before,self.store.db.total_changes)

 def test_hermes_canonical_name_probe_reaches_original_imported_link(self):
  import json
  self.redirect();before=self.store.db.total_changes
  result=json.loads(self.h.provider.handle_tool_call('fact_store',{'action':'probe','entity':'Canonical service'}))
  self.assertEqual([item['fact_id'] for item in result['results']],[7])
  self.assertEqual(result['results'][0]['entity_identity_reviews'][0]['canonical_id'],self.target)
  self.assertEqual(before,self.store.db.total_changes)

class NoteCanonicalTests(unittest.TestCase):
 def test_note_overlay_preserves_old_binding_with_identity_review(self):
  import test_legacy_access as access_fixtures
  from seraph_platform.entity_redirects import EntityRedirects
  f=access_fixtures.LegacyTests();f.setUp();self.addCleanup(f.doCleanups);f.apply()
  original=f.access.note_targets(f.agent,f.scope,instance_id='fixture',note_id='unbound');source=original['entity_ids'][0]
  target=f.store.create_entity(f.session,f.scope,namespace='note-canonical',external_key='target',type_key='service',name='Target',operation_id='note-target')['entity_id']
  with f.store.transaction():
   EntityRedirects(f.store)._append_in_transaction(f.session,f.scope,source_id=source,target_id=target,state='active',expected_redirect_revision=0,expected_source_revision=1,expected_target_revision=1,reason='Synthetic note identity',operation_id='note-identity')
  before=f.store.db.total_changes;result=f.access.note_targets(f.agent,f.scope,instance_id='fixture',note_id='unbound')
  for key,value in original.items():self.assertEqual(result[key],value)
  self.assertEqual(result['entity_identity_reviews'][0]['canonical_id'],target);self.assertFalse(result['retrieval_approved']);self.assertEqual(before,f.store.db.total_changes)
  f.store.set_grants(f.session,f.agent.principal_id,f.scope,[])
  from seraph_platform import PlatformError
  with self.assertRaises(PlatformError):f.access.note_targets(f.agent,f.scope,instance_id='fixture',note_id='unbound')

 def test_note_assertion_binding_adds_metadata_without_exposing_body(self):
  import test_legacy_access as access_fixtures
  from seraph_platform.entity_redirects import EntityRedirects
  f=access_fixtures.LegacyTests();f.setUp();self.addCleanup(f.doCleanups);f.apply()
  source=f.resolve()['targets'][0]['id']
  target=f.store.create_entity(f.session,f.scope,namespace='note-assertion',external_key='target',type_key='service',name='Target',operation_id='note-assertion-target')['entity_id']
  evidence=f.store.record_source(f.session,f.scope,system='synthetic',external_id='note',content='SYNTHETIC_PRIVATE_NOTE_BODY',operation_id='note-evidence')
  claim=f.store.create_assertion(f.session,f.scope,body={'text':'SYNTHETIC_PRIVATE_NOTE_BODY','subject_id':source,'predicate':'state','object_value':{'type':'string','value':'ready'}},source_id=evidence['source_id'],source_revision=1,operation_id='note-assertion')
  f.store.db.execute('INSERT INTO trilium_bindings(batch_id,note_id,scope_id,target_kind,target_id,assertion_id) VALUES (?,?,?,?,?,?)',(f.batch,'unbound',f.scope,'assertion',claim['assertion_id'],claim['assertion_id']))
  with f.store.transaction():
   EntityRedirects(f.store)._append_in_transaction(f.session,f.scope,source_id=source,target_id=target,state='active',expected_redirect_revision=0,expected_source_revision=1,expected_target_revision=1,reason='Synthetic note identity',operation_id='note-assertion-identity')
  before=f.store.db.total_changes;result=f.access.note_targets(f.agent,f.scope,instance_id='fixture',note_id='unbound')
  self.assertEqual(result['assertion_ids'],[claim['assertion_id']]);review=result['assertion_identity_reviews'][0]
  self.assertEqual(review['revision'],1);self.assertEqual(review['entity_resolution']['endpoints']['subject_id']['canonical_id'],target)
  self.assertNotIn('SYNTHETIC_PRIVATE_NOTE_BODY',str(result));self.assertEqual(before,f.store.db.total_changes)
