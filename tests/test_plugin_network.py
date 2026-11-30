"""Actual synthetic TLS companion transport and host-owned ephemeral credentials."""
import json,ssl,subprocess,threading,unittest
from pathlib import Path
import test_platform_service as fixtures
import test_trilium_connector as transport_fixtures
from seraph_platform import PlatformError
from seraph_platform.plugins import PluginRegistry
from seraph_platform.plugin_sdk import NativePluginHost
from seraph_platform.plugin_network import PluginNetworkHost,BoundedHTTPTransport,SecretHandle
from seraph_platform.trilium_connector import TriliumConnector
from seraph_platform.client import ClientError

class NetworkTests(unittest.TestCase):
    def setUp(self):
        self.f=fixtures.ServiceTests();self.f.setUp();self.addCleanup(self.f.doCleanups)
        self.remote=transport_fixtures.ConnectorTests();self.remote.setUp();self.addCleanup(self.remote.tearDown)
        self.remote.server.shutdown();self.remote.thread.join()
        parent=Path(self.f.temp.name);key=parent/'network-key.pem';cert=parent/'network-cert.pem'
        subprocess.run(['/usr/bin/openssl','req','-x509','-newkey','rsa:2048','-nodes','-keyout',str(key),'-out',str(cert),'-days','1','-subj','/CN=localhost','-addext','subjectAltName=DNS:localhost'],check=True,stdout=subprocess.DEVNULL,stderr=subprocess.DEVNULL);key.chmod(0o600)
        tls=ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER);tls.load_cert_chain(cert,key)
        self.remote.server.socket=tls.wrap_socket(self.remote.server.socket,server_side=True)
        self.remote.thread=threading.Thread(target=self.remote.server.serve_forever,kwargs={'poll_interval':.01},daemon=True);self.remote.thread.start()
        self.config={'instance_id':'fixture','endpoint':f'https://localhost:{self.remote.server.server_port}/custom/seraph','credential_ref':'secret://existing/trilium'}
        self.store=self.f.store;self.owner=self.f.owner;self.scope=self.f.scope;self.registry=PluginRegistry(self.store);self.grants=['notes.read'];self.revision=1
        self.registry.configure(self.owner,self.scope,plugin_id='trilium',enabled=True,grants=self.grants,config=self.config,expected_revision=0,reason='Existing synthetic companion',operation_id='network-config')
        self.now=10.;self.resolutions=[];self.cert=cert
        self.host=NativePluginHost(self.store,resolve_secret=self.resolve,http_transport=BoundedHTTPTransport(ca_file=cert),clock=lambda:self.now)
        self.binding=self.bind();self.network=PluginNetworkHost(self.host,resolve_secret=self.resolve,transport=BoundedHTTPTransport(ca_file=cert),clock=lambda:self.now);self.handle=self.network.issue(self.binding)
    def resolve(self,ref):self.resolutions.append(ref);return self.remote.token
    def bind(self,host=None):return (host or self.host).bind(self.owner,self.scope,plugin_id='trilium',configuration_revision=self.revision,capabilities=self.grants)
    def client(self):
        proxy=self.host.trilium_transport(self.binding,timeout=5)
        def no_raw_secret(ref):raise AssertionError('Plugin adapter must not resolve credentials')
        return TriliumConnector(self.config['endpoint'],'fixture',self.config['credential_ref'],no_raw_secret,allow_writes='notes.write' in self.grants,host_request=proxy.request_json)
    def test_actual_tls_request_uses_live_host_secret_and_preserves_existing_binding_identity(self):
        client=self.client();first=client.observe('fixtureNote');self.assertEqual(first.content,'<p>中文</p>')
        self.assertEqual(first.binding_id,TriliumConnector(self.config['endpoint'],'fixture',self.config['credential_ref'],lambda _:None).binding_id)
        self.remote.token='rotated-fictional-fixture-value';client.observe('fixtureNote')
        self.assertEqual(self.remote.calls[-1][1],'Bearer '+self.remote.token);self.assertEqual(len(self.resolutions),2)
        self.assertNotIn(self.remote.token,'\n'.join(self.store.db.iterdump()));self.assertNotIn(self.remote.token,repr(self.handle));self.assertNotIn(self.handle._key,repr(self.handle))
    def test_arbitrary_action_url_headers_and_missing_write_grant_are_denied_before_wire(self):
        for payload in ({'action':'observe','note_id':'fixtureNote','endpoint':'https://elsewhere.invalid'}, {'action':'observe','note_id':'fixtureNote','headers':{}},{'action':'create','note_id':'newNote'},{'action':'compare_replace','note_id':'fixtureNote','expected_blob_id':'old','expected_content':'old','content':'new'}):
            with self.subTest(payload=payload),self.assertRaises(PlatformError):self.network.request_json(self.binding,self.handle,payload)
        self.assertEqual(self.remote.calls,[]);self.assertEqual(self.resolutions,[])
    def test_forged_expired_other_host_and_other_scope_handles_cannot_resolve_credentials(self):
        other_host=NativePluginHost(self.store);other_binding=self.bind(other_host)
        with self.assertRaises(PlatformError):self.network.request_json(other_binding,self.handle,{'action':'capabilities'})
        self.registry.configure(self.owner,self.f.private,plugin_id='trilium',enabled=True,grants=['notes.read'],config=self.config,expected_revision=0,reason='Separate scope',operation_id='network-private')
        private=self.host.bind(self.owner,self.f.private,plugin_id='trilium',configuration_revision=1,capabilities=['notes.read'])
        with self.assertRaises(PlatformError):self.network.request_json(private,self.handle,{'action':'capabilities'})
        with self.assertRaises(PlatformError):self.network.request_json(self.binding,SecretHandle('unissued'),{'action':'capabilities'})
        self.now+=301
        with self.assertRaises(PlatformError):self.network.request_json(self.binding,self.handle,{'action':'capabilities'})
        self.assertEqual(self.resolutions,[]);self.assertEqual(self.remote.calls,[])
    def test_network_is_forbidden_inside_a_database_transaction(self):
        with self.store.transaction(),self.assertRaises(PlatformError) as error:self.network.request_json(self.binding,self.handle,{'action':'capabilities'})
        self.assertEqual(error.exception.code,'PLUGIN_NETWORK_TRANSACTION');self.assertEqual(self.resolutions,[])
    def test_configuration_withdrawn_by_secret_resolver_stops_before_wire(self):
        def withdrawn(ref):
            self.registry.configure(self.owner,self.scope,plugin_id='trilium',enabled=False,grants=['notes.read'],config=self.config,expected_revision=1,reason='Withdraw authority',operation_id='network-withdraw')
            return self.remote.token
        self.network._resolver=withdrawn
        with self.assertRaises(PlatformError):self.network.request_json(self.binding,self.handle,{'action':'capabilities'})
        self.assertEqual(self.remote.calls,[])
    def test_change_during_actual_network_discards_the_response_without_retry(self):
        def respond(payload):
            self.registry.configure(self.owner,self.scope,plugin_id='trilium',enabled=False,grants=['notes.read'],config=self.config,expected_revision=1,reason='Withdraw during request',operation_id='network-withdraw-flight')
            return 200,self.remote.reply
        self.remote.respond=respond
        with self.assertRaises(PlatformError):self.network.request_json(self.binding,self.handle,{'action':'observe','note_id':'fixtureNote'})
        self.assertEqual(len(self.remote.calls),1)
    def test_redirect_authentication_and_tls_failures_never_follow_or_return_upstream_bodies(self):
        self.remote.status=307
        with self.assertRaises(ClientError) as error:self.client().observe('fixtureNote')
        self.assertEqual(error.exception.code,'TRILIUM_REMOTE_ERROR');self.assertEqual(len(self.remote.calls),1)
        self.remote.status=401;self.remote.raw=json.dumps({'error':self.remote.token}).encode()
        with self.assertRaises(ClientError) as error:self.client().observe('fixtureNote')
        self.assertEqual(error.exception.code,'TRILIUM_AUTHENTICATION');self.assertNotIn(self.remote.token,str(error.exception))
        untrusted=PluginNetworkHost(self.host,resolve_secret=self.resolve);handle=untrusted.issue(self.binding)
        with self.assertRaises(PlatformError) as error:untrusted.request_json(self.binding,handle,{'action':'capabilities'})
        self.assertEqual(error.exception.code,'TRILIUM_TRANSPORT_ERROR');self.assertEqual(len(self.remote.calls),2)
    def test_literal_and_json_escaped_credential_echo_and_invalid_json_are_withheld(self):
        for raw in (json.dumps({'value':self.remote.token}).encode(),json.dumps({'value':self.remote.token}).replace('synthetic','\\u0073ynthetic').encode(),b'{"same":1,"same":2}'):
            self.remote.raw=raw
            with self.assertRaises(PlatformError) as error:self.network.request_json(self.binding,self.handle,{'action':'capabilities'})
            self.assertEqual(error.exception.code,'TRILIUM_RESPONSE_INVALID');self.assertNotIn(self.remote.token,str(error.exception))
    def test_authorized_compare_replace_uses_same_connector_protocol_and_before_write_guard(self):
        self.registry.configure(self.owner,self.scope,plugin_id='trilium',enabled=True,grants=['notes.read','notes.write'],config=self.config,expected_revision=1,reason='Explicit write approval',operation_id='network-writes');self.revision=2;self.grants=['notes.read','notes.write'];self.binding=self.bind()
        def respond(payload):
            if payload['action']=='capabilities':return 200,{'protocol':'seraph.trilium-cas/1','write_enabled':True,'atomic_observe':True,'concurrency':'synchronous_transaction','replay':'desired_state','operation_ledger':False}
            return 200,{'note_id':'fixtureNote','blob_id':'new','state':'updated'}
        self.remote.respond=respond;guarded=[]
        result=self.client().compare_replace(note_id='fixtureNote',expected_blob_id='old',expected_content='before',content='after',before_write=lambda:guarded.append(True))
        self.assertEqual(result['state'],'updated');self.assertEqual(guarded,[True]);self.assertEqual([v[3]['action'] for v in self.remote.calls],['capabilities','compare_replace'])
    def test_large_valid_request_envelope_is_not_reduced_by_core_command_json_limit(self):
        # Escaped quotes exceed 1 MiB on the wire while the actual content remains bounded.
        self.registry.configure(self.owner,self.scope,plugin_id='trilium',enabled=True,grants=['notes.read','notes.write'],config=self.config,expected_revision=1,reason='Write fixture',operation_id='network-large');self.revision=2;self.grants=['notes.read','notes.write'];binding=self.bind();handle=self.network.issue(binding)
        class Transport:
            size=0
            def send(inner,endpoint,body,authorization,**kwargs):inner.size=len(body);return b'{"accepted":true}'
        transport=Transport();self.network._transport=transport
        result=self.network.request_json(binding,handle,{'action':'compare_replace','note_id':'fixtureNote','expected_blob_id':'old','expected_content':'','content':'"'*600000})
        self.assertTrue(result['accepted']);self.assertGreater(transport.size,1048576);self.assertLess(transport.size,2097152)

    def test_actual_native_worker_recovers_lost_write_reply_and_pulls_manual_note_correction(self):
        from contextlib import contextmanager
        from seraph_platform.config_sync import ConfigDocuments,HermesFiles,note_encode,KIND as SYNC_KIND
        from seraph_platform.plugin_worker import NativePluginWorker
        self.registry.configure(self.owner,self.scope,plugin_id='trilium',enabled=True,grants=['notes.read','notes.write'],config=self.config,expected_revision=1,reason='Explicit fixture write permission',operation_id='network-worker-write')
        home=Path(self.f.temp.name)/'hermes-network';home.mkdir(mode=0o700);file=home/'SOUL.md';file.write_text('Existing synthetic configuration');file.chmod(0o600)
        self.registry.configure(self.owner,self.scope,plugin_id='hermes',enabled=True,grants=['files.read','files.write'],config={'profile_id':'fixture','home':str(home)},expected_revision=0,reason='Existing fixture home',operation_id='network-worker-hermes')
        pages={'content':note_encode(file.read_text()),'revision':1,'writes':0}
        docs=ConfigDocuments(self.store);bound=docs.bind(self.owner,self.scope,profile_id='fixture',relative_path='SOUL.md',note_id='fixtureNote',local_content=file.read_text(),remote_content=pages['content'],remote_blob_id='1',reason='Existing synthetic endpoints',operation_id='network-worker-binding')
        document_id=bound['document_id'];original=docs.get(self.owner,self.scope,document_id=document_id)
        docs.write(self.owner,self.scope,document_id=document_id,content='Desired synthetic configuration',expected_revision=original['source']['revision'],reason='Synthetic user edit',operation_id='network-worker-edit')
        def respond(payload):
            if payload['action']=='capabilities':return 200,{'protocol':'seraph.trilium-cas/1','write_enabled':True,'atomic_observe':True,'concurrency':'synchronous_transaction','replay':'desired_state','operation_ledger':False}
            if payload['action']=='observe':return 200,{'protocol':'seraph.trilium-cas/1','note_id':'fixtureNote','blob_id':str(pages['revision']),'content':pages['content']}
            if payload['expected_blob_id']!=str(pages['revision']) or payload['expected_content']!=pages['content']:return 409,{'error':'changed'}
            pages['content']=payload['content'];pages['revision']+=1;pages['writes']+=1
            return 200,{'note_id':'fixtureNote','blob_id':str(pages['revision']),'state':'updated'}
        self.remote.respond=respond;self.remote.drop_write_reply=True
        @contextmanager
        def lock(path):yield
        worker=NativePluginWorker(self.store,resolver=self.resolve,files_factory=lambda path:HermesFiles(home,lock=lock),plugin_http_transport=BoundedHTTPTransport(ca_file=self.cert))
        first=worker.documents(self.owner,self.scope);self.assertEqual(first['delivery'],'retry_wait');self.assertEqual(pages['writes'],1)
        self.assertEqual(file.read_text(),'Existing synthetic configuration')
        self.store.db.execute("UPDATE jobs SET run_after=0 WHERE kind=?",(SYNC_KIND,))
        second=worker.documents(self.owner,self.scope);self.assertEqual(second['delivery'],'succeeded');self.assertEqual(pages['writes'],1);self.assertEqual(file.read_text(),'Desired synthetic configuration')
        pages['content']=note_encode('Manual synthetic note correction');pages['revision']+=1
        third=worker.documents(self.owner,self.scope);self.assertEqual(third['delivery'],'succeeded');self.assertEqual(file.read_text(),'Manual synthetic note correction');self.assertEqual(pages['writes'],1)
        final=docs.get(self.owner,self.scope,document_id=document_id);self.assertEqual(final['source_id'],original['source_id']);self.assertEqual(final['source']['content'],'Manual synthetic note correction')
        self.assertEqual(self.store.db.execute('SELECT count(*) FROM plugin_documents').fetchone()[0],1)
