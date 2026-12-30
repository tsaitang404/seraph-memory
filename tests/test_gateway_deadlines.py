from test_schema_fixture import without_forgetting_schema
"""Actual local TLS slow headers/JSON/SSE, subprocess admission and independent DELETE receipts."""
import fcntl,json,multiprocessing,os,socket,socketserver,struct,threading,time,unittest
from unittest.mock import patch
import test_gateway as fixtures
import test_gateway_routing as routing_fixtures
from seraph_platform import PlatformError
from seraph_platform.gateway_transport import MCPUpstreamClient
from seraph_platform import gateway_wire


def blocked_dns(channel,parent_pid,guard_fd):
    socket.getaddrinfo=lambda *args,**kwargs:threading.Event().wait(30)
    gateway_wire._exchange_child(channel,parent_pid,guard_fd)

def partial_frame(channel,parent_pid,guard_fd):
    gateway_wire._secure_child(parent_pid);channel.send_bytes(b'{"event":"ready"}');channel.recv_bytes(524288);os.write(channel.fileno(),struct.pack('!i',100)+b'{');threading.Event().wait(30)

class SparseDescriptorTests(unittest.TestCase):
    def high_socket(self):
        low,peer=socket.socketpair()
        try:fd=fcntl.fcntl(low.fileno(),fcntl.F_DUPFD,2048)
        finally:low.close()
        channel=socket.socket(fileno=fd)
        self.addCleanup(peer.close);self.addCleanup(channel.close)
        channel.setblocking(False)
        self.assertGreaterEqual(channel.fileno(),2048)
        return channel,peer

    def test_high_descriptor_reads_complete_frame_and_detects_eof(self):
        channel,peer=self.high_socket()
        body=b'{"event":"ready"}'
        peer.sendall(struct.pack('!i',len(body))+body)
        self.assertEqual(gateway_wire._read(channel,time.monotonic()+1),{'event':'ready'})
        peer.sendall(struct.pack('!i',20)+b'{');peer.close()
        with self.assertRaises(PlatformError) as error:
            gateway_wire._read(channel,time.monotonic()+1)
        self.assertEqual(error.exception.code,'GATEWAY_TRANSPORT_ERROR')

    def test_high_descriptor_partial_frame_obeys_absolute_deadline(self):
        channel,peer=self.high_socket()
        peer.sendall(struct.pack('!i',20)+b'{')
        started=time.monotonic()
        with self.assertRaises(PlatformError) as error:
            gateway_wire._read(channel,started+.08)
        self.assertEqual(error.exception.code,'GATEWAY_DEADLINE')
        self.assertLess(time.monotonic()-started,.8)

    def test_high_descriptor_writes_complete_frame(self):
        channel,peer=self.high_socket()
        gateway_wire._write(channel,{'event':'ready'},time.monotonic()+1)
        data=peer.recv(4096)
        size=struct.unpack('!i',data[:4])[0]
        self.assertEqual(json.loads(data[4:]),{'event':'ready'})
        self.assertEqual(size,len(data)-4)

    def test_high_descriptor_write_timeout_when_peer_does_not_read(self):
        channel,peer=self.high_socket()
        while True:
            try:channel.send(b'x'*65536)
            except BlockingIOError:break
        started=time.monotonic()
        with self.assertRaises(PlatformError) as error:
            gateway_wire._write(channel,{'event':'ready'},started+.08)
        self.assertEqual(error.exception.code,'GATEWAY_DEADLINE')
        self.assertLess(time.monotonic()-started,.8)

class DeadlineTests(unittest.TestCase):
    def setUp(self):
        self.f=fixtures.GatewayTests();self.addCleanup(self.f.doCleanups);self.f.setUp();self.f.f.remote.server.handle_error=lambda *args:None;self.release=threading.Event();self.addCleanup(self.release.set)
    def client(self,timeout=1,cleanup_timeout=.5):return MCPUpstreamClient(self.f.config,resolve_secret=lambda ref:self.f.f.remote.token,ca_file=self.f.f.cert,timeout=timeout,cleanup_timeout=cleanup_timeout)
    def error(self,fn,code):
        started=time.monotonic()
        with self.assertRaises(PlatformError) as e:fn()
        self.assertEqual(e.exception.code,code);self.assertLess(time.monotonic()-started,2.5)
    def slow(self,kind):
        def respond(handler,message):
            if kind!='headers' and message['method']!='tools/list':return False
            try:
                if kind=='headers':handler.wfile.write(b'HTTP/1.1 200 OK\r\n');parts=[bytes([v]) for v in b'X-Slow: abcdefghijklmnopqrstuvwxyz\r\n\r\n']
                elif kind=='sse':handler.send_response(200);handler.send_header('Content-Type','text/event-stream');handler.end_headers();parts=[b': keepalive\n\n']*80
                else:
                    data=json.dumps({'jsonrpc':'2.0','id':message['id'],'result':{'tools':[]}}).encode();handler.send_response(200);handler.send_header('Content-Type','application/json');handler.send_header('Content-Length',str(len(data)));handler.end_headers();parts=[bytes([v]) for v in data]
                for part in parts:
                    if self.release.is_set():break
                    handler.wfile.write(part);handler.wfile.flush();time.sleep(.04)
            except OSError:pass
            return True
        self.f.before_http=respond
    def test_sse_keepalives_do_not_extend_the_total_deadline(self):
        self.slow('sse');client=self.client();self.error(client.discover,'GATEWAY_DEADLINE');self.assertEqual(client.close()['outcome'],'closed');self.assertEqual(len(self.f.deletes),1)
    def test_json_byte_dribble_does_not_extend_the_total_deadline(self):
        self.slow('json');client=self.client();self.error(client.discover,'GATEWAY_DEADLINE');client.close();self.assertEqual(sum(r['method']=='tools/list' for r in self.f.requests),1)
    def test_slow_http_headers_are_bounded_even_before_a_session_is_available(self):
        self.slow('headers');client=self.client();self.error(client.discover,'GATEWAY_DEADLINE');self.assertEqual(client.close()['outcome'],'not_required');self.assertEqual(len(self.f.requests),1)
    def test_pagination_shares_one_budget_instead_of_resetting_per_request(self):
        def slow(handler,message):
            if message['method']=='tools/list':time.sleep(.45)
            return False
        self.f.before_http=slow;client=self.client();self.error(client.discover,'GATEWAY_DEADLINE');client.close();self.assertLessEqual(sum(r['method']=='tools/list' for r in self.f.requests),2)
    def test_dns_and_partial_ipc_frames_cannot_block_parent_beyond_deadline(self):
        for worker in (blocked_dns,partial_frame):
            with self.subTest(worker=worker.__name__),patch.object(gateway_wire,'_exchange_child',worker):
                client=self.client(timeout=.5);self.error(client.discover,'GATEWAY_DEADLINE');self.assertEqual(client.close()['outcome'],'not_required')
        self.assertEqual(self.f.requests,[])
    def test_stalled_tls_handshake_is_terminated_without_an_http_retry(self):
        release=self.release
        class Handler(socketserver.BaseRequestHandler):
            def handle(self):self.request.recv(64);release.wait(3)
        class Server(socketserver.ThreadingTCPServer):allow_reuse_address=True;daemon_threads=True
        server=Server(('127.0.0.1',0),Handler);thread=threading.Thread(target=server.serve_forever,kwargs={'poll_interval':.01},daemon=True);thread.start()
        try:
            client=MCPUpstreamClient({**self.f.config,'endpoint':f'https://127.0.0.1:{server.server_address[1]}/mcp'},resolve_secret=lambda ref:self.f.f.remote.token,ca_file=self.f.f.cert,timeout=.5,cleanup_timeout=.2);self.error(client.discover,'GATEWAY_DEADLINE');self.assertEqual(client.close()['outcome'],'not_required')
        finally:release.set();server.shutdown();thread.join();server.server_close()
    def test_success_and_unsupported_or_expired_delete_are_independent_and_idempotent(self):
        for status,state in ((204,'closed'),(405,'not_supported'),(404,'expired'),(401,'failed')):
            self.f.delete_status=status;client=self.client(timeout=3);client.discover();result=client.call('echo',{'text':'synthetic'});self.assertFalse(result['isError']);before=len(self.f.deletes);r=client.close();self.assertEqual(r['outcome'],state);self.assertTrue(r['attempted']);self.assertEqual(client.close(),r);self.assertEqual(len(self.f.deletes),before+1);self.assertTrue(self.f.deletes[-1]['auth_ok']);self.assertTrue(self.f.deletes[-1]['session_ok']);self.assertEqual(self.f.deletes[-1]['version'],'2025-11-25')
    def test_cleanup_timeout_does_not_reclassify_a_received_business_result(self):
        def delayed(handler):self.release.wait(2);handler.send_response(204);handler.send_header('Content-Length','0');handler.end_headers()
        self.f.delete_hook=delayed;client=self.client(timeout=3,cleanup_timeout=.2);client.discover();result=client.call('echo',{});self.assertFalse(result['isError']);started=time.monotonic();self.assertEqual(client.close()['outcome'],'deadline');self.assertLess(time.monotonic()-started,1.5)
    def test_authority_withdrawal_blocks_cleanup_without_using_a_stale_credential(self):
        allowed=[True]
        def guard():
            if not allowed[0]:raise PlatformError('GATEWAY_ROUTE_UNAVAILABLE','withdrawn')
        client=MCPUpstreamClient(self.f.config,resolve_secret=lambda ref:self.f.f.remote.token,ca_file=self.f.f.cert,before_request=guard,timeout=3,cleanup_timeout=.2);client.discover();allowed[0]=False;self.assertEqual(client.close(),{'outcome':'blocked','attempted':False});self.assertEqual(self.f.deletes,[])
    def test_expired_session_never_replays_the_business_call_or_tries_delete_again(self):
        client=self.client(timeout=3);client.discover();self.f.auth_status=404;before=len(self.f.requests);self.error(lambda:client.call('echo',{}),'GATEWAY_SESSION_EXPIRED');self.assertEqual(len(self.f.requests),before+1);self.assertEqual(client.close(),{'outcome':'expired','attempted':False});self.assertEqual(self.f.deletes,[])
    def test_no_workers_remain_after_budget_failure_and_no_secrets_enter_error_text(self):
        before={p.pid for p in multiprocessing.active_children()};self.slow('sse');client=self.client(timeout=.6);self.error(client.discover,'GATEWAY_DEADLINE');client.close();self.assertEqual({p.pid for p in multiprocessing.active_children()},before);self.assertNotIn(self.f.f.remote.token,'\n'.join(self.f.store.db.iterdump()))

class RoutedDeadlineTests(unittest.TestCase):
    def setUp(self):
        self.f=routing_fixtures.RoutingTests();self.addCleanup(self.f.doCleanups);self.f.setUp();self.f.f.f.remote.server.handle_error=lambda *args:None;self.release=threading.Event();self.addCleanup(self.release.set);self.f.policy('inspect','write')
    def test_after_issue_timeout_is_unknown_and_does_not_replay_or_consume_another_approval(self):
        original=self.f.f.on_call
        received=threading.Event()
        def delayed(params):
            result=original(params)
            received.set()  # The synthetic upstream confirms this write before stalling its reply.
            self.release.wait(8)
            return result
        self.f.f.on_call=delayed
        self.f.http.service.gateway_router._factory=lambda config,**kwargs:MCPUpstreamClient(
            config,resolve_secret=lambda ref:self.f.f.f.remote.token,ca_file=self.f.f.f.cert,
            timeout=3,cleanup_timeout=1,**kwargs)
        approval=self.f.approve({},'deadline-write')
        self.f.assert_error(self.f.routed(self.f.write_name,{},'deadline-write',approval),'GATEWAY_DEADLINE')
        self.release.set()
        self.assertTrue(received.is_set(),'The synthetic upstream must receive the write before the timeout')
        self.assertEqual(self.f.remote_writes,1)
        call=self.f.routing.lookup(self.f.agent,self.f.scope,call_operation_id='deadline-write')
        self.assertEqual(call['result']['outcome'],'unknown')
        self.assertEqual(call['session_cleanup']['outcome'],'closed')
        before=len(self.f.f.requests)
        self.f.assert_error(self.f.routed(self.f.write_name,{},'deadline-write',approval),'GATEWAY_CALL_UNCERTAIN')
        self.assertEqual(len(self.f.f.requests),before)
    def test_before_issue_timeout_is_not_sent_with_a_separate_cleanup_receipt(self):
        def slow(handler,message):
            if message['method']=='tools/list':time.sleep(.6)
            return False
        self.f.f.before_http=slow;self.f.http.service.gateway_router._factory=lambda config,**kwargs:MCPUpstreamClient(config,resolve_secret=lambda ref:self.f.f.f.remote.token,ca_file=self.f.f.f.cert,timeout=.8,cleanup_timeout=.5,**kwargs)
        approval=self.f.approve({},'deadline-discovery');self.f.assert_error(self.f.routed(self.f.write_name,{},'deadline-discovery',approval),'GATEWAY_DEADLINE');call=self.f.routing.lookup(self.f.agent,self.f.scope,call_operation_id='deadline-discovery');self.assertEqual(call['result']['outcome'],'not_sent');self.assertEqual(self.f.remote_writes,0);self.assertFalse(self.f.routing.approval_get(self.f.agent,self.f.scope,approval_id=approval)['used']);self.assertIsNotNone(call['session_cleanup'])
    def test_real_service_entrypoint_uses_default_spawn_transport_and_current_package_modules(self):
        import hashlib,http.client,subprocess,sys
        from pathlib import Path
        import seraph_platform
        values={**self.f.f.config,'auth':'none','credential_ref':''}
        self.f.f.api.configure(self.f.owner,self.f.scope,upstream_id='synthetic',values=values,expected_revision=1,reason='Synthetic service entrypoint without secret files',operation_id=self.f.op())
        self.f.f.api.discover(self.f.owner,self.f.scope,upstream_id='synthetic',expected_revision=2,reason='Synthetic current catalog',operation_id=self.f.op());self.assertEqual(self.f.f.process()['state'],'succeeded');self.f.policy('inspect','write');approval=self.f.approve({},'real-cli')
        path=self.f.store.path.parent/'cli-credential-digests.json';fd=os.open(path,os.O_WRONLY|os.O_CREAT|os.O_EXCL,0o600)
        with os.fdopen(fd,'w') as output:json.dump({'credentials':[{'sha256':hashlib.sha256(self.f.http.token.encode()).hexdigest(),'principal_id':self.f.agent.principal_id,'scope_ids':[self.f.scope],'expires_at':time.time()+600}]},output)
        with socket.socket() as listener:listener.bind(('127.0.0.1',0));port=listener.getsockname()[1]
        entry='import sys,runpy;sys.path.insert(0,sys.argv.pop(1));runpy.run_module("seraph_platform.service",run_name="__main__",alter_sys=True)'
        env={**os.environ,'SSL_CERT_FILE':str(self.f.f.f.cert)};process=subprocess.Popen([sys.executable,'-I','-B','-c',entry,str(Path(seraph_platform.__file__).parent.parent),'--database',str(self.f.store.path),'--credentials',str(path),'--port',str(port),'--enable-gateway-routing','--gateway-timeout','4','--gateway-cleanup-timeout','1'],stdout=subprocess.DEVNULL,stderr=subprocess.PIPE,env=env)
        try:
            deadline=time.monotonic()+5
            while True:
                self.assertIsNone(process.poll(),'Synthetic CLI exited before admission')
                try:
                    with socket.create_connection(('127.0.0.1',port),timeout=.1):break
                except OSError:
                    if time.monotonic()>deadline:raise
                    time.sleep(.02)
            connection=http.client.HTTPConnection('127.0.0.1',port,timeout=8);body={'jsonrpc':'2.0','id':'cli-write','method':'tools/call','params':{'name':self.f.write_name,'arguments':{'scope_id':self.f.scope,'arguments':{},'operation_id':'real-cli','approval_id':approval}}}
            connection.request('POST','/mcp',json.dumps(body),{'Authorization':'Bearer '+self.f.http.token,'Content-Type':'application/json','Accept':'application/json, text/event-stream','MCP-Protocol-Version':'2025-11-25'});response=connection.getresponse();result=json.loads(response.read());connection.close();self.assertEqual(response.status,200);self.assertFalse(result['result']['isError']);self.assertEqual(self.f.remote_writes,1);call=self.f.routing.lookup(self.f.agent,self.f.scope,call_operation_id='real-cli');self.assertEqual(call['session_cleanup']['outcome'],'closed')
        finally:
            process.terminate()
            try:process.communicate(timeout=5)
            except subprocess.TimeoutExpired:process.kill();process.communicate(timeout=5)
        self.assertEqual(process.returncode,0)
    def test_schema40_upgrade_does_not_invent_cleanup_confirmation(self):
        import sqlite3
        from seraph_platform import PlatformStore
        from seraph_platform.gateway_routing import GatewayRouting
        approval=self.f.approve({},'before-upgrade');self.assertFalse(self.f.routed(self.f.write_name,{},'before-upgrade',approval)['result']['isError']);call=self.f.routing.lookup(self.f.agent,self.f.scope,call_operation_id='before-upgrade');before=len(self.f.f.deletes)
        path=self.f.store.path.parent/'schema40.db';db=sqlite3.connect(path);self.f.store.db.backup(db);db.execute('DROP TABLE gateway_authorization_bindings');db.execute('DROP TABLE gateway_session_cleanups');without_forgetting_schema(db);db.execute("DELETE FROM platform_meta WHERE key='migration_43_digest'");db.execute("DELETE FROM platform_meta WHERE key='migration_42_digest'");db.execute("DELETE FROM platform_meta WHERE key='migration_41_digest'");db.execute("UPDATE platform_meta SET value='40' WHERE key='schema_version'");db.commit();db.close();store=PlatformStore(path)
        try:
            result=GatewayRouting(store).call_status(self.f.agent,self.f.scope,call_id=call['id']);self.assertEqual(result['result']['outcome'],'success');self.assertIsNone(result['session_cleanup']);self.assertEqual(len(self.f.f.deletes),before);self.assertEqual(store.db.execute('PRAGMA foreign_key_check').fetchall(),[])
        finally:store.close()
    def test_cleanup_failure_preserves_known_execution_and_is_visible_after_reopen(self):
        self.f.f.delete_status=405;approval=self.f.approve({},'clean-write');self.assertFalse(self.f.routed(self.f.write_name,{},'clean-write',approval)['result']['isError']);c=self.f.routing.lookup(self.f.agent,self.f.scope,call_operation_id='clean-write');self.assertEqual(c['result']['outcome'],'success');self.assertEqual(c['session_cleanup']['outcome'],'not_supported');self.assertEqual(self.f.remote_writes,1)
        import sqlite3
        with self.assertRaises(sqlite3.IntegrityError):self.f.store.db.execute('DELETE FROM gateway_session_cleanups')
        self.assertNotIn('fictional-session','\n'.join(self.f.store.db.iterdump()))
        from seraph_platform import PlatformStore
        from seraph_platform.gateway_routing import GatewayRouting
        store=PlatformStore(self.f.store.path)
        try:self.assertEqual(GatewayRouting(store).call_status(self.f.agent,self.f.scope,call_id=c['id'])['session_cleanup']['outcome'],'not_supported');self.assertEqual(store.db.execute('PRAGMA foreign_key_check').fetchall(),[])
        finally:store.close()

if __name__=='__main__':unittest.main()
