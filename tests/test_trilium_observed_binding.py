"""First binding observes real managed HTML and never sends a remote write."""
import unittest
from unittest.mock import patch
from seraph_platform import PlatformStore,PlatformError,Session
from seraph_platform.trilium_tools import TriliumTools
from seraph_platform.trilium_html import compose
import test_trilium_adoption as fixtures


class ObservedBindingTests(unittest.TestCase):
    def setUp(self):
        self.f=fixtures.AdoptionTests();self.f.setUp();self.addCleanup(self.f.doCleanups)
        self.store,self.scope,self.session=self.f.store,self.f.scope,self.f.session
        self.host=TriliumTools(self.store,resolver=lambda _:self.f.remote.token,read_enabled=True)
        document=self.host.mapping.snapshot(self.session,self.scope,self.f.entity)['document']
        self.managed=compose(document,manual_html=self.f.raw)
        self.f.remote.reply['content']=self.managed

    def bind(self,**changes):
        args=dict(instance_id='fixture',entity_id=self.f.entity,note_id='unbound',configuration_revision=1,
                  reason='Reviewed existing managed template',operation_id='observed-bind');args.update(changes)
        return self.host.bind_observed(self.session,self.scope,**args)

    def test_read_only_connection_binds_archives_exact_html_and_replays_after_reopen(self):
        self.f.registry.configure(self.session,self.scope,instance_id='fixture',endpoint=self.f.remote.endpoint,
            credential_ref='secret://fixture',expected_revision=1,enabled=True,mode='read_only',
            reason='Observation only',operation_id='readonly-config')
        first=self.bind(configuration_revision=2)
        self.assertFalse(first['remote_write_sent']);self.assertEqual(first['revision'],1)
        self.assertEqual(self.store.get_source(self.session,self.scope,first['source_id'],1)['content'],self.managed)
        self.assertEqual(self.store.db.execute('SELECT COUNT(*) FROM acceptances').fetchone()[0],0)
        self.assertEqual(len(self.f.remote.calls),1);self.assertEqual(self.f.changed,0)
        reopened=PlatformStore(self.f.f.path)
        try:
            disabled=TriliumTools(reopened)
            self.assertEqual(first,disabled.bind_observed(self.session,self.scope,instance_id='fixture',entity_id=self.f.entity,
                note_id='unbound',configuration_revision=2,reason='Reviewed existing managed template',operation_id='observed-bind'))
            self.assertEqual(len(self.f.remote.calls),1)
        finally:reopened.close()
        self.assertEqual(self.host.mapping.get(self.session,self.scope,mapping_id=first['mapping_id'])['revision'],1)

    def test_different_template_or_entity_never_creates_mapping(self):
        self.f.remote.reply['content']=self.managed.replace('Service','A changed name')
        with self.assertRaises(PlatformError) as error:self.bind()
        self.assertEqual(error.exception.code,'TRILIUM_BASELINE_MISMATCH')
        self.assertEqual(self.store.db.execute('SELECT COUNT(*) FROM trilium_sync_maps').fetchone()[0],0)
        self.assertEqual(self.f.changed,0)

    def test_atomic_failure_after_binding_retains_no_partial_source_mapping_or_receipt(self):
        tables=('sources','source_revisions','trilium_sync_maps','trilium_sync_baselines','operations','outbox')
        before={t:self.store.db.execute('SELECT COUNT(*) FROM '+t).fetchone()[0] for t in tables}
        with patch.object(self.host.mapping,'prepare_html',side_effect=RuntimeError('synthetic archive failure')):
            with self.assertRaises(RuntimeError):self.bind()
        self.assertEqual(before,{t:self.store.db.execute('SELECT COUNT(*) FROM '+t).fetchone()[0] for t in tables})
        self.assertEqual(self.bind()['revision'],1);self.assertEqual(self.f.changed,0)

    def test_changed_configuration_during_observation_and_unprivileged_calls_are_rejected(self):
        def resolver(ref):
            self.f.registry.configure(self.session,self.scope,instance_id='fixture',endpoint=self.f.remote.endpoint,
                credential_ref='secret://fixture',expected_revision=1,enabled=False,mode='read_only',
                reason='Disabled concurrently',operation_id='disable-bind')
            return self.f.remote.token
        self.host._resolver=resolver
        with self.assertRaises(PlatformError):self.bind()
        self.assertEqual(self.store.db.execute('SELECT COUNT(*) FROM trilium_sync_maps').fetchone()[0],0)
        principal=self.store.provision_principal(self.session,'Nonadmin')
        self.store.set_grants(self.session,principal,self.scope,['read','write'])
        with self.assertRaises(PlatformError):self.host.bind_observed(Session(principal),self.scope,instance_id='fixture',
            entity_id=self.f.entity,note_id='unbound',configuration_revision=1,reason='Denied',operation_id='nonadmin-bind')
        self.assertEqual(len(self.f.remote.calls),1)

    def test_pending_adoption_cannot_be_bypassed_and_default_network_gate_is_closed(self):
        disabled=TriliumTools(self.store)
        with self.assertRaises(PlatformError) as error:disabled.bind_observed(self.session,self.scope,instance_id='fixture',
            entity_id=self.f.entity,note_id='unbound',configuration_revision=1,reason='Disabled',operation_id='disabled-bind')
        self.assertEqual(error.exception.code,'TRILIUM_HOST_READ_DISABLED')
        self.assertEqual(self.f.remote.calls,[])
        self.f.remote.reply['content']=self.f.raw
        intent=self.f.stage()['adoption_id']
        self.f.remote.reply['content']=self.f.host.get(self.session,self.scope,adoption_id=intent)['target_content']
        with self.assertRaises(PlatformError) as error:self.bind()
        self.assertEqual(error.exception.code,'TRILIUM_ADOPTION_EXISTS')
        self.assertEqual(len(self.f.remote.calls),1);self.assertEqual(self.f.changed,0)

    def test_actual_mcp_binding_without_remote_mutation(self):
        import hashlib,http.client,json,threading
        from seraph_platform.service import ToolService,Credential,local_server
        token='synthetic-observed-binding-token-123456789'
        credential=Credential(hashlib.sha256(token.encode()).hexdigest(),self.session.principal_id,
                              frozenset([self.scope]),self.store.clock()+3600)
        service=ToolService(self.store,[credential],trilium_resolver=lambda _:self.f.remote.token,trilium_read_enabled=True)
        server=local_server(service)
        thread=threading.Thread(target=server.serve_forever,kwargs={'poll_interval':.01},daemon=True);thread.start()
        def stop():server.shutdown();thread.join(5);server.server_close()
        self.addCleanup(stop)
        connection=http.client.HTTPConnection('127.0.0.1',server.server_port,timeout=5)
        try:
            connection.request('POST','/mcp',json.dumps({'jsonrpc':'2.0','id':1,'method':'tools/call','params':{
                'name':'trilium_note_bind_observed','arguments':dict(scope_id=self.scope,instance_id='fixture',
                    entity_id=self.f.entity,note_id='unbound',configuration_revision=1,
                    reason='MCP managed binding review',operation_id='mcp-managed-bind')}}),
                {'Authorization':'Bearer '+token,'Content-Type':'application/json',
                 'Accept':'application/json, text/event-stream','MCP-Protocol-Version':'2025-11-25'})
            response=connection.getresponse();self.assertEqual(response.status,200)
            result=json.loads(response.read())['result'];self.assertFalse(result['isError'],result)
            self.assertFalse(json.loads(result['content'][0]['text'])['remote_write_sent'])
        finally:connection.close()
        self.assertEqual(len(self.f.remote.calls),1);self.assertEqual(self.f.changed,0)
        self.assertEqual(self.store.db.execute('SELECT COUNT(*) FROM trilium_sync_maps').fetchone()[0],1)
