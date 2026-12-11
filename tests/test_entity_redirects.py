"""Staged storage fixture only: Core64 and public commands remain unchanged."""
import unittest
from seraph_platform.entity_redirects import EntityRedirects
from seraph_platform.core import PlatformError
import test_retrieval as fixtures

class EntityRedirectTests(unittest.TestCase):
 def setUp(self):
  f=self.f=fixtures.RetrievalTests();f.setUp();self.addCleanup(f.doCleanups)
  from test_schema_fixture import without_entity_redirect_schema
  # Only this isolated staged fixture reverses current schema resources.
  f.store.db.execute('PRAGMA foreign_keys=OFF')
  try:without_entity_redirect_schema(f.store.db)
  finally:f.store.db.execute('PRAGMA foreign_keys=ON')
  self.resolver=EntityRedirects(f.store);self.ids=[]
  for n in range(3):
   self.ids.append(f.store.create_entity(f.admin,f.scope,namespace='redirect-fixture',external_key=str(n),type_key='host',name='PRIVATE_NAME',operation_id='redirect-'+str(n))['entity_id'])
 def enable(self):
  self.f.store.db.executescript('''CREATE TABLE entity_redirect_revisions(source_id TEXT,scope_id TEXT,revision INTEGER,target_id TEXT,state TEXT,PRIMARY KEY(source_id,revision));
   CREATE TABLE entity_redirect_heads(source_id TEXT PRIMARY KEY,scope_id TEXT,revision INTEGER);''')
 def edge(self,a,b,scope=None,state='active'):
  db=self.f.store.db;scope=scope or self.f.scope
  db.execute('INSERT INTO entity_redirect_revisions VALUES (?,?,1,?,?)',(a,scope,b,state));db.execute('INSERT INTO entity_redirect_heads VALUES (?,?,1)',(a,scope))
 def read(self,key=None):return self.resolver.resolve(self.f.admin,self.f.scope,entity_id=key or self.ids[0])
 def fails(self,code,call):
  with self.assertRaises(PlatformError) as e:call()
  self.assertEqual(e.exception.code,code)
 def test_absent_storage_never_silently_returns_same_id(self):self.fails('ENTITY_REDIRECTS_UNAVAILABLE',self.read)
 def test_unredirected_and_chain_are_metadata_only_and_readonly(self):
  self.enable();self.assertFalse(self.read()['redirected'])
  self.edge(self.ids[0],self.ids[1]);self.edge(self.ids[1],self.ids[2]);before=self.f.store.db.total_changes
  result=self.read();self.assertEqual(result['canonical_id'],self.ids[2]);self.assertEqual(len(result['path']),2)
  self.assertNotIn('PRIVATE_NAME',str(result));self.assertFalse(result['identity_verification_transferred']);self.assertEqual(before,self.f.store.db.total_changes)
 def test_cycle_and_dangling_target_fail(self):
  self.enable();self.edge(self.ids[0],self.ids[1]);self.edge(self.ids[1],self.ids[0]);self.fails('ENTITY_REDIRECT_INTEGRITY',self.read)
  self.f.store.db.execute('UPDATE entity_redirect_revisions SET target_id=? WHERE source_id=?',('missing',self.ids[1]));self.fails('ENTITY_REDIRECT_INTEGRITY',self.read)
 def test_foreign_scope_head_does_not_disclose_target(self):
  self.enable();self.edge(self.ids[0],self.ids[1],scope='foreign');self.fails('ENTITY_REDIRECT_INTEGRITY',self.read)
 def test_missing_history_is_not_a_terminal_identity(self):
  self.enable();self.f.store.db.execute('INSERT INTO entity_redirect_heads VALUES (?,?,1)',(self.ids[0],self.f.scope));self.fails('ENTITY_REDIRECT_INTEGRITY',self.read)
 def test_released_redirect_stops_at_original_identity(self):
  self.enable();self.edge(self.ids[0],None,state='released');result=self.read();self.assertEqual(result['canonical_id'],self.ids[0]);self.assertFalse(result['redirected']);self.assertEqual(result['path'][0]['state'],'released')
 def test_budget_never_returns_partial_chain(self):
  self.enable();self.edge(self.ids[0],self.ids[1]);self.edge(self.ids[1],self.ids[2]);self.resolver.MAX_HOPS=1;self.fails('ENTITY_REDIRECT_LIMIT',self.read)
 def test_writable_parent_transaction_refused(self):
  self.enable()
  with self.f.store.transaction():self.fails('ENTITY_REDIRECT_CONTEXT',self.read)
 def test_scope_authorization_before_storage_discovery(self):
  other=self.f.store.create_scope(self.f.admin,'private redirect scope')
  self.fails('NOT_FOUND',lambda:self.resolver.resolve(self.f.agent,other,entity_id=self.ids[0]))

 def test_missing_revision_table_does_not_silently_resolve(self):
  self.enable();self.f.store.db.execute('DROP TABLE entity_redirect_revisions');self.fails('ENTITY_REDIRECTS_UNAVAILABLE',self.read)
 def test_exact_budget_terminal_is_valid(self):
  self.enable();self.edge(self.ids[0],self.ids[1]);self.resolver.MAX_HOPS=1
  self.assertEqual(self.read()['canonical_id'],self.ids[1])
 def test_invalid_released_target_is_rejected(self):
  self.enable();self.edge(self.ids[0],self.ids[1],state='released');self.fails('ENTITY_REDIRECT_INTEGRITY',self.read)
