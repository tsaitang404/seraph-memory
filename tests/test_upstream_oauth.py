"""Real local TLS OAuth + MCP; all issuers, codes and credentials are fictional."""
import json,ssl,subprocess,tempfile,threading,time,unittest
from pathlib import Path
from http.server import BaseHTTPRequestHandler,ThreadingHTTPServer
from urllib.parse import parse_qs,urlsplit
from seraph_platform.core import PlatformError
from seraph_platform.upstream_oauth import UpstreamOAuthClient,UpstreamOAuthSession,discover_resource,parse_challenge,challenge_verifier
from seraph_platform.gateway_transport import MCPUpstreamClient

def require_execution_fd(channel,parent_pid,guard_fd):
    import os
    from seraph_platform.upstream_oauth import _oauth_worker
    from seraph_platform.gateway_wire import _secure_child,_encode
    if guard_fd is None:
        _secure_child(parent_pid);channel.send_bytes(_encode({'event':'ready'}));channel.recv_bytes(524288);channel.send_bytes(_encode({'event':'error','code':'GATEWAY_OAUTH_MISSING_GUARD'}));channel.close();return
    os.fstat(guard_fd);_oauth_worker(channel,parent_pid,guard_fd)

class UpstreamOAuthTests(unittest.TestCase):
    def setUp(self):
        scratch=Path(__file__).resolve().parents[1]/'artifacts/upstream-oauth-tests';scratch.mkdir(parents=True,exist_ok=True)
        self.tmp=tempfile.TemporaryDirectory(dir=scratch);self.addCleanup(self.tmp.cleanup);self.now=1800000000;self.requests=[];self.overrides={};self.token_error=None;self.expansion=False;self.current='a'*32;self.refresh_count=0;self.release=threading.Event();self.slow=False;owner=self
        class Handler(BaseHTTPRequestHandler):
            def log_message(self,*args):pass
            def reply(self,status,body,headers=None,kind='application/json'):
                raw=body if isinstance(body,bytes) else json.dumps(body).encode();self.send_response(status);self.send_header('Content-Type',kind);self.send_header('Content-Length',str(len(raw)))
                for key,value in (headers or {}).items():self.send_header(key,value)
                self.end_headers()
                try:
                    if owner.slow and self.path.endswith('/token'):
                        for value in raw:
                            if owner.release.is_set():break
                            self.wfile.write(bytes([value]));self.wfile.flush();owner.release.wait(.03)
                    else:self.wfile.write(raw)
                except (BrokenPipeError,ConnectionResetError,ssl.SSLError):pass
            def do_GET(self):
                owner.requests.append(('GET',self.path,None,None))
                if self.path in owner.overrides:
                    status,body,kind=owner.overrides[self.path];self.reply(status,body,kind=kind);return
                if self.path.startswith('/.well-known/oauth-protected-resource'):self.reply(200,{'resource':owner.resource,'authorization_servers':[owner.issuer],'scopes_supported':['read','extra']});return
                self.reply(200,owner.metadata())
            def do_DELETE(self):owner.requests.append(('DELETE',self.path,None,self.headers.get('Authorization')));self.reply(200,{})
            def do_POST(self):
                raw=self.rfile.read(int(self.headers['Content-Length']))
                if self.path.endswith('/token'):
                    form={k:v[0] for k,v in parse_qs(raw.decode()).items()};owner.requests.append(('POST',self.path,form,self.headers.get('Authorization')))
                    if owner.token_error:self.reply(400,{'error':owner.token_error,'error_description':'private-response-description'});return
                    if form['grant_type']=='refresh_token':owner.refresh_count+=1;owner.current='b'*32
                    self.reply(200,{'access_token':owner.current,'token_type':'Bearer','refresh_token':'refresh-'+str(owner.refresh_count)+'-fictional','expires_in':120,'scope':'read admin' if owner.expansion else 'read'});return
                message=json.loads(raw);owner.requests.append(('POST',self.path,message,self.headers.get('Authorization')))
                if self.headers.get('Authorization')!='Bearer '+owner.current:self.reply(401,{});return
                if message['method']=='notifications/initialized':self.send_response(202);self.send_header('Content-Length','0');self.end_headers();return
                if message['method']=='initialize':result={'protocolVersion':'2025-11-25','capabilities':{'tools':{}},'serverInfo':{'name':'fictional','version':'1'}}
                elif message['method']=='tools/list':result={'tools':[{'name':'read','inputSchema':{'type':'object'}}]}
                else:result={'content':[{'type':'text','text':'Fictional result'}],'isError':False}
                self.reply(200,{'jsonrpc':'2.0','id':message['id'],'result':result},{'MCP-Session-Id':'fictional-session'})
        cert=Path(self.tmp.name)/'cert.pem';key=Path(self.tmp.name)/'key.pem'
        subprocess.run(['/usr/bin/openssl','req','-x509','-newkey','rsa:2048','-nodes','-keyout',str(key),'-out',str(cert),'-days','1','-subj','/CN=localhost','-addext','subjectAltName=DNS:localhost'],check=True,stdout=subprocess.DEVNULL,stderr=subprocess.DEVNULL);key.chmod(0o600);self.cert=cert
        self.server=ThreadingHTTPServer(('127.0.0.1',0),Handler);self.server.handle_error=lambda *args:None
        tls=ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER);tls.load_cert_chain(cert,key);self.server.socket=tls.wrap_socket(self.server.socket,server_side=True)
        self.root='https://localhost:'+str(self.server.server_port);self.issuer=self.root+'/tenant';self.resource=self.root+'/mcp'
        self.thread=threading.Thread(target=self.server.serve_forever,kwargs={'poll_interval':.01},daemon=True);self.thread.start();self.addCleanup(self.stop)
        self.client=self.new_client()
    def stop(self):self.release.set();self.server.shutdown();self.thread.join(3);self.server.server_close()
    def new_client(self,**kwargs):return UpstreamOAuthClient(self.resource,self.issuer,client_id='existing-client',ca_file=self.cert,clock=lambda:self.now,**kwargs)
    def deadline(self,seconds=5):return time.monotonic()+seconds
    def metadata(self):return {'issuer':self.issuer,'authorization_endpoint':self.issuer+'/authorize','token_endpoint':self.issuer+'/token','response_types_supported':['code'],'code_challenge_methods_supported':['S256'],'token_endpoint_auth_methods_supported':['none','client_secret_basic','client_secret_post'],'authorization_response_iss_parameter_supported':True}
    def authorize(self,client=None):
        client=client or self.client;client.discover(deadline=self.deadline());pending,url=client.begin('https://callback.invalid/return',['read']);query={k:v[0] for k,v in parse_qs(urlsplit(url).query).items()}
        self.assertEqual(query['resource'],self.resource);self.assertEqual(query['code_challenge'],challenge_verifier(pending.verifier));self.assertEqual(query['code_challenge_method'],'S256')
        tokens=client.complete(pending,{'state':pending.state,'iss':self.issuer,'code':'fictional-code'},deadline=self.deadline());return tokens,pending
    def error(self,code,fn):
        with self.assertRaises(PlatformError) as caught:fn()
        self.assertEqual(caught.exception.code,code);self.assertNotIn('private-response-description',str(caught.exception));return caught.exception
    def session(self,tokens):
        self.events=[]
        return UpstreamOAuthSession(self.client,tokens,credential_ref='secret://existing/upstream',record_attempt=lambda old:self.events.append('attempt'),record_success=lambda new:self.events.append('success'),record_failure=lambda state:self.events.append(state))
    def resolve(self,session,**kwargs):return session.resolve_for_gateway('secret://existing/upstream',self.resource,deadline=self.deadline(),allow_refresh=True,before_send=lambda:None,**kwargs)
    def test_resource_challenge_and_well_known_fallback(self):
        self.overrides['/.well-known/oauth-protected-resource/mcp']=(404,b'<html>missing</html>','text/html')
        value=discover_resource(self.resource,deadline=self.deadline(),ca_file=self.cert)
        self.assertEqual(value['authorization_servers'],[self.issuer]);self.assertEqual(len(self.requests),3)
        value=discover_resource(self.resource,deadline=self.deadline(),ca_file=self.cert,challenge_headers=['Basic realm="other", Bearer resource_metadata="'+self.root+'/.well-known/oauth-protected-resource", scope="different"'])
        self.assertEqual(value['scopes'],('different',));self.assertTrue(value['scope_from_challenge'])
    def test_issuer_oidc_path_fallback_and_metadata_types(self):
        for path in ('/.well-known/oauth-authorization-server/tenant','/.well-known/openid-configuration/tenant'):self.overrides[path]=(404,b'not found','text/plain')
        self.client.discover(deadline=self.deadline());self.assertEqual(self.requests[-1][1],'/tenant/.well-known/openid-configuration')
        self.overrides['/tenant/.well-known/openid-configuration']=(200,{**self.metadata(),'code_challenge_methods_supported':'S256'},'application/json')
        self.error('GATEWAY_OAUTH_METADATA',lambda:self.client.discover(deadline=self.deadline()))
    def test_pkce_code_one_use_and_resource_bound_refresh(self):
        tokens,pending=self.authorize();self.assertNotIn(tokens.access_token,repr(tokens));self.assertNotIn(pending.verifier,repr(pending))
        self.error('GATEWAY_OAUTH_STATE',lambda:self.client.complete(pending,{'state':pending.state,'iss':self.issuer,'code':'fictional-code'},deadline=self.deadline()))
        renewed=self.client.refresh(tokens,deadline=self.deadline());self.assertEqual(renewed.access_token,'b'*32);self.assertEqual(self.requests[-1][2]['resource'],self.resource)
        self.error('GATEWAY_OAUTH_REAUTH_REQUIRED',lambda:self.client.refresh(tokens,deadline=self.deadline()))
    def test_wrong_state_issuer_and_expired_callback_do_not_send_code(self):
        self.client.discover(deadline=self.deadline());pending,_=self.client.begin('http://127.0.0.1:4000/cb',['read']);before=len(self.requests)
        for reply,code in [({'state':'wrong','iss':self.issuer},'GATEWAY_OAUTH_STATE'),({'state':pending.state,'iss':'https://wrong.invalid'},'GATEWAY_OAUTH_ISSUER')]:self.error(code,lambda:self.client.complete(pending,reply,deadline=self.deadline()))
        self.now+=301;self.error('GATEWAY_OAUTH_STATE',lambda:self.client.complete(pending,{'state':pending.state,'iss':self.issuer},deadline=self.deadline()));self.assertEqual(len(self.requests),before)
    def test_unapproved_token_destination_and_duplicate_challenge_are_rejected(self):
        self.overrides['/.well-known/oauth-authorization-server/tenant']=(200,{**self.metadata(),'token_endpoint':'https://unapproved.invalid/token'},'application/json')
        self.error('GATEWAY_OAUTH_DESTINATION',lambda:self.client.discover(deadline=self.deadline()))
        self.error('GATEWAY_OAUTH_CHALLENGE',lambda:parse_challenge(['Bearer scope="read", scope="write"']))
        before=len(self.requests);self.error('GATEWAY_OAUTH_DESTINATION',lambda:discover_resource(self.resource,deadline=self.deadline(),ca_file=self.cert,challenge_headers=['Bearer resource_metadata="https://unapproved.invalid/meta"']));self.assertEqual(len(self.requests),before)
    def test_managed_token_refresh_then_actual_mcp_tls_call(self):
        tokens,_=self.authorize();session=self.session(tokens);self.now+=121
        config={'name':'Existing upstream','endpoint':self.resource,'transport':'streamable-http','auth':'bearer','credential_ref':'secret://existing/upstream','verification_tool':'read'}
        client=MCPUpstreamClient(config,resolve_secret=session,ca_file=self.cert,timeout=5)
        client.discover();result=client.call('read',{});client.close();self.assertEqual(result['content'][0]['text'],'Fictional result');self.assertEqual(self.events,['attempt','success']);self.assertEqual(self.refresh_count,1)
        self.assertTrue(all(row[3]=='Bearer '+self.current for row in self.requests if row[1]=='/mcp'))
    def test_cleanup_does_not_refresh_expired_tokens(self):
        tokens,_=self.authorize();session=self.session(tokens);config={'name':'Existing','endpoint':self.resource,'transport':'streamable-http','auth':'bearer','credential_ref':'secret://existing/upstream','verification_tool':'read'}
        client=MCPUpstreamClient(config,resolve_secret=session,ca_file=self.cert);client.discover();self.now+=121;cleanup=client.close();self.assertEqual(cleanup,{'outcome':'blocked','attempted':False});self.assertEqual(self.refresh_count,0)
    def test_uncertain_rotating_refresh_never_replays(self):
        tokens,_=self.authorize();session=self.session(tokens);self.now+=121;self.slow=True
        self.error('GATEWAY_DEADLINE',lambda:session.resolve_for_gateway('secret://existing/upstream',self.resource,deadline=self.deadline(.8),allow_refresh=True,before_send=lambda:None))
        before=len(self.requests);self.error('GATEWAY_OAUTH_REAUTH_REQUIRED',lambda:self.resolve(session));self.assertEqual(len(self.requests),before);self.assertEqual(session.state,'uncertain');self.assertEqual(self.events,['attempt','uncertain'])
    def test_invalid_grant_and_expanded_scopes_require_reauthorization(self):
        tokens,_=self.authorize();session=self.session(tokens);self.now+=121;self.token_error='invalid_grant'
        self.error('GATEWAY_OAUTH_INVALID_GRANT',lambda:self.resolve(session));self.assertEqual(session.state,'reauth_required');self.assertEqual(self.events,['attempt','reauth_required'])
        self.token_error=None;tokens,_=self.authorize();self.expansion=True;self.error('GATEWAY_OAUTH_SCOPE',lambda:self.client.refresh(tokens,deadline=self.deadline()))
    def test_foreign_grant_resource_reference_and_pre_send_denial(self):
        tokens,_=self.authorize();other=self.new_client(client_auth='client_secret_post',resolve_client_secret=lambda:'fictional-client-secret');other.discover(deadline=self.deadline())
        self.error('GATEWAY_OAUTH_REAUTH_REQUIRED',lambda:other.refresh(tokens,deadline=self.deadline()))
        session=self.session(tokens);self.error('GATEWAY_OAUTH_BINDING',lambda:session.resolve_for_gateway('secret://other',self.resource,deadline=self.deadline(),allow_refresh=True,before_send=lambda:None))
        self.now+=121
        def deny():raise PlatformError('GATEWAY_FORBIDDEN','Denied synthetic guard')
        before=len(self.requests);self.error('GATEWAY_FORBIDDEN',lambda:session.resolve_for_gateway('secret://existing/upstream',self.resource,deadline=self.deadline(),allow_refresh=True,before_send=deny));self.assertEqual(len(self.requests),before);self.assertEqual(session.state,'ready')
    def test_confidential_basic_client_and_tls_validation(self):
        client=self.new_client(client_auth='client_secret_basic',resolve_client_secret=lambda:'fictional-client-secret');self.authorize(client);self.assertTrue(self.requests[-1][3].startswith('Basic '));self.assertNotIn('client_secret',self.requests[-1][2])
        untrusted=UpstreamOAuthClient(self.resource,self.issuer,client_id='existing-client');self.error('GATEWAY_OAUTH_TRANSPORT',lambda:untrusted.discover(deadline=self.deadline()))

    def test_gateway_refresh_worker_inherits_original_execution_descriptor(self):
        import os,fcntl
        from unittest.mock import patch
        tokens,_=self.authorize();session=self.session(tokens);self.now+=121
        fd=os.open(Path(self.tmp.name)/'execution.guard',os.O_CREAT|os.O_EXCL|os.O_RDWR,0o600);fcntl.flock(fd,fcntl.LOCK_EX)
        try:
            config={'name':'Existing','endpoint':self.resource,'transport':'streamable-http','auth':'bearer','credential_ref':'secret://existing/upstream','verification_tool':'read'}
            client=MCPUpstreamClient(config,resolve_secret=session,ca_file=self.cert,execution_fd=fd)
            with patch('seraph_platform.upstream_oauth._oauth_worker',require_execution_fd):client.discover()
            client.close();self.assertEqual(self.refresh_count,1)
        finally:os.close(fd)
    def test_concurrent_resolution_performs_one_rotating_refresh(self):
        from concurrent.futures import ThreadPoolExecutor
        tokens,_=self.authorize();session=self.session(tokens);self.now+=121
        with ThreadPoolExecutor(max_workers=2) as pool:result=list(pool.map(lambda _:self.resolve(session),range(2)))
        self.assertEqual(result,['b'*32,'b'*32]);self.assertEqual(self.refresh_count,1);self.assertEqual(self.events,['attempt','success'])
    def test_persistence_failures_do_not_send_or_replay_credentials(self):
        tokens,_=self.authorize();session=self.session(tokens);self.now+=121
        def broken(*args):raise ValueError('private-callback-marker')
        session.attempt=broken;before=len(self.requests)
        self.error('GATEWAY_OAUTH_PERSISTENCE',lambda:self.resolve(session));self.assertEqual(len(self.requests),before);self.assertEqual(session.state,'uncertain')
        session=self.session(tokens);session.success=broken
        self.error('GATEWAY_OAUTH_PERSISTENCE',lambda:self.resolve(session));self.assertEqual(session.state,'uncertain')
        before=len(self.requests);self.error('GATEWAY_OAUTH_REAUTH_REQUIRED',lambda:self.resolve(session));self.assertEqual(len(self.requests),before)
    def test_resource_mismatch_duplicate_json_and_unsafe_metadata_never_sends_secret(self):
        self.overrides['/.well-known/oauth-protected-resource/mcp']=(200,{'resource':self.root+'/wrong','authorization_servers':[self.issuer]},'application/json')
        self.error('GATEWAY_OAUTH_RESOURCE',lambda:discover_resource(self.resource,deadline=self.deadline(),ca_file=self.cert))
        self.overrides['/.well-known/oauth-authorization-server/tenant']=(200,b'{"issuer":"a","issuer":"b"}','application/json')
        self.error('GATEWAY_OAUTH_RESPONSE',lambda:self.client.discover(deadline=self.deadline()))
        for value in ('http://example.invalid/mcp','https://user:secret@example.invalid/mcp','https://example.invalid/mcp?access_token=private','https://example.invalid/../secret'):
            self.error('GATEWAY_OAUTH_METADATA',lambda:UpstreamOAuthClient(value,self.issuer,client_id='existing'))

    def test_resource_probe_uses_supplied_bearer_metadata_and_scopes(self):
        original=self.server.RequestHandlerClass.do_GET
        owner=self
        def get(handler):
            if handler.path=='/mcp':
                owner.requests.append(('GET','/mcp',None,None));handler.send_response(401);handler.send_header('WWW-Authenticate','Bearer resource_metadata="'+owner.root+'/.well-known/oauth-protected-resource", scope="different"');handler.send_header('Content-Length','0');handler.end_headers();return
            original(handler)
        self.server.RequestHandlerClass.do_GET=get
        value=discover_resource(self.resource,deadline=self.deadline(),ca_file=self.cert)
        self.assertEqual(value['scopes'],('different',));self.assertEqual([v[1] for v in self.requests],['/mcp','/.well-known/oauth-protected-resource'])

    def test_mcp_auth_rejection_invalidates_cache_without_refresh_or_business_retry(self):
        tokens,_=self.authorize();session=self.session(tokens)
        config={'name':'Existing','endpoint':self.resource,'transport':'streamable-http','auth':'bearer','credential_ref':'secret://existing/upstream','verification_tool':'read'}
        client=MCPUpstreamClient(config,resolve_secret=session,ca_file=self.cert);client.discover();self.current='c'*32;before=len(self.requests)
        self.error('GATEWAY_AUTHENTICATION',lambda:client.call('read',{}));self.assertEqual(len(self.requests),before+1);self.assertEqual(self.refresh_count,0);self.assertEqual(session.state,'reauth_required')
        before=len(self.requests);self.error('GATEWAY_OAUTH_REAUTH_REQUIRED',lambda:client.call('read',{}));self.assertEqual(len(self.requests),before);client.close()
    def test_old_access_rejection_does_not_invalidate_a_new_rotated_token(self):
        tokens,_=self.authorize();session=self.session(tokens);self.now+=121;self.resolve(session)
        session.reject_for_gateway('secret://existing/upstream',self.resource,tokens.access_token);self.assertEqual(session.state,'ready')
    def test_failed_metadata_recheck_cannot_reuse_old_authorization_context(self):
        tokens,_=self.authorize();session=self.session(tokens)
        self.overrides['/.well-known/oauth-authorization-server/tenant']=(200,{**self.metadata(),'issuer':'https://foreign.invalid'},'application/json')
        self.error('GATEWAY_OAUTH_METADATA',lambda:self.client.discover(deadline=self.deadline()))
        self.error('GATEWAY_OAUTH_REAUTH_REQUIRED',lambda:self.resolve(session))

    def test_wrong_resource_token_forwarding_is_blocked_before_mcp_wire(self):
        tokens,_=self.authorize();session=self.session(tokens);before=len(self.requests)
        config={'name':'Other path','endpoint':self.root+'/other','transport':'streamable-http','auth':'bearer','credential_ref':'secret://existing/upstream','verification_tool':'read'}
        client=MCPUpstreamClient(config,resolve_secret=session,ca_file=self.cert)
        self.error('GATEWAY_OAUTH_BINDING',client.discover);self.assertEqual(len(self.requests),before)
        other=UpstreamOAuthClient(self.root+'/other',self.issuer,client_id='existing-client',ca_file=self.cert);other.discover(deadline=self.deadline())
        before=len(self.requests);self.error('GATEWAY_OAUTH_REAUTH_REQUIRED',lambda:other.refresh(tokens,deadline=self.deadline()));self.assertEqual(len(self.requests),before)
    def test_discovery_budget_is_shared_across_fallbacks(self):
        original=self.server.RequestHandlerClass.do_GET;owner=self
        for path in ('/.well-known/oauth-authorization-server/tenant','/.well-known/openid-configuration/tenant'):self.overrides[path]=(404,b'not found','text/plain')
        def slow(handler):owner.release.wait(.3);original(handler)
        self.server.RequestHandlerClass.do_GET=slow;start=time.monotonic()
        self.error('GATEWAY_DEADLINE',lambda:self.client.discover(deadline=self.deadline(.6)));self.assertLess(time.monotonic()-start,2)
    def test_redirect_and_oversized_metadata_never_follow_or_leak(self):
        path='/.well-known/oauth-authorization-server/tenant';self.overrides[path]=(307,b'private-response-description','text/html')
        self.error('GATEWAY_OAUTH_RESPONSE',lambda:self.client.discover(deadline=self.deadline()));self.assertEqual(len(self.requests),1)
        self.overrides[path]=(200,{**self.metadata(),'padding':'x'*70000},'application/json')
        self.error('GATEWAY_OAUTH_RESPONSE',lambda:self.client.discover(deadline=self.deadline()))

if __name__=='__main__':unittest.main()
