"""Synthetic declared-FK inventories; never contact a service."""
import json,sqlite3,unittest
from types import SimpleNamespace
from seraph_platform.core import PlatformError
from seraph_platform.entity_reference_inventory import EntityReferenceInventory

class ReferenceInventoryTests(unittest.TestCase):
 def setUp(self):
  self.db=sqlite3.connect(':memory:');self.db.row_factory=sqlite3.Row;self.addCleanup(self.db.close)
  self.store=SimpleNamespace(db=self.db)
  self.db.executescript('''
   CREATE TABLE roots(id TEXT PRIMARY KEY COLLATE NOCASE,scope_id TEXT,revision INTEGER,body TEXT);
   CREATE TABLE children(id TEXT PRIMARY KEY,root TEXT REFERENCES roots(id),scope_id TEXT,state TEXT,body TEXT);
   CREATE TABLE leaves(id TEXT PRIMARY KEY,a TEXT REFERENCES children(id),b TEXT REFERENCES children(id),scope_id TEXT,status TEXT);
   INSERT INTO roots VALUES('A','s',1,'PRIVATE_BODY'),('B','s',1,'PRIVATE_BODY');
   INSERT INTO children VALUES('c','a','s','prepared','PRIVATE_BODY'),('d','B','s','SECRET_STATE','PRIVATE_BODY');
   INSERT INTO leaves VALUES('l','c','d','s','completed');
  ''')
 def collect(self,**kw):
  self.db.commit();self.db.execute('PRAGMA query_only=ON');self.db.execute('BEGIN')
  try:return EntityReferenceInventory(self.store).census('s',[('roots',{'id':'A'},{'source'}),('roots',{'id':'B'},{'target'})],**kw)
  finally:self.db.rollback();self.db.execute('PRAGMA query_only=OFF')
 def fails(self,code,call):
  with self.assertRaises(PlatformError) as e:call()
  self.assertEqual(e.exception.code,code)
 def test_readonly_snapshot_required(self):
  self.fails('MERGE_PREVIEW_CONTEXT',lambda:EntityReferenceInventory(self.store))
  self.db.execute('BEGIN');self.fails('MERGE_PREVIEW_CONTEXT',lambda:EntityReferenceInventory(self.store));self.db.rollback()
 def test_collector_cannot_be_reused_in_writable_context(self):
  self.db.execute('PRAGMA query_only=ON');self.db.execute('BEGIN')
  collector=EntityReferenceInventory(self.store);self.db.rollback();self.db.execute('PRAGMA query_only=OFF');self.db.execute('BEGIN')
  self.fails('MERGE_PREVIEW_CONTEXT',lambda:collector.census('s',[]))
 def test_schema_change_invalidates_cached_catalogue(self):
  self.db.execute('PRAGMA query_only=ON');self.db.execute('BEGIN')
  collector=EntityReferenceInventory(self.store);self.db.rollback();self.db.execute('PRAGMA query_only=OFF')
  self.db.execute('CREATE TABLE later(id TEXT PRIMARY KEY,root TEXT REFERENCES roots(id))')
  self.db.execute('PRAGMA query_only=ON');self.db.execute('BEGIN')
  self.fails('MERGE_REFERENCE_SCHEMA',lambda:collector.census('s',[]))
 def test_multihop_shared_provenance_collation_and_privacy(self):
  result=self.collect();tables={r['table']:r for r in result['tables']}
  self.assertEqual(result['rows'],5);self.assertEqual(tables['leaves']['source_rows'],1);self.assertEqual(tables['leaves']['target_rows'],1)
  self.assertEqual(tables['children']['states'],{'state':{'other':1,'prepared':1}})
  for private in ('PRIVATE_BODY','SECRET_STATE'):self.assertNotIn(private,json.dumps(result))
  self.assertEqual(result,self.collect())
 def test_metadata_changes_fingerprint(self):
  old=self.collect();self.db.execute("UPDATE children SET state='failed' WHERE id='c'")
  self.assertNotEqual(old,self.collect())
 def test_cross_scope_is_not_silently_filtered(self):
  self.db.execute("UPDATE children SET scope_id='other' WHERE id='c'")
  self.fails('MAPPING_INTEGRITY',self.collect)
 def test_null_scope_is_not_silently_filtered(self):
  self.db.execute("UPDATE children SET scope_id=NULL WHERE id='c'")
  self.fails('MAPPING_INTEGRITY',self.collect)
 def test_blob_primary_key_is_rejected(self):
  self.db.execute("UPDATE children SET id=x'1234' WHERE id='c'")
  self.fails('MERGE_REFERENCE_SCHEMA',self.collect)
 def test_budgets_and_boolean_inputs(self):
  for key in ('max_rows','max_edges','max_bytes'):
   self.fails('MERGE_PREVIEW_LIMIT',lambda key=key:self.collect(**{key:1}))
   self.fails('INPUT_INVALID',lambda key=key:self.collect(**{key:True}))
 def test_missing_primary_key_refuses_partial_inventory(self):
  self.db.execute('CREATE TABLE no_key(root TEXT REFERENCES roots(id))')
  self.fails('MERGE_REFERENCE_SCHEMA',self.collect)
 def test_composite_implicit_parent_key(self):
  self.db.executescript('''CREATE TABLE pair(a TEXT,b INTEGER,PRIMARY KEY(a,b));
   CREATE TABLE pair_child(id TEXT PRIMARY KEY,a TEXT,b INTEGER,FOREIGN KEY(a,b) REFERENCES pair);
   INSERT INTO pair VALUES('x',2);INSERT INTO pair_child VALUES('z','x',2);''')
  self.db.execute('PRAGMA query_only=ON');self.db.execute('BEGIN')
  result=EntityReferenceInventory(self.store).census('s',[('pair',{'a':'x','b':2},{'source'})])
  self.assertEqual(result['rows'],2)
 def test_cycle_terminates(self):
  self.db.execute('CREATE TABLE cycle(id TEXT PRIMARY KEY,parent TEXT REFERENCES cycle(id))')
  self.db.execute("INSERT INTO cycle VALUES('x','y'),('y','x')");self.db.commit()
  self.db.execute('PRAGMA query_only=ON');self.db.execute('BEGIN')
  result=EntityReferenceInventory(self.store).census('s',[('cycle',{'id':'x'},{'source'})])
  self.assertEqual(result['rows'],2);self.assertEqual(result['matched_edges'],2)
