"""Only synthetic transports; identity metadata never rewrites embedded content."""
import unittest
import test_vector_index as fixtures
from seraph_platform.context import MemoryContext
from seraph_platform.context_pins import ContextPins
from seraph_platform.resident_summary import ResidentSummary
from test_resident_summary import FakeModel

class SemanticContextIdentityTests(unittest.TestCase):
 def setUp(self):
  f=self.f=fixtures.VectorTests();f.setUp();self.addCleanup(f.doCleanups);self.ids=[]
  for n in range(2):self.ids.append(f.store.create_entity(f.admin,f.scope,namespace='semantic-id',external_key=str(n),type_key='host',name='Synthetic',operation_id='semantic-id-'+str(n))['entity_id'])
  self.claim,_=f.add('dog memory stable identity',subject_id=self.ids[0],predicate='value',object_value={'type':'string','value':'ready'})
  f.build(self.claim,operation='identity-vector')
 def redirect(self):
  f=self.f
  with f.store.transaction():
   f.store.db.execute('INSERT INTO entity_redirect_revisions VALUES (?,?,1,?,?,?,?,?)',(self.ids[0],f.scope,self.ids[1],'active','Synthetic','semantic-redirect',0))
   f.store.db.execute('INSERT INTO entity_redirect_heads VALUES (?,?,1)',(self.ids[0],f.scope))
 def accept_and_pin(self):
  f=self.f;f.store.set_grants(f.admin,f.agent.principal_id,f.scope,['read','write','work'])
  f.store.accept(f.admin,f.scope,self.claim['assertion_id'],assertion_revision=1,expected_assertion_revision=1,expected_acceptance_revision=0,reason='Synthetic',operation_id='identity-accept')
  ref={'assertion_id':self.claim['assertion_id'],'assertion_revision':1,'acceptance_revision':1}
  ContextPins(f.store).set(f.agent,f.scope,references=[ref],expected_revision=0,reason='Synthetic',operation_id='identity-pin')
  return ref
 def check(self,item):
  self.assertTrue(item['requires_identity_review']);self.assertEqual(item['entity_resolution']['endpoints']['subject_id']['canonical_id'],self.ids[1])
 def test_semantic_and_fusion_preserve_bodies_scores_and_embedding_provenance(self):
  f=self.f;original=f.index.search(f.agent,f.scope,query='dog');self.redirect();before=f.store.db.total_changes
  for query in (lambda:f.index.search(f.agent,f.scope,query='dog'),lambda:f.index.hybrid_search(f.agent,f.scope,query='dog',use_semantic=True)):
   calls=f.transport.calls;result=query();self.assertEqual(f.transport.calls,calls+1)
   item=next(i for i in result['items'] if i['assertion_id']==self.claim['assertion_id']);self.check(item);self.assertEqual(item['body']['subject_id'],self.ids[0])
  self.assertEqual(f.store.db.total_changes,before);self.assertEqual(original['items'][0]['score'],1.)
 def test_identity_change_during_synthetic_embedding_is_observed_after_network(self):
  f=self.f
  def hook():f.transport.hook=None;self.redirect()
  f.transport.hook=hook
  result=f.index.search(f.agent,f.scope,query='dog');self.check(result['items'][0])
 def test_default_hybrid_keeps_no_model_boundary_and_annotation(self):
  f=self.f;self.redirect();calls=f.transport.calls
  result=f.index.hybrid_search(f.agent,f.scope,query='identity');self.check(result['items'][0]);self.assertFalse(result['model_called']);self.assertEqual(calls,f.transport.calls)
 def test_search_context_does_not_drop_l2_identity_warning(self):
  f=self.f;self.redirect();before=f.store.db.total_changes
  result=MemoryContext(f.store).build(f.agent,f.scope,task='identity',include_l2=True)
  item=result['items'][0];self.check(item);self.assertTrue(item['needs_verification']);self.assertEqual(item['content'],'dog memory stable identity');self.assertEqual(before,f.store.db.total_changes)
 def test_pinned_l3_keeps_identity_review_without_changing_acceptance(self):
  ref=self.accept_and_pin();self.redirect();f=self.f;before=f.store.db.total_changes
  result=MemoryContext(f.store).build(f.agent,f.scope,task='nonmatching')
  item=result['items'][0];self.check(item);self.assertTrue(item['pinned']);self.assertTrue(item['needs_verification']);self.assertEqual(item['acceptance_revision'],ref['acceptance_revision']);self.assertEqual(item['section'],'L3');self.assertEqual(before,f.store.db.total_changes)
 def test_resident_summary_retains_review_for_its_original_citations(self):
  ref=self.accept_and_pin();f=self.f;model=FakeModel();api=ResidentSummary(f.store,transport=model)
  api.enqueue(f.agent,f.scope,expected_pin_revision=1,expected_model_revision=1,operation_id='identity-summary',target_chars=64)
  self.assertEqual(api.run_one(f.agent,f.scope)['state'],'succeeded');self.redirect();before=f.store.db.total_changes;calls=model.calls
  result=MemoryContext(f.store).build(f.agent,f.scope,task='nonmatching',include_resident_summary=True)
  item=result['items'][0];self.assertEqual(item['section'],'resident_summary');self.assertTrue(item['requires_identity_review']);self.assertTrue(item['needs_verification'])
  self.assertEqual(item['identity_reviews'][0]['knowledge_reference'],ref);self.assertEqual(item['identity_reviews'][0]['entity_resolution']['endpoints']['subject_id']['canonical_id'],self.ids[1]);self.assertEqual(item['content'],'stable');self.assertEqual(model.calls,calls);self.assertEqual(before,f.store.db.total_changes)

 def test_direct_pin_and_summary_reads_keep_fresh_identity_warnings(self):
  ref=self.accept_and_pin();f=self.f;model=FakeModel();api=ResidentSummary(f.store,transport=model)
  api.enqueue(f.agent,f.scope,expected_pin_revision=1,expected_model_revision=1,operation_id='direct-identity-summary',target_chars=64)
  self.assertEqual(api.run_one(f.agent,f.scope)['state'],'succeeded');original=api.get(f.agent,f.scope)
  self.assertNotIn('requires_identity_review',original);self.redirect();before=f.store.db.total_changes;calls=model.calls
  resolved=ContextPins(f.store).resolve(f.agent,f.scope);self.check(resolved['items'][0])
  inspected=ContextPins(f.store).inspect(f.agent,f.scope);self.check(inspected['items'][0])
  result=api.get(f.agent,f.scope)
  self.assertEqual(result['state'],'ready');self.assertEqual(result['content'],original['content']);self.assertEqual(result['report'],original['report'])
  self.assertEqual(result['references'],[ref]);self.assertTrue(result['needs_verification']);self.assertFalse(result['independent_evidence'])
  self.assertEqual(result['identity_reviews'][0]['knowledge_reference'],ref)
  self.assertEqual(result['identity_reviews'][0]['entity_resolution']['endpoints']['subject_id']['canonical_id'],self.ids[1])
  self.assertEqual(model.calls,calls);self.assertEqual(before,f.store.db.total_changes)
  with f.store.transaction():
   f.store.db.execute('INSERT INTO entity_redirect_revisions VALUES (?,?,2,NULL,?,?,?,?)',(self.ids[0],f.scope,'released','Synthetic','summary-release',0))
   f.store.db.execute('UPDATE entity_redirect_heads SET revision=2 WHERE source_id=?',(self.ids[0],))
  self.assertEqual(api.get(f.agent,f.scope),original)
  self.assertNotIn('requires_identity_review',ContextPins(f.store).inspect(f.agent,f.scope)['items'][0])

 def test_uncited_pin_identity_change_does_not_misattribute_summary_warning(self):
  ref=self.accept_and_pin();f=self.f
  other,_=f.add('memory stable other')
  f.store.accept(f.admin,f.scope,other['assertion_id'],assertion_revision=1,expected_assertion_revision=1,expected_acceptance_revision=0,reason='Synthetic other',operation_id='accept-other-summary')
  first={'assertion_id':other['assertion_id'],'assertion_revision':1,'acceptance_revision':1}
  ContextPins(f.store).set(f.agent,f.scope,references=[first,ref],expected_revision=1,reason='Synthetic two inputs',operation_id='two-summary-pins')
  api=ResidentSummary(f.store,transport=FakeModel())
  api.enqueue(f.agent,f.scope,expected_pin_revision=2,expected_model_revision=1,operation_id='summary-first-only',target_chars=64)
  self.assertEqual(api.run_one(f.agent,f.scope)['state'],'succeeded');self.redirect()
  result=api.get(f.agent,f.scope)
  self.assertEqual(result['report']['items'][0]['evidence'][0]['knowledge_reference'],first)
  self.assertNotIn('requires_identity_review',result)
  self.assertTrue(ContextPins(f.store).resolve(f.agent,f.scope)['items'][1]['requires_identity_review'])
