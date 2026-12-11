"""Indexed append lookup on unrelated journal volume and nonempty 89->90 migration."""
import sqlite3,unittest
from contextlib import closing
from pathlib import Path
from unittest.mock import patch
from seraph_platform import PlatformStore,PlatformError
from seraph_platform.coalescence_extension_inventory import LOOKUP_SQL,ExtensionInventory
from seraph_platform.coalescence_extension_lookup import NAMES
from seraph_platform.coalescence_routing import CoalescenceRouting
from test_schema_fixture import without_coalescence_extension_lookup,assert_current_schema
import test_coalescence_extension_apply as fixtures

class ExtensionLookupTests(unittest.TestCase):
 def setUp(self):
  self.h=fixtures.ExtensionApplyTests();self.addCleanup(self.h.doCleanups);self.h.setUp();self.value=self.h.apply();self.store=self.h.store;self.admin=self.h.admin;self.agent=self.h.agent;self.scope=self.h.scope
 def alias(self):return next(a for a in self.h.approval['preparation']['retained_member_ids'] if a!=self.value['assertion_id'])
 def old(self,name):
  path=self.store.path.parent/name
  with closing(sqlite3.connect(path)) as db:self.store.db.backup(db);without_coalescence_extension_lookup(db);db.execute("UPDATE platform_meta SET value='89' WHERE key='schema_version'");db.commit()
  return path
 def test_nonempty_migration_preserves_every_row_inode_and_actual_route(self):
  path=self.old('lookup-predecessor.db');inode=path.stat().st_ino
  with closing(sqlite3.connect(path)) as db:before={r[0]:db.execute('SELECT * FROM "'+r[0]+'"').fetchall() for r in db.execute("SELECT name FROM sqlite_master WHERE type='table' AND name NOT IN ('platform_meta','sqlite_sequence','read_mutation_events')").fetchall()}
  with closing(sqlite3.connect(path)) as db:old_events=db.execute('SELECT * FROM read_mutation_events ORDER BY sequence').fetchall()
  with closing(PlatformStore(path,clock=self.store.clock)) as other:
   assert_current_schema(self,other);self.assertEqual(inode,path.stat().st_ino)
   for table,rows in before.items():self.assertEqual(rows,[tuple(r) for r in other.db.execute('SELECT * FROM "'+table+'"')])
   events=[tuple(r) for r in other.db.execute('SELECT * FROM read_mutation_events ORDER BY sequence')];self.assertEqual(events[:len(old_events)],old_events);self.assertEqual([(r[1],r[2]) for r in events[len(old_events):]],[('platform_meta','INSERT'),('platform_meta','UPDATE')]*(int(PlatformStore.SCHEMA_VERSION)-89));self.assertTrue(all(r['table_name']=='platform_meta' for r in other.db.execute('SELECT * FROM read_mutation_events WHERE sequence>?',(old_events[-1][0],))))
   self.assertFalse(other.db.execute('PRAGMA foreign_key_check').fetchall());self.assertTrue(CoalescenceRouting(other).resolve(self.agent,self.scope,assertion_id=self.alias())['routing_verified'])
 def test_late_failed_migration_rolls_back_both_indexes_and_allows_retry(self):
  path=self.old('lookup-rollback.db');read=Path.read_text
  with closing(sqlite3.connect(path)) as db:before=list(db.iterdump())
  def broken(p,*args,**kwargs):return read(p,*args,**kwargs)+'\nCREATE TABLE incomplete(' if p.name=='migration_v90.sql' else read(p,*args,**kwargs)
  with patch.object(Path,'read_text',broken),self.assertRaises(PlatformError):PlatformStore(path,clock=self.store.clock)
  with closing(sqlite3.connect(path)) as db:self.assertEqual(before,list(db.iterdump()))
  with closing(PlatformStore(path,clock=self.store.clock)) as other:assert_current_schema(self,other)
 def test_missing_index_refuses_reopen_without_implicit_repair(self):
  path=self.old('lookup-missing.db')
  with closing(PlatformStore(path,clock=self.store.clock)):pass
  with closing(sqlite3.connect(path)) as db:db.execute('DROP INDEX '+NAMES[0]);db.commit();before=list(db.iterdump())
  with self.assertRaises(PlatformError):PlatformStore(path,clock=self.store.clock)
  with closing(sqlite3.connect(path)) as db:self.assertEqual(before,list(db.iterdump()))
 def test_lookup_uses_two_exact_ranges_despite_large_unrelated_journal(self):
  import json
  workspace=self.store.db.execute('SELECT workspace_id FROM scopes WHERE id=?',(self.scope,)).fetchone()[0]
  with self.store.transaction():
   self.store.db.executemany('INSERT INTO operations VALUES (?,?,?,?,?,?)',((workspace,self.agent.principal_id,'unrelated-'+str(i),'synthetic',json.dumps(dict(unrelated=i)),self.store.clock()) for i in range(10000)))
   self.store.db.executemany('INSERT INTO outbox(event_id,scope_id,aggregate_type,aggregate_id,aggregate_revision,event_type,operation_id,created_at) VALUES (?,?,?,?,?,?,?,?)',(('unrelated-event-'+str(i),self.scope,'synthetic.unrelated','unrelated',1,'synthetic.noop','unrelated-'+str(i),self.store.clock()) for i in range(10000)))
  with self.store.transaction():
   self.store.db.executemany('INSERT INTO operations VALUES (?,?,?,?,?,?)',((workspace,self.agent.principal_id,'other-registration-'+str(i),'synthetic',json.dumps(dict(schema='seraph.coalescence-extension-registration/1',unrelated=i)),self.store.clock()) for i in range(2000)))
   self.store.db.executemany('INSERT INTO outbox(event_id,scope_id,aggregate_type,aggregate_id,aggregate_revision,event_type,operation_id,created_at) VALUES (?,?,?,?,?,?,?,?)',(('other-registration-event-'+str(i),self.scope,'coalescence_extension_application',self.value['assertion_id'] if i%2 else 'other-target',self.value['assertion_revision']+1 if i%2 else self.value['assertion_revision'],'assertion.coalescence_extension_registered','other-registration-'+str(i),self.store.clock()) for i in range(2000)))
  args=(workspace,self.scope,self.value['assertion_id'],self.value['assertion_revision'],101);plan=' '.join(r[3] for r in self.store.db.execute('EXPLAIN QUERY PLAN '+LOOKUP_SQL,args));self.assertIn('SEARCH e USING',plan);self.assertIn(NAMES[0],plan);self.assertIn('SEARCH o USING',plan);self.assertIn(NAMES[1],plan)
  ticks=[0]
  def progress():ticks[0]+=1;return int(ticks[0]>100)
  self.store.db.set_progress_handler(progress,100)
  try:rows=self.store.db.execute(LOOKUP_SQL,args).fetchall()
  finally:self.store.db.set_progress_handler(None,0)
  self.assertEqual(len(rows),1);self.assertLessEqual(ticks[0],100)
  with self.store.transaction(read_only=True):self.assertEqual(len(ExtensionInventory(self.store).load(self.agent,self.scope,self.value['assertion_id'],self.value['assertion_revision'])),1)
  self.assertTrue(CoalescenceRouting(self.store).resolve(self.agent,self.scope,assertion_id=self.alias())['routing_verified'])
 def test_incompatible_named_index_refuses_reopen_without_repair(self):
  path=self.old('lookup-incompatible.db')
  with closing(PlatformStore(path,clock=self.store.clock)):pass
  with closing(sqlite3.connect(path)) as db:db.execute('DROP INDEX '+NAMES[1]);db.execute('CREATE INDEX '+NAMES[1]+' ON operations(workspace_id)');db.commit();before=list(db.iterdump())
  with self.assertRaises(PlatformError):PlatformStore(path,clock=self.store.clock)
  with closing(sqlite3.connect(path)) as db:self.assertEqual(before,list(db.iterdump()))
 def test_missing_runtime_index_is_not_replaced_by_a_broad_scan(self):
  with self.store.transaction():
   self.store.db.execute('DROP INDEX '+NAMES[0])
   with self.assertRaises(PlatformError) as error:ExtensionInventory(self.store).load(self.agent,self.scope,self.value['assertion_id'],self.value['assertion_revision'])
   self.assertEqual(error.exception.code,'SCHEMA_VERSION');self.assertIsNone(self.store.db.execute('SELECT 1 FROM sqlite_master WHERE name=?',(NAMES[0],)).fetchone())
