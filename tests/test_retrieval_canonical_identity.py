import unittest
from seraph_platform import PlatformError
from seraph_platform.retrieval import Retrieval
import test_retrieval as fixtures

class RetrievalCanonicalTests(unittest.TestCase):
 def setUp(self):
  f=self.f=fixtures.RetrievalTests();f.setUp();self.addCleanup(f.doCleanups);self.ids=[]
  for n in range(2):self.ids.append(f.store.create_entity(f.admin,f.scope,namespace='search-id',external_key=str(n),type_key='host',name='Synthetic',operation_id='search-id-'+str(n))['entity_id'])
  self.claims=[f.add('memory original '+str(n),subject_id=self.ids[0],predicate='value',object_value={'type':'number','value':n})[0] for n in range(3)]
 def redirect(self):
  f=self.f
  with f.store.transaction():
   f.store.db.execute('INSERT INTO entity_redirect_revisions VALUES (?,?,1,?,?,?,?,?)',(self.ids[0],f.scope,self.ids[1],'active','Synthetic','search-redirect',0))
   f.store.db.execute('INSERT INTO entity_redirect_heads VALUES (?,?,1)',(self.ids[0],f.scope))
 def release(self):
  f=self.f
  with f.store.transaction():
   f.store.db.execute('INSERT INTO entity_redirect_revisions VALUES (?,?,2,NULL,?,?,?,?)',(self.ids[0],f.scope,'released','Synthetic','search-release',0))
   f.store.db.execute('UPDATE entity_redirect_heads SET revision=2 WHERE source_id=?',(self.ids[0],))
 def test_original_body_and_evidence_stay_immutable_with_fresh_annotations(self):
  f=self.f;original=f.search();self.redirect();before=f.store.db.total_changes;result=f.search()
  self.assertEqual([i['assertion_id'] for i in original['items']],[i['assertion_id'] for i in result['items']])
  for old,item in zip(original['items'],result['items']):
   self.assertEqual(old['body'],item['body']);self.assertEqual(old['evidence'],item['evidence']);self.assertTrue(item['requires_identity_review'])
   endpoint=item['entity_resolution']['endpoints']['subject_id'];self.assertEqual(endpoint['original_id'],self.ids[0]);self.assertEqual(endpoint['canonical_id'],self.ids[1]);self.assertFalse(item['entity_resolution']['identity_verification_transferred'])
  self.assertEqual(before,f.store.db.total_changes)
 def test_new_redirect_invalidates_existing_cursor_without_outbox_event(self):
  f=self.f;page=f.search(limit=1);watermark=page['watermark'];self.redirect()
  self.assertEqual(f.search(limit=1)['watermark'],watermark)
  with self.assertRaises(PlatformError) as error:f.search(limit=1,cursor=page['next_cursor'])
  self.assertEqual(error.exception.code,'CURSOR_STALE')
 def test_release_invalidates_cursor_and_drops_annotations(self):
  f=self.f;self.redirect();page=f.search(limit=1);self.release()
  with self.assertRaises(PlatformError) as error:f.search(limit=1,cursor=page['next_cursor'])
  self.assertEqual(error.exception.code,'CURSOR_STALE');self.assertNotIn('entity_resolution',f.search()['items'][0])
 def test_pagination_with_unchanged_identity_still_works(self):
  f=self.f;self.redirect();first=f.search(limit=1);second=f.search(limit=1,cursor=first['next_cursor'])
  self.assertNotEqual(first['items'][0]['assertion_id'],second['items'][0]['assertion_id']);self.assertIn('entity_resolution',second['items'][0])
 def test_l3_annotations_never_transfer_acceptance(self):
  f=self.f;claim=self.claims[0]
  f.store.accept(f.admin,f.scope,claim['assertion_id'],assertion_revision=1,expected_assertion_revision=1,expected_acceptance_revision=0,reason='Synthetic',operation_id='accept-search')
  self.redirect();result=f.search(layer='L3');self.assertEqual(result['total'],1)
  item=result['items'][0];self.assertEqual(item['revision'],1);self.assertEqual(item['acceptance_revision'],1);self.assertTrue(item['requires_identity_review']);self.assertEqual(item['body']['subject_id'],self.ids[0])
 def test_live_scope_revocation_still_precedes_annotation(self):
  f=self.f;self.redirect();f.store.set_grants(f.admin,f.agent.principal_id,f.scope,[])
  with self.assertRaises(PlatformError):f.search()

 def test_projection_hits_do_not_retain_mutated_identity_annotations(self):
  f=self.f;self.redirect();reader=f.store.open_reader();self.addCleanup(reader.close);api=Retrieval(reader,result_projection=True)
  def search():return api.search(f.agent,f.scope,query='memory')
  first=search();first['items'][0]['entity_resolution']['endpoints']['subject_id']['canonical_id']='caller-edit'
  second=search();self.assertEqual(second['items'][0]['entity_resolution']['endpoints']['subject_id']['canonical_id'],self.ids[1])
  self.assertGreater(api._projection.statistics()['hits'],0)
  self.release();self.assertNotIn('entity_resolution',search()['items'][0]);self.assertEqual(reader.db.total_changes,0)
 def test_missing_identity_tracking_refuses_cursor_proof(self):
  f=self.f;self.redirect();f.store.db.execute('DROP TRIGGER read_mutation_track_entity_redirect_heads_update')
  with self.assertRaises(PlatformError) as error:f.search()
  self.assertEqual(error.exception.code,'ENTITY_REDIRECT_INTEGRITY')
