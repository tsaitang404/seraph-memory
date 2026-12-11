from test_schema_fixture import POST_84_TABLES
from test_schema_fixture import assert_current_schema,assert_empty_alias_table,ALIAS_TABLES
from test_schema_fixture import INTERPRETATION_TABLES,INTERPRETATION_OBJECTS
from test_schema_fixture import NOTE_SELECTION_TABLES,NOTE_SELECTION_OBJECTS
from test_schema_fixture import EVIDENCE_IDENTITY_TABLES,EVIDENCE_IDENTITY_OBJECTS
from test_schema_fixture import IDENTITY_REVIEW_TABLES,IDENTITY_REVIEW_OBJECTS
"""Persisted scheduling, never a service switch or permission expansion."""
from contextlib import closing
from pathlib import Path
import sqlite3
from test_schema_fixture import REDIRECT_TABLES
import unittest
from unittest.mock import patch
import test_lexical_jobs as fixtures
from seraph_platform import PlatformStore, PlatformError, Session
from seraph_platform.lexical_jobs import LexicalMaintenanceJobs
from seraph_platform.lexical_policy import LexicalSchedulePolicy, DEFAULTS
from test_schema_fixture import without_lexical_policy_schema,LEXICAL_POLICY_TABLES

class LexicalPolicyTests(unittest.TestCase):
    def setUp(self):
        self.h=fixtures.LexicalJobTests();self.h.setUp();self.addCleanup(self.h.doCleanups)
        self.policy=LexicalSchedulePolicy(self.h.store)
    def prepare(self):
        h=self.h;h.add('synthetic original observation');h.enqueue(mode='rebuild');h.jobs.run_one(h.owner,h.scope)
    def configure(self,enabled=True,interval=300,expected=0,op='policy'):
        h=self.h
        return self.policy.configure(h.owner,h.scope,values={'enabled':enabled,'min_interval_seconds':interval},
            expected_revision=expected,reason='Synthetic scheduling preference',operation_id=op)
    def test_default_off_does_not_bind_scope_or_enqueue(self):
        h=self.h;before=h.store.db.total_changes
        self.assertEqual(self.policy.get(h.owner,h.scope)['values'],DEFAULTS)
        self.assertEqual(h.jobs.schedule_configured(h.owner,h.scope),{'state':'disabled'})
        self.assertEqual(h.store.db.total_changes,before)
        self.assertIsNone(h.store.db.execute('SELECT queue_scope_id FROM lexical_canonical_generation').fetchone()[0])
        with self.assertRaises(PlatformError) as error:self.configure()
        self.assertEqual(error.exception.code,'LEXICAL_INDEX_ANCHOR_UNCONFIGURED')
    def test_revision_history_replay_and_reopen_preserve_policy(self):
        h=self.h;self.prepare();receipt=self.configure()
        self.configure(False,expected=1,op='disable')
        self.assertEqual(self.configure(),receipt)
        with closing(PlatformStore(h.store.path)) as other:
            api=LexicalSchedulePolicy(other)
            self.assertEqual(api.get(h.owner,h.scope)['revision'],2)
            self.assertFalse(api.get(h.owner,h.scope)['values']['enabled'])
            self.assertTrue(api.get(h.owner,h.scope,policy_revision=1)['values']['enabled'])
        with self.assertRaises(PlatformError) as error:self.configure(expected=1,op='stale')
        self.assertEqual(error.exception.code,'REVISION_CONFLICT')
    def test_enabled_policy_throttles_changed_generation_and_survives_reopen(self):
        h=self.h;self.prepare();self.configure();h.add('first new observation')
        first=h.jobs.schedule_configured(h.owner,h.scope);self.assertEqual(first['state'],'scheduled')
        h.jobs.run_one(h.owner,h.scope);h.now+=1;h.add('second new observation')
        with closing(PlatformStore(h.store.path,clock=lambda:h.now)) as other:
            api=LexicalMaintenanceJobs(other);before=other.db.total_changes
            limited=api.schedule_configured(h.owner,h.scope)
            self.assertEqual(limited,{'state':'throttled','eligible_at':1800000300})
            self.assertEqual(other.db.total_changes,before)
        h.now=1800000300
        next_job=h.jobs.schedule_configured(h.owner,h.scope)
        self.assertEqual(next_job['state'],'scheduled');self.assertNotEqual(next_job['job_id'],first['job_id'])
    def test_manual_request_bypasses_interval_but_disabled_policy_creates_nothing(self):
        h=self.h;self.prepare();self.configure();h.add('first new observation')
        h.jobs.step(h.owner,h.scope,use_policy=True)
        h.add('second new observation');self.configure(False,expected=1,op='disable')
        self.assertEqual(h.jobs.schedule_configured(h.owner,h.scope),{'state':'disabled'})
        # Existing explicit host scheduling remains an intentional one-shot request.
        self.assertEqual(h.jobs.step(h.owner,h.scope,schedule=True)['state'],'succeeded')
    def test_disable_does_not_cancel_previously_approved_pending_job(self):
        h=self.h;self.prepare();self.configure();h.add('new observation')
        job=h.jobs.schedule_configured(h.owner,h.scope);self.configure(False,expected=1,op='disable')
        done=h.jobs.step(h.owner,h.scope,use_policy=True)
        self.assertEqual(done['scheduling']['state'],'disabled');self.assertEqual(done['job']['id'],job['job_id'])
        self.assertEqual(done['state'],'succeeded')
    def test_no_host_opt_in_keeps_policy_from_scheduling(self):
        h=self.h;self.prepare();self.configure();h.add('new observation')
        before=h.store.db.execute('SELECT count(*) FROM jobs').fetchone()[0]
        self.assertEqual(h.jobs.step(h.owner,h.scope)['state'],'idle')
        self.assertEqual(h.store.db.execute('SELECT count(*) FROM jobs').fetchone()[0],before)
    def test_zero_interval_and_clock_rollback_are_explicit(self):
        h=self.h;self.prepare();self.configure(interval=0);h.add('new observation')
        h.jobs.step(h.owner,h.scope,use_policy=True);h.add('next observation')
        self.assertEqual(h.jobs.schedule_configured(h.owner,h.scope)['state'],'scheduled')
        h.jobs.run_one(h.owner,h.scope);h.now-=1;h.add('later observation')
        self.assertEqual(h.jobs.schedule_configured(h.owner,h.scope)['state'],'throttled')
    def test_throttle_survives_completed_job_history_pruning(self):
        h=self.h;self.prepare();self.configure();h.add('new observation')
        planned=h.jobs.schedule_configured(h.owner,h.scope);h.jobs.run_one(h.owner,h.scope)
        with h.store.transaction():h.store.db.execute('DELETE FROM jobs WHERE id=?',(planned['job_id'],))
        h.add('later observation')
        self.assertEqual(h.jobs.schedule_configured(h.owner,h.scope)['state'],'throttled')
    def test_concurrent_policy_planners_enqueue_once_and_share_cooldown(self):
        from concurrent.futures import ThreadPoolExecutor
        from threading import Barrier
        h=self.h;self.prepare();self.configure();h.add('new observation')
        with closing(PlatformStore(h.store.path,clock=lambda:h.now)) as other:
            peer=LexicalMaintenanceJobs(other);barrier=Barrier(2)
            def plan(api):
                barrier.wait(timeout=5)
                return api.schedule_configured(h.owner,h.scope)['state']
            with ThreadPoolExecutor(max_workers=2) as executor:
                first=executor.submit(plan,h.jobs);second=executor.submit(plan,peer)
                self.assertEqual(sorted([first.result(timeout=10),second.result(timeout=10)]),['scheduled','throttled'])
        self.assertEqual(h.store.db.execute('SELECT count(*) FROM jobs').fetchone()[0],2)
    def test_state_write_failure_rolls_back_enqueue_and_operation_receipt(self):
        h=self.h;self.prepare();self.configure();h.add('new observation')
        before=[tuple(row) for row in h.store.db.execute('SELECT * FROM jobs')]
        receipts=h.store.db.execute('SELECT count(*) FROM operations').fetchone()[0]
        with h.store.transaction():h.store.db.execute("CREATE TRIGGER fail_schedule_state BEFORE INSERT ON lexical_schedule_state BEGIN SELECT RAISE(ABORT,'synthetic failure'); END")
        with self.assertRaises(sqlite3.IntegrityError):h.jobs.schedule_configured(h.owner,h.scope)
        self.assertEqual([tuple(row) for row in h.store.db.execute('SELECT * FROM jobs')],before)
        self.assertEqual(h.store.db.execute('SELECT count(*) FROM operations').fetchone()[0],receipts)
    def test_nonowner_invalid_values_and_shared_scope_are_refused(self):
        h=self.h;self.prepare();worker=Session(h.store.provision_principal(h.owner,'Worker'))
        for method in (lambda:self.policy.get(worker,h.scope),lambda:self.policy.configure(worker,h.scope,
            values=DEFAULTS,expected_revision=0,reason='Synthetic',operation_id='worker')):
            with self.assertRaises(PlatformError):method()
        for values in ({'enabled':1,'min_interval_seconds':0},{'enabled':True,'min_interval_seconds':True},
                       {'enabled':True,'min_interval_seconds':86401},{'enabled':True}):
            with self.assertRaises(PlatformError):self.policy.configure(h.owner,h.scope,values=values,
                expected_revision=0,reason='Synthetic',operation_id='invalid')
        with self.assertRaises(PlatformError):h.jobs.step(h.owner,h.scope,schedule=True,use_policy=True)
        with h.store.transaction():
            with self.assertRaises(sqlite3.IntegrityError):
                # No successful configure occurred, so first write this revision.
                self.configure();h.store.db.execute("UPDATE lexical_policy_revisions SET reason='changed'")
        h.store.set_grants(h.owner,worker.principal_id,h.scope,['read'])
        with self.assertRaises(PlatformError) as error:self.policy.get(h.owner,h.scope)
        self.assertEqual(error.exception.code,'LEXICAL_INDEX_SCOPE')

    def test_real_cli_requires_host_policy_opt_in_and_honors_persistent_interval(self):
        import subprocess,json
        h=self.h;self.prepare();self.configure(interval=86400);h.add('new observation')
        command=h.lexical_cli_command()+['--database',str(h.store.path),'--principal',h.owner.principal_id,
            '--scope',h.scope,'--once']
        disabled=subprocess.run(command,capture_output=True,text=True,timeout=10)
        self.assertEqual(disabled.returncode,0,disabled.stderr)
        self.assertEqual(json.loads(disabled.stdout)['scheduling'],'disabled')
        first=subprocess.run(command+['--use-policy'],capture_output=True,text=True,timeout=10)
        self.assertEqual(first.returncode,0,first.stderr)
        self.assertEqual(json.loads(first.stdout)['state'],'succeeded')
        h.add('later observation')
        second=subprocess.run(command+['--use-policy'],capture_output=True,text=True,timeout=10)
        self.assertEqual(second.returncode,0,second.stderr)
        self.assertEqual(json.loads(second.stdout)['scheduling'],'throttled')
        self.assertFalse(h.api.audit()['checkpoint_current'])

    def test_export_restore_keeps_policy_interval_and_existing_read_barrier(self):
        from seraph_platform.maintenance import ScopeMaintenance
        from seraph_platform.frozen_export import FrozenExport,DB,file_sha
        from seraph_platform.protected_restore import ProtectedRestore
        from seraph_platform.forgetting_catalog import ForgettingCatalog
        h=self.h;self.prepare();self.configure();h.add('new observation')
        h.jobs.step(h.owner,h.scope,use_policy=True)
        original=self.policy.get(h.owner,h.scope)
        bundle=h.store.path.parent/'export';target=h.store.path.parent/'restored'
        ScopeMaintenance(h.store).configure(h.owner,h.scope,frozen=True,expected_revision=0,
            reason='Synthetic export',operation_id='freeze')
        catalog=ForgettingCatalog(h.store).export(h.owner,h.scope)
        FrozenExport(h.store).create(h.owner,output_dir=bundle,expected_maintenance_revisions={h.scope:1},export_id='policy-export')
        fingerprint=file_sha(bundle/DB)
        ProtectedRestore().restore(bundle=bundle,output_dir=target,restore_id='policy-restore',
            catalogs=[{k:catalog[k] for k in ('catalog','catalog_digest')}],confirm_restore=True,confirm_read_barrier=True)
        with closing(PlatformStore(target/DB,clock=lambda:h.now)) as restored:
            api=LexicalSchedulePolicy(restored)
            with self.assertRaises(PlatformError) as error:api.get(h.owner,h.scope)
            self.assertEqual(error.exception.code,'SCOPE_RECOVERY_REQUIRED')
            ScopeMaintenance(restored).configure(h.owner,h.scope,frozen=False,expected_revision=1,
                reason='Synthetic resume',operation_id='resume')
            self.assertEqual(api.get(h.owner,h.scope),original)
            self.assertEqual(LexicalMaintenanceJobs(restored).schedule_configured(h.owner,h.scope)['state'],'throttled')
        self.assertEqual(file_sha(bundle/DB),fingerprint)

class LexicalPolicyMigrationTests(unittest.TestCase):
    def test_nonempty54_upgrade_failure_and_success_preserve_original_rows(self):
        h=LexicalPolicyTests();h.setUp();self.addCleanup(h.doCleanups);h.prepare();store=h.h.store
        path=store.path.parent/'historical54.db'
        with closing(sqlite3.connect(path)) as db:
            store.db.backup(db);without_lexical_policy_schema(db)
            db.execute("UPDATE platform_meta SET value='54' WHERE key='schema_version'");db.commit()
        def snapshot():
            with closing(sqlite3.connect(path)) as db:
                names=[row[0] for row in db.execute("SELECT name FROM sqlite_master WHERE type='table' AND name NOT LIKE 'sqlite_%'")]
                return {name:sorted(repr(tuple(row)) for row in db.execute('SELECT * FROM "'+name+'"')) for name in names}
        before=snapshot();inode=path.stat().st_ino;read=Path.read_text
        def broken(p,*a,**kw):return 'CREATE TABLE partial55(id TEXT);\nCREATE TABLE incomplete(' if p.name=='migration_v55.sql' else read(p,*a,**kw)
        with patch.object(Path,'read_text',broken):
            with self.assertRaises(PlatformError):PlatformStore(path)
        self.assertEqual(snapshot(),before)
        with closing(PlatformStore(path)) as upgraded:
            assert_current_schema(self,upgraded);assert_empty_alias_table(self,upgraded);self.assertEqual(path.stat().st_ino,inode)
            self.assertEqual(upgraded.lexical_startup_status['state'],'verified')
            self.assertEqual(LexicalSchedulePolicy(upgraded).get(h.h.owner,h.h.scope)['revision'],0)
            self.assertEqual(upgraded.db.execute('PRAGMA foreign_key_check').fetchall(),[])
        after=snapshot();self.assertEqual(set(after)-set(before),LEXICAL_POLICY_TABLES|{'evidence_contributions','evidence_producer_bindings','evidence_contribution_withdrawals','read_payload_meta','read_body_payloads','read_evidence_meta','read_evidence_generation','read_evidence_payloads','read_mutation_events'}|REDIRECT_TABLES|IDENTITY_REVIEW_TABLES|EVIDENCE_IDENTITY_TABLES|NOTE_SELECTION_TABLES|INTERPRETATION_TABLES|{'scope_mutation_epochs'}|ALIAS_TABLES|POST_84_TABLES)
        self.assertEqual({k:after[k] for k in before if k!='platform_meta'},{k:v for k,v in before.items() if k!='platform_meta'})
