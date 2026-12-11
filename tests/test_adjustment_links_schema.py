"""Core80->81 additive cursor migration, strict definitions and rollback."""
from contextlib import closing
from pathlib import Path
from unittest.mock import patch
import sqlite3,unittest
import test_platform_core as fixtures
from test_schema_fixture import without_adjustment_links_schema,assert_current_schema
from seraph_platform import PlatformStore,PlatformError


class AdjustmentLinkSchemaTests(unittest.TestCase):
 def setUp(self):
  self.f=fixtures.PlatformCase();self.f.setUp();self.addCleanup(self.f.doCleanups);self.f.entity();self.f.source()
 def old(self,name):
  path=self.f.path.parent/name
  with closing(sqlite3.connect(path)) as db:
   self.f.store.db.backup(db);without_adjustment_links_schema(db);db.execute("UPDATE platform_meta SET value='80' WHERE key='schema_version'");db.commit()
  return path
 def test_upgrade_preserves_business_rows_permissions_receipts_and_inode(self):
  path=self.old('core80.db');tables=('entities','entity_revisions','sources','source_revisions','scope_grants','operations','jobs')
  with closing(sqlite3.connect(path)) as db:before={t:db.execute('SELECT * FROM '+t+' ORDER BY rowid').fetchall() for t in tables}
  inode=path.stat().st_ino
  with closing(PlatformStore(path)) as upgraded:
   assert_current_schema(self,upgraded);self.assertEqual({t:[tuple(r) for r in upgraded.db.execute('SELECT * FROM '+t+' ORDER BY rowid')] for t in tables},before);self.assertEqual(upgraded.db.execute('PRAGMA foreign_key_check').fetchall(),[])
  self.assertEqual(path.stat().st_ino,inode)
 def test_existing_invalid_and_large_payloads_do_not_break_index_migration(self):
  from seraph_platform.queue import JobQueue
  import json
  q=JobQueue(self.f.store)
  keys=[q.enqueue(self.f.admin,self.f.scope,kind='knowledge.adjust-assess',dedupe_key='schema-link-'+str(n),payload={})['id'] for n in range(2)]
  self.f.store.db.execute('UPDATE jobs SET payload_json=? WHERE id=?',('{',keys[0]));self.f.store.db.execute('UPDATE jobs SET payload_json=? WHERE id=?',(json.dumps({'extra':'x'*270000}),keys[1]))
  path=self.old('invalid-core80.db')
  with closing(sqlite3.connect(path)) as db:before=db.execute('SELECT * FROM jobs ORDER BY id').fetchall()
  with closing(PlatformStore(path)) as store:self.assertEqual([tuple(r) for r in store.db.execute('SELECT * FROM jobs ORDER BY id')],before);assert_current_schema(self,store)
 def test_failed_migration_rolls_back_both_indexes_and_metadata(self):
  path=self.old('failed81.db')
  with closing(sqlite3.connect(path)) as db:before=list(db.iterdump())
  read=Path.read_text
  def broken(p,*a,**kw):return read(p,*a,**kw)+('\nCREATE TABLE unfinished(' if p.name=='migration_v81.sql' else '')
  with patch.object(Path,'read_text',broken),self.assertRaises(PlatformError):PlatformStore(path)
  with closing(sqlite3.connect(path)) as db:self.assertEqual(list(db.iterdump()),before)
 def test_missing_or_replaced_index_is_rejected_not_repaired_on_open(self):
  for replacement in (False,True):
   path=self.old('replaced.db' if replacement else 'missing.db')
   with closing(PlatformStore(path)):pass
   with closing(sqlite3.connect(path)) as db:
    db.execute('DROP INDEX adjustment_assessment_parent')
    if replacement:db.execute('CREATE INDEX adjustment_assessment_parent ON jobs(scope_id,id)')
    db.commit();before=list(db.iterdump())
   with self.assertRaises(PlatformError) as error:PlatformStore(path)
   self.assertEqual(error.exception.code,'SCHEMA_VERSION')
   with closing(sqlite3.connect(path)) as db:self.assertEqual(list(db.iterdump()),before)
