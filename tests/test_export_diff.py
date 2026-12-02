"""Read-only delta accounting without source payload/key leakage or replay."""
import json
from pathlib import Path
import unittest
from seraph_platform import PlatformError
from seraph_platform.maintenance import ScopeMaintenance
from seraph_platform.frozen_export import FrozenExport,file_sha,DB
from seraph_platform.export_diff import compare
import test_frozen_export as fixtures


class ExportDiffTests(unittest.TestCase):
    def setUp(self):
        self.f=fixtures.FrozenExportTests();self.f.setUp();self.addCleanup(self.f.doCleanups)
        self.f.create();self.before=self.f.folder;self.after=Path(self.f.f.temp.name)/'after'
        self.store,self.owner,self.scope=self.f.store,self.f.session,self.f.f.scope
        self.maintenance=ScopeMaintenance(self.store)
    def seal(self):
        return FrozenExport(self.store).create(self.owner,output_dir=self.after,
            expected_maintenance_revisions={self.scope:3,self.f.f.private:1},export_id='current')
    def cycle(self):
        self.maintenance.configure(self.owner,self.scope,frozen=False,expected_revision=1,reason='Simulated cutover',operation_id='resume')
    def freeze(self):
        self.maintenance.configure(self.owner,self.scope,frozen=True,expected_revision=2,reason='Preserve current state',operation_id='freeze-current')

    def test_same_snapshot_is_identical_and_not_a_recovery_authorization(self):
        report=compare(self.before,self.before)
        self.assertTrue(report['summary']['logical_data_identical'])
        self.assertTrue(report['summary']['append_only_history_preserved'])
        self.assertFalse(report['automatic_merge_performed']);self.assertFalse(report['ready_for_rollback'])

    def test_new_knowledge_preserved_and_report_does_not_include_payload_or_key_values(self):
        self.cycle()
        self.store.record_source(self.owner,self.scope,system='fixture',external_id='private-external-key',
            content='synthetic-private-payload-should-not-appear',operation_id='private-operation-id')
        self.freeze();self.seal()
        hashes=[file_sha(path/DB) for path in (self.before,self.after)]
        report=compare(self.before,self.after)
        self.assertFalse(report['summary']['logical_data_identical'])
        self.assertTrue(report['summary']['append_only_history_preserved'])
        table=next(row for row in report['tables'] if row['table']=='sources')
        self.assertEqual(table['counts'],{'added':1,'modified':0,'removed':0})
        encoded=json.dumps(report)
        for secret in ('synthetic-private-payload-should-not-appear','private-external-key','private-operation-id'):
            self.assertNotIn(secret,encoded)
        self.assertEqual(hashes,[file_sha(path/DB) for path in (self.before,self.after)])
        self.assertEqual(report,compare(self.before,self.after))

    def test_security_changes_are_not_classified_as_disposable_runtime(self):
        self.cycle();self.store.set_grants(self.owner,self.f.f.agent.principal_id,self.scope,['read'])
        self.freeze();self.seal();report=compare(self.before,self.after)
        self.assertTrue(report['summary']['security_changes_present'])
        grants=next(row for row in report['tables'] if row['table']=='scope_grants')
        self.assertEqual(grants['category'],'security_and_scope');self.assertEqual(grants['counts']['removed'],2)

    def test_backward_comparison_reports_lost_immutable_history(self):
        self.cycle();self.store.record_source(self.owner,self.scope,system='fixture',external_id='added',content='Retain',operation_id='add')
        self.freeze();self.seal();report=compare(self.after,self.before)
        self.assertFalse(report['summary']['append_only_history_preserved'])
        self.assertIn('source_revisions',{row['table'] for row in report['lineage_violations']})

    def test_mutable_head_changes_name_columns_without_values(self):
        self.cycle();self.store.record_source(self.owner,self.scope,system='fixture',external_id='source-1',
            content='Changed private contents',expected_revision=1,operation_id='edit')
        self.freeze();self.seal();report=compare(self.before,self.after)
        table=next(row for row in report['tables'] if row['table']=='sources')
        self.assertEqual(table['counts']['modified'],1)
        self.assertEqual(table['changes'][0]['changed_columns'],['current_revision'])
        self.assertNotIn('Changed private contents',json.dumps(report))

    def test_bounded_mutation_journal_is_runtime_not_business_append_only_history(self):
        from seraph_platform.export_diff import category,_append_only
        self.assertEqual(category('read_mutation_events'),'runtime_and_audit')
        protected=_append_only(self.store.db)
        self.assertNotIn('read_mutation_events',protected);self.assertIn('source_revisions',protected)

    def test_unknown_extension_tables_and_blobs_require_review_without_payload_leakage(self):
        self.store.db.execute('CREATE TABLE custom_aux(id INTEGER PRIMARY KEY,value BLOB)')
        before=Path(self.f.f.temp.name)/'extension-before'
        FrozenExport(self.store).create(self.owner,output_dir=before,expected_maintenance_revisions={self.scope:1,self.f.f.private:1},export_id='extension-baseline')
        self.cycle();self.store.db.execute('INSERT INTO custom_aux VALUES (?,?)',(1,b'synthetic-private-blob-value'))
        self.freeze();self.seal();report=compare(before,self.after)
        self.assertTrue(report['summary']['unclassified_changes_present'])
        self.assertEqual(report['categories']['unclassified']['added'],1)
        self.assertNotIn('synthetic-private-blob-value',json.dumps(report))

    def test_schema_change_and_unrelated_workspace_are_not_treated_as_mergeable(self):
        self.store.db.execute('CREATE TABLE custom_aux(id INTEGER PRIMARY KEY)');self.cycle();self.freeze();self.seal()
        with self.assertRaises(PlatformError) as exc:compare(self.before,self.after)
        self.assertEqual(exc.exception.code,'DIFF_SCHEMA_DIVERGED')
        other=fixtures.FrozenExportTests();other.setUp();self.addCleanup(other.doCleanups);other.create()
        with self.assertRaises(PlatformError) as exc:compare(self.before,other.folder)
        self.assertEqual(exc.exception.code,'DIFF_WORKSPACE_MISMATCH')

    def test_cli_writes_private_report_and_refuses_to_overwrite_or_approve_it(self):
        import subprocess,sys
        self.cycle();self.store.record_source(self.owner,self.scope,system='fixture',external_id='cli',content='Private CLI source',operation_id='cli-add')
        self.freeze();self.seal();output=Path(self.f.f.temp.name)/'diff.json'
        command=[sys.executable,'-m','seraph_platform','export-diff','--baseline',str(self.before),'--current',str(self.after),'--output',str(output)]
        first=subprocess.run(command,capture_output=True,text=True)
        self.assertEqual(first.returncode,0,first.stderr);self.assertFalse(json.loads(first.stdout)['ready_for_rollback'])
        self.assertEqual(output.stat().st_mode&0o777,0o600)
        original=output.read_bytes()
        duplicate=subprocess.run(command,capture_output=True,text=True)
        self.assertEqual(duplicate.returncode,2);self.assertEqual(json.loads(duplicate.stderr)['code'],'DIFF_REPORT_EXISTS')
        checked=subprocess.run(command+['--verify-existing'],capture_output=True,text=True)
        self.assertEqual(checked.returncode,0,checked.stderr);self.assertTrue(json.loads(checked.stdout)['report_verified_existing'])
        self.assertEqual(output.read_bytes(),original)
        changed=json.loads(original);changed['tampered']=True;output.write_text(json.dumps(changed))
        rejected=subprocess.run(command+['--verify-existing'],capture_output=True,text=True)
        self.assertEqual(rejected.returncode,2);self.assertEqual(json.loads(rejected.stderr)['code'],'DIFF_REPORT_CHANGED')
        self.assertTrue(json.loads(output.read_text())['tampered'])
