"""Native-plugin profile planning is scoped, read-only and explicit about readiness."""
import json,unittest
from pathlib import Path
from test_retrieval import RetrievalTests
from seraph_platform.profiles import Profiles
from seraph_platform.profile_delivery import ProfileDelivery
from seraph_platform.plugins import PluginRegistry
from seraph_platform.config_sync import ConfigDocuments,note_encode
from seraph_platform.cache import MemoryCache

class DeliveryTests(unittest.TestCase):
    def setUp(self):
        RetrievalTests.setUp(self);self.profiles=Profiles(self.store);self.preview=ProfileDelivery(self.store)
        registry=PluginRegistry(self.store)
        registry.configure(self.admin,self.scope,plugin_id='hermes',enabled=True,grants=['files.read','files.write'],config={'profile_id':'fixture','home':str(Path(self.temp.name)/'hermes')},expected_revision=0,reason='Synthetic fixture',operation_id='hermes')
        registry.configure(self.admin,self.scope,plugin_id='trilium',enabled=True,grants=['notes.read','notes.write'],config={'instance_id':'fixture','endpoint':'https://fixture.example/etapi','credential_ref':'secret://fixture'},expected_revision=0,reason='Synthetic fixture',operation_id='trilium')
        self.preset=self.profiles.create(self.admin,self.scope,name='Shared fixture',description='',operation_id='preset')['preset_id'];self.files={};self.documents={}
        for path,relative,category,order in [('SOUL.md','SOUL.md','identity',10),('USER.md','memories/USER.md','user',20)]:
            self.files[path]=self.profiles.file_create(self.admin,self.scope,preset_id=self.preset,path=path,category=category,visibility='shared',content='Desired '+path,enabled=True,load_order=order,operation_id='file-'+path)['file_id']
            cache=MemoryCache(self.store).create(self.admin,self.scope,name='hermes/fixture/USER.md',content='Existing '+path,auto_compress=False,operation_id='cache')['cache_id'] if category=='user' else None
            self.documents[path]=ConfigDocuments(self.store).bind(self.admin,self.scope,profile_id='fixture',relative_path=relative,note_id='FixtureSoul' if category=='identity' else 'FixtureUser',local_content='Existing '+path,remote_content=note_encode('Existing '+path),remote_blob_id='synthetic-blob',cache_id=cache,reason='Existing synthetic binding',operation_id='bind-'+path)['document_id']
        self.profiles.select(self.admin,self.scope,preset_id=self.preset,expected_revision=0,expected_preset_revision=3,reason='Explicit selection',operation_id='selection')

    def test_ready_metadata_is_read_only_and_never_claims_endpoint_or_agent_application(self):
        before=self.store.db.total_changes;plan=self.preview.preview(self.admin,self.scope)
        self.assertEqual(self.store.db.total_changes,before);self.assertEqual(plan['state'],'metadata_ready');self.assertEqual(len(plan['targets']),2)
        self.assertFalse(plan['host_files_changed']);self.assertFalse(plan['persistent_intent_created']);self.assertTrue(plan['fresh_endpoint_observation_required']);self.assertEqual(plan['host_delivery'],'not_verified')
        self.assertEqual({t['document_id'] for t in plan['targets']},set(self.documents.values()))
        self.assertEqual(self.preview.preview(self.admin,self.scope)['plan_digest'],plan['plan_digest'])

    def test_private_override_never_enters_shared_delivery_payload(self):
        self.profiles.file_create(self.admin,self.scope,preset_id=self.preset,path='USER.md',category='user',visibility='private',content='Hidden private body',enabled=True,load_order=20,operation_id='private')
        plan=self.preview.preview(self.admin,self.scope)
        self.assertEqual(plan['state'],'blocked');self.assertIn('PRIVATE_DESTINATION_NOT_AUTHORIZED',plan['reasons']);self.assertNotIn('Hidden private body',json.dumps(plan))
        self.assertEqual([t['path'] for t in plan['targets']],['SOUL.md'])

    def test_pending_existing_document_change_requires_reconciliation(self):
        ConfigDocuments(self.store).write(self.admin,self.scope,document_id=self.documents['SOUL.md'],content='New pending original',expected_revision=1,reason='Original changed',operation_id='original-change')
        plan=self.preview.preview(self.admin,self.scope)
        self.assertIn('DOCUMENT_RECONCILIATION_REQUIRED',plan['reasons']);self.assertEqual(plan['state'],'blocked')

    def test_disabled_slot_does_not_silently_inherit_old_agent_file(self):
        self.profiles.file_edit(self.admin,self.scope,file_id=self.files['USER.md'],content='Desired USER.md',enabled=False,load_order=20,expected_revision=1,reason='Explicitly disabled',operation_id='disabled')
        plan=self.preview.preview(self.admin,self.scope)
        self.assertIn('PROFILE_DESTINATION_SET_INCOMPLETE',plan['reasons']);self.assertEqual(plan['state'],'blocked')

    def test_existing_plugin_disabled_state_is_preserved_without_implicit_grants(self):
        registry=PluginRegistry(self.store);old=registry.get(self.admin,self.scope,plugin_id='hermes')
        registry.configure(self.admin,self.scope,plugin_id='hermes',enabled=False,grants=[],config=old['config'],expected_revision=1,reason='Fixture disabled',operation_id='disabled-plugin')
        before=self.store.db.total_changes;plan=self.preview.preview(self.admin,self.scope)
        self.assertIn('HERMES_READ_DISABLED',plan['reasons']);self.assertIn('HERMES_WRITE_DISABLED',plan['reasons']);self.assertEqual(self.store.db.total_changes,before)
