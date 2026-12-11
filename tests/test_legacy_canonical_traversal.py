"""Canonical name/link traversal preserves original facts and native gates."""
import unittest
from seraph_platform import PlatformError
from seraph_platform.importer import OfflineImporter
from seraph_platform.legacy_access import LegacyAccess
from seraph_platform.legacy_fact_tools import LegacyFactTools
from seraph_platform.entity_redirects import EntityRedirects
import test_platform_core as fixtures


class CanonicalTraversalTests(unittest.TestCase):
 def setUp(self):
  f=self.f=fixtures.PlatformCase();f.setUp();self.addCleanup(f.doCleanups)
  self.store=f.store;self.scope=f.scope;self.access=LegacyAccess(f.store)
  OfflineImporter(f.store).import_data(f.admin,f.scope,instance_id='canonical-traversal',data={
   'entities':[{'entity_id':n,'name':name,'entity_type':'service'} for n,name in ((1,'Original'),(2,'Neighbor'),(3,'Far'),(4,'Canonical'))],
   'facts':[{'fact_id':n,'content':'Synthetic fact '+str(n)} for n in (1,2,3)],
   'fact_entities':[{'fact_id':n,'entity_id':n} for n in (1,2,3)],
   'relations':[{'relation_id':n,'source_entity':n,'target_entity':n+1,'relation':'uses'} for n in (1,2)]})
  self.ids={n:self.resolve('entity',n)['targets'][0]['id'] for n in (1,2,3,4)}
  self.link(1,4)
 def resolve(self,kind,key):return self.access.resolve(self.f.agent,self.scope,instance_id='canonical-traversal',kind=kind,legacy_id=str(key))
 def link(self,left,right):
  with self.store.transaction():
   EntityRedirects(self.store)._append_in_transaction(self.f.admin,self.scope,source_id=self.ids[left],target_id=self.ids[right],state='active',expected_redirect_revision=0,expected_source_revision=1,expected_target_revision=1,reason='Synthetic identity',operation_id='link-'+str(left))
 def read(self,action='probe',**args):return LegacyFactTools(self.store).read(self.f.agent,self.scope,instance_id='canonical-traversal',action=action,**args)
 def test_old_and_canonical_names_recall_original_linked_fact(self):
  before=self.store.db.total_changes
  old=self.read(entity='Original');current=self.read(entity='Canonical')
  self.assertEqual([item['fact_id'] for item in old['results']],[1]);self.assertEqual(old['results'],current['results'])
  self.assertEqual(old['query_entity_identity_reviews'][0]['canonical_id'],self.ids[4]);self.assertNotIn('query_entity_identity_reviews',current)
  self.assertEqual(before,self.store.db.total_changes)
 def test_related_is_exactly_one_canonical_hop(self):
  result=self.read('related',entity='Canonical')
  self.assertEqual({item['fact_id'] for item in result['results']},{1,2})
  self.assertEqual(result['method'],'structural_one_hop_legacy_projection')
 def test_ineligible_relation_cannot_support_canonical_expansion(self):
  from seraph_platform.review import KnowledgeReview
  relation=self.resolve('relation',1)['targets'][0]
  KnowledgeReview(self.store).feedback(self.f.agent,self.scope,relation['id'],assertion_revision=relation['revision'],kind='uncertain',reason='Synthetic relation held',operation_id='hold-relation')
  self.assertEqual({item['fact_id'] for item in self.read('related',entity='Canonical')['results']},{1})
 def test_same_name_aliases_are_unambiguous_only_with_same_canonical_identity(self):
  self.store.revise_entity(self.f.admin,self.scope,self.ids[4],name='Original',description='',expected_revision=1,reason='Synthetic name',operation_id='same-name')
  self.assertEqual(self.read(entity='Original')['count'],1)
  self.store.revise_entity(self.f.admin,self.scope,self.ids[2],name='Original',description='',expected_revision=1,reason='Synthetic other name',operation_id='ambiguous-name')
  with self.assertRaises(PlatformError) as error:self.read(entity='Original')
  self.assertEqual(error.exception.code,'LEGACY_ENTITY_AMBIGUOUS')
 def test_reason_deduplicates_two_names_for_same_identity(self):
  result=self.read('reason',entities=['Original','Canonical'])
  self.assertEqual([item['fact_id'] for item in result['results']],[1])
 def test_release_restores_original_name_membership(self):
  with self.store.transaction():
   EntityRedirects(self.store)._append_in_transaction(self.f.admin,self.scope,source_id=self.ids[1],target_id=None,state='released',expected_redirect_revision=1,expected_source_revision=1,expected_target_revision=None,reason='Synthetic release',operation_id='release')
  self.assertEqual(self.read(entity='Canonical')['count'],0)
  result=self.read(entity='Original');self.assertEqual(result['count'],1);self.assertNotIn('query_entity_identity_reviews',result)
 def test_read_grant_rechecked_before_canonical_name_discovery(self):
  self.store.set_grants(self.f.admin,self.f.agent.principal_id,self.scope,[])
  with self.assertRaises(PlatformError) as error:self.read(entity='Canonical')
  self.assertEqual(error.exception.code,'NOT_FOUND')
