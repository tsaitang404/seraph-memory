import copy,unittest
from seraph_platform.plugins import PluginRegistry
from seraph_platform.plugin_worker import NativePluginWorker
from seraph_platform.trilium_html import decode,rewrite
from seraph_platform import PlatformError
import test_trilium_adoption as fixtures


class NativeWorkerTests(unittest.TestCase):
    def setUp(self):
        self.f=fixtures.AdoptionTests();self.f.setUp();self.addCleanup(self.f.doCleanups)
        self.f.send(self.f.stage()['adoption_id'])
        self.store,self.owner,self.scope=self.f.store,self.f.session,self.f.scope
        self.registry=PluginRegistry(self.store)
        self.config=dict(instance_id='fixture',endpoint=self.f.remote.endpoint,credential_ref='secret://fixture')
        self.registry.configure(self.owner,self.scope,plugin_id='trilium',enabled=True,grants=['notes.read','notes.write','graph.sync'],config=self.config,expected_revision=0,reason='Existing destination',operation_id='plugin')
        self.worker=NativePluginWorker(self.store,resolver=lambda _:self.f.remote.token)
    def test_native_plugin_pulls_manual_edit_then_pushes_platform_change(self):
        before=decode(self.f.remote.reply['content']);doc=copy.deepcopy(before.document);doc['entity']['name']='Manually corrected entity'
        self.f.remote.reply.update(content=rewrite(self.f.remote.reply['content'],doc),blob_id='manual-version')
        out=self.worker.graphs(self.owner,self.scope)
        self.assertEqual(out['checked'][0]['state'],'pulled')
        entity=self.store.get_entity(self.owner,self.scope,self.f.entity);self.assertEqual(entity['name'],'Manually corrected entity')
        self.store.revise_entity(self.owner,self.scope,self.f.entity,name='Platform corrected entity',description=entity['description'],expected_revision=entity['current_revision'],reason='Platform correction',operation_id='platform-edit')
        out=self.worker.graphs(self.owner,self.scope);self.assertEqual(out['checked'][0]['state'],'queued')
        out=self.worker.graphs(self.owner,self.scope);self.assertEqual(out['delivery'],'succeeded')
        self.assertEqual(decode(self.f.remote.reply['content']).document['entity']['name'],'Platform corrected entity')
        self.assertEqual(decode(self.f.remote.reply['content']).manual_html,before.manual_html)
    def test_idle_poll_is_noop_and_disabled_plugin_cannot_read_remote(self):
        before=self.store.db.execute('SELECT count(*) FROM trilium_sync_plans').fetchone()[0]
        for _ in range(3):self.assertEqual(self.worker.graphs(self.owner,self.scope)['checked'][0]['state'],'unchanged')
        self.assertEqual(self.store.db.execute('SELECT count(*) FROM trilium_sync_plans').fetchone()[0],before)
        self.registry.configure(self.owner,self.scope,plugin_id='trilium',enabled=False,grants=['notes.read'],config=self.config,expected_revision=1,reason='Disabled',operation_id='disable')
        calls=len(self.f.remote.calls)
        with self.assertRaises(PlatformError):self.worker.graphs(self.owner,self.scope)
        self.assertEqual(len(self.f.remote.calls),calls)
