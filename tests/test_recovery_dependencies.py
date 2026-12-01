"""Snapshot recovery reports must not imply external credentials were restored."""
from contextlib import closing
import json,sqlite3,subprocess,sys,unittest
import test_upstream_activation as fixtures
from seraph_platform.frozen_export import FrozenExport,verify,file_sha,DB,MANIFEST
from seraph_platform.frozen_restore import FrozenRestore
from seraph_platform.maintenance import ScopeMaintenance
from seraph_platform.recovery_dependencies import inventory


class RecoveryDependencyTests(unittest.TestCase):
    def setUp(self):
        self.f=fixtures.ActivationTests();self.f.setUp();self.addCleanup(self.f.doCleanups)
        self.store=self.f.store;self.owner=self.f.owner;self.scope=self.f.scope
        self.folder=self.store.path.parent/'sealed-recovery';self.exporter=FrozenExport(self.store)
    def report(self):
        with self.store.transaction():return inventory(self.store.db)
    def seal(self):
        expected={}
        for row in self.store.db.execute('SELECT id FROM scopes'):
            scope=row[0];m=ScopeMaintenance(self.store);state=m.get(self.owner,scope)
            result=m.configure(self.owner,scope,frozen=True,expected_revision=state['revision'],reason='Local recovery validation',operation_id='freeze-'+scope)
            expected[scope]=result['revision']
        return self.exporter.create(self.owner,output_dir=self.folder,expected_maintenance_revisions=expected,export_id='recovery-fixture')
    def test_static_and_bound_then_suspended_states_do_not_claim_remote_readiness(self):
        static=self.report();self.assertEqual(static['upstream_oauth']['history_rows'],0)
        self.assertEqual(static['gateway']['connections'],1);self.assertFalse(static['ready_for_service_resume'])
        self.f.activate();active=self.report();self.assertEqual(active['upstream_oauth']['current_active'],1)
        plan=self.f.api.suspension_preview(self.owner,self.scope,'existing')
        self.f.api.suspension_apply(self.owner,self.scope,'existing',plan_digest=plan['plan_digest'],reason='Recovery review',operation_id='stop')
        stopped=self.report();self.assertEqual(stopped['upstream_oauth']['history_rows'],2)
        self.assertEqual(stopped['upstream_oauth']['current_active'],0);self.assertEqual(stopped['upstream_oauth']['current_suspended'],1)
        self.assertFalse(stopped['upstream_oauth']['private_vault_included']);self.assertFalse(stopped['credentials_read'])
    def test_config_changed_head_and_shared_reference_are_counted_once(self):
        self.f.activate();other=self.f.add_shared();before=self.report()
        self.assertEqual(before['upstream_oauth']['current_active'],1)
        self.assertEqual(before['upstream_oauth']['history_without_current_binding'],1)
        self.f.activate('shared');after=self.report()
        self.assertEqual(after['upstream_oauth']['current_active'],2)
        self.assertEqual(after['upstream_oauth']['history_without_current_binding'],0)
        self.assertEqual(after['gateway']['connections'],2)
    def test_schema42_binding_is_active_and_absent_old_tables_are_unknown(self):
        self.f.activate()
        with closing(sqlite3.connect(':memory:')) as copy:
            self.store.db.backup(copy);copy.execute('ALTER TABLE gateway_authorization_bindings DROP COLUMN state')
            old=inventory(copy);self.assertEqual(old['upstream_oauth']['current_active'],1)
            self.assertEqual(old['upstream_oauth']['current_suspended'],0)
        with closing(sqlite3.connect(':memory:')) as missing:
            old=inventory(missing);self.assertIsNone(old['upstream_oauth']['history_rows'])
            self.assertIsNone(old['gateway']['unresolved_calls']);self.assertFalse(old['external_state_verified'])
    def test_sealed_verify_restore_and_cli_report_only_core_identity_preservation(self):
        self.f.activate();private_before=self.f.v.status(self.owner,self.f.f.f.reference)
        plan=self.exporter.plan(self.owner);self.assertEqual(plan['recovery_dependencies'],self.report())
        created=self.seal();before={n:file_sha(self.folder/n) for n in (DB,MANIFEST)}
        checked=verify(self.folder);self.assertEqual(created['recovery_dependencies'],checked['recovery_dependencies'])
        restored=FrozenRestore().restore(bundle=self.folder,output_dir=self.store.path.parent/'restored-recovery',restore_id='recovery-target',confirm_restore=True)
        self.assertEqual(restored['identity_preservation_scope'],'core_database_only')
        self.assertEqual(restored['recovery_dependencies'],checked['recovery_dependencies'])
        self.assertFalse(restored['recovery_dependencies']['external_configuration']['accounts_and_sessions_included'])
        self.assertFalse(restored['recovery_dependencies']['ready_for_service_resume'])
        # Existing export-verify is the only CLI needed; no alternate export or
        # credentials are introduced and no file identities are recreated.
        cli=subprocess.run([sys.executable,'-B','-m','seraph_platform','export-verify','--bundle',str(self.folder)],capture_output=True,text=True)
        self.assertEqual(cli.returncode,0,cli.stderr);self.assertEqual(json.loads(cli.stdout)['recovery_dependencies'],checked['recovery_dependencies'])
        self.assertEqual({n:file_sha(self.folder/n) for n in (DB,MANIFEST)},before)
        self.assertEqual(self.f.v.status(self.owner,self.f.f.f.reference),private_before)
        self.assertEqual({p.name for p in self.folder.iterdir()},{DB,MANIFEST})
    def test_copied_vault_and_guard_bytes_cannot_impersonate_original_execution_identity(self):
        import shutil,time
        from seraph_platform import PlatformStore,PlatformError
        from seraph_platform.upstream_vault import UpstreamVault
        self.f.activate();binding=self.f.binding();self.seal()
        target=self.store.path.parent/'restored-identity'
        FrozenRestore().restore(bundle=self.folder,output_dir=target,restore_id='identity-target',confirm_restore=True)
        private=target/'upstream.db'
        with closing(sqlite3.connect(private)) as clone:self.f.v.db.backup(clone)
        private.chmod(0o600)
        guards=target/('.'+private.name+'.upstream-oauth-locks')
        original_guards={p.name:p.stat().st_ino for p in self.f.v.guards.root.iterdir()}
        shutil.copytree(self.f.v.guards.root,guards)
        restored=PlatformStore(target/DB)
        try:
            vault=UpstreamVault(private,restored,owner_principal_id=self.owner.principal_id,clock=self.f.v.clock)
            try:
                # Metadata and grant bytes alone can look ready. The original
                # native guard must still refuse, before any HTTP operation.
                self.assertEqual(vault.summary(self.owner,self.f.f.f.reference)['state'],'ready')
                before=len(self.f.f.f.f.requests)
                resolver=vault.resolver(self.f.client,self.f.f.f.reference,expected_grant=binding['grant_id'])
                with self.assertRaises(PlatformError) as caught:
                    resolver.resolve_for_gateway(self.f.f.f.reference,self.f.client.resource,deadline=time.monotonic()+1,allow_refresh=True,before_send=lambda:None)
                self.assertEqual(caught.exception.code,'GATEWAY_EXECUTOR_IDENTITY')
                self.assertEqual(len(self.f.f.f.f.requests),before)
            finally:vault.close()
        finally:restored.close()
        self.assertEqual({p.name:p.stat().st_ino for p in self.f.v.guards.root.iterdir()},original_guards)

    def test_inventory_does_not_load_configs_arguments_or_secret_columns(self):
        self.f.activate();denied=[]
        def authorizer(action,table,column,*_):
            if action==sqlite3.SQLITE_READ and column in ('binding_json','guard_json','access_value','refresh_value','config_json','args_digest'):
                # config_json is needed only for exact credential-reference
                # comparison. SQLite evaluates JSON locally; it never returns
                # full configuration text into Python or the report.
                if column!='config_json':denied.append((table,column));return sqlite3.SQLITE_DENY
            return sqlite3.SQLITE_OK
        self.store.db.set_authorizer(authorizer)
        try:report=self.report()
        finally:self.store.db.set_authorizer(None)
        self.assertEqual(denied,[]);encoded=json.dumps(report)
        self.assertNotIn('secret://',encoded);self.assertNotIn(self.f.client.resource,encoded)
        self.assertNotIn('grant_id',encoded);self.assertNotIn('guard_digest',encoded)


class RecoveryCallAccountingTests(unittest.TestCase):
    def test_only_unresolved_issued_calls_are_counted_and_unknown_is_not_success(self):
        # A real SQLite query across multiple pending and terminal receipts;
        # report generation does not update/reconcile/retry any operation.
        with closing(sqlite3.connect(':memory:')) as db:
            db.executescript('''CREATE TABLE gateway_calls(id TEXT PRIMARY KEY);
              CREATE TABLE gateway_call_attempts(call_id TEXT PRIMARY KEY);
              CREATE TABLE gateway_call_results(call_id TEXT PRIMARY KEY,outcome TEXT);
              INSERT INTO gateway_calls VALUES ('unissued'),('issued'),('unknown'),('success');
              INSERT INTO gateway_call_attempts VALUES ('issued'),('unknown'),('success');
              INSERT INTO gateway_call_results VALUES ('unknown','unknown'),('success','success');''')
            before=db.total_changes;report=inventory(db)
            self.assertEqual(report['gateway']['unresolved_calls'],2)
            self.assertEqual(report['gateway']['unresolved_issued_calls'],1)
            self.assertEqual(report['gateway']['unknown_results'],1)
            self.assertEqual(db.total_changes,before);self.assertFalse(report['gateway']['executor_ownership_verified'])
