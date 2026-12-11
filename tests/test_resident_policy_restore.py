from test_schema_fixture import POST_84_TABLES
from test_schema_fixture import assert_current_schema,assert_empty_alias_table,ALIAS_TABLES
from test_schema_fixture import INTERPRETATION_TABLES,INTERPRETATION_OBJECTS
from test_schema_fixture import NOTE_SELECTION_TABLES,NOTE_SELECTION_OBJECTS
from test_schema_fixture import EVIDENCE_IDENTITY_TABLES,EVIDENCE_IDENTITY_OBJECTS
from test_schema_fixture import IDENTITY_REVIEW_TABLES,IDENTITY_REVIEW_OBJECTS
"""Nonempty policy export/restore and atomic migration from a synthetic Core52 copy."""
from test_schema_fixture import REDIRECT_TABLES
import unittest,sqlite3,hashlib
from pathlib import Path
from unittest.mock import patch
import test_resident_policy as fixtures
from seraph_platform import PlatformStore,PlatformError
from seraph_platform.resident_policy import ResidentPolicy
from seraph_platform.resident_summary import ResidentSummary
from seraph_platform.maintenance import ScopeMaintenance
from seraph_platform.frozen_export import FrozenExport,DB,file_sha
from seraph_platform.protected_restore import ProtectedRestore
from seraph_platform.forgetting_catalog import ForgettingCatalog
from test_schema_fixture import without_resident_policy_schema

class ResidentPolicyRestoreTests(unittest.TestCase):
    def setUp(self):
        self.h=fixtures.ResidentPolicyTests();self.h.setUp();self.addCleanup(self.h.doCleanups);self.f=self.h.f
    def test_nonempty_private_policy_and_summary_restore_with_read_barrier(self):
        h=self.h;f=self.f;h.h.enqueue();h.h.process();receipt=h.save();h.save(values={'enabled':False,'min_interval_seconds':600},expected_revision=1,operation_id='policy-disable')
        original=h.policy.get(f.agent,f.scope);summary=h.h.get()
        ScopeMaintenance(f.store).configure(f.admin,f.scope,frozen=True,expected_revision=0,reason='Synthetic policy export',operation_id='policy-freeze')
        catalog=ForgettingCatalog(f.store).export(f.admin,f.scope);bundle=f.store.path.parent/'policy-export';target=f.store.path.parent/'policy-restored'
        FrozenExport(f.store).create(f.admin,output_dir=bundle,expected_maintenance_revisions={f.scope:1},export_id='policy-export');fingerprint=file_sha(bundle/DB)
        ProtectedRestore().restore(bundle=bundle,output_dir=target,restore_id='policy-restore',catalogs=[{k:catalog[k] for k in ('catalog','catalog_digest')}],confirm_restore=True,confirm_read_barrier=True)
        restored=PlatformStore(target/DB)
        try:
            api=ResidentPolicy(restored)
            with self.assertRaises(PlatformError) as error:api.get(f.agent,f.scope)
            self.assertEqual(error.exception.code,'SCOPE_RECOVERY_REQUIRED')
            ScopeMaintenance(restored).configure(f.admin,f.scope,frozen=False,expected_revision=1,reason='Synthetic policy resume',operation_id='policy-resume')
            self.assertEqual(api.get(f.agent,f.scope),original);self.assertEqual(api.get(f.admin,f.scope)['revision'],0)
            self.assertTrue(api.get(f.agent,f.scope,policy_revision=1)['values']['enabled'])
            self.assertEqual(api.configure(f.agent,f.scope,values={'enabled':True,'min_interval_seconds':0},expected_revision=0,reason='Synthetic automatic scheduling',operation_id='resident-policy'),receipt)
            self.assertEqual(api.get(f.agent,f.scope)['revision'],2)
            self.assertEqual(ResidentSummary(restored).get(f.agent,f.scope),summary)
            self.assertEqual(restored.db.execute('PRAGMA foreign_key_check').fetchall(),[])
        finally:restored.close()
        self.assertEqual(file_sha(bundle/DB),fingerprint)
    def test_failed53_migration_preserves_nonempty52_then_adds_empty_policy_tables(self):
        h=self.h;f=self.f;h.h.enqueue();h.h.process();path=f.store.path.parent/'old52.db';db=sqlite3.connect(path);f.store.db.backup(db)
        without_resident_policy_schema(db);db.execute("UPDATE platform_meta SET value='52' WHERE key='schema_version'");db.commit();db.close()
        def rows():
            db=sqlite3.connect(path)
            try:return {r[0]:hashlib.sha256(repr(sorted(repr(tuple(v)) for v in db.execute('SELECT * FROM "'+r[0]+'"'))).encode()).hexdigest() for r in db.execute("SELECT name FROM sqlite_master WHERE type='table' AND name NOT LIKE 'sqlite_%' AND name!='platform_meta'")}
            finally:db.close()
        before=rows();inode=path.stat().st_ino;original=Path.read_text
        def broken(p,*args,**kwargs):return 'CREATE TABLE failed53_probe(id TEXT);\nCREATE TABLE unfinished(' if p.name=='migration_v53.sql' else original(p,*args,**kwargs)
        with patch.object(Path,'read_text',broken):
            with self.assertRaises(PlatformError):PlatformStore(path)
        self.assertEqual(rows(),before)
        db=sqlite3.connect(path)
        try:self.assertEqual(db.execute("SELECT value FROM platform_meta WHERE key='schema_version'").fetchone()[0],'52')
        finally:db.close()
        upgraded=PlatformStore(path)
        try:
            assert_current_schema(self,upgraded);assert_empty_alias_table(self,upgraded);self.assertEqual(path.stat().st_ino,inode)
            self.assertEqual(upgraded.db.execute('SELECT count(*) FROM resident_summaries').fetchone()[0],1)
            self.assertEqual(ResidentPolicy(upgraded).get(f.agent,f.scope)['revision'],0)
            self.assertEqual(upgraded.db.execute('PRAGMA foreign_key_check').fetchall(),[])
            self.assertEqual(upgraded.db.execute('PRAGMA integrity_check').fetchone()[0],'ok')
        finally:upgraded.close()
        after=rows();self.assertEqual({k:after[k] for k in before},before)
        from test_schema_fixture import LEXICAL_TABLES,LEXICAL_POLICY_TABLES
        self.assertEqual(set(after)-set(before),{'resident_policy_heads','resident_policy_revisions'}|LEXICAL_TABLES|LEXICAL_POLICY_TABLES|{'evidence_contributions','evidence_producer_bindings','evidence_contribution_withdrawals','read_payload_meta','read_body_payloads','read_evidence_meta','read_evidence_generation','read_evidence_payloads','read_mutation_events'}|REDIRECT_TABLES|IDENTITY_REVIEW_TABLES|EVIDENCE_IDENTITY_TABLES|NOTE_SELECTION_TABLES|INTERPRETATION_TABLES|{'scope_mutation_epochs'}|ALIAS_TABLES|POST_84_TABLES)
