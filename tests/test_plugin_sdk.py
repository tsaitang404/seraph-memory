from test_schema_fixture import without_forgetting_schema
"""Native cooperative SDK authority, operational state and scoped event contracts."""
import copy,json,sqlite3,unittest
from pathlib import Path
from unittest.mock import patch
import test_platform_service as fixtures
from seraph_platform import PlatformError,PlatformStore
from seraph_platform.plugins import PluginRegistry,MANIFESTS
from seraph_platform.plugin_sdk import NativePluginHost
from seraph_platform.skills import SkillRegistry

class SDKTests(unittest.TestCase):
    def setUp(self):
        self.f=fixtures.ServiceTests();self.f.setUp();self.addCleanup(self.f.doCleanups)
        self.store=self.f.store;self.owner=self.f.owner;self.scope=self.f.scope;self.registry=PluginRegistry(self.store)
        self.config={'repository_label':'skills','endpoint':'https://example.invalid/skills.git','branch':'refs/heads/main','auth':'none','username':'','credential_ref':''}
        self.registry.configure(self.owner,self.scope,plugin_id='git',enabled=True,grants=['repository.read'],config=self.config,expected_revision=0,reason='Existing read approval',operation_id='sdk-config')
        self.host=NativePluginHost(self.store);self.binding=self.bind()
    def bind(self,**changes):return self.host.bind(self.owner,self.scope,**{'plugin_id':'git','configuration_revision':1,'capabilities':['repository.read'],**changes})
    def test_binding_pins_existing_configuration_and_cannot_expand_its_ceiling(self):
        self.assertEqual(self.binding.config(),self.config)
        config=self.binding.config();config['endpoint']='https://example.invalid/other.git';self.assertEqual(self.binding.config(),self.config)
        with self.assertRaises(PlatformError):self.binding.check('repository.write')
        self.registry.configure(self.owner,self.scope,plugin_id='git',enabled=True,grants=['repository.read'],config=self.config,expected_revision=1,reason='Explicit new configuration revision',operation_id='sdk-reconfigure')
        with self.assertRaises(PlatformError) as error:self.binding.check()
        self.assertEqual(error.exception.code,'GIT_CONFIGURATION_CHANGED')
    def test_manifest_upgrade_disable_and_scope_revocation_close_existing_bindings(self):
        updated={**copy.deepcopy(MANIFESTS['git']),'version':'99.0.0'}
        with patch.dict(MANIFESTS,{'git':updated}),self.assertRaises(PlatformError):self.binding.check()
        self.registry.configure(self.owner,self.scope,plugin_id='git',enabled=False,grants=['repository.read'],config=self.config,expected_revision=1,reason='Stop plugin',operation_id='sdk-stop')
        with self.assertRaises(PlatformError):self.binding.check()
        with self.assertRaises(PlatformError):self.host.bind(self.f.agent,self.scope,plugin_id='git',configuration_revision=1,capabilities=['repository.read'])
        with self.assertRaises(PlatformError):self.host.bind(self.owner,'missing-scope',plugin_id='git',configuration_revision=1,capabilities=['repository.read'])
    def test_core_read_uses_fixed_identity_scope_and_only_allowlisted_published_export(self):
        result=self.binding.core('skill.export',{'skill_id':'memory.extract'});self.assertEqual(result['document']['source_revision'],0)
        for name,args in [('skill.export',{'skill_id':'memory.extract','scope_id':self.f.private}),('entity.get',{'entity_id':'unavailable'}),('skill.publish',{}),('skill.export',{'arbitrary':'argument'})]:
            with self.subTest(name=name,args=args),self.assertRaises(PlatformError):self.binding.core(name,args)
        skills=SkillRegistry(self.store);skills.save_draft(self.owner,self.scope,'project.extract',purpose='extract',instructions='Unpublished processing instructions',expected_revision=0,reason='Synthetic draft',operation_id='sdk-draft')
        with self.assertRaises(PlatformError):self.binding.core('skill.export',{'skill_id':'project.extract','skill_revision':1})
    def test_state_cas_idempotency_history_restart_and_plugin_isolation(self):
        self.assertEqual(self.binding.state_get('cursor/events'),{'key':'cursor/events','revision':0,'value':None})
        args={'expected_revision':0,'reason':'Operational event cursor only','operation_id':'event-page'}
        first=self.binding.state_put('cursor/events',{'sequence':10},**args);self.assertEqual(first,self.binding.state_put('cursor/events',{'sequence':10},**args))
        with self.assertRaises(PlatformError):self.binding.state_put('cursor/events',{'sequence':11},**args)
        self.binding.state_put('cursor/events',{'sequence':20},expected_revision=1,reason='Next event page',operation_id='event-page-two')
        with self.assertRaises(PlatformError):self.binding.state_put('cursor/events',{'sequence':30},expected_revision=1,reason='Stale update',operation_id='event-stale')
        history=self.binding.state_history('cursor/events',limit=1);self.assertEqual(history['items'][0]['value'],{'sequence':20})
        self.assertEqual(self.binding.state_history('cursor/events',before_revision=history['next_before'])['items'][0]['value'],{'sequence':10})
        with self.assertRaises(sqlite3.IntegrityError):self.store.db.execute('DELETE FROM plugin_state_revisions')
        self.registry.configure(self.owner,self.scope,plugin_id='hermes',enabled=True,grants=['files.read'],config={'profile_id':'fixture','home':self.f.temp.name},expected_revision=0,reason='Separate plugin namespace',operation_id='sdk-hermes')
        other=self.host.bind(self.owner,self.scope,plugin_id='hermes',configuration_revision=1,capabilities=['files.read']);self.assertEqual(other.state_get('cursor/events')['revision'],0)
        reopened=PlatformStore(self.store.path);self.addCleanup(reopened.close)
        same=NativePluginHost(reopened).bind(self.owner,self.scope,plugin_id='git',configuration_revision=1,capabilities=['repository.read']);self.assertEqual(same.state_get('cursor/events')['value'],{'sequence':20})
        self.assertEqual(self.store.db.execute('PRAGMA foreign_key_check').fetchall(),[])
    def test_state_rejects_secret_labels_paths_oversize_and_nonfinite_json(self):
        for key,value in [('cursor',{'password':'synthetic-only'}),('../escape',{}),('cursor',{'large':'x'*17000}),('cursor',float('nan'))]:
            with self.subTest(key=key),self.assertRaises(PlatformError):self.binding.state_put(key,value,expected_revision=0,reason='Reject invalid metadata',operation_id='bad')
        self.assertEqual(self.store.db.execute('SELECT count(*) FROM plugin_state_revisions').fetchone()[0],0)
    def test_event_pages_are_capability_filtered_scoped_metadata_without_side_effects(self):
        skills=SkillRegistry(self.store)
        for id in ('project.extract','other.extract'):
            skills.save_draft(self.owner,self.scope,id,purpose='extract',instructions='Published synthetic instructions',expected_revision=0,reason='Create',operation_id='draft-'+id)
            skills.publish(self.owner,self.scope,id,expected_revision=1,release_version='1.0.0',reason='Review',operation_id='publish-'+id)
        with self.store.transaction():self.store._event(self.f.private,'skill','private-skill',1,'skill.published','private-event')
        before=self.store.db.total_changes;first=self.binding.events(event_types=['skill.published'],limit=1);second=self.binding.events(event_types=['skill.published'],after_sequence=first['next_after'],limit=1)
        self.assertEqual(self.store.db.total_changes,before);self.assertEqual(len(first['items']),1);self.assertEqual(len(second['items']),1)
        self.assertNotEqual(first['items'][0]['aggregate_id'],second['items'][0]['aggregate_id']);self.assertNotIn('private-skill',json.dumps([first,second]));self.assertNotIn('instructions',json.dumps(first))
        for event_types in (['entity.updated'],[],['unknown.event']):
            with self.assertRaises(PlatformError):self.binding.events(event_types=event_types)
    def test_database_failure_rolls_back_state_revision_head_and_idempotency_receipt(self):
        self.store.db.execute("CREATE TRIGGER fail_plugin_head BEFORE INSERT ON plugin_state_heads BEGIN SELECT RAISE(ABORT,'synthetic'); END")
        with self.assertRaises(sqlite3.IntegrityError):self.binding.state_put('cursor',1,expected_revision=0,reason='Synthetic failure',operation_id='atomic')
        self.assertEqual(self.binding.state_get('cursor')['revision'],0);self.assertEqual(self.store.db.execute('SELECT count(*) FROM plugin_state_revisions').fetchone()[0],0)
        self.store.db.execute('DROP TRIGGER fail_plugin_head');self.assertEqual(self.binding.state_put('cursor',1,expected_revision=0,reason='Synthetic failure',operation_id='atomic')['revision'],1)

    def test_job_metadata_and_contributions_do_not_expose_other_plugin_payloads(self):
        from seraph_platform.queue import JobQueue
        queue=JobQueue(self.store)
        own=queue.enqueue(self.owner,self.scope,kind='git.repository.read/1',dedupe_key='sdk-job',payload={'body':'not returned by SDK'})
        other=queue.enqueue(self.owner,self.scope,kind='trilium.read/1',dedupe_key='sdk-other-job',payload={'body':'another plugin'})
        private=queue.enqueue(self.owner,self.f.private,kind='git.repository.read/1',dedupe_key='sdk-private-job',payload={})
        status=self.binding.job_status(own['id']);self.assertEqual(status['state'],'queued');self.assertNotIn('payload',status);self.assertNotIn('result',status)
        for key in (other['id'],private['id']):
            with self.assertRaises(PlatformError):self.binding.job_status(key)
        self.assertIn('skills.publish',self.binding.contributions())
        self.assertEqual(self.store.db.execute('SELECT count(*) FROM jobs').fetchone()[0],3)
    def test_scope_namespaces_and_schema35_upgrade_preserve_existing_configuration(self):
        self.registry.configure(self.owner,self.f.private,plugin_id='git',enabled=True,grants=['repository.read'],config=self.config,expected_revision=0,reason='Independent scope',operation_id='sdk-private')
        other=self.host.bind(self.owner,self.f.private,plugin_id='git',configuration_revision=1,capabilities=['repository.read'])
        self.binding.state_put('cursor',1,expected_revision=0,reason='Shared operational cursor',operation_id='same-logical-operation')
        other.state_put('cursor',2,expected_revision=0,reason='Private operational cursor',operation_id='same-logical-operation')
        self.assertEqual(self.binding.state_get('cursor')['value'],1);self.assertEqual(other.state_get('cursor')['value'],2)
        legacy=Path(self.f.temp.name)/'schema35.db';db=sqlite3.connect(legacy);self.store.db.backup(db)

        for table in ('gateway_authorization_bindings','gateway_session_cleanups','gateway_call_executors','gateway_approval_reconciliations','gateway_call_reconciliations','gateway_call_results','gateway_approval_uses','gateway_call_attempts','gateway_calls','gateway_call_approvals','gateway_route_heads','gateway_route_revisions','gateway_verifications','gateway_observations','gateway_requests','gateway_upstream_heads','gateway_upstream_revisions'):db.execute('DROP TABLE '+table)
        without_forgetting_schema(db);db.execute("DELETE FROM platform_meta WHERE key='migration_43_digest'");db.execute("DELETE FROM platform_meta WHERE key='migration_42_digest'");db.execute("DELETE FROM platform_meta WHERE key='migration_41_digest'");db.execute("DELETE FROM platform_meta WHERE key='migration_40_digest'");db.execute("DELETE FROM platform_meta WHERE key='migration_39_digest'");db.execute("DELETE FROM platform_meta WHERE key='migration_38_digest'");db.execute("DELETE FROM platform_meta WHERE key='migration_37_digest'");db.execute('DROP TABLE plugin_state_heads');db.execute('DROP TABLE plugin_state_revisions');db.execute("DELETE FROM platform_meta WHERE key='migration_36_digest'");db.execute("UPDATE platform_meta SET value='35' WHERE key='schema_version'");db.commit();db.close()
        upgraded=PlatformStore(legacy)
        try:
            current=PluginRegistry(upgraded).get(self.owner,self.scope,plugin_id='git');self.assertEqual(current['revision'],1);self.assertFalse(current['review_required']);self.assertEqual(current['grants'],['repository.read'])
            self.assertEqual(upgraded.db.execute('PRAGMA foreign_key_check').fetchall(),[])
            self.assertEqual(upgraded.db.execute('PRAGMA integrity_check').fetchone()[0],'ok')
            self.assertEqual(upgraded.db.execute("SELECT value FROM platform_meta WHERE key='schema_version'").fetchone()[0],'48')
        finally:upgraded.close()
