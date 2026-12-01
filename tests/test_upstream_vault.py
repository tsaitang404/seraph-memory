"""Private disk vault, real TLS refresh and exact-lock process crash recovery."""
import hashlib,json,multiprocessing,os,sqlite3,threading,time,unittest
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from unittest.mock import patch
from seraph_platform import PlatformStore,Session,PlatformError
from seraph_platform.upstream_vault import UpstreamVault
from seraph_platform.upstream_oauth import UpstreamOAuthClient
from seraph_platform.gateway_transport import MCPUpstreamClient
import test_upstream_oauth as tls_fixtures

def process_resolve(path,platform_path,owner,resource,issuer,cert,now,channel,barrier=None,crash=None):
    platform=PlatformStore(Path(platform_path));vault=UpstreamVault(Path(path),platform,owner_principal_id=owner,clock=lambda:now)
    client=UpstreamOAuthClient(resource,issuer,client_id='existing-client',ca_file=cert,clock=lambda:now);client.discover(deadline=time.monotonic()+5)
    if barrier is not None:barrier.wait(5)
    if crash=='before_send':
        import seraph_platform.gateway_wire as wire
        original=wire._write
        def die(channel,payload,deadline):
            if payload.get('method')=='POST' and 'grant_type=refresh_token' in payload.get('data',''):os._exit(23)
            return original(channel,payload,deadline)
        wire._write=die
    if crash=='after_response':vault._check_tokens=lambda *args:os._exit(24)
    try:
        value=vault.resolver(client,'secret://existing/upstream').resolve_for_gateway('secret://existing/upstream',resource,deadline=time.monotonic()+10,allow_refresh=True,before_send=lambda:None)
        channel.send(('ok',hashlib.sha256(value.encode()).hexdigest()))
    except PlatformError as error:channel.send(('error',error.code))
    finally:vault.close();platform.close();channel.close()

def require_two_guards(channel,parent_pid,guard_fd,*,expected=None):
    from seraph_platform.upstream_oauth import _oauth_worker
    from seraph_platform.gateway_wire import _secure_child,_encode,_close_guards
    if not isinstance(guard_fd,tuple) or len(guard_fd)!=2:
        _secure_child(parent_pid);channel.send_bytes(_encode({'event':'ready'}));channel.recv_bytes(524288);channel.send_bytes(_encode({'event':'error','code':'GATEWAY_OAUTH_MISSING_GUARDS'}));_close_guards(guard_fd);channel.close();return
    import fcntl
    actual={(os.fstat(fd).st_dev,os.fstat(fd).st_ino) for fd in guard_fd}
    if expected is not None and actual!=set(expected):raise RuntimeError('Wrong inherited guard identities')
    for fd in guard_fd:fcntl.flock(fd,fcntl.LOCK_EX|fcntl.LOCK_NB)
    _oauth_worker(channel,parent_pid,guard_fd)

def process_authorize_crash(path,platform_path,owner,resource,issuer,cert,now,pending_id,reply):
    platform=PlatformStore(Path(platform_path));vault=UpstreamVault(Path(path),platform,owner_principal_id=owner,clock=lambda:now)
    client=UpstreamOAuthClient(resource,issuer,client_id='existing-client',ca_file=cert,clock=lambda:now);client.discover(deadline=time.monotonic()+5)
    import seraph_platform.gateway_wire as wire
    original=wire._write
    def die(channel,payload,deadline):
        if payload.get('method')=='POST' and 'grant_type=authorization_code' in payload.get('data',''):os._exit(25)
        return original(channel,payload,deadline)
    wire._write=die
    vault.complete_authorization(Session(owner),pending_id,client,reply,deadline=time.monotonic()+5)

class VaultTests(unittest.TestCase):
    def setUp(self):
        self.f=tls_fixtures.UpstreamOAuthTests();self.f.setUp();self.addCleanup(self.f.doCleanups)
        self.platform=PlatformStore(Path(self.f.tmp.name)/'knowledge.db',clock=lambda:self.f.now);self.addCleanup(self.platform.close)
        self.owner=Session(self.platform.bootstrap('Fictional','Owner')['principal_id'])
        self.folder=Path(self.f.tmp.name)/'private-vault';self.folder.mkdir(mode=0o700);self.path=self.folder/'upstreams.db'
        self.vault=self.open();self.addCleanup(lambda:self.vault.close());self.reference='secret://existing/upstream';self.tokens,_=self.f.authorize()
        self.installed=self.vault.install(self.owner,self.reference,self.f.client,self.tokens,expected_revision=0)
    def open(self):return UpstreamVault(self.path,self.platform,owner_principal_id=self.owner.principal_id,clock=lambda:self.f.now)
    def resolve(self,vault=None,deadline=None):
        return (vault or self.vault).resolver(self.f.client,self.reference).resolve_for_gateway(self.reference,self.f.resource,deadline=deadline or time.monotonic()+5,allow_refresh=True,before_send=lambda:None)
    def error(self,code,fn):
        with self.assertRaises(PlatformError) as caught:fn()
        self.assertEqual(caught.exception.code,code)
    def test_reopen_preserves_tokens_and_status_never_exposes_values(self):
        self.vault.close();self.vault=self.open();self.assertEqual(self.resolve(),self.tokens.access_token)
        status=self.vault.status(self.owner,self.reference);self.assertNotIn(self.tokens.access_token,json.dumps(status));self.assertNotIn(self.tokens.refresh_token,json.dumps(status));self.assertEqual(status['state'],'ready');self.assertEqual(self.path.stat().st_mode&0o777,0o600)
        self.assertEqual(self.platform.db.execute("SELECT count(*) FROM sqlite_master WHERE name='upstream_credentials'").fetchone()[0],0)
    def test_refresh_is_durable_before_wire_and_reopens_new_generation(self):
        self.f.now+=121;self.assertEqual(self.resolve(),'b'*32);status=self.vault.status(self.owner,self.reference)
        self.assertEqual(status['revision'],3);self.assertEqual(status['attempts'][0]['state'],'succeeded')
        self.vault.close();self.vault=self.open();self.assertEqual(self.resolve(),'b'*32);self.assertEqual(self.f.refresh_count,1)
    def test_two_connections_refresh_once_without_holding_sql_transaction(self):
        self.f.now+=121;second=self.open()
        try:
            with ThreadPoolExecutor(max_workers=2) as pool:result=list(pool.map(lambda v:self.resolve(v),[self.vault,second]))
            self.assertEqual(result,['b'*32,'b'*32]);self.assertEqual(self.f.refresh_count,1)
        finally:second.close()
    def test_two_processes_refresh_once(self):
        self.f.now+=121;context=multiprocessing.get_context('spawn');barrier=context.Barrier(2);processes=[];channels=[]
        try:
            for _ in range(2):
                parent,child=context.Pipe(False);p=context.Process(target=process_resolve,args=(str(self.path),str(self.platform.path),self.owner.principal_id,self.f.resource,self.f.issuer,str(self.f.cert),self.f.now,child,barrier));p.start();child.close();processes.append(p);channels.append(parent)
            for channel in channels:self.assertTrue(channel.poll(15));self.assertEqual(channel.recv(),('ok',hashlib.sha256(b'b'*32).hexdigest()))
            for p in processes:p.join(5);self.assertEqual(p.exitcode,0)
            self.assertEqual(self.f.refresh_count,1)
        finally:
            for p in processes:
                if p.is_alive():p.kill()
                p.join();p.close()
            for channel in channels:channel.close()
    def test_uncertain_refresh_is_not_replayed_after_restart(self):
        self.f.now+=121;self.f.slow=True
        self.error('GATEWAY_DEADLINE',lambda:self.resolve(deadline=time.monotonic()+.8));self.f.release.set()
        self.vault.close();self.vault=self.open();before=len(self.f.requests)
        self.error('GATEWAY_OAUTH_REAUTH_REQUIRED',self.resolve);self.assertEqual(len(self.f.requests),before);self.assertEqual(self.vault.status(self.owner,self.reference)['state'],'uncertain')
    def test_commit_failure_after_rotation_never_returns_or_replays_new_token(self):
        self.f.now+=121
        self.vault.db.execute("CREATE TRIGGER synthetic_commit_failure BEFORE UPDATE ON upstream_credentials WHEN OLD.state='refreshing' AND NEW.state='ready' BEGIN SELECT RAISE(ABORT,'synthetic'); END")
        with self.assertRaises(sqlite3.IntegrityError):self.resolve()
        self.assertEqual(self.f.refresh_count,1);self.assertEqual(self.vault.status(self.owner,self.reference)['state'],'uncertain')
        before=len(self.f.requests);self.error('GATEWAY_OAUTH_REAUTH_REQUIRED',self.resolve);self.assertEqual(len(self.f.requests),before)
    def crash(self,kind):
        self.f.now+=121;context=multiprocessing.get_context('spawn');parent,child=context.Pipe(False)
        p=context.Process(target=process_resolve,args=(str(self.path),str(self.platform.path),self.owner.principal_id,self.f.resource,self.f.issuer,str(self.f.cert),self.f.now,child,None,kind));p.start();child.close()
        try:p.join(10);self.assertEqual(p.exitcode,23 if kind=='before_send' else 24)
        finally:
            if p.is_alive():p.kill();p.join()
            p.close();parent.close()
        self.assertEqual(self.vault.status(self.owner,self.reference)['state'],'refreshing')
        self.error('GATEWAY_OAUTH_RECOVERY_REQUIRED',self.resolve)
        until=time.monotonic()+3
        while True:
            try:return self.vault.recovery_preview(self.owner,self.reference)
            except PlatformError as error:
                if error.code!='GATEWAY_EXECUTOR_ACTIVE' or time.monotonic()>until:raise
                time.sleep(.01)
    def test_crash_after_marker_before_payload_stays_unknown_without_replay(self):
        plan=self.crash('before_send');self.assertEqual(self.f.refresh_count,0);self.assertFalse(plan['remote_result_known']);self.assertEqual(plan['proposed_state'],'uncertain')
        self.vault.recovery_apply(self.owner,self.reference,plan_digest=plan['plan_digest']);self.error('GATEWAY_OAUTH_REAUTH_REQUIRED',self.resolve);self.assertEqual(self.f.refresh_count,0)
    def test_crash_after_remote_rotation_stays_unknown_without_replay(self):
        plan=self.crash('after_response');self.assertEqual(self.f.refresh_count,1)
        self.vault.recovery_apply(self.owner,self.reference,plan_digest=plan['plan_digest']);before=len(self.f.requests)
        self.error('GATEWAY_OAUTH_REAUTH_REQUIRED',self.resolve);self.assertEqual(len(self.f.requests),before)
    def test_missing_original_guard_is_not_recreated(self):
        row=self.vault.db.execute('SELECT guard_id FROM upstream_credentials').fetchone();path=self.vault.guards.root/row[0];path.unlink()
        self.error('GATEWAY_EXECUTOR_IDENTITY',self.resolve);self.assertFalse(path.exists())
    def test_cas_owner_and_private_file_validation(self):
        other=Session(self.platform.provision_principal(self.owner,'Other'))
        self.error('FORBIDDEN',lambda:self.vault.status(other,self.reference));self.error('REVISION_CONFLICT',lambda:self.vault.install(self.owner,self.reference,self.f.client,self.tokens,expected_revision=0))
        self.path.chmod(0o644)
        with self.assertRaises(ValueError):self.open()
        self.path.chmod(0o600)
    def test_authorization_pending_survives_restart_and_reuses_same_flow(self):
        plan=self.vault.begin_authorization(self.owner,self.reference,self.f.client,callback='https://callback.invalid/return',requested_scopes=['read'],expected_revision=1)
        self.vault.close();self.vault=self.open()
        again=self.vault.begin_authorization(self.owner,self.reference,self.f.client,callback='https://callback.invalid/return',requested_scopes=['read'],expected_revision=1);self.assertEqual(plan,again)
        from urllib.parse import parse_qs,urlsplit
        reply={'state':parse_qs(urlsplit(plan['authorization_url']).query)['state'][0],'iss':self.f.issuer,'code':'fictional-code'}
        status=self.vault.complete_authorization(self.owner,plan['pending_id'],self.f.client,reply,deadline=time.monotonic()+5);self.assertEqual(status['state'],'ready');self.assertEqual(status['authorizations'][0]['state'],'succeeded')
        self.assertEqual(self.vault.db.execute('SELECT verifier,state_value FROM upstream_authorizations').fetchone()[:],('',''))
        self.error('GATEWAY_OAUTH_STATE',lambda:self.vault.complete_authorization(self.owner,plan['pending_id'],self.f.client,reply,deadline=time.monotonic()+5))
    def test_native_mcp_uses_durable_resolver(self):
        self.f.now+=121;resolver=self.vault.resolver(self.f.client,self.reference)
        client=MCPUpstreamClient({'name':'Existing','endpoint':self.f.resource,'transport':'streamable-http','auth':'bearer','credential_ref':self.reference,'verification_tool':'read'},resolve_secret=resolver,ca_file=self.f.cert,timeout=5)
        client.discover();self.assertFalse(client.call('read',{})['isError']);client.close();self.assertEqual(self.vault.status(self.owner,self.reference)['state'],'ready')

    def test_pending_cancel_and_denial_preserve_existing_grant(self):
        args={'callback':'https://callback.invalid/return','requested_scopes':['read'],'expected_revision':1}
        first=self.vault.begin_authorization(self.owner,self.reference,self.f.client,**args)
        self.error('REVISION_CONFLICT',lambda:self.vault.begin_authorization(self.owner,self.reference,self.f.client,**{**args,'requested_scopes':['other']}))
        self.vault.cancel_authorization(self.owner,first['pending_id']);self.assertEqual(self.resolve(),self.tokens.access_token)
        second=self.vault.begin_authorization(self.owner,self.reference,self.f.client,**args)
        from urllib.parse import parse_qs,urlsplit
        state=parse_qs(urlsplit(second['authorization_url']).query)['state'][0]
        self.error('GATEWAY_OAUTH_DENIED',lambda:self.vault.complete_authorization(self.owner,second['pending_id'],self.f.client,{'state':state,'iss':self.f.issuer,'error':'access_denied'},deadline=time.monotonic()+5))
        self.assertEqual(self.resolve(),self.tokens.access_token)
    def test_attempt_marker_is_visible_before_network_finishes(self):
        entered=threading.Event();release=threading.Event();handler=self.f.server.RequestHandlerClass;original=handler.reply;owner=self
        def gated(h,*args,**kwargs):
            if h.path.endswith('/token') and owner.f.refresh_count>0:entered.set();release.wait(5)
            return original(h,*args,**kwargs)
        handler.reply=gated;self.f.now+=121
        with ThreadPoolExecutor(max_workers=1) as pool:
            future=pool.submit(self.resolve)
            try:
                self.assertTrue(entered.wait(3));start=time.monotonic();status=self.vault.status(self.owner,self.reference);self.assertLess(time.monotonic()-start,1)
                self.assertEqual(status['state'],'refreshing');self.assertEqual(status['attempts'][0]['state'],'pending')
                self.error('GATEWAY_EXECUTOR_ACTIVE',lambda:self.vault.recovery_preview(self.owner,self.reference))
            finally:release.set()
            self.assertEqual(future.result(5),'b'*32)
    def test_reservation_and_pending_exchange_without_an_existing_token(self):
        reference='secret://existing/second';status=self.vault.reserve(self.owner,reference,self.f.client,expected_revision=0);self.assertEqual(status['state'],'reauth_required')
        first=self.vault.begin_authorization(self.owner,reference,self.f.client,callback='https://callback.invalid/return',requested_scopes=['read'],expected_revision=1)
        from urllib.parse import parse_qs,urlsplit
        state=parse_qs(urlsplit(first['authorization_url']).query)['state'][0]
        before=len(self.f.requests)
        self.error('GATEWAY_OAUTH_STATE',lambda:self.vault.complete_authorization(self.owner,first['pending_id'],self.f.client,{'state':'wrong','iss':self.f.issuer,'code':'fictional-code'},deadline=time.monotonic()+5))
        self.assertEqual(len(self.f.requests),before)
        self.vault.complete_authorization(self.owner,first['pending_id'],self.f.client,{'state':state,'iss':self.f.issuer,'code':'fictional-code'},deadline=time.monotonic()+5)
        value=self.vault.resolver(self.f.client,reference).resolve_for_gateway(reference,self.f.resource,deadline=time.monotonic()+5,allow_refresh=True,before_send=lambda:None);self.assertEqual(value,self.f.current)
    def test_expired_pending_is_replaced_only_after_expiry(self):
        args={'callback':'https://callback.invalid/return','requested_scopes':['read'],'expected_revision':1}
        first=self.vault.begin_authorization(self.owner,self.reference,self.f.client,**args);self.f.now+=301
        second=self.vault.begin_authorization(self.owner,self.reference,self.f.client,**args);self.assertNotEqual(first['pending_id'],second['pending_id'])
        old=self.vault.db.execute('SELECT state,verifier,state_value FROM upstream_authorizations WHERE id=?',(first['pending_id'],)).fetchone();self.assertEqual(tuple(old),('expired','',''))

    def test_code_exchange_crash_never_replays_callback_after_reopen(self):
        from urllib.parse import parse_qs,urlsplit
        plan=self.vault.begin_authorization(self.owner,self.reference,self.f.client,callback='https://callback.invalid/return',requested_scopes=['read'],expected_revision=1)
        reply={'state':parse_qs(urlsplit(plan['authorization_url']).query)['state'][0],'iss':self.f.issuer,'code':'fictional-code'}
        context=multiprocessing.get_context('spawn');p=context.Process(target=process_authorize_crash,args=(str(self.path),str(self.platform.path),self.owner.principal_id,self.f.resource,self.f.issuer,str(self.f.cert),self.f.now,plan['pending_id'],reply));p.start()
        try:p.join(10);self.assertEqual(p.exitcode,25)
        finally:
            if p.is_alive():p.kill();p.join()
            p.close()
        self.assertEqual(self.vault.status(self.owner,self.reference)['state'],'authorizing')
        until=time.monotonic()+3
        while True:
            try:recovery=self.vault.recovery_preview(self.owner,self.reference);break
            except PlatformError as error:
                if error.code!='GATEWAY_EXECUTOR_ACTIVE' or time.monotonic()>until:raise
                time.sleep(.01)
        self.assertEqual(recovery['kind'],'authorization');self.vault.recovery_apply(self.owner,self.reference,plan_digest=recovery['plan_digest'])
        before=len(self.f.requests);self.error('GATEWAY_OAUTH_STATE',lambda:self.vault.complete_authorization(self.owner,plan['pending_id'],self.f.client,reply,deadline=time.monotonic()+5));self.assertEqual(len(self.f.requests),before)
    def test_code_commit_failure_quarantines_new_grant(self):
        from urllib.parse import parse_qs,urlsplit
        plan=self.vault.begin_authorization(self.owner,self.reference,self.f.client,callback='https://callback.invalid/return',requested_scopes=['read'],expected_revision=1)
        reply={'state':parse_qs(urlsplit(plan['authorization_url']).query)['state'][0],'iss':self.f.issuer,'code':'fictional-code'}
        self.vault.db.execute("CREATE TRIGGER synthetic_code_failure BEFORE UPDATE ON upstream_credentials WHEN OLD.state='authorizing' AND NEW.state='ready' BEGIN SELECT RAISE(ABORT,'synthetic'); END")
        with self.assertRaises(sqlite3.IntegrityError):self.vault.complete_authorization(self.owner,plan['pending_id'],self.f.client,reply,deadline=time.monotonic()+5)
        status=self.vault.status(self.owner,self.reference);self.assertEqual(status['state'],'uncertain');self.assertEqual(status['authorizations'][0]['state'],'uncertain')
        self.error('GATEWAY_OAUTH_REAUTH_REQUIRED',self.resolve)
    def test_refresh_worker_keeps_both_core_and_vault_descriptors(self):
        import fcntl,functools
        self.f.now+=121;fd=os.open(self.folder/'synthetic-core.guard',os.O_CREAT|os.O_EXCL|os.O_RDWR,0o600);fcntl.flock(fd,fcntl.LOCK_EX)
        key=self.vault.db.execute('SELECT guard_id FROM upstream_credentials').fetchone()[0];private=(self.vault.guards.root/key).stat();core=os.fstat(fd);expected=((private.st_dev,private.st_ino),(core.st_dev,core.st_ino))
        try:
            resolver=self.vault.resolver(self.f.client,self.reference)
            with patch('seraph_platform.upstream_oauth._oauth_worker',functools.partial(require_two_guards,expected=expected)):
                value=resolver.resolve_for_gateway(self.reference,self.f.resource,deadline=time.monotonic()+5,allow_refresh=True,before_send=lambda:None,execution_fd=fd)
            self.assertEqual(value,'b'*32)
        finally:os.close(fd)
    def test_old_access_rejection_does_not_replace_rotated_generation(self):
        self.f.now+=121;self.resolve();resolver=self.vault.resolver(self.f.client,self.reference)
        resolver.reject_for_gateway(self.reference,self.f.resource,self.tokens.access_token);self.assertEqual(self.vault.status(self.owner,self.reference)['state'],'ready')
        resolver.reject_for_gateway(self.reference,self.f.resource,'b'*32);self.assertEqual(self.vault.status(self.owner,self.reference)['state'],'reauth_required')

    def test_unrelated_database_is_rejected_before_changing_its_journal_mode(self):
        before=self.platform.db.execute('PRAGMA journal_mode').fetchone()[0]
        with self.assertRaises(ValueError):UpstreamVault(self.platform.path,self.platform,owner_principal_id=self.owner.principal_id)
        self.assertEqual(self.platform.db.execute('PRAGMA journal_mode').fetchone()[0],before)
        unrelated=self.folder/'unrelated.db';db=sqlite3.connect(unrelated);db.execute('CREATE TABLE unrelated (value TEXT)');db.commit();db.close();unrelated.chmod(0o600)
        with self.assertRaises(ValueError):UpstreamVault(unrelated,self.platform,owner_principal_id=self.owner.principal_id)
        db=sqlite3.connect(unrelated)
        try:self.assertEqual(db.execute("SELECT count(*) FROM sqlite_master WHERE name='upstream_credentials'").fetchone()[0],0)
        finally:db.close()

if __name__=='__main__':unittest.main()
