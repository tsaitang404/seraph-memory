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

    def test_transport_echo_does_not_invalidate_knowledge_snapshot(self):
        from seraph_platform.trilium_mapping import TriliumMapping
        mapping=TriliumMapping(self.store);before=mapping.snapshot(self.owner,self.scope,self.f.entity)
        self.store.record_source(self.owner,self.scope,system='trilium.notification/1',external_id='echo',content='Template echo',operation_id='echo')
        with self.store.transaction():self.store._event(self.scope,'legacy_http','echo',1,'legacy.http_received','echo-event')
        self.assertEqual(mapping.snapshot(self.owner,self.scope,self.f.entity),before)
        entity=self.store.get_entity(self.owner,self.scope,self.f.entity)
        self.store.revise_entity(self.owner,self.scope,self.f.entity,name='Actual knowledge edit',description=entity['description'],expected_revision=entity['current_revision'],reason='Actual edit',operation_id='edit')
        self.assertNotEqual(mapping.snapshot(self.owner,self.scope,self.f.entity)['version'],before['version'])

    def test_initial_adoption_with_real_ingress_callback_preserves_old_evidence(self):
        import json,hashlib,secrets
        from seraph_platform.service import Credential
        from seraph_platform.legacy_http import LegacyHTTP
        g=fixtures.AdoptionTests();g.setUp();self.addCleanup(g.doCleanups)
        token=secrets.token_urlsafe(30);credential=Credential(hashlib.sha256(token.encode()).hexdigest(),g.session.principal_id,frozenset({g.scope}),g.store.clock()+900)
        bridge=LegacyHTTP(g.store,[credential],[dict(credential_sha256=credential.digest,scope_id=g.scope,instance_id='fixture')])
        bridge.ingest(credential,dict(note_id='unbound',content=g.raw))
        old=bridge._head(g.scope,'fixture','unbound')['source_id']
        g.store.db.execute('INSERT INTO plugin_runtime_state VALUES (?,?,?,?)',(g.scope,'trilium','managed_note_ids',json.dumps(['unbound'])))
        respond=g.remote.respond
        def notified(payload):
            status,body=respond(payload)
            if payload['action']=='compare_replace' and status==200:bridge.ingest(credential,dict(note_id='unbound',content=payload['content']))
            return status,body
        g.remote.respond=notified
        self.assertEqual(g.send(g.stage()['adoption_id'])['state'],'confirmed')
        self.assertEqual(g.store.db.execute('SELECT current_revision FROM sources WHERE id=?',(old,)).fetchone()[0],1)
        head=bridge._head(g.scope,'fixture','unbound');self.assertNotEqual(head['source_id'],old)
        self.assertEqual(g.store.db.execute('SELECT system FROM sources WHERE id=?',(head['source_id'],)).fetchone()[0],'trilium.notification/1')

    def test_event_priority_is_durable_and_replays_interrupted_ready_ids(self):
        self.worker._priority(self.owner,self.scope,'graph')
        entity=self.store.get_entity(self.owner,self.scope,self.f.entity)
        self.store.revise_entity(self.owner,self.scope,self.f.entity,name='Priority edit',description=entity['description'],expected_revision=entity['current_revision'],reason='Edit',operation_id='priority-edit')
        first=self.worker._priority(self.owner,self.scope,'graph');self.assertEqual(len(first),1)
        # No completion checkpoint: reopening the host retains the in-flight IDs.
        again=NativePluginWorker(self.store,resolver=lambda _:self.f.remote.token)
        self.assertEqual(again._priority(self.owner,self.scope,'graph'),first)
