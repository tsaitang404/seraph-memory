"""Core93 native migration, selective indexed lookup and refusal without repair."""
import sqlite3,unittest
from contextlib import closing
from pathlib import Path
from unittest.mock import patch
from seraph_platform import PlatformStore,PlatformError
from seraph_platform.source_review_history import SourceReviewHistory,LOOKUP_SQL
from seraph_platform.source_review_history_lookup import NAME
from test_schema_fixture import without_scope_current_lookup,assert_current_schema
import test_source_review_history as fixtures
class LookupTests(unittest.TestCase):
 def setUp(self):
  self.h=fixtures.HistoryTests();self.addCleanup(self.h.doCleanups);self.h.setUp();self.store=self.h.store;self.admin=self.h.admin;self.agent=self.h.agent;self.scope=self.h.scope;self.extension=self.h.extension
 def old_copy(self):
  path=self.store.path.parent/'history-native-92.db';path.touch(mode=0o600,exist_ok=False)
  with closing(sqlite3.connect(path)) as db:
   self.store.db.backup(db);without_scope_current_lookup(db);db.execute('DROP INDEX '+NAME);db.execute("DELETE FROM platform_meta WHERE key='migration_93_digest'");db.execute("UPDATE platform_meta SET value='92' WHERE key='schema_version'");db.commit()
  return path
 def canonical(self,db):return {t:[tuple(r) for r in db.execute('SELECT * FROM '+t)] for t in ('source_revisions','operations','jobs','outbox')}
 def test_native_92_migration_is_persistent_and_retains_canonical_history(self):
  path=self.old_copy()
  with closing(sqlite3.connect(path)) as raw:before=self.canonical(raw)
  with closing(PlatformStore(path,clock=self.store.clock)) as reopened:
   assert_current_schema(self,reopened);self.assertEqual(before,self.canonical(reopened.db));self.assertTrue(reopened.db.execute('SELECT 1 FROM sqlite_master WHERE name=?',(NAME,)).fetchone());self.assertEqual([r['job_id'] for r in SourceReviewHistory(reopened).list(self.agent,self.scope,extension_id=self.extension)['items']],[self.h.h.job])
  with closing(PlatformStore(path,clock=self.store.clock)) as reopened:self.assertEqual(before,self.canonical(reopened.db))
 def test_interrupted_native_migration_rolls_back_index_and_version(self):
  path=self.old_copy();read=Path.read_text
  def broken(p,*args,**kw):return read(p,*args,**kw)+'\nCREATE TABLE incomplete(' if p.name=='migration_v93.sql' else read(p,*args,**kw)
  with patch.object(Path,'read_text',broken),self.assertRaises(PlatformError):PlatformStore(path,clock=self.store.clock)
  with closing(sqlite3.connect(path)) as raw:
   self.assertEqual(raw.execute("SELECT value FROM platform_meta WHERE key='schema_version'").fetchone()[0],'92');self.assertIsNone(raw.execute('SELECT 1 FROM sqlite_master WHERE name=?',(NAME,)).fetchone());self.assertIsNone(raw.execute("SELECT 1 FROM platform_meta WHERE key='migration_93_digest'").fetchone())
 def test_untracked_colliding_object_is_never_overwritten_or_adopted(self):
  path=self.old_copy()
  with closing(sqlite3.connect(path)) as db:db.execute('CREATE INDEX '+NAME+' ON outbox(sequence)');db.commit();before=self.canonical(db)
  with self.assertRaises(PlatformError):PlatformStore(path,clock=self.store.clock)
  with closing(sqlite3.connect(path)) as db:self.assertEqual(db.execute('SELECT sql FROM sqlite_master WHERE name=?',(NAME,)).fetchone()[0],'CREATE INDEX '+NAME+' ON outbox(sequence)');self.assertEqual(before,self.canonical(db));self.assertEqual(db.execute("SELECT value FROM platform_meta WHERE key='schema_version'").fetchone()[0],'92')
 def test_missing_or_wrong_index_fails_closed_without_read_repair(self):
  with self.store.transaction():self.store.db.execute('DROP INDEX '+NAME)
  for wrong in (False,True):
   if wrong:
    with self.store.transaction():self.store.db.execute('CREATE INDEX '+NAME+' ON outbox(sequence)')
   before=list(self.store.db.iterdump())
   with self.assertRaises(PlatformError) as error:SourceReviewHistory(self.store).list(self.agent,self.scope,extension_id=self.extension)
   self.assertEqual(error.exception.code,'SCHEMA_VERSION');self.assertEqual(before,list(self.store.db.iterdump()))
 def test_ten_thousand_unrelated_events_do_not_create_sparse_history_pages(self):
  with self.store.transaction():
   for _ in range(10000):self.store._event(self.scope,'synthetic.capacity','unrelated',1,'synthetic.capacity.unrelated','synthetic-history-background')
  before=self.store.db.total_changes;history=SourceReviewHistory(self.store).list(self.agent,self.scope,extension_id=self.extension,limit=1);self.assertFalse(history['has_more']);self.assertEqual(history['scanned'],1);self.assertEqual([r['job_id'] for r in history['items']],[self.h.h.job]);self.assertEqual(before,self.store.db.total_changes)
  plan=[r[3] for r in self.store.db.execute('EXPLAIN QUERY PLAN '+LOOKUP_SQL,(self.scope,self.extension,0,history['through_sequence'],2))];self.assertTrue(any(NAME in detail for detail in plan));self.assertFalse(any('outbox_scope_sequence' in detail for detail in plan))
