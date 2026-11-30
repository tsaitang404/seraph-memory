"""Packaged manifest review, exact CAS and capability isolation; no external calls."""
import copy,sqlite3,unittest
from unittest.mock import patch
import test_platform_service as fixtures
from seraph_platform import PlatformError,PlatformStore
from seraph_platform.plugins import PluginRegistry,MANIFESTS

class UpgradeTests(unittest.TestCase):
    def setUp(self):
        self.f=fixtures.ServiceTests();self.f.setUp();self.addCleanup(self.f.doCleanups)
        self.store=self.f.store;self.actor=self.f.owner;self.scope=self.f.scope;self.registry=PluginRegistry(self.store)
        self.config={'repository_label':'skills','endpoint':'https://example.invalid/skills.git','branch':'refs/heads/main','auth':'none','username':'','credential_ref':''}
        self.registry.configure(self.actor,self.scope,plugin_id='git',enabled=True,grants=['repository.read'],config=self.config,expected_revision=0,reason='Existing approval',operation_id='existing')
        self.registry.configure(self.actor,self.scope,plugin_id='hermes',enabled=True,grants=['files.read'],config={'profile_id':'fixture','home':str(self.f.temp.name)},expected_revision=0,reason='Preserve Hermes',operation_id='hermes')
        self.updated={**copy.deepcopy(MANIFESTS['git']),'version':'3.0.0','capabilities':['repository.read','repository.write']}
    def preview(self,**extra):return self.registry.review_preview(self.actor,self.scope,**{'plugin_id':'git','enabled':True,'grants':['repository.read'],'config':self.config,**extra})
    def apply(self,plan,**extra):
        return self.registry.review_apply(self.actor,self.scope,**{'plugin_id':'git','enabled':plan['enabled'],'grants':plan['grants'],'config':plan['config'],'expected_revision':plan['expected_revision'],'plan_digest':plan['plan_digest'],'reason':'Reviewed packaged upgrade','operation_id':'review',**extra})
    def test_changed_plugin_is_inspectable_and_blocked_without_affecting_hermes(self):
        with patch.dict(MANIFESTS,{'git':self.updated}):
            before=self.store.db.total_changes;items=self.registry.list(self.actor,self.scope)['items'];git=next(i for i in items if i['manifest']['id']=='git')
            self.assertEqual(self.store.db.total_changes,before);self.assertTrue(git['review_required']);self.assertFalse(git['enabled']);self.assertEqual(git['effective_grants'],[]);self.assertEqual(git['grants'],['repository.read'])
            with self.assertRaises(PlatformError):self.registry.require(self.actor,self.scope,'git','repository.read')
            with self.assertRaises(PlatformError):self.registry.configure(self.actor,self.scope,plugin_id='git',enabled=True,grants=['repository.read'],config=self.config,expected_revision=1,reason='Bypass attempt',operation_id='bypass')
            self.assertTrue(self.registry.require(self.actor,self.scope,'hermes','files.read')['enabled'])
    def test_exact_review_preserves_approval_and_reopens_without_new_capability(self):
        with patch.dict(MANIFESTS,{'git':self.updated}):
            plan=self.preview();self.assertEqual(plan['newly_requested_grants'],[])
            result=self.apply(plan);self.assertEqual(result,self.apply(plan));self.assertEqual(result['revision'],2)
            self.assertTrue(self.registry.require(self.actor,self.scope,'git','repository.read')['enabled'])
            with self.assertRaises(PlatformError):self.registry.require(self.actor,self.scope,'git','repository.write')
            self.assertEqual(self.store.db.execute("SELECT grants_json FROM plugin_revisions WHERE plugin_id='git' AND revision=1").fetchone()[0],'["repository.read"]')
            other=PlatformStore(self.store.path)
            try:self.assertEqual(PluginRegistry(other).get(self.actor,self.scope,plugin_id='git')['revision'],2)
            finally:other.close()
    def test_new_grant_is_explicit_and_stale_manifest_or_configuration_is_rejected(self):
        with patch.dict(MANIFESTS,{'git':self.updated}):
            plan=self.preview(grants=['repository.read','repository.write']);self.assertEqual(plan['newly_requested_grants'],['repository.write'])
            newer={**self.updated,'version':'3.1.0'}
            with patch.dict(MANIFESTS,{'git':newer}),self.assertRaises(PlatformError):self.apply(plan)
            self.apply(self.preview(),operation_id='preserve')
            with self.assertRaises(PlatformError):self.apply(plan)
            refreshed=self.preview(grants=['repository.read','repository.write']);self.apply(refreshed,operation_id='explicit-write')
            self.assertTrue(self.registry.require(self.actor,self.scope,'git','repository.write')['enabled'])
    def test_dropped_grants_are_visible_and_cannot_be_reapproved_as_undeclared(self):
        with patch.dict(MANIFESTS,{'git':{**self.updated,'capabilities':[]}}):
            self.assertEqual(self.registry.inspect(self.actor,self.scope,plugin_id='git')['obsolete_grants'],['repository.read'])
            with self.assertRaises(PlatformError):self.preview()
            plan=self.preview(enabled=False,grants=[]);self.assertEqual(plan['removed_grants'],['repository.read']);self.assertFalse(self.apply(plan)['enabled'])
    def test_unsupported_host_api_cannot_be_approved_or_run(self):
        with patch.dict(MANIFESTS,{'git':{**self.updated,'api_version':999}}):
            self.assertEqual(self.registry.inspect(self.actor,self.scope,plugin_id='git')['state'],'api_unsupported')
            with self.assertRaises(PlatformError):self.preview()
            with self.assertRaises(PlatformError):self.registry.get(self.actor,self.scope,plugin_id='git')
    def test_failed_review_commit_leaves_old_head_and_upgrade_gate_intact(self):
        with patch.dict(MANIFESTS,{'git':self.updated}):
            plan=self.preview();self.store.db.execute("CREATE TRIGGER reject_upgrade BEFORE UPDATE ON plugin_heads WHEN NEW.plugin_id='git' BEGIN SELECT RAISE(ABORT,'synthetic'); END")
            with self.assertRaises(sqlite3.IntegrityError):self.apply(plan)
            self.assertEqual(self.registry.inspect(self.actor,self.scope,plugin_id='git')['revision'],1);self.assertEqual(self.store.db.execute("SELECT count(*) FROM plugin_revisions WHERE plugin_id='git'").fetchone()[0],1)
    def test_http_descriptors_are_typed_and_nonadmin_cannot_approve_review(self):
        tools={t['name']:t for t in self.f.service.descriptors()}
        schema=tools['plugin_review_apply']['inputSchema'];self.assertEqual(schema['properties']['config']['type'],'object');self.assertEqual(schema['properties']['grants']['type'],'array');self.assertEqual(schema['properties']['expected_revision']['minimum'],0)
        with patch.dict(MANIFESTS,{'git':self.updated}):
            status,r=self.f.call('plugin_review_preview',plugin_id='git',enabled=True,grants=['repository.read'],config=self.config);self.assertEqual(status,200)
            self.assertEqual(self.f.call('plugin_review_apply',plugin_id='git',enabled=True,grants=['repository.read'],config=self.config,expected_revision=1,plan_digest=r['result']['plan_digest'],reason='No admin grant',operation_id='forbidden-review')[0],403)
        with self.assertRaises(PlatformError):self.registry.review_preview(self.f.agent,self.f.private,plugin_id='git',enabled=True,grants=['repository.read'],config=self.config)
    def test_paged_history_preserves_old_grants_and_is_not_execution_authority(self):
        with patch.dict(MANIFESTS,{'git':self.updated}):
            self.apply(self.preview())
            first=self.registry.history(self.actor,self.scope,plugin_id='git',limit=1)
            second=self.registry.history(self.actor,self.scope,plugin_id='git',before_revision=first['next_before'],limit=1)
            self.assertEqual(first['items'][0]['revision'],2);self.assertTrue(first['items'][0]['matches_current_manifest'])
            self.assertEqual(second['items'][0]['revision'],1);self.assertFalse(second['items'][0]['matches_current_manifest']);self.assertEqual(second['items'][0]['grants'],['repository.read'])
            with self.assertRaises(PlatformError):self.registry.history(self.f.agent,self.f.private,plugin_id='git')
            with self.assertRaises(sqlite3.IntegrityError):self.store.db.execute("DELETE FROM plugin_revisions WHERE plugin_id='git'")
        with patch.dict(MANIFESTS,{},clear=True):
            self.assertFalse(self.registry.history(self.actor,self.scope,plugin_id='git')['packaged'])
