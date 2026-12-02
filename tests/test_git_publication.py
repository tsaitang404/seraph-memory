from test_schema_fixture import without_forgetting_schema
"""Native durable publication workflow using an actual private HTTPS Git server."""
import copy,json,sqlite3,unittest
from unittest.mock import patch
import test_git_writer as fixtures
from seraph_platform import PlatformError,PlatformStore
from seraph_platform.git_publication import GitPublication
from seraph_platform.plugins import PluginRegistry,MANIFESTS
from seraph_platform.git_transport import GitFetcher
from seraph_platform.queue import JobQueue

class PublicationTests(unittest.TestCase):
    def setUp(self):
        self.f=fixtures.WriterTests();self.f.setUp();self.addCleanup(self.f.doCleanups)
        self.store=self.f.f.store;self.owner=self.f.f.owner;self.scope=self.f.f.scope;self.api=GitPublication(self.store)
        self.manifest={**copy.deepcopy(MANIFESTS['git']),'version':'2.0.0','capabilities':['repository.read','repository.write']}
        self.patch=patch.dict(MANIFESTS,{'git':self.manifest});self.patch.start();self.addCleanup(self.patch.stop)
        self.f.f.configure();req=self.f.f.request()
        self.f.f.api.process_one(self.owner,self.scope,fetcher=GitFetcher(scratch=self.f.f.scratch,resolver=lambda ref:self.f.password,ca_file=self.f.cert))
        self.base_job=req['job_id'];self.counter=0
    def op(self):self.counter+=1;return 'publication-op-'+str(self.counter)
    def request(self):
        return self.api.request(self.owner,self.scope,skill_id='memory.extract',skill_revision=2,base_observation_job_id=self.base_job,expected_revision=1,reason='Publish synthetic Skill',operation_id=self.op())
    def run_stage(self,kind):return self.api.process_one(self.owner,self.scope,kind=kind,writer=self.f.writer)
    def state(self,key):return self.api.status(self.owner,self.scope,publication_id=key)
    def write_grant(self):
        r=PluginRegistry(self.store);v=r.get(self.owner,self.scope,plugin_id='git')
        return r.configure(self.owner,self.scope,plugin_id='git',enabled=True,grants=['repository.read','repository.write'],config=self.f.f.values,expected_revision=v['revision'],reason='Explicit synthetic write authorization',operation_id=self.op())
    def prepared(self):
        key=self.request()['publication_id'];self.assertEqual(self.run_stage('prepare')['state'],'succeeded');return key
    def approve(self,key):
        plan=self.api.preview(self.owner,self.scope,publication_id=key)
        return self.api.approve(self.owner,self.scope,publication_id=key,expected_revision=plan['expected_revision'],expected_approval_revision=plan['expected_approval_revision'],plan_digest=plan['plan_digest'],reason='Approve exact synthetic candidate',operation_id=self.op())
    def reconcile(self,key):
        v=PluginRegistry(self.store).get(self.owner,self.scope,plugin_id='git')
        self.api.observe(self.owner,self.scope,publication_id=key,expected_revision=v['revision'],reason='Read after uncertain result',operation_id=self.op())
        return self.run_stage('observe')
    def test_prepare_is_read_only_and_write_grant_does_not_change_candidate(self):
        first=self.request();self.assertEqual(self.request()['publication_id'],first['publication_id']);self.run_stage('prepare');key=first['publication_id']
        plan=self.api.preview(self.owner,self.scope,publication_id=key);self.assertIn('WRITE_GRANT_REQUIRED',plan['blockers'])
        with self.assertRaises(PlatformError):self.approve(key)
        self.assertEqual(self.f.git('rev-parse',self.f.f.values['branch']),self.f.base)
        target=self.state(key)['target_commit'];self.write_grant();self.approve(key)
        self.assertEqual(self.state(key)['target_commit'],target);self.assertEqual(self.run_stage('push')['state'],'succeeded')
        status=self.state(key);self.assertEqual(status['phase'],'confirmed');self.assertEqual(status['confirmation']['commit_id'],target)
        self.assertEqual(self.store.db.execute('SELECT count(*) FROM git_publication_attempts').fetchone()[0],1)
        self.assertEqual(self.store.db.execute('SELECT count(*) FROM skill_git_publication_links').fetchone()[0],1)
        self.assertEqual(self.f.skills.get(self.owner,self.scope,'memory.extract')['revision'],2)
        link=self.api.skills.links(self.owner,self.scope,skill_id='memory.extract')['items'][0]
        self.assertTrue(link['repository_membership_verified']);self.assertTrue(link['current_ref_unchecked']);self.assertFalse(link['signature_verified'])
    def test_stale_preview_and_configuration_stop_before_write(self):
        key=self.prepared();self.write_grant();plan=self.api.preview(self.owner,self.scope,publication_id=key)
        self.approve(key)
        with self.assertRaises(PlatformError):self.api.approve(self.owner,self.scope,publication_id=key,expected_revision=2,expected_approval_revision=0,plan_digest=plan['plan_digest'],reason='Stale approval',operation_id=self.op())
        r=PluginRegistry(self.store);r.configure(self.owner,self.scope,plugin_id='git',enabled=False,grants=['repository.read'],config=self.f.f.values,expected_revision=2,reason='Disable before execution',operation_id=self.op())
        self.assertEqual(self.run_stage('push')['state'],'failed');self.assertEqual(self.store.db.execute('SELECT count(*) FROM git_publication_attempts').fetchone()[0],0)
        self.assertEqual(self.f.git('rev-parse',self.f.f.values['branch']),self.f.base)
    def test_lost_acknowledgement_reopens_and_reconciles_without_write_grant(self):
        key=self.prepared();self.write_grant();self.approve(key);observe=self.f.writer.observe
        def lost(*args,**kwargs):raise PlatformError('GIT_FETCH_FAILED','Synthetic acknowledgement lost')
        self.f.writer.observe=lost;result=self.run_stage('push');self.assertEqual(result['state'],'failed');self.assertEqual(result['error_code'],'GIT_PUSH_UNKNOWN')
        self.assertEqual(self.state(key)['phase'],'needs_reconciliation')
        with self.assertRaises(PlatformError):self.approve(key)
        self.f.writer.observe=observe
        r=PluginRegistry(self.store);r.configure(self.owner,self.scope,plugin_id='git',enabled=True,grants=['repository.read'],config=self.f.f.values,expected_revision=2,reason='Revoke writes, keep reads',operation_id=self.op())
        reopened=PlatformStore(self.store.path);self.addCleanup(reopened.close);self.api=GitPublication(reopened)
        self.assertEqual(self.reconcile(key)['state'],'succeeded');self.assertEqual(self.state(key)['phase'],'confirmed')
        self.assertEqual(self.store.db.execute('SELECT count(*) FROM git_publication_attempts').fetchone()[0],1)
    def test_database_failure_after_wire_keeps_attempt_and_reconciles(self):
        key=self.prepared();self.write_grant();self.approve(key)
        self.store.db.execute("CREATE TRIGGER fail_git_complete BEFORE UPDATE OF state ON jobs WHEN NEW.kind='git.publication.push/1' AND NEW.state='succeeded' BEGIN SELECT RAISE(ABORT,'synthetic'); END")
        with self.assertRaises(sqlite3.IntegrityError):self.run_stage('push')
        self.assertEqual(self.f.git('rev-parse',self.f.f.values['branch']),self.state(key)['target_commit'])
        self.assertEqual(self.store.db.execute('SELECT count(*) FROM git_publication_confirmations').fetchone()[0],0)
        self.assertEqual(self.state(key)['phase'],'needs_reconciliation')
        task=next(t for t in self.state(key)['tasks'] if t['kind']=='push');JobQueue(self.store).cancel(self.owner,self.scope,task['job_id'])
        self.assertEqual(self.reconcile(key)['state'],'succeeded');self.assertEqual(self.state(key)['phase'],'confirmed')
    def test_interrupted_before_wire_can_only_retry_after_specific_attempt_check(self):
        key=self.prepared();self.write_grant();self.approve(key);push=self.f.writer.push
        def interrupted(values,proposal,document,content,**kwargs):
            kwargs['before_push']();raise PlatformError('GIT_PUSH_UNKNOWN','Synthetic interruption before wire')
        self.f.writer.push=interrupted;self.run_stage('push');first=self.state(key)['unresolved_attempt_id'];self.assertIsNotNone(first)
        self.assertEqual(self.reconcile(key)['result']['state'],'not_applied');self.assertIsNone(self.state(key)['unresolved_attempt_id'])
        self.approve(key);self.run_stage('push');second=self.state(key)['unresolved_attempt_id'];self.assertNotEqual(second,first)
        with self.assertRaises(PlatformError):self.approve(key)
        self.reconcile(key);self.f.writer.push=push;self.approve(key);self.run_stage('push');self.assertEqual(self.state(key)['phase'],'confirmed')
    def test_concurrent_branch_change_blocks_old_candidate(self):
        key=self.prepared();self.write_grant();self.approve(key);other=self.f.advance()
        self.assertEqual(self.run_stage('push')['error_code'],'GIT_REF_CHANGED');self.assertEqual(self.f.git('rev-parse',self.f.f.values['branch']),other)
        self.reconcile(key)
        with self.assertRaises(PlatformError):self.approve(key)
        self.assertEqual(self.store.db.execute('SELECT count(*) FROM git_publication_attempts').fetchone()[0],0)
    def test_forged_jobs_and_other_principals_cannot_write(self):
        q=JobQueue(self.store);q.enqueue(self.owner,self.scope,kind='git.publication.push/1',dedupe_key='forged',payload={'publication_id':'x','actor':self.owner.principal_id})
        self.assertEqual(self.run_stage('push')['error_code'],'GIT_REQUEST_UNTRUSTED')
        key=self.prepared()
        with self.assertRaises(PlatformError):self.api.status(self.f.f.f.actor,self.scope,publication_id=key)
        self.assertEqual(self.api.list(self.f.f.f.actor,self.scope)['items'],[])
        self.assertEqual(self.store.db.execute('SELECT count(*) FROM git_publication_attempts').fetchone()[0],0)
    def test_receipts_are_immutable_and_preparation_failure_can_be_explicitly_retried(self):
        key=self.request()['publication_id'];prepare=self.f.writer.prepare
        def failed(*args,**kwargs):raise PlatformError('GIT_FETCH_FAILED','Synthetic read failure')
        self.f.writer.prepare=failed;self.run_stage('prepare');task=self.state(key)['tasks'][0]
        with self.assertRaises(sqlite3.IntegrityError):self.store.db.execute('DELETE FROM git_publications WHERE id=?',(key,))
        self.api.prepare_retry(self.owner,self.scope,publication_id=key,expected_task_job_id=task['job_id'],expected_fencing_token=task['fencing_token'],expected_revision=1,reason='Explicit preparation retry',operation_id=self.op())
        self.f.writer.prepare=prepare;self.assertEqual(self.run_stage('prepare')['state'],'succeeded')
        self.assertEqual(len(self.state(key)['tasks']),2)

    def test_service_descriptors_and_worker_keep_proof_out_of_logs(self):
        from seraph_platform.plugin_worker import NativePluginWorker
        from seraph_platform.git_writer import GitWriter
        service=self.f.f.f.f.service
        descriptions={t['name']:t for t in service.descriptors()}
        self.assertEqual(descriptions['git_publication_approve']['inputSchema']['properties']['expected_approval_revision'],{'type':'integer','minimum':0})
        key=self.request()['publication_id']
        worker=NativePluginWorker(self.store,resolver=lambda ref:None,git_resolver=lambda ref:self.f.password,git_writer_factory=lambda scratch:GitWriter(scratch=scratch,resolver=lambda ref:self.f.password,ca_file=self.f.cert))
        self.assertEqual(worker.git(self.owner,self.scope)['state'],'succeeded');self.write_grant();self.approve(key)
        result=worker.step(self.owner,self.scope)
        self.assertEqual(result['git']['state'],'succeeded');self.assertEqual(self.state(key)['phase'],'confirmed')
        self.assertNotIn('proof',json.dumps(result));self.assertNotIn(self.f.password,json.dumps(worker._state(self.scope,'last_step',{})))
    def test_expired_native_tasks_do_not_remain_running_forever(self):
        from seraph_platform.plugin_worker import NativePluginWorker
        key=self.request()['publication_id'];queue=JobQueue(self.store)
        job=queue.claim(self.owner,self.scope,kinds=['git.publication.prepare/1'],lease_seconds=1)
        self.store.db.execute('UPDATE jobs SET lease_until=0 WHERE id=?',(job['id'],))
        worker=NativePluginWorker(self.store,resolver=lambda ref:None)
        worker.git(self.owner,self.scope)
        task=self.state(key)['tasks'][0];self.assertEqual(task['state'],'failed');self.assertEqual(task['error_code'],'LEASE_EXHAUSTED')
    def test_read_settings_form_cannot_silently_drop_write_authorization(self):
        self.write_grant()
        with self.assertRaises(PlatformError) as error:self.f.f.api.configure(self.owner,self.scope,values=self.f.f.values,enabled=True,expected_revision=2,reason='Read-only form',operation_id=self.op())
        self.assertEqual(error.exception.code,'GIT_WRITE_SETTINGS_REVIEW')
        self.assertIn('repository.write',PluginRegistry(self.store).get(self.owner,self.scope,plugin_id='git')['grants'])

    def test_branch_only_observation_allows_first_skill_in_existing_repository(self):
        # Existing commit with no Skill path, rather than an empty/unborn branch.
        empty_tree=self.f.git('mktree')
        baseline=self.f.git('-c','user.name=Synthetic','-c','user.email=synthetic@example.invalid','commit-tree',empty_tree,'-p',self.f.base,'-m','Empty existing repository baseline')
        self.f.git('update-ref',self.f.f.values['branch'],baseline,self.f.base)
        request=self.f.f.api.request(self.owner,self.scope,commit_id=baseline,path='',expected_revision=1,reason='Observe first publication baseline',operation_id=self.op())
        result=self.f.f.api.process_one(self.owner,self.scope,fetcher=GitFetcher(scratch=self.f.f.scratch,resolver=lambda ref:self.f.password,ca_file=self.f.cert));self.assertEqual(result['state'],'succeeded')
        status=self.f.f.api.status(self.owner,self.scope,job_id=request['job_id']);self.assertIsNone(status['proof']);self.assertEqual(status['snapshot']['commit_id'],baseline)
        self.base_job=request['job_id'];key=self.prepared();self.write_grant();self.approve(key);self.run_stage('push')
        self.assertEqual(self.state(key)['phase'],'confirmed')
        target=self.state(key)['target_commit'];self.assertEqual(json.loads(self.f.git('show',target+':skills/memory.extract/skill.json')),self.f.export['document'])

    def test_all_native_receipt_tables_are_immutable_and_foreign_keys_hold(self):
        key=self.prepared();self.write_grant();self.approve(key);self.run_stage('push');self.reconcile(key)
        tables=('git_publications','git_publication_tasks','git_publication_preparations','git_publication_approvals','git_publication_attempts','git_publication_attempt_results','git_publication_check_results','git_publication_confirmations','skill_git_publication_links')
        for table in tables:
            with self.subTest(table=table):
                self.assertGreater(self.store.db.execute('SELECT count(*) FROM '+table).fetchone()[0],0)
                with self.assertRaises(sqlite3.IntegrityError):self.store.db.execute('DELETE FROM '+table)
                first=self.store.db.execute('PRAGMA table_info('+table+')').fetchone()['name']
                with self.assertRaises(sqlite3.IntegrityError):self.store.db.execute('UPDATE '+table+' SET '+first+'='+first)
        self.assertEqual(self.store.db.execute('PRAGMA foreign_key_check').fetchall(),[])
        self.assertEqual(self.store.db.execute('PRAGMA integrity_check').fetchone()[0],'ok')
    def test_schema34_upgrade_preserves_existing_skill_and_native_observation(self):
        from pathlib import Path
        legacy=Path(self.f.f.f.f.temp.name)/'schema34.db'
        db=sqlite3.connect(legacy);self.store.db.backup(db)
        for table in ('gateway_authorization_bindings','gateway_session_cleanups','gateway_call_executors','gateway_approval_reconciliations','gateway_call_reconciliations','gateway_call_results','gateway_approval_uses','gateway_call_attempts','gateway_calls','gateway_call_approvals','gateway_route_heads','gateway_route_revisions','gateway_verifications','gateway_observations','gateway_requests','gateway_upstream_heads','gateway_upstream_revisions','plugin_state_heads','plugin_state_revisions','skill_git_publication_links','git_publication_confirmations','git_publication_check_results','git_publication_attempt_results','git_publication_attempts','git_publication_approvals','git_publication_preparations','git_publication_tasks','git_publications'):db.execute('DROP TABLE '+table)
        without_forgetting_schema(db);db.execute("DELETE FROM platform_meta WHERE key='migration_43_digest'");db.execute("DELETE FROM platform_meta WHERE key='migration_42_digest'");db.execute("DELETE FROM platform_meta WHERE key='migration_41_digest'");db.execute("DELETE FROM platform_meta WHERE key='migration_40_digest'");db.execute("DELETE FROM platform_meta WHERE key='migration_39_digest'");db.execute("DELETE FROM platform_meta WHERE key='migration_38_digest'");db.execute("DELETE FROM platform_meta WHERE key='migration_37_digest'");db.execute("DELETE FROM platform_meta WHERE key='migration_36_digest'");db.execute("DELETE FROM platform_meta WHERE key='migration_35_digest'");db.execute("UPDATE platform_meta SET value='34' WHERE key='schema_version'");db.commit();db.close()
        upgraded=PlatformStore(legacy)
        try:
            self.assertEqual(upgraded.db.execute("SELECT value FROM platform_meta WHERE key='schema_version'").fetchone()[0],'59')
            api=GitPublication(upgraded)
            self.assertEqual(api.skills.export(self.owner,self.scope,skill_id='memory.extract',skill_revision=2),self.f.export)
            self.assertIsNotNone(upgraded.db.execute('SELECT 1 FROM git_repository_observations WHERE job_id=?',(self.base_job,)).fetchone())
            self.assertEqual(upgraded.db.execute('PRAGMA foreign_key_check').fetchall(),[])
            self.assertEqual(upgraded.db.execute('PRAGMA integrity_check').fetchone()[0],'ok')
        finally:upgraded.close()
