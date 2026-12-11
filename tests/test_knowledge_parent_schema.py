"""Core83->84 additive knowledge-candidate task parent index preserves data and rollback."""
from contextlib import closing
from pathlib import Path
from unittest.mock import patch
import sqlite3,unittest,json
import test_platform_core as fixtures
from test_schema_fixture import without_knowledge_parent_schema,assert_current_schema
from seraph_platform import PlatformStore,PlatformError
from seraph_platform.adjustment_links import knowledge_statement

class KnowledgeParentSchemaTests(unittest.TestCase):
 def setUp(self):
  self.f=fixtures.PlatformCase();self.f.setUp();self.addCleanup(self.f.doCleanups);self.f.entity();self.f.source()
  from seraph_platform.queue import JobQueue
  JobQueue(self.f.store).enqueue(self.f.admin,self.f.scope,kind='synthetic.retained',dedupe_key='schema-retained-task',payload={'retained':True})
 def old(self,name):
  path=self.f.path.parent/name
  with closing(sqlite3.connect(path)) as db:self.f.store.db.backup(db);without_knowledge_parent_schema(db);db.execute("UPDATE platform_meta SET value='83' WHERE key='schema_version'");db.commit()
  return path
 def test_upgrade_preserves_native_rows_foreign_keys_and_inode(self):
  path=self.old('core83.db');tables=('entities','entity_revisions','sources','source_revisions','scope_grants','operations','jobs')
  with closing(sqlite3.connect(path)) as db:before={t:db.execute('SELECT * FROM '+t+' ORDER BY rowid').fetchall() for t in tables}
  inode=path.stat().st_ino
  with closing(PlatformStore(path)) as db:
   assert_current_schema(self,db);self.assertEqual({t:[tuple(r) for r in db.db.execute('SELECT * FROM '+t+' ORDER BY rowid')] for t in tables},before);self.assertEqual(db.db.execute('PRAGMA foreign_key_check').fetchall(),[])
  self.assertEqual(path.stat().st_ino,inode)
 def test_invalid_oversized_and_nontext_parent_records_remain_retained(self):
  from seraph_platform.queue import JobQueue
  f=self.f
  rows=[JobQueue(f.store).enqueue(f.admin,f.scope,kind='knowledge.adjust-revision',dedupe_key='composite-index-'+str(n),payload={})['id'] for n in range(3)]
  for key,raw in zip(rows,('{',json.dumps({'assessment_job_id':'parent','extra':'x'*270000}),json.dumps({'assessment_job_id':42}))):f.store.db.execute('UPDATE jobs SET payload_json=? WHERE id=?',(raw,key))
  path=self.old('invalid83.db')
  with closing(sqlite3.connect(path)) as db:before=db.execute('SELECT * FROM jobs ORDER BY id').fetchall()
  with closing(PlatformStore(path)) as db:self.assertEqual([tuple(r) for r in db.db.execute('SELECT * FROM jobs ORDER BY id')],before);self.assertEqual(db.db.execute(knowledge_statement(),(f.scope,'parent','',26)).fetchall(),[])
 def test_new_lookup_uses_exact_native_index_without_temporary_sort(self):
  rows=self.f.store.db.execute('EXPLAIN QUERY PLAN '+knowledge_statement(),(self.f.scope,'parent','',26)).fetchall();value=' '.join(r[3] for r in rows);self.assertIn('SEARCH',value);self.assertIn('adjustment_knowledge_parent',value);self.assertNotIn('TEMP B-TREE',value)
 def test_failed_migration_rolls_back_index_and_metadata(self):
  path=self.old('failed84.db')
  with closing(sqlite3.connect(path)) as db:before=list(db.iterdump())
  read=Path.read_text
  def broken(p,*a,**kw):return read(p,*a,**kw)+('\nCREATE TABLE incomplete(' if p.name=='migration_v84.sql' else '')
  with patch.object(Path,'read_text',broken),self.assertRaises(PlatformError):PlatformStore(path)
  with closing(sqlite3.connect(path)) as db:self.assertEqual(list(db.iterdump()),before)
 def test_missing_or_replaced_index_is_rejected_without_repair(self):
  for replaced in (False,True):
   path=self.old('replaced84.db' if replaced else 'missing84.db')
   with closing(PlatformStore(path)):pass
   with closing(sqlite3.connect(path)) as db:
    db.execute('DROP INDEX adjustment_knowledge_parent')
    if replaced:db.execute('CREATE INDEX adjustment_knowledge_parent ON jobs(scope_id,id)')
    db.commit();before=list(db.iterdump())
   with self.assertRaises(PlatformError):PlatformStore(path)
   with closing(sqlite3.connect(path)) as db:self.assertEqual(list(db.iterdump()),before)
