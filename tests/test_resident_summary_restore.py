"""Nonempty generated draft remains private and gated through protected restoration."""
from test_schema_fixture import assert_current_schema
import unittest,sqlite3
from pathlib import Path
from unittest.mock import patch
import test_resident_summary as fixtures
from test_schema_fixture import without_resident_summary_schema
from seraph_platform import PlatformStore,PlatformError
from seraph_platform.resident_summary import ResidentSummary
from seraph_platform.maintenance import ScopeMaintenance
from seraph_platform.frozen_export import FrozenExport,DB,file_sha
from seraph_platform.protected_restore import ProtectedRestore
from seraph_platform.forgetting_catalog import ForgettingCatalog

class ResidentRestoreTests(unittest.TestCase):
    def setUp(self):
        self.h=fixtures.ResidentTests();self.h.setUp();self.addCleanup(self.h.doCleanups);self.f=self.h.f
    def test_nonempty_summary_request_citations_and_private_head_survive_protected_restore(self):
        h=self.h;f=self.f;h.enqueue();h.process();original=h.get()
        ScopeMaintenance(f.store).configure(f.admin,f.scope,frozen=True,expected_revision=0,reason='Synthetic export',operation_id='resident-freeze')
        catalog=ForgettingCatalog(f.store).export(f.admin,f.scope);root=f.store.path.parent;bundle=root/'resident-export';target=root/'resident-restored'
        FrozenExport(f.store).create(f.admin,output_dir=bundle,expected_maintenance_revisions={f.scope:1},export_id='resident-export')
        fingerprint=file_sha(bundle/DB)
        ProtectedRestore().restore(bundle=bundle,output_dir=target,restore_id='resident-restore',catalogs=[{k:catalog[k] for k in ('catalog','catalog_digest')}],confirm_restore=True,confirm_read_barrier=True)
        restored=PlatformStore(target/DB)
        try:
            api=ResidentSummary(restored)
            with self.assertRaises(PlatformError) as error:api.get(f.agent,f.scope)
            self.assertEqual(error.exception.code,'SCOPE_RECOVERY_REQUIRED')
            ScopeMaintenance(restored).configure(f.admin,f.scope,frozen=False,expected_revision=1,reason='Synthetic resume',operation_id='resident-resume')
            self.assertEqual(api.get(f.agent,f.scope),original)
            self.assertEqual(api.get(f.admin,f.scope)['state'],'missing')
            self.assertEqual(restored.db.execute('SELECT count(*) FROM resident_summary_evidence').fetchone()[0],1)
            self.assertEqual(restored.db.execute('PRAGMA integrity_check').fetchone()[0],'ok');self.assertEqual(restored.db.execute('PRAGMA foreign_key_check').fetchall(),[])
        finally:restored.close()
        self.assertEqual(file_sha(bundle/DB),fingerprint)
    def test_failed_migration52_preserves_original51_selection_then_upgrades(self):
        f=self.f;path=f.store.path.parent/'old51.db';db=sqlite3.connect(path);f.store.db.backup(db)
        without_resident_summary_schema(db);db.execute("UPDATE platform_meta SET value='51' WHERE key='schema_version'");db.commit();db.close()
        original=Path.read_text
        def broken(p,*args,**kwargs):return 'CREATE TABLE failed52_probe(id TEXT);\nCREATE TABLE unfinished(' if p.name=='migration_v52.sql' else original(p,*args,**kwargs)
        with patch.object(Path,'read_text',broken):
            with self.assertRaises(PlatformError):PlatformStore(path)
        db=sqlite3.connect(path)
        try:
            self.assertEqual(db.execute("SELECT value FROM platform_meta WHERE key='schema_version'").fetchone()[0],'51')
            self.assertFalse(db.execute("SELECT 1 FROM sqlite_master WHERE name='failed52_probe'").fetchall())
        finally:db.close()
        upgraded=PlatformStore(path)
        try:
            assert_current_schema(self,upgraded)
            self.assertEqual(upgraded.db.execute('SELECT count(*) FROM context_pin_heads').fetchone()[0],1)
            self.assertEqual(upgraded.db.execute('SELECT count(*) FROM resident_summaries').fetchone()[0],0)
        finally:upgraded.close()
