"""Explicit runtime preparation is local, bounded and reuses existing objects."""
import copy,json,os,unittest
from unittest.mock import patch
import test_upstream_web as fixtures
from seraph_platform.upstream_runtime import prepare_providers
from seraph_platform.core import PlatformError

class UpstreamRuntimeTests(unittest.TestCase):
    def setUp(self):
        self.f=fixtures.UpstreamWebTests();self.f.setUp();self.addCleanup(self.f.doCleanups)
        client=self.f.f.f.client
        self.item={'scope_id':self.f.scope,'upstream_id':'existing','resource':client.resource,'issuer':client.issuer,'client_id':client.client_id,'client_auth':'none','requested_scopes':['read'],'approved_origins':[],'metadata':copy.deepcopy(client._metadata_source)}
        self.path=self.f.f.folder/'providers.json';self.write([self.item])
    def write(self,items):
        self.path.write_text(json.dumps({'format':'seraph-upstream-web/1','providers':items}));self.path.chmod(0o600)
    def prepare(self,**kwargs):return prepare_providers(self.f.service,self.path,owner_principal_id=self.f.owner.principal_id,**kwargs)
    def test_preparation_reuses_exact_existing_client_without_network_or_credentials(self):
        before=self.f.gateway.get(self.f.owner,self.f.scope,upstream_id='existing')
        with patch('seraph_platform.upstream_oauth.UpstreamOAuthClient._request',side_effect=AssertionError('No network')):
            providers=self.prepare(resolve_secret=lambda ref:self.fail('No secret resolution on view'))
        client,rights=providers[(self.f.scope,'existing')]
        self.assertEqual(client.binding(),self.f.f.f.client.binding());self.assertEqual(rights,('read',))
        self.assertEqual(before,self.f.gateway.get(self.f.owner,self.f.scope,upstream_id='existing'))
    def test_confidential_client_reference_is_lazy_and_not_a_literal_secret(self):
        self.item.update(client_auth='client_secret_basic',client_secret_ref='secret://existing/client');self.item['metadata']['token_endpoint_auth_methods_supported']=['client_secret_basic'];self.write([self.item]);calls=[]
        providers=self.prepare(resolve_secret=lambda ref:calls.append(ref) or 'fictional-value')
        self.assertEqual(calls,[]);client,_=next(iter(providers.values()));self.assertEqual(client._secret(),'fictional-value');self.assertEqual(calls,['secret://existing/client'])
        self.item['client_secret']='forbidden-literal';self.write([self.item])
        with self.assertRaises(ValueError):self.prepare(resolve_secret=lambda ref:None)
    def test_nonexistent_upstream_does_not_create_replacement(self):
        self.item['upstream_id']='absent';self.write([self.item])
        with self.assertRaises(PlatformError):self.prepare()
        self.assertEqual(self.f.store.db.execute('SELECT count(*) FROM gateway_upstream_heads').fetchone()[0],1)
    def test_duplicate_mapping_and_resource_mismatch_are_rejected(self):
        self.write([self.item,self.item])
        with self.assertRaises(ValueError):self.prepare()
        self.item['resource']='https://other.invalid/mcp';self.write([self.item])
        with self.assertRaises(ValueError):self.prepare()
    def test_private_regular_file_required(self):
        self.path.chmod(0o644)
        with self.assertRaises(ValueError):self.prepare()
        self.path.chmod(0o600);link=self.path.with_name('linked.json');link.symlink_to(self.path)
        with self.assertRaises(OSError):prepare_providers(self.f.service,link,owner_principal_id=self.f.owner.principal_id)
    def test_cli_opt_in_constructs_broker_and_closes_private_handles(self):
        from seraph_platform.web_server import main
        seen=[]
        def serve(server):
            seen.append(server.server_port)
            self.assertGreater(server.server_port,0)
        args=['serve','--database',str(self.f.store.path),'--accounts',str(self.f.accounts.path),'--origin','https://fictional.invalid','--port','0','--upstream-oauth-config',str(self.path),'--upstream-oauth-vault',str(self.f.f.path),'--upstream-oauth-owner',self.f.owner.principal_id]
        with patch('seraph_platform.web_server._serve_until_signal',side_effect=serve),patch('seraph_platform.upstream_oauth.UpstreamOAuthClient._request',side_effect=AssertionError('No startup network')):
            self.assertEqual(main(args),0)
        self.assertEqual(len(seen),1)
    def test_incomplete_cli_configuration_does_not_create_vault(self):
        from seraph_platform.web_server import main
        target=self.f.f.folder/'absent.db'
        self.assertEqual(main(['serve','--database',str(self.f.store.path),'--accounts',str(self.f.accounts.path),'--origin','https://fictional.invalid','--upstream-oauth-vault',str(target)]),1)
        self.assertFalse(target.exists())
    def test_invalid_callback_origin_does_not_create_vault(self):
        from seraph_platform.web_server import main
        target=self.f.f.folder/'invalid-origin.db'
        args=['serve','--database',str(self.f.store.path),'--accounts',str(self.f.accounts.path),'--origin','http://fictional.invalid','--upstream-oauth-config',str(self.path),'--upstream-oauth-vault',str(target),'--upstream-oauth-owner',self.f.owner.principal_id]
        self.assertEqual(main(args),1);self.assertFalse(target.exists())
    def test_plugin_worker_cli_loads_same_explicit_host_without_startup_network(self):
        import contextlib,io
        from seraph_platform.plugin_worker import main
        args=['--database',str(self.f.store.path),'--principal',self.f.owner.principal_id,'--scope',self.f.scope,'--once','--enable-gateway-network','--upstream-oauth-config',str(self.path),'--upstream-oauth-vault',str(self.f.f.path),'--upstream-oauth-owner',self.f.owner.principal_id]
        with patch('signal.signal'),contextlib.redirect_stdout(io.StringIO()),patch('seraph_platform.upstream_oauth.UpstreamOAuthClient._request',side_effect=AssertionError('No startup network')):
            self.assertEqual(main(args),0)
