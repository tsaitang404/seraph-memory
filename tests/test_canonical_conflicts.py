"""Canonical comparison does not relax native qualification or raw budgets."""
import unittest
from seraph_platform.promotion_conflicts import PromotionConflicts
from seraph_platform.predicate_policy import PredicatePolicy
import test_retrieval as fixtures

class CanonicalConflictTests(unittest.TestCase):
 def setUp(self):
  f=self.f=fixtures.RetrievalTests();f.setUp();self.addCleanup(f.doCleanups);self.ids=[]
  for n in range(3):self.ids.append(f.store.create_entity(f.admin,f.scope,namespace='conflict-id',external_key=str(n),type_key='host',name='Synthetic',operation_id='conflict-id-'+str(n))['entity_id'])
 def add(self,subject,number=1,**kw):return self.f.add('memory structured '+str(self.f.counter+1),subject_id=subject,predicate='value',object_value={'type':'number','value':number},**kw)
 def edge(self,a,b):
  f=self.f
  with f.store.transaction():
   f.store.db.execute('INSERT INTO entity_redirect_revisions VALUES (?,?,1,?,?,?,?,?)',(a,f.scope,b,'active','Synthetic','conflict-edge-'+a,0))
   f.store.db.execute('INSERT INTO entity_redirect_heads VALUES (?,?,1)',(a,f.scope))
 def check(self,claim):
  f=self.f
  with f.store.transaction(read_only=True):
   record=f.store.get_assertion(f.agent,f.scope,claim['assertion_id'])
   return PromotionConflicts(f.store).check(f.agent,f.scope,record)
 def test_opposite_claims_across_original_subjects_hold_without_rewriting(self):
  a,b,_=self.ids;first,_=self.add(a);other,_=self.add(b,polarity='negative');self.edge(a,b);before=self.f.store.db.total_changes
  result=self.check(first);self.assertTrue(result['complete']);self.assertEqual(result['conflicting_counterpart_count'],1);self.assertFalse(result['verified_contradiction'])
  self.assertEqual(result['conflicts'][0]['assertion_id'],other['assertion_id']);self.assertTrue(result['identity_projection']);self.assertEqual(before,self.f.store.db.total_changes)
  self.assertEqual(self.f.store.get_assertion(self.f.admin,self.f.scope,first['assertion_id'])['body']['subject_id'],a)
 def test_target_aliases_compare_as_same_target_for_opposite_polarity(self):
  a,b,c=self.ids;f=self.f
  first,_=f.add('memory target positive',subject_id=c,predicate='uses',object_entity_id=a)
  f.add('memory target negative',subject_id=c,predicate='uses',object_entity_id=b,polarity='negative');self.edge(a,b)
  self.assertEqual(self.check(first)['conflicting_counterpart_count'],1)
 def test_single_predicate_compares_values_across_subject_aliases(self):
  a,b,_=self.ids;first,_=self.add(a,1);self.add(b,2);self.edge(a,b)
  PredicatePolicy(self.f.store).configure(self.f.admin,self.f.scope,values={'predicates':{'value':'single'}},expected_revision=0,reason='Synthetic',operation_id='single-alias')
  self.assertEqual(self.check(first)['conflicts'][0]['reason'],'different_values_explicit_single_predicate')
 def test_stale_source_does_not_become_eligible_through_identity(self):
  a,b,_=self.ids;first,_=self.add(a);_,source=self.add(b,polarity='negative');self.edge(a,b)
  self.f.store.record_source(self.f.admin,self.f.scope,system='test',external_id='2',content='Changed',expected_revision=1,operation_id='source-stale')
  result=self.check(first);self.assertEqual(result['checked_counterparts'],0);self.assertEqual(result['conflicting_counterpart_count'],0)
 def test_future_counterpart_is_excluded_by_native_time_guard(self):
  a,b,_=self.ids;first,_=self.add(a);self.add(b,polarity='negative',valid_from='2099-01-01T00:00:00Z');self.edge(a,b)
  self.assertEqual(self.check(first)['checked_counterparts'],0)
 def test_combined_alias_raw_budget_counts_excluded_self_and_future_rows(self):
  a,b,_=self.ids;first,_=self.add(a)
  with self.f.store.transaction():
   for n in range(500):self.add(a if n%2 else b,n+2,valid_from='2099-01-01T00:00:00Z')
  self.edge(a,b);result=self.check(first)
  self.assertFalse(result['complete']);self.assertEqual(result['blocker'],'PROMOTION_CONFLICT_SCAN_LIMIT')

 def test_automatic_promotion_does_not_transfer_old_verified_identity(self):
  import test_promotion as promotion_fixtures
  h=promotion_fixtures.PromotionTests();h.setUp();self.addCleanup(h.doCleanups);h.ready()
  target=h.store.create_entity(h.admin,h.scope,namespace='inventory',external_key='canonical-service',type_key='service',name='Canonical',operation_id='canonical-service')['entity_id']
  with h.store.transaction():
   h.store.db.execute('INSERT INTO entity_redirect_revisions VALUES (?,?,1,?,?,?,?,?)',(h.entities[0],h.scope,target,'active','Synthetic','promotion-redirect',0))
   h.store.db.execute('INSERT INTO entity_redirect_heads VALUES (?,?,1)',(h.entities[0],h.scope))
  report=h.promotion.check(h.agent,h.scope,h.id);self.assertFalse(report['ready']);self.assertIn('CANONICAL_IDENTITY_REVIEW_REQUIRED',report['reasons'])
  self.assertEqual(h.search('Service',layer='L3')['total'],0)
  h.store.accept(h.admin,h.scope,h.id,assertion_revision=1,expected_assertion_revision=1,expected_acceptance_revision=1,reason='Explicit original-version review',operation_id='manual-old-accept')
  manual=h.search('Service',layer='L3');self.assertEqual(manual['total'],1);self.assertTrue(manual['items'][0]['requires_identity_review'])

 def test_source_refresh_slots_are_bypassed_and_native_guards_refresh_alias_conflicts(self):
  from unittest.mock import patch
  from seraph_platform.retrieval import Retrieval
  a,b,_=self.ids;first,_=self.add(a);self.add(b,polarity='negative');self.edge(a,b);f=self.f
  f.store.accept(f.admin,f.scope,first['assertion_id'],assertion_revision=1,expected_assertion_revision=1,expected_acceptance_revision=0,reason='Manual original-version acceptance',operation_id='manual-conflict')
  reader=f.store.open_reader();self.addCleanup(reader.close);fast=Retrieval(reader,source_refresh=True,l3_source_refresh=True,grouped_structural=True);native=Retrieval(reader)
  def search(api,layer):return api.search(f.agent,f.scope,query='memory',layer=layer)
  with patch('seraph_platform.read_l2_refresh_slot.SourceRefreshSlot.get',side_effect=AssertionError('Raw-subject L2 slot reused')),patch('seraph_platform.read_l3_refresh_slot.L3RefreshSlot.get',side_effect=AssertionError('Raw-subject L3 slot reused')):
   for layer in ('L2','L3'):self.assertEqual(search(fast,layer),search(native,layer))
   self.assertTrue(search(fast,'L3')['items'][0]['requires_conflict_review'])
   f.store.record_source(f.admin,f.scope,system='test',external_id='2',content='Changed',expected_revision=1,operation_id='alias-source-refresh')
   current=search(fast,'L3');self.assertEqual(current,search(native,'L3'));self.assertFalse(current['items'][0].get('requires_conflict_review',False));self.assertTrue(current['items'][0]['requires_identity_review'])
  self.assertEqual(reader.db.total_changes,0)

 def test_alias_scan_rejects_prefiltered_or_memoized_shortcuts(self):
  from seraph_platform.retrieval import Retrieval
  from types import SimpleNamespace
  f=self.f
  with f.store.transaction(read_only=True):
   for options in ({'_assertion_id':'selected'},{'_structural_union':object()},{'terms':['memory']},{'_grouped':True}):
    with self.assertRaises(ValueError):Retrieval(f.store)._eligible(f.agent,f.scope,'L2',None,_promotion_conflicts=True,_canonical_subject_ids=(self.ids[0],),**options)
   with self.assertRaises(ValueError):Retrieval(f.store,candidate_index=SimpleNamespace(store=f.store))._eligible(f.agent,f.scope,'L2',None,_promotion_conflicts=True,_canonical_subject_ids=(self.ids[0],))
