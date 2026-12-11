"""Registration reuses canonical identity while preserving physical history."""
import unittest
from unittest.mock import patch
from seraph_platform import PlatformError
from seraph_platform.entity_identity import EntityIdentity
from seraph_platform.entity_redirects import EntityRedirects
import test_retrieval as fixtures

class RedirectRegistrationTests(unittest.TestCase):
 def setUp(self):
  f=self.f=fixtures.RetrievalTests();f.setUp();self.addCleanup(f.doCleanups);self.serial=0
  self.identity=EntityIdentity(f.store)
 def register(self,key,namespace='fixture',type_key='host',operation_id=None):
  self.serial+=1
  return self.f.store.create_entity(self.f.admin,self.f.scope,namespace=namespace,external_key=key,type_key=type_key,name='Synthetic',operation_id=operation_id or 'register-'+str(self.serial))
 def edge(self,a,b):
  f=self.f
  with f.store.transaction():
   f.store.db.execute('INSERT INTO entity_redirect_revisions VALUES (?,?,1,?,?,?,?,?)',(a,f.scope,b,'active','Synthetic','edge-'+a,0))
   f.store.db.execute('INSERT INTO entity_redirect_heads VALUES (?,?,1)',(a,f.scope))
 def test_old_exact_key_returns_canonical_without_changing_key_or_history(self):
  a=self.register('old');b=self.register('canonical');self.edge(a['entity_id'],b['entity_id'])
  before=self.f.store.db.execute('SELECT COUNT(*) FROM entity_revisions').fetchone()[0]
  self.assertEqual(self.register('old'),b)
  self.assertEqual(self.f.store.db.execute("SELECT entity_id FROM entity_keys WHERE external_key='old'").fetchone()[0],a['entity_id'])
  self.assertEqual(self.f.store.db.execute('SELECT COUNT(*) FROM entity_revisions').fetchone()[0],before)
  self.assertEqual(self.f.store.get_entity(self.f.admin,self.f.scope,a['entity_id'])['entity_id'],a['entity_id'])
 def test_prior_operation_receipt_preserves_original_id(self):
  a=self.register('old',operation_id='original');b=self.register('new');self.edge(a['entity_id'],b['entity_id'])
  self.assertEqual(self.register('old',operation_id='original'),a)
  self.assertEqual(self.register('old'),b)
 def test_canonical_type_controls_registration_conflict(self):
  a=self.register('old');b=self.register('new',type_key='service');self.edge(a['entity_id'],b['entity_id'])
  before=self.f.store.db.total_changes
  with self.assertRaises(PlatformError) as error:self.register('old')
  self.assertEqual(error.exception.code,'IDENTITY_AMBIGUOUS');self.assertEqual(before,self.f.store.db.total_changes)
  self.assertEqual(self.register('old',type_key='service'),b)
 def test_lookup_reports_canonical_entity_and_current_revision(self):
  a=self.register('old');b=self.register('new');self.edge(a['entity_id'],b['entity_id'])
  self.f.store.revise_entity(self.f.admin,self.f.scope,b['entity_id'],name='Canonical',description='',expected_revision=1,reason='Synthetic',operation_id='revise-target')
  result=self.identity.lookup(self.f.admin,self.f.scope,namespace='fixture',external_key='old')
  self.assertEqual(result['status'],'matched');self.assertEqual(result['items'][0]['entity_id'],b['entity_id']);self.assertEqual(result['items'][0]['revision'],2)
 def test_normalized_legacy_collisions_collapse_only_after_existing_redirect(self):
  with patch('seraph_platform.entity_identity.registration_key',side_effect=lambda s,scope,namespace,value:(value,None)):
   a=self.register('EXAMPLE.COM',namespace='domain',type_key='domain');b=self.register('example.com',namespace='domain',type_key='domain')
  with self.assertRaises(PlatformError):self.register('Example.Com.',namespace='domain',type_key='domain')
  self.edge(a['entity_id'],b['entity_id'])
  self.assertEqual(self.register('Example.Com.',namespace='domain',type_key='domain'),b)
  result=self.identity.lookup(self.f.admin,self.f.scope,namespace='domain',external_key='EXAMPLE.COM.')
  self.assertEqual(result['matched_entity_count'],1);self.assertEqual(result['items'][0]['entity_id'],b['entity_id'])
 def test_source_mentions_use_same_canonical_rule(self):
  a=self.register('example.com',namespace='domain',type_key='domain');b=self.register('other.example',namespace='domain',type_key='domain');self.edge(a['entity_id'],b['entity_id'])
  source=self.f.store.record_source(self.f.admin,self.f.scope,system='fixture',external_id='mentions',content='See example.com',operation_id='source-mentions')
  result=self.identity.source_domain_candidates(self.f.admin,self.f.scope,source_id=source['source_id'],source_revision=1)
  self.assertEqual(result['items'][0]['entity_id'],b['entity_id']);self.assertFalse(result['identity_verification_performed'])
 def test_internal_resolution_requires_transaction(self):
  a=self.register('old')
  with self.assertRaises(PlatformError) as error:EntityRedirects(self.f.store)._resolve_in_snapshot(self.f.scope,a['entity_id'])
  self.assertEqual(error.exception.code,'ENTITY_REDIRECT_CONTEXT')
 def test_release_restores_key_registration_to_original_identity(self):
  a=self.register('old');b=self.register('new');self.edge(a['entity_id'],b['entity_id']);self.assertEqual(self.register('old'),b)
  with self.f.store.transaction():
   self.f.store.db.execute('INSERT INTO entity_redirect_revisions VALUES (?,?,2,NULL,?,?,?,?)',(a['entity_id'],self.f.scope,'released','Synthetic','release',0))
   self.f.store.db.execute('UPDATE entity_redirect_heads SET revision=2 WHERE source_id=?',(a['entity_id'],))
  self.assertEqual(self.register('old'),a)

 def test_concurrent_old_key_registration_reuses_one_canonical_without_new_entities(self):
  from concurrent.futures import ThreadPoolExecutor
  from seraph_platform import PlatformStore
  a=self.register('old');b=self.register('new');self.edge(a['entity_id'],b['entity_id'])
  baseline=self.f.store.db.execute("SELECT COUNT(*) FROM outbox WHERE event_type='entity.created'").fetchone()[0]
  def call(number):
   store=PlatformStore(self.f.store.path)
   try:return store.create_entity(self.f.admin,self.f.scope,namespace='fixture',external_key='old',type_key='host',name='Concurrent',operation_id='concurrent-redirect-'+str(number))
   finally:store.close()
  with ThreadPoolExecutor(max_workers=3) as pool:results=list(pool.map(call,range(6)))
  self.assertEqual(results,[b]*6)
  self.assertEqual(self.f.store.db.execute('SELECT COUNT(*) FROM entities').fetchone()[0],2)
  self.assertEqual(self.f.store.db.execute("SELECT COUNT(*) FROM outbox WHERE event_type='entity.created'").fetchone()[0],baseline)
