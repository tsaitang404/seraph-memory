"""Core90->91 adds scanner state/index only and preserves actual native support."""
import sqlite3,unittest
from contextlib import closing
from pathlib import Path
from unittest.mock import patch
from seraph_platform import PlatformStore,PlatformError
from seraph_platform.scope_mutation_tracking import audit
from seraph_platform.evidence_append_scanner import EvidenceAppendScanner
from test_schema_fixture import without_evidence_append_scan_schema,assert_current_schema
import test_evidence_append_scanner as fixtures

class AppendScanSchemaTests(unittest.TestCase):
 def setUp(self):
  self.h=fixtures.EvidenceScannerTests();self.addCleanup(self.h.doCleanups);self.h.setUp();self.h.ready();self.store=self.h.store
 def old(self,name):
  path=self.store.path.parent/name
  with closing(sqlite3.connect(path)) as db:self.store.db.backup(db);without_evidence_append_scan_schema(db);db.execute("UPDATE platform_meta SET value='90' WHERE key='schema_version'");db.commit()
  return path
 def test_nonempty_upgrade_preserves_business_rows_inode_and_native_execution(self):
  path=self.old('scan-predecessor.db');inode=path.stat().st_ino;tables=('assertions','assertion_revisions','assertion_evidence','evidence_contributions','coalescence_adoptions','coalescence_adoption_states','coalescence_evidence_extensions','operations','source_revisions')
  with closing(sqlite3.connect(path)) as db:before={t:db.execute('SELECT * FROM '+t).fetchall() for t in tables}
  with closing(PlatformStore(path,clock=self.store.clock)) as other:
   assert_current_schema(self,other);self.assertEqual(inode,path.stat().st_ino)
   for t,rows in before.items():self.assertEqual(rows,[tuple(r) for r in other.db.execute('SELECT * FROM '+t)])
   self.assertTrue(audit(other)['intact']);self.assertFalse(other.db.execute('PRAGMA foreign_key_check').fetchall());self.assertEqual(EvidenceAppendScanner(other).step(self.h.admin,self.h.scope)['applied'],1)
 def test_late_migration_failure_restores_whole_predecessor_and_retry(self):
  path=self.old('scan-rollback.db');read=Path.read_text
  with closing(sqlite3.connect(path)) as db:before=list(db.iterdump())
  def broken(p,*a,**kw):return read(p,*a,**kw)+'\nCREATE TABLE incomplete(' if p.name=='migration_v91.sql' else read(p,*a,**kw)
  with patch.object(Path,'read_text',broken),self.assertRaises(PlatformError):PlatformStore(path,clock=self.store.clock)
  with closing(sqlite3.connect(path)) as db:self.assertEqual(before,list(db.iterdump()))
  with closing(PlatformStore(path,clock=self.store.clock)) as other:assert_current_schema(self,other)
 def test_missing_scanner_guard_refuses_reopen_without_implicit_repair(self):
  path=self.old('scan-guard.db')
  with closing(PlatformStore(path,clock=self.store.clock)):pass
  with closing(sqlite3.connect(path)) as db:db.execute('DROP TRIGGER evidence_append_scan_update');db.commit();before=list(db.iterdump())
  with self.assertRaises(PlatformError):PlatformStore(path,clock=self.store.clock)
  with closing(sqlite3.connect(path)) as db:self.assertEqual(before,list(db.iterdump()))
