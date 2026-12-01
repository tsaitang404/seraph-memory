"""Owner-maintenance queue in local synthetic databases only."""
import unittest
from unittest.mock import patch
import test_lexical_canonical as fixtures
from seraph_platform import Session,PlatformStore,PlatformError
from seraph_platform.lexical_jobs import LexicalMaintenanceJobs,KIND
from seraph_platform.queue import JobQueue

class LexicalJobTests(unittest.TestCase):
    add=fixtures.CanonicalLexicalIndexTests.add
    def setUp(self):
        fixtures.CanonicalLexicalIndexTests.setUp(self)
        self.now=1800000000;self.store.clock=lambda:self.now
        self.api.initialize();self.jobs=LexicalMaintenanceJobs(self.store)
    def enqueue(self,op='enqueue',mode='refresh'):
        return self.jobs.enqueue(self.owner,self.scope,operation_id=op,mode=mode)
    def test_deduplication_restart_completion_and_receipt_replay(self):
        fact,_=self.add('original phrase');job=self.enqueue(mode='rebuild')
        self.assertEqual(self.enqueue('second',mode='rebuild')['id'],job['id'])
        other=PlatformStore(self.store.path,clock=lambda:self.now)
        try:
            worker=LexicalMaintenanceJobs(other);done=worker.run_one(self.owner,self.scope)
            self.assertEqual(done['id'],job['id']);self.assertEqual(done['state'],'succeeded')
            self.assertNotIn('expected_documents',done['result'])
            with patch.object(worker.index,'rebuild',side_effect=AssertionError('must not repeat')):
                self.assertEqual(worker.complete(self.owner,self.scope,done['id'],done['fencing_token']),done)
        finally:other.close()
        with self.store.transaction(read_only=True):
            self.assertEqual(self.api.candidates(self.scope,'original'),{(fact['assertion_id'],1)})
    def test_changed_generation_supersedes_before_claim_and_new_request_works(self):
        self.add('old phrase');old=self.enqueue();self.add('new phrase')
        self.assertIsNone(self.jobs.run_one(self.owner,self.scope))
        self.assertEqual(self.jobs.queue.get(self.owner,self.scope,old['id'])['state'],'superseded')
        new=self.enqueue('next-generation');self.assertNotEqual(new['id'],old['id'])
        self.assertEqual(self.jobs.run_one(self.owner,self.scope)['state'],'succeeded')
    def test_generation_change_after_claim_skips_effect(self):
        self.add('old phrase');job=self.enqueue()
        claim=self.jobs.queue.claim(self.owner,self.scope,kinds=[KIND]);self.add('new phrase')
        with patch.object(self.jobs.index,'refresh',side_effect=AssertionError('stale input')):
            done=self.jobs.complete(self.owner,self.scope,job['id'],claim['fencing_token'])
        self.assertEqual(done['state'],'superseded')
    def test_expired_fence_cannot_apply_and_reclaimed_task_succeeds(self):
        self.add('original phrase');job=self.enqueue()
        old=self.jobs.queue.claim(self.owner,self.scope,kinds=[KIND],lease_seconds=1)
        self.now+=2
        newer=self.jobs.queue.claim(self.owner,self.scope,kinds=[KIND])
        with self.assertRaises(PlatformError) as caught:self.jobs.complete(self.owner,self.scope,job['id'],old['fencing_token'])
        self.assertEqual(caught.exception.code,'STALE_LEASE')
        self.assertEqual(self.jobs.complete(self.owner,self.scope,job['id'],newer['fencing_token'])['state'],'succeeded')
    def test_lease_expiry_during_effect_rolls_back_index_and_job_result(self):
        self.add('original phrase');job=self.enqueue()
        claim=self.jobs.queue.claim(self.owner,self.scope,kinds=[KIND],lease_seconds=1)
        refresh=self.jobs.index.refresh
        def slow():
            report=refresh();self.now+=2;return report
        with patch.object(self.jobs.index,'refresh',side_effect=slow):
            with self.assertRaises(PlatformError) as caught:self.jobs.complete(self.owner,self.scope,job['id'],claim['fencing_token'])
        self.assertEqual(caught.exception.code,'STALE_LEASE')
        self.assertEqual(self.store.db.execute('SELECT count(*) FROM lexical_documents').fetchone()[0],0)
        self.assertEqual(self.jobs.queue.get(self.owner,self.scope,job['id'])['state'],'running')
    def test_retryable_failure_keeps_canonical_data_and_eventually_completes(self):
        fact,_=self.add('original phrase');job=self.enqueue()
        with patch.object(self.jobs.index,'refresh',side_effect=PlatformError('LEXICAL_INDEX_COVERAGE','synthetic')):
            failed=self.jobs.run_one(self.owner,self.scope)
        self.assertEqual(failed['state'],'retry_wait');self.assertEqual(failed['error_code'],'LEXICAL_INDEX_COVERAGE')
        self.assertEqual(self.store.get_assertion(self.owner,self.scope,fact['assertion_id'])['revision'],1)
        self.now=failed['run_after']
        self.assertEqual(self.jobs.run_one(self.owner,self.scope)['state'],'succeeded')
    def test_nonadmin_and_shared_anchor_refused_without_permission_changes(self):
        user=Session(self.store.provision_principal(self.owner,'Worker'))
        self.store.set_grants(self.owner,user.principal_id,self.scope,['read','write','work'])
        before=self.store.db.total_changes
        for session in (user,self.owner):
            with self.assertRaises(PlatformError):self.jobs.enqueue(session,self.scope,operation_id='refused')
        self.assertEqual(self.store.db.total_changes,before)
    def test_generic_queue_forgery_cannot_trigger_global_maintenance(self):
        self.add('original phrase')
        payload={'schema':'seraph.lexical-job/1','generation':self.api._generation(),'mode':'refresh',
                 'requester':self.owner.principal_id,'operation_id':'not-an-owner-command'}
        fake=JobQueue(self.store).enqueue(self.owner,self.scope,kind=KIND,dedupe_key='forged',payload=payload)
        with patch.object(self.jobs.index,'refresh',side_effect=AssertionError('unverified request')):
            done=self.jobs.run_one(self.owner,self.scope)
        self.assertEqual(done['id'],fake['id']);self.assertEqual(done['state'],'failed')
        self.assertEqual(done['error_code'],'LEXICAL_INDEX_REQUEST')

    def test_scoped_worker_cannot_claim_owner_job_after_grants_change(self):
        self.add('original phrase');job=self.enqueue()
        user=Session(self.store.provision_principal(self.owner,'Scoped worker'))
        self.store.set_grants(self.owner,user.principal_id,self.scope,['work'])
        with self.assertRaises(PlatformError):self.jobs.queue.claim(user,self.scope,kinds=[KIND])
        self.assertEqual(self.jobs.queue._read(self.scope,job['id'])['state'],'queued')
        self.assertEqual(self.jobs.queue._read(self.scope,job['id'])['fencing_token'],0)

    def test_limited_owner_credential_cannot_claim_or_read_global_job(self):
        from seraph_platform.core import request_authority
        self.add('original phrase');job=self.enqueue()
        for action in (lambda:self.jobs.queue.claim(self.owner,self.scope,kinds=[KIND]),
                       lambda:self.jobs.queue.get(self.owner,self.scope,job['id'])):
            with request_authority([self.scope],['read','write','work']):
                with self.assertRaises(PlatformError):action()
        self.assertEqual(self.jobs.queue._read(self.scope,job['id'])['state'],'queued')

    def test_retry_budget_is_finite_and_does_not_create_replacement_jobs(self):
        self.add('original phrase');job=self.enqueue()
        with patch.object(self.jobs.index,'refresh',side_effect=PlatformError('LEXICAL_INDEX_COVERAGE','synthetic')):
            for attempt in range(3):
                result=self.jobs.run_one(self.owner,self.scope)
                self.assertEqual(result['attempts'],attempt+1)
                if result['state']=='retry_wait':self.now=result['run_after']
        self.assertEqual(result['state'],'failed')
        self.assertEqual(self.enqueue('explicit-retry')['id'],job['id'])
        self.assertEqual(self.store.db.execute('SELECT count(*) FROM jobs WHERE kind=?',(KIND,)).fetchone()[0],1)

    def test_foreign_workspace_prevents_global_maintenance(self):
        with self.store.transaction():self.store.db.execute("INSERT INTO workspaces VALUES('foreign','Other workspace')")
        before=self.store.db.total_changes
        with self.assertRaises(PlatformError) as caught:self.enqueue()
        self.assertEqual(caught.exception.code,'LEXICAL_INDEX_WORKSPACE')
        self.assertEqual(self.store.db.total_changes,before)

    def test_persisted_anchor_prevents_cross_scope_duplicate_requests(self):
        self.add('original phrase');first=self.enqueue()
        other=self.store.create_scope(self.owner,'Other private scope')
        before=self.store.db.total_changes
        with self.assertRaises(PlatformError) as caught:
            self.jobs.enqueue(self.owner,other,operation_id='wrong-anchor')
        self.assertEqual(caught.exception.code,'LEXICAL_INDEX_SCOPE')
        self.assertEqual(self.store.db.total_changes,before)
        self.assertEqual(self.enqueue('same-anchor')['id'],first['id'])
        self.assertEqual(self.store.db.execute('SELECT count(*) FROM jobs WHERE kind=?',(KIND,)).fetchone()[0],1)
        self.assertEqual(self.store.db.execute('SELECT queue_scope_id FROM lexical_canonical_generation').fetchone()[0],self.scope)

    def test_legacy_verified_receipt_restores_anchor_without_new_job(self):
        first=self.enqueue();other=self.store.create_scope(self.owner,'Other private scope')
        with self.store.transaction():self.store.db.execute('UPDATE lexical_canonical_generation SET queue_scope_id=NULL')
        with self.assertRaises(PlatformError):self.jobs.enqueue(self.owner,other,operation_id='do-not-move')
        self.assertEqual(self.enqueue('adopt-existing')['id'],first['id'])
        self.assertEqual(self.store.db.execute('SELECT queue_scope_id FROM lexical_canonical_generation').fetchone()[0],self.scope)

    def test_failed_enqueue_rolls_back_first_anchor_binding(self):
        self.add('original phrase')
        with patch.object(self.jobs.queue,'_enqueue',side_effect=RuntimeError('synthetic failure')):
            with self.assertRaises(RuntimeError):self.enqueue()
        self.assertIsNone(self.store.db.execute('SELECT queue_scope_id FROM lexical_canonical_generation').fetchone()[0])
        self.assertEqual(self.store.db.execute('SELECT count(*) FROM jobs WHERE kind=?',(KIND,)).fetchone()[0],0)

    def test_anchor_survives_terminal_job_history_removal(self):
        self.enqueue();done=self.jobs.run_one(self.owner,self.scope)
        with self.store.transaction():self.store.db.execute('DELETE FROM jobs WHERE id=?',(done['id'],))
        other=self.store.create_scope(self.owner,'Other private scope')
        with self.assertRaises(PlatformError):self.jobs.enqueue(self.owner,other,operation_id='do-not-replace-anchor')

    def test_conflicting_verified_history_is_reported_without_choosing_or_deleting(self):
        first=self.enqueue();other=self.store.create_scope(self.owner,'Other private scope')
        operation='historical-second-anchor'
        payload={'schema':'seraph.lexical-job/1','generation':self.api._generation(),'mode':'refresh',
                 'requester':self.owner.principal_id,'operation_id':operation}
        self.store._command(self.owner,other,'maintenance',operation,'lexical.index.enqueue',{'mode':'refresh'},
            lambda:self.jobs.queue._enqueue(other,kind=KIND,dedupe_key='historical',payload=payload,input_versions=[]))
        before=self.store.db.total_changes
        with self.assertRaises(PlatformError) as caught:self.enqueue('do-not-guess')
        self.assertEqual(caught.exception.code,'LEXICAL_INDEX_ANCHOR')
        self.assertEqual(self.store.db.total_changes,before)
        self.assertEqual(self.store.db.execute('SELECT count(*) FROM jobs WHERE kind=?',(KIND,)).fetchone()[0],2)
        self.assertEqual(self.store.db.execute('SELECT queue_scope_id FROM lexical_canonical_generation').fetchone()[0],self.scope)

    def test_malformed_unverified_history_cannot_crash_anchor_discovery(self):
        payload={'schema':'seraph.lexical-job/1','generation':0,'mode':'refresh',
                 'requester':['invalid'],'operation_id':'invalid'}
        self.jobs.queue.enqueue(self.owner,self.scope,kind=KIND,dedupe_key='malformed',payload=payload)
        self.assertEqual(self.enqueue()['state'],'queued')

    def test_older_prototype_metadata_is_not_silently_upgraded(self):
        self.add('original phrase');self.api.rebuild()
        with self.store.transaction():self.store.db.execute('ALTER TABLE lexical_canonical_generation DROP COLUMN queue_scope_id')
        before=self.store.db.total_changes
        with self.assertRaises(PlatformError) as caught:self.enqueue()
        self.assertEqual(caught.exception.code,'LEXICAL_INDEX_CONFIGURATION')
        self.assertEqual(self.store.db.total_changes,before)
        with self.store.transaction(read_only=True):self.assertTrue(self.api.candidates(self.scope,'original'))

    def failed_job(self):
        self.add('original phrase');job=self.enqueue()
        claim=self.jobs.queue.claim(self.owner,self.scope,kinds=[KIND])
        return self.jobs.queue.retry(self.owner,self.scope,job['id'],claim['fencing_token'],
            error_code='SYNTHETIC_FAILURE',retryable=False)

    def test_explicit_restart_reuses_id_preserves_failure_receipt_and_fences_old_worker(self):
        failed=self.failed_job()
        restarted=self.jobs.restart_failed(self.owner,self.scope,failed['id'],expected_fencing_token=failed['fencing_token'],
            reason='Synthetic repair verified',operation_id='restart')
        self.assertEqual(restarted['id'],failed['id']);self.assertEqual(restarted['attempts'],0)
        self.assertEqual(restarted['restart']['previous'],failed)
        with self.assertRaises(PlatformError) as caught:
            self.jobs.complete(self.owner,self.scope,failed['id'],failed['fencing_token'])
        self.assertEqual(caught.exception.code,'STALE_LEASE')
        done=self.jobs.run_one(self.owner,self.scope);self.assertEqual(done['state'],'succeeded')
        self.assertEqual(done['id'],failed['id'])
        with patch.object(self.jobs.index,'refresh',side_effect=AssertionError('no repeat')):
            replay=self.jobs.restart_failed(self.owner,self.scope,failed['id'],expected_fencing_token=failed['fencing_token'],
                reason='Synthetic repair verified',operation_id='restart')
        self.assertEqual(replay,restarted)
        self.assertEqual(self.jobs.queue.get(self.owner,self.scope,failed['id'])['state'],'succeeded')
        self.assertEqual(self.store.db.execute('SELECT count(*) FROM jobs WHERE kind=?',(KIND,)).fetchone()[0],1)

    def test_restart_requires_matching_fence_and_current_canonical_generation(self):
        failed=self.failed_job();before=self.store.db.total_changes
        with self.assertRaises(PlatformError) as caught:
            self.jobs.restart_failed(self.owner,self.scope,failed['id'],expected_fencing_token=failed['fencing_token']+1,
                reason='Synthetic repair',operation_id='stale-restart')
        self.assertEqual(caught.exception.code,'STALE_LEASE');self.assertEqual(self.store.db.total_changes,before)
        self.add('new canonical phrase')
        with self.assertRaises(PlatformError) as caught:
            self.jobs.restart_failed(self.owner,self.scope,failed['id'],expected_fencing_token=failed['fencing_token'],
                reason='Synthetic repair',operation_id='changed-restart')
        self.assertEqual(caught.exception.code,'LEXICAL_INDEX_GENERATION')
        self.assertEqual(self.jobs.queue.get(self.owner,self.scope,failed['id'])['state'],'failed')

    def test_current_owner_can_explicitly_reapprove_after_old_requester_is_disabled(self):
        failed=self.failed_job()
        replacement=Session(self.store.provision_principal(self.owner,'Other owner',admin=True))
        with self.store.transaction():self.store.db.execute('UPDATE principals SET disabled=1 WHERE id=?',(self.owner.principal_id,))
        restarted=self.jobs.restart_failed(replacement,self.scope,failed['id'],expected_fencing_token=failed['fencing_token'],
            reason='Synthetic owner approved repair',operation_id='new-owner-restart')
        self.assertEqual(restarted['payload']['requester'],replacement.principal_id)
        self.assertEqual(restarted['restart']['previous']['payload']['requester'],self.owner.principal_id)
        self.assertEqual(self.jobs.run_one(replacement,self.scope)['state'],'succeeded')

    def test_live_or_succeeded_tasks_and_credential_reasons_cannot_restart(self):
        self.add('original phrase');job=self.enqueue();before=self.store.db.total_changes
        with self.assertRaises(PlatformError):
            self.jobs.restart_failed(self.owner,self.scope,job['id'],expected_fencing_token=1,
                reason='Synthetic repair',operation_id='live-restart')
        self.assertEqual(self.store.db.total_changes,before)
        done=self.jobs.run_one(self.owner,self.scope)
        with self.assertRaises(PlatformError):
            self.jobs.restart_failed(self.owner,self.scope,job['id'],expected_fencing_token=done['fencing_token'],
                reason='Synthetic repair',operation_id='succeeded-restart')
        with self.assertRaises(PlatformError):
            self.jobs.restart_failed(self.owner,self.scope,job['id'],expected_fencing_token=done['fencing_token'],
                reason='password: synthetic-placeholder-only',operation_id='private-reason')

    def test_multiple_restart_cycles_keep_distinct_failure_receipts(self):
        failed=self.failed_job()
        first=self.jobs.restart_failed(self.owner,self.scope,failed['id'],expected_fencing_token=failed['fencing_token'],
            reason='First synthetic repair',operation_id='restart-one')
        self.assertEqual(self.enqueue('observe-restart')['id'],failed['id'])
        claim=self.jobs.queue.claim(self.owner,self.scope,kinds=[KIND])
        second_failure=self.jobs.queue.retry(self.owner,self.scope,failed['id'],claim['fencing_token'],
            error_code='SECOND_SYNTHETIC_FAILURE',retryable=False)
        second=self.jobs.restart_failed(self.owner,self.scope,failed['id'],expected_fencing_token=second_failure['fencing_token'],
            reason='Second synthetic repair',operation_id='restart-two')
        self.assertEqual(first['restart']['previous']['error_code'],'SYNTHETIC_FAILURE')
        self.assertEqual(second['restart']['previous']['error_code'],'SECOND_SYNTHETIC_FAILURE')
        self.assertEqual(self.jobs.run_one(self.owner,self.scope)['state'],'succeeded')
        self.assertEqual(self.store.db.execute('SELECT count(*) FROM jobs WHERE kind=?',(KIND,)).fetchone()[0],1)

    def test_restart_replay_rechecks_owner_credential_ceiling(self):
        from seraph_platform.core import request_authority
        failed=self.failed_job()
        arguments={'expected_fencing_token':failed['fencing_token'],'reason':'Synthetic repair','operation_id':'restart'}
        self.jobs.restart_failed(self.owner,self.scope,failed['id'],**arguments)
        before=self.store.db.total_changes
        with request_authority([self.scope],['read','write','work']):
            with self.assertRaises(PlatformError):self.jobs.restart_failed(self.owner,self.scope,failed['id'],**arguments)
        self.assertEqual(self.store.db.total_changes,before)

    def test_automatic_schedule_requires_existing_anchor_and_defaults_off(self):
        self.add('original phrase')
        self.assertEqual(self.jobs.step(self.owner,self.scope)['state'],'idle')
        blocked=self.jobs.schedule(self.owner,self.scope)
        self.assertEqual(blocked['reason'],'LEXICAL_INDEX_ANCHOR_UNCONFIGURED')
        self.assertEqual(self.store.db.execute('SELECT count(*) FROM jobs WHERE kind=?',(KIND,)).fetchone()[0],0)
        self.assertIsNone(self.store.db.execute('SELECT queue_scope_id FROM lexical_canonical_generation').fetchone()[0])

    def test_explicit_schedule_updates_new_generation_once_without_model_configuration(self):
        self.enqueue(mode='rebuild');self.jobs.run_one(self.owner,self.scope)
        self.add('newly added phrase')
        first=self.jobs.schedule(self.owner,self.scope);second=self.jobs.schedule(self.owner,self.scope)
        self.assertEqual(first['job_id'],second['job_id'])
        self.assertEqual(self.jobs.step(self.owner,self.scope,schedule=True)['state'],'succeeded')
        self.assertEqual(self.jobs.step(self.owner,self.scope,schedule=True)['state'],'idle')
        self.assertEqual(self.jobs.schedule(self.owner,self.scope),{'state':'current'})
        self.assertEqual(self.store.db.execute('SELECT count(*) FROM model_configuration_heads').fetchone()[0],0)

    def test_scheduler_never_restarts_terminal_failure_implicitly(self):
        failed=self.failed_job()
        planned=self.jobs.schedule(self.owner,self.scope)
        self.assertEqual(planned['reason'],'LEXICAL_INDEX_MANUAL_RECOVERY_REQUIRED')
        self.assertEqual(planned['job_id'],failed['id'])
        self.assertEqual(self.store.db.execute('SELECT count(*) FROM jobs WHERE kind=?',(KIND,)).fetchone()[0],1)

    def test_step_can_execute_explicit_rebuild_despite_blocked_refresh_schedule(self):
        self.failed_job();rebuild=self.enqueue('manual-rebuild',mode='rebuild')
        outcome=self.jobs.step(self.owner,self.scope,schedule=True)
        self.assertEqual(outcome['state'],'succeeded');self.assertEqual(outcome['job']['id'],rebuild['id'])
        self.assertEqual(self.jobs.schedule(self.owner,self.scope),{'state':'current'})

    def test_invalid_step_arguments_do_not_schedule_or_write(self):
        before=self.store.db.total_changes
        for arguments in ({'schedule':1},{'schedule':True,'lease_seconds':0}):
            with self.assertRaises(PlatformError):self.jobs.step(self.owner,self.scope,**arguments)
        self.assertEqual(self.store.db.total_changes,before)

    def lexical_cli_command(self):
        import os,sys
        site=os.environ.get('SERAPH_PLATFORM_TEST_SITE')
        if site:
            code="import sys,runpy;from pathlib import Path;site=Path(sys.argv.pop(1)).resolve();sys.path.insert(0,str(site));import seraph_platform;assert Path(seraph_platform.__file__).resolve().is_relative_to(site);runpy.run_module('seraph_platform.lexical_jobs',run_name='__main__')"
            return [sys.executable,'-I','-B','-c',code,site]
        return [sys.executable,'-B','-m','seraph_platform.lexical_jobs']

    def test_real_foreground_cli_requires_opt_in_and_completes_local_task(self):
        import os,json,subprocess,sys
        self.enqueue(mode='rebuild');self.jobs.run_one(self.owner,self.scope)
        self.add('newly added phrase')
        command=self.lexical_cli_command()
        arguments=['--database',str(self.store.path),'--principal',self.owner.principal_id,'--scope',self.scope,'--once']
        disabled=subprocess.run(command+arguments,capture_output=True,text=True)
        self.assertEqual(disabled.returncode,0,disabled.stderr)
        self.assertEqual(json.loads(disabled.stdout)['scheduling'],'disabled')
        self.assertFalse(self.api.audit()['checkpoint_current'])
        enabled=subprocess.run(command+arguments+['--schedule'],capture_output=True,text=True)
        self.assertEqual(enabled.returncode,0,enabled.stderr)
        self.assertEqual(json.loads(enabled.stdout)['state'],'succeeded')
        self.assertTrue(self.api.audit()['checkpoint_current'])

    def test_scheduler_replans_new_generation_if_inputs_change_before_claim(self):
        self.enqueue(mode='rebuild');self.jobs.run_one(self.owner,self.scope)
        self.add('first update')
        def concurrent_update(*args,**kwargs):
            self.add('second update');return None
        with patch.object(self.jobs,'run_one',side_effect=concurrent_update):
            outcome=self.jobs.step(self.owner,self.scope,schedule=True)
        self.assertEqual(outcome['state'],'waiting')
        self.assertEqual(outcome['scheduling']['state'],'scheduled')
        self.assertEqual(self.jobs.step(self.owner,self.scope,schedule=True)['state'],'succeeded')
        self.assertTrue(self.api.audit()['checkpoint_current'])

    def test_foreground_loop_processes_then_exits_cleanly_on_termination(self):
        import subprocess,time
        self.enqueue(mode='rebuild');self.jobs.run_one(self.owner,self.scope)
        self.add('newly added phrase')
        command=self.lexical_cli_command()+['--database',str(self.store.path),'--principal',self.owner.principal_id,
            '--scope',self.scope,'--schedule','--poll-seconds','0.1']
        process=subprocess.Popen(command,stdout=subprocess.PIPE,stderr=subprocess.PIPE,text=True)
        def cleanup():
            if process.poll() is None:process.kill()
            process.wait()
            for stream in (process.stdout,process.stderr):stream.close()
        self.addCleanup(cleanup)
        deadline=time.monotonic()+5
        while time.monotonic()<deadline:
            if self.api.audit()['checkpoint_current']:break
            if process.poll() is not None:self.fail('Foreground worker exited before maintaining the index')
            time.sleep(.02)
        self.assertTrue(self.api.audit()['checkpoint_current'])
        process.terminate();stdout,stderr=process.communicate(timeout=5)
        self.assertEqual(process.returncode,0,stderr)
        self.assertEqual(stdout,'')
