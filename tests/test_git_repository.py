"""Actual synthetic HTTPS smart-Git server, in-memory credentials and native queue."""
import base64,json,os,ssl,sqlite3,subprocess,threading,unittest
from pathlib import Path
from http.server import BaseHTTPRequestHandler,HTTPServer
from urllib.parse import urlsplit
import test_skill_git as fixtures
from seraph_platform import PlatformError
from seraph_platform.git_repository import GitRepository
from seraph_platform.git_transport import GitFetcher,configuration
from seraph_platform.skill_git import SkillGit
from seraph_platform.queue import JobQueue

class RepositoryTests(unittest.TestCase):
    def setUp(self):
        self.f=fixtures.SkillGitTests();self.f.setUp();self.addCleanup(self.f.doCleanups)
        self.store=self.f.store;self.owner=self.f.f.owner;self.scope=self.f.scope;self.api=GitRepository(self.store)
        parent=Path(self.f.f.temp.name);self.scratch=parent/'fetch-work';self.scratch.mkdir(mode=0o700)
        self.values={'repository_label':'synthetic-skills','endpoint':'https://localhost:443/repo.git','branch':self.f.git('symbolic-ref','HEAD').strip(),'auth':'basic-token','username':'token-user','credential_ref':'secret://synthetic/git'}
    def configure(self,**updates):
        value={**self.values,**updates};return self.api.configure(self.owner,self.scope,values=value,enabled=True,expected_revision=0,reason='Synthetic Git reader',operation_id='configure')
    def request(self,op='read'):return self.api.request(self.owner,self.scope,commit_id=self.f.commit,path=self.f.path,expected_revision=1,reason='Read reviewed branch snapshot',operation_id=op)
    def test_configuration_is_versioned_no_secret_and_no_connection(self):
        self.assertEqual(self.api.get(self.owner,self.scope)['revision'],0);self.configure()
        r=self.api.get(self.owner,self.scope);self.assertEqual(r['state'],'configured_not_checked');self.assertFalse(r['credentials_stored'])
        with self.assertRaises(PlatformError):self.api.configure(self.f.actor,self.scope,values=self.values,enabled=True,expected_revision=1,reason='No admin',operation_id='no-admin')
        for updates in ({'endpoint':'http://example.invalid/repo.git'},{'endpoint':'https://name:password@example.invalid/repo.git'},{'branch':'refs/heads/../wrong'},{'credential_ref':'actual-token-value'},{'auth':'none'}):
            with self.subTest(updates=updates),self.assertRaises(PlatformError):configuration({**self.values,**updates})
        self.assertEqual(self.store.db.execute('SELECT count(*) FROM git_repository_requests').fetchone()[0],0)
    def test_queued_request_is_idempotent_and_forged_job_never_calls_fetcher(self):
        self.configure();request=self.request();self.assertEqual(self.request(),request);self.assertEqual(self.request('duplicate')['job_id'],request['job_id'])
        other=JobQueue(self.store)._enqueue(self.scope,kind='git.repository.read/1',dedupe_key='forged',payload={'actor':self.owner.principal_id},input_versions=[])
        class Fetcher:
            calls=0
            def fetch(inner,*args,**kwargs):inner.calls+=1;raise AssertionError('forged network call')
        # Claim the untrusted job explicitly first, leaving approved request untouched.
        self.store.db.execute('UPDATE jobs SET run_after=run_after+1000 WHERE id=?',(request['job_id'],))
        fetcher=Fetcher();result=self.api.process_one(self.owner,self.scope,fetcher=fetcher)
        self.assertEqual(result['error_code'],'GIT_REQUEST_UNTRUSTED');self.assertEqual(fetcher.calls,0)
        with self.assertRaises(PlatformError):self.api.status(self.f.actor,self.scope,job_id=request['job_id'])
    def test_settings_change_after_queue_blocks_network_and_keeps_import_empty(self):
        self.configure();self.request()
        self.api.configure(self.owner,self.scope,values=self.values,enabled=False,expected_revision=1,reason='Stop reading',operation_id='disabled')
        class Fetcher:
            def fetch(inner,*args,**kwargs):raise AssertionError('disabled network call')
        self.assertEqual(self.api.process_one(self.owner,self.scope,fetcher=Fetcher())['state'],'failed')
        self.assertEqual(self.store.db.execute('SELECT count(*) FROM skill_heads').fetchone()[0],0)
    def server(self):
        parent=Path(self.f.f.temp.name);web=parent/'web';web.mkdir()
        subprocess.run(['/usr/bin/git','clone','--bare','--quiet',str(self.f.repo),str(web/'repo.git')],check=True,capture_output=True)
        subprocess.run(['/usr/bin/git','-C',str(web/'repo.git'),'config','uploadpack.allowFilter','true'],check=True,capture_output=True)
        key=parent/'key.pem';cert=parent/'cert.pem'
        subprocess.run(['/usr/bin/openssl','req','-x509','-newkey','rsa:2048','-nodes','-keyout',str(key),'-out',str(cert),'-days','1','-subj','/CN=localhost','-addext','subjectAltName=DNS:localhost,IP:127.0.0.1'],check=True,stdout=subprocess.DEVNULL,stderr=subprocess.DEVNULL);key.chmod(0o600)
        password='fictional-git-password';expected='Basic '+base64.b64encode(('token-user:'+password).encode()).decode();seen=[]
        backend=Path(subprocess.check_output(['/usr/bin/git','--exec-path'],text=True).strip())/'git-http-backend'
        class Handler(BaseHTTPRequestHandler):
            def log_message(self,*args):pass
            def do_GET(self):self.process()
            def do_POST(self):self.process()
            def process(self):
                if self.headers.get('Authorization')!=expected:
                    self.send_response(401);self.send_header('WWW-Authenticate','Basic realm="Synthetic"');self.send_header('Content-Length','0');self.end_headers();return
                path=urlsplit(self.path);seen.append((self.command,path.path))
                n=int(self.headers.get('Content-Length','0'));assert 0<=n<=1048576
                env={**os.environ,'GIT_PROJECT_ROOT':str(web),'GIT_HTTP_EXPORT_ALL':'1','PATH_INFO':path.path,'QUERY_STRING':path.query,'REQUEST_METHOD':self.command,'CONTENT_TYPE':self.headers.get('Content-Type',''),'CONTENT_LENGTH':str(n),'REMOTE_USER':'synthetic'}
                r=subprocess.run([str(backend)],input=self.rfile.read(n),capture_output=True,env=env,timeout=10)
                separator=b'\r\n\r\n' if b'\r\n\r\n' in r.stdout else b'\n\n';head,body=r.stdout.split(separator,1)
                headers=[line.decode().split(':',1) for line in head.splitlines()];status=next((int(value.strip().split()[0]) for name,value in headers if name.lower()=='status'),200)
                self.send_response(status)
                for name,value in headers:
                    if name.lower() not in ('status','content-length'):self.send_header(name,value.strip())
                self.send_header('Content-Length',str(len(body)));self.end_headers();self.wfile.write(body)
        class QuietServer(HTTPServer):
            def handle_error(self,request,address):pass
        server=QuietServer(('127.0.0.1',0),Handler);context=ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER);context.load_cert_chain(cert,key);server.socket=context.wrap_socket(server.socket,server_side=True)
        thread=threading.Thread(target=server.serve_forever,kwargs={'poll_interval':.01},daemon=True);thread.start()
        def close():server.shutdown();thread.join();server.server_close()
        self.addCleanup(close)
        self.values['endpoint']='https://localhost:'+str(server.server_port)+'/repo.git'
        return cert,password,seen
    def test_actual_authenticated_https_read_is_observed_but_never_imported_or_published(self):
        cert,password,seen=self.server();self.configure();request=self.request()
        fetcher=GitFetcher(scratch=self.scratch,resolver=lambda ref:password,ca_file=cert)
        result=self.api.process_one(self.owner,self.scope,fetcher=fetcher);self.assertEqual(result['state'],'succeeded');self.assertTrue(seen)
        status=self.api.status(self.owner,self.scope,job_id=request['job_id']);self.assertEqual(status['observation']['commit_id'],self.f.commit);self.assertFalse(status['skill_imported'])
        self.assertEqual(self.store.db.execute('SELECT count(*) FROM skill_heads').fetchone()[0],0);self.assertEqual(list(self.scratch.iterdir()),[])
        api=SkillGit(self.store);plan=api.preview(self.f.actor,self.scope,repository_label='synthetic-skills',proof=status['proof']);self.assertTrue(plan['provenance']['repository_membership_verified']);self.assertFalse(plan['provenance']['signature_verified'])
        imported=api.import_draft(self.f.actor,self.scope,repository_label='synthetic-skills',proof=status['proof'],plan_digest=plan['plan_digest'],expected_revision=0,reason='Explicit draft import after read',operation_id='import-observed')
        self.assertTrue(imported['repository_membership_verified']);link=api.links(self.f.actor,self.scope,skill_id='memory.extract')['items'][0];self.assertTrue(link['repository_membership_verified']);self.assertTrue(link['current_ref_unchecked'])
        self.assertEqual(api.skills.get(self.f.actor,self.scope,'memory.extract')['revision'],0)
    def test_bad_credential_ref_changed_and_untrusted_tls_do_not_create_observations(self):
        cert,password,seen=self.server();self.configure();request=self.request()
        result=self.api.process_one(self.owner,self.scope,fetcher=GitFetcher(scratch=self.scratch,resolver=lambda ref:'wrong-fictional-password',ca_file=cert))
        self.assertEqual(result['state'],'failed');self.assertEqual(self.store.db.execute('SELECT count(*) FROM git_repository_observations').fetchone()[0],0)
        for commit,ca in ((self.f.commit,None),('a'*40,cert)):
            with self.subTest(commit=commit,ca=bool(ca)),self.assertRaises(PlatformError):GitFetcher(scratch=self.scratch,resolver=lambda ref:password,ca_file=ca).fetch(self.values,commit,self.f.path)
        self.assertEqual(list(self.scratch.iterdir()),[])
    def test_explicit_retry_reuses_job_and_completion_failure_rolls_back_observation(self):
        self.configure();request=self.request()
        class Failed:
            def fetch(inner,*args,**kwargs):raise PlatformError('GIT_FETCH_FAILED','Synthetic transport failed')
        self.api.process_one(self.owner,self.scope,fetcher=Failed())
        status=self.api.status(self.owner,self.scope,job_id=request['job_id'])
        retry=self.api.retry(self.owner,self.scope,job_id=request['job_id'],expected_fencing_token=status['fencing_token'],reason='Explicit retry of synthetic read',operation_id='retry')
        self.assertEqual(retry['job_id'],request['job_id']);self.assertEqual(self.store.db.execute('SELECT count(*) FROM git_repository_requests').fetchone()[0],1)
        proof=self.f.proof
        class Good:
            def fetch(inner,*args,**kwargs):kwargs['before_request']();return {'proof':proof,'credential_used':False}
        self.store.db.execute("CREATE TRIGGER reject_observation_complete BEFORE UPDATE OF state ON jobs WHEN NEW.kind='git.repository.read/1' AND NEW.state='succeeded' BEGIN SELECT RAISE(ABORT,'synthetic'); END")
        with self.assertRaises(sqlite3.IntegrityError):self.api.process_one(self.owner,self.scope,fetcher=Good())
        self.assertEqual(self.store.db.execute('SELECT count(*) FROM git_repository_observations').fetchone()[0],0)
        self.assertEqual(self.api.list(self.owner,self.scope)['items'][0]['attempts'],2)
    def test_native_worker_step_keeps_git_proof_out_of_coordinator_logs(self):
        from seraph_platform.plugin_worker import NativePluginWorker
        cert,password,seen=self.server();self.configure();self.request()
        worker=NativePluginWorker(self.store,resolver=lambda ref:None,git_resolver=lambda ref:password,git_fetcher_factory=lambda scratch:GitFetcher(scratch=scratch,resolver=lambda ref:password,ca_file=cert))
        result=worker.step(self.owner,self.scope)
        self.assertEqual(result['git']['state'],'succeeded');self.assertEqual(set(result['git']),{'state','job_id','error_code'})
        serialized=json.dumps(result);self.assertNotIn('proof',serialized);self.assertNotIn(password,serialized)
        self.assertNotIn('proof',json.dumps(worker._state(self.owner,self.scope,'last_step',{})))
