"""One-shot CLI with ephemeral credentials and local synthetic providers only."""
import json,os,subprocess,sys,threading,unittest
from pathlib import Path
from http.server import HTTPServer,BaseHTTPRequestHandler
from test_verification_model import VerificationModelTests
from test_model_transport import configuration

class VerificationHostTests(unittest.TestCase):
    def setUp(self):
        self.f=VerificationModelTests();self.addCleanup(self.f.doCleanups);self.f.setUp()
        self.fixture=self.f.f.f.fixture;root=Path(self.fixture.temp.name)
        self.secrets=root/'api-secrets.json';self.secrets.write_text(json.dumps({'secret://agent':self.fixture.token}));self.secrets.chmod(0o600)
        self.journal=root/'host-reports.db';self.config=root/'host.json'
        self.values={'endpoint':f'http://127.0.0.1:{self.fixture.server.server_port}','scope_id':self.fixture.scope,'credential_ref':'secret://agent','credential_file':str(self.secrets),'delivery_path':str(self.journal),'model_revision':1,'timeout':2}
        self.save()
    def save(self):self.config.write_text(json.dumps(self.values));self.config.chmod(0o600)
    def host_command(self,*arguments):
        site=os.environ.get('SERAPH_PLATFORM_TEST_SITE')
        if site:
            wrapper="import os,sys; from pathlib import Path; site=Path(os.environ['SERAPH_PLATFORM_TEST_SITE']).resolve(); sys.path.insert(0,str(site)); import seraph_platform; assert Path(seraph_platform.__file__).resolve().is_relative_to(site); from seraph_platform.verification_host import main; raise SystemExit(main())"
            command=[sys.executable,'-B','-W','error::ResourceWarning','-c',wrapper]
        else:command=[sys.executable,'-B','-W','error::ResourceWarning','-m','seraph_platform.verification_host']
        return [*command,'--config',str(self.config),*arguments]
    def run_host(self,*arguments):
        result=subprocess.run(self.host_command(*arguments),cwd=Path(__file__).resolve().parents[1],env={**os.environ,'PYTHONDONTWRITEBYTECODE':'1'},capture_output=True,text=True,timeout=20)
        self.assertNotIn(self.fixture.token,result.stdout+result.stderr)
        return result,json.loads(result.stdout)
    def test_default_run_is_disabled_without_creating_journal_or_claiming(self):
        before=self.fixture.store.db.total_changes
        result,data=self.run_host('run-once')
        self.assertEqual(result.returncode,2);self.assertEqual(data['reason'],'MODEL_DISABLED')
        self.assertFalse(self.journal.exists());self.assertEqual(self.fixture.store.db.total_changes,before)

    def test_check_reads_fixed_metadata_without_claim_model_or_journal_access(self):
        # A deliberately unusable journal location must remain untouched.
        self.values['delivery_path']=str(self.journal/'absent'/'reports.db');self.save()
        before=self.fixture.store.db.total_changes
        result,data=self.run_host('check')
        self.assertEqual(result.returncode,0,result.stderr)
        self.assertEqual(data['state'],'preflight_passed');self.assertEqual(data['model_revision'],1)
        self.assertEqual(data['skill']['skill_id'],'memory.verify')
        for field in ('model_network_called','work_permission_verified','journal_checked','provider_quality_proven'):
            self.assertFalse(data[field])
        self.assertFalse(self.journal.exists());self.assertEqual(self.fixture.store.db.total_changes,before)

    def test_check_rejects_stale_metadata_and_model_network_flag_without_writes(self):
        before=self.fixture.store.db.total_changes
        result,data=self.run_host('check','--enable-model-network')
        self.assertEqual(result.returncode,1);self.assertEqual(data['state'],'failed')
        self.values['model_revision']=99;self.save()
        result,data=self.run_host('check')
        self.assertEqual(result.returncode,1);self.assertEqual(data['state'],'failed')
        self.assertFalse(self.journal.exists());self.assertEqual(self.fixture.store.db.total_changes,before)

    def test_check_requires_explicit_model_credential_without_api_secret_fallback(self):
        values=configuration();values['language']['auth']='bearer';values['language']['credential_ref']='secret://model'
        self.f.settings.configure(self.fixture.owner,self.fixture.scope,values=values,expected_revision=1,
            reason='Synthetic model credential check',operation_id='check-credential')
        self.values['model_revision']=2;self.save();before=self.fixture.store.db.total_changes
        result,data=self.run_host('check')
        self.assertEqual(result.returncode,1);self.assertEqual(data['state'],'failed')
        model_secrets=self.config.parent/'model-secrets.json'
        model_secrets.write_text(json.dumps({'secret://model':'synthetic-model-credential'}));model_secrets.chmod(0o600)
        self.values['model_credential_file']=str(model_secrets);self.save()
        result,data=self.run_host('check');self.assertEqual(result.returncode,0,result.stderr)
        self.assertEqual(data['state'],'preflight_passed')
        self.assertNotIn('synthetic-model-credential',result.stdout+result.stderr)
        self.assertFalse(self.journal.exists());self.assertEqual(self.fixture.store.db.total_changes,before)
    def test_empty_status_is_read_only_and_private_configuration_required(self):
        result,data=self.run_host('status');self.assertEqual(result.returncode,0);self.assertEqual(data['state'],'no_pending_report');self.assertFalse(self.journal.exists())
        self.config.chmod(0o644)
        result,data=self.run_host('status');self.assertEqual(result.returncode,1);self.assertEqual(data['state'],'failed')
    def test_enabled_one_shot_uses_actual_local_model_http_and_keeps_review_pending(self):
        outer=self
        class Handler(BaseHTTPRequestHandler):
            def log_message(self,*args):pass
            def do_POST(self):
                self.rfile.read(int(self.headers['Content-Length']))
                body=json.dumps({'choices':[{'finish_reason':'stop','message':{'content':json.dumps(outer.f.output)}}]}).encode()
                self.send_response(200);self.send_header('Content-Type','application/json');self.send_header('Content-Length',str(len(body)));self.end_headers();self.wfile.write(body)
        server=HTTPServer(('127.0.0.1',0),Handler);thread=threading.Thread(target=server.serve_forever,kwargs={'poll_interval':.01},daemon=True);thread.start()
        try:
            self.f.settings.configure(self.fixture.owner,self.fixture.scope,values=configuration(f'http://127.0.0.1:{server.server_port}/v1'),expected_revision=1,reason='Local provider',operation_id='host-model')
            self.values['model_revision']=2;self.save()
            result,data=self.run_host('run-once','--enable-model-network')
            self.assertEqual(result.returncode,0,result.stderr);self.assertEqual(data['state'],'reported');self.assertFalse(data['assessment_applied'])
            self.assertTrue(self.journal.exists())
            _,status=self.run_host('status');self.assertEqual(status['state'],'no_pending_report')
            self.assertEqual(self.fixture.store.db.execute('SELECT count(*) FROM acceptances').fetchone()[0],0)
        finally:server.shutdown();thread.join(timeout=5);server.server_close()

    def test_status_refuses_dangling_symlink_and_unrelated_existing_file(self):
        target=self.journal.parent/'missing-target'
        self.journal.symlink_to(target)
        result,data=self.run_host('status');self.assertEqual(result.returncode,1);self.assertEqual(data['state'],'failed')
        self.assertFalse(target.exists());self.journal.unlink()
        self.journal.write_bytes(b'Fictional unrelated file');self.journal.chmod(0o600)
        result,data=self.run_host('status');self.assertEqual(result.returncode,1);self.assertEqual(data['state'],'failed')
        self.assertEqual(self.journal.read_bytes(),b'Fictional unrelated file')

    def test_unused_abandon_flags_and_network_flags_do_not_change_state(self):
        result,data=self.run_host('status','--enable-model-network')
        self.assertEqual(result.returncode,1);self.assertFalse(self.journal.exists())
        result,data=self.run_host('run-once','--confirm-abandon')
        self.assertEqual(result.returncode,1);self.assertFalse(self.journal.exists())

    def test_stale_model_configuration_does_not_consume_verification_attempt(self):
        self.values['model_revision']=99;self.save()
        before=tuple(self.fixture.store.db.execute("SELECT state,attempts,fencing_token FROM jobs WHERE kind='knowledge.verify'").fetchone())
        result,data=self.run_host('run-once','--enable-model-network')
        self.assertEqual(result.returncode,1);self.assertEqual(data['state'],'failed')
        self.assertEqual(tuple(self.fixture.store.db.execute("SELECT state,attempts,fencing_token FROM jobs WHERE kind='knowledge.verify'").fetchone()),before)

    def test_unresolved_model_credential_never_falls_back_or_claims(self):
        values=configuration();values['language']['auth']='bearer';values['language']['credential_ref']='secret://model-existing'
        self.f.settings.configure(self.fixture.owner,self.fixture.scope,values=values,expected_revision=1,reason='Synthetic existing model reference',operation_id='model-bearer')
        self.values['model_revision']=2;self.save()
        before=self.secrets.read_bytes()
        result,data=self.run_host('run-once','--enable-model-network')
        self.assertEqual(result.returncode,1);self.assertEqual(data['state'],'failed')
        row=self.fixture.store.db.execute("SELECT state,attempts FROM jobs WHERE kind='knowledge.verify'").fetchone()
        self.assertEqual(tuple(row),('queued',0));self.assertEqual(self.secrets.read_bytes(),before)

    def test_pending_report_recovery_bypasses_unrelated_model_preflight(self):
        from seraph_platform.verification_delivery import VerificationDelivery
        client=self.f.f.f.client;job=client.call('verification_claim',{})
        journal=VerificationDelivery(self.journal,client)
        try:journal.enqueue_report({'job_id':job['id'],'fencing_token':job['fencing_token'],'outcome':'uncertain','confidence':.2,'evidence':[self.f.f.ref],'reason':'Persisted pending proposal','apply_assessment':False})
        finally:journal.close()
        self.values['model_revision']=99;self.save()
        result,data=self.run_host('run-once','--enable-model-network')
        self.assertEqual(result.returncode,3);self.assertEqual(data['state'],'report_retry_required')
        result,data=self.run_host('retry-report')
        self.assertEqual(result.returncode,0);self.assertEqual(data['state'],'reported')
        self.assertFalse(data['assessment_applied'])

    def test_foreground_loop_sigterm_drains_and_exits_without_model_call(self):
        import selectors
        self.fixture.store.db.execute("UPDATE jobs SET state='superseded' WHERE kind='knowledge.verify'")
        process=subprocess.Popen(self.host_command('run','--enable-model-network','--poll-seconds','60'),cwd=Path(__file__).resolve().parents[1],stdout=subprocess.PIPE,stderr=subprocess.PIPE,text=True)
        try:
            assert process.stdout is not None
            with selectors.DefaultSelector() as selector:
                selector.register(process.stdout,selectors.EVENT_READ)
                self.assertTrue(selector.select(10),'Worker did not emit a bounded step')
            first=json.loads(process.stdout.readline());self.assertEqual(first['state'],'idle')
            process.terminate();stdout,stderr=process.communicate(timeout=10)
            self.assertEqual(process.returncode,0,stderr)
            self.assertEqual(json.loads(stdout.strip())['state'],'stopped')
            self.assertNotIn(self.fixture.token,stdout+stderr)
        finally:
            if process.poll() is None:process.kill();process.communicate()
            process.stdout.close();process.stderr.close()

    def test_loop_stops_before_replaying_uncertain_report(self):
        from seraph_platform.verification_host import run_consumer
        class Consumer:
            calls=0
            def run_once(self):self.calls+=1;return {'state':'report_retry_required'}
        class Stop:
            def is_set(self):return False
            def wait(self,*_):raise AssertionError('Must stop before waiting or retrying')
        consumer=Consumer();events=[]
        self.assertEqual(run_consumer(consumer,Stop(),emit=events.append),3)
        self.assertEqual(consumer.calls,1);self.assertEqual(len(events),1)

    def test_invalid_poll_interval_is_rejected_before_creating_journal(self):
        for value in ('nan','0','61'):
            result,data=self.run_host('run','--enable-model-network','--poll-seconds',value)
            self.assertEqual(result.returncode,1);self.assertFalse(self.journal.exists())

    def test_sigterm_during_model_call_commits_proposal_then_stops(self):
        from seraph_platform.verification_delivery import VerificationDelivery
        entered=threading.Event();release=threading.Event();outer=self;process=None
        class Handler(BaseHTTPRequestHandler):
            def log_message(self,*args):pass
            def do_POST(self):
                self.rfile.read(int(self.headers['Content-Length']));entered.set()
                if not release.wait(5):return
                body=json.dumps({'choices':[{'finish_reason':'stop','message':{'content':json.dumps(outer.f.output)}}]}).encode()
                self.send_response(200);self.send_header('Content-Type','application/json');self.send_header('Content-Length',str(len(body)));self.end_headers();self.wfile.write(body)
        server=HTTPServer(('127.0.0.1',0),Handler)
        thread=threading.Thread(target=server.serve_forever,kwargs={'poll_interval':.01},daemon=True);thread.start()
        try:
            values=configuration(f'http://127.0.0.1:{server.server_port}/v1');values['language']['timeout']=5
            self.f.settings.configure(self.fixture.owner,self.fixture.scope,values=values,expected_revision=1,reason='In-flight synthetic stop',operation_id='drain-model')
            self.values['model_revision']=2;self.save()
            process=subprocess.Popen(self.host_command('run','--enable-model-network','--poll-seconds','60'),cwd=Path(__file__).resolve().parents[1],stdout=subprocess.PIPE,stderr=subprocess.PIPE,text=True)
            self.assertTrue(entered.wait(5),'Model request was not observed')
            process.terminate();release.set()
            stdout,stderr=process.communicate(timeout=10)
            self.assertEqual(process.returncode,0,stderr)
            events=[json.loads(line) for line in stdout.splitlines()]
            self.assertEqual([event['state'] for event in events],['reported','stopped'])
            self.assertFalse(events[0]['assessment_applied']);self.assertFalse(events[1]['model_call_cancelled'])
            self.assertNotIn(self.fixture.token,stdout+stderr)
            journal=VerificationDelivery(self.journal,self.f.f.f.client)
            try:self.assertIsNone(journal.pending_report());self.assertEqual(journal.status()['total'],1)
            finally:journal.close()
            report=self.f.f.f.client.call('verification_get',{'job_id':events[0]['job_id']})
            self.assertEqual(report['state'],'succeeded');self.assertFalse(report['result']['applied'])
            self.assertEqual(self.fixture.store.db.execute("SELECT count(*) FROM jobs WHERE kind='knowledge.adjudicate'").fetchone()[0],1)
            self.assertEqual(self.fixture.store.db.execute('SELECT count(*) FROM acceptances').fetchone()[0],0)
        finally:
            release.set()
            if process is not None:
                if process.poll() is None:process.kill();process.communicate()
                process.stdout.close();process.stderr.close()
            server.shutdown();thread.join(timeout=5);server.server_close()

    def test_actual_report_connection_loss_recovers_without_second_model_request(self):
        import http.client,socket
        outer=self;counts={'model':0,'report':0}
        class Provider(BaseHTTPRequestHandler):
            def log_message(self,*args):pass
            def do_POST(self):
                self.rfile.read(int(self.headers['Content-Length']));counts['model']+=1
                data=json.dumps({'choices':[{'finish_reason':'stop','message':{'content':json.dumps(outer.f.output)}}]}).encode()
                self.send_response(200);self.send_header('Content-Type','application/json');self.send_header('Content-Length',str(len(data)));self.end_headers();self.wfile.write(data)
        class LostReportProxy(BaseHTTPRequestHandler):
            def log_message(self,*args):pass
            def do_POST(self):
                raw=self.rfile.read(int(self.headers['Content-Length']))
                request=json.loads(raw);connection=http.client.HTTPConnection('127.0.0.1',outer.fixture.server.server_port,timeout=5)
                try:
                    connection.request('POST',self.path,body=raw,headers={'Content-Type':'application/json','Authorization':self.headers.get('Authorization','')})
                    response=connection.getresponse();data=response.read();status=response.status
                finally:connection.close()
                if request.get('name')=='verification_report':
                    counts['report']+=1
                    self.connection.shutdown(socket.SHUT_RDWR);self.connection.close();return
                self.send_response(status);self.send_header('Content-Type','application/json');self.send_header('Content-Length',str(len(data)));self.end_headers();self.wfile.write(data)
        provider=HTTPServer(('127.0.0.1',0),Provider);proxy=HTTPServer(('127.0.0.1',0),LostReportProxy)
        threads=[threading.Thread(target=s.serve_forever,kwargs={'poll_interval':.01},daemon=True) for s in (provider,proxy)]
        for thread in threads:thread.start()
        try:
            self.f.settings.configure(self.fixture.owner,self.fixture.scope,values=configuration(f'http://127.0.0.1:{provider.server_port}/v1'),expected_revision=1,reason='Synthetic lost reply',operation_id='lost-response-model')
            self.values.update(endpoint=f'http://127.0.0.1:{proxy.server_port}',model_revision=2);self.save()
            result,data=self.run_host('run-once','--enable-model-network')
            self.assertEqual(result.returncode,1);self.assertEqual(data['state'],'failed')
            result,status=self.run_host('status');self.assertEqual(result.returncode,3);self.assertEqual(status['state'],'report_retry_required')
            result,recovered=self.run_host('reconcile-report')
            self.assertEqual(result.returncode,0);self.assertEqual(recovered['state'],'reported')
            self.assertEqual(counts,{'model':1,'report':1})
            _,status=self.run_host('status');self.assertEqual(status['state'],'no_pending_report')
            self.assertEqual(self.fixture.store.db.execute("SELECT count(*) FROM jobs WHERE kind='knowledge.adjudicate'").fetchone()[0],1)
            self.assertEqual(self.fixture.store.db.execute('SELECT count(*) FROM acceptances').fetchone()[0],0)
        finally:
            for server in (provider,proxy):server.shutdown()
            for thread in threads:thread.join(timeout=5)
            for server in (provider,proxy):server.server_close()

    def test_same_journal_exclusive_owner_is_not_inferred_from_pid_or_age(self):
        from seraph_platform.verification_host import lock_journal
        fd=lock_journal(self.journal)
        try:
            before=self.fixture.store.db.total_changes
            result,data=self.run_host('run-once','--enable-model-network')
            self.assertEqual(result.returncode,3);self.assertEqual(data,{'state':'blocked','reason':'VERIFICATION_HOST_BUSY'})
            self.assertEqual(self.fixture.store.db.total_changes,before)
            result,data=self.run_host('status')
            self.assertEqual(result.returncode,3);self.assertEqual(data['reason'],'VERIFICATION_HOST_BUSY')
            self.assertEqual(self.journal.read_bytes(),b'')
        finally:os.close(fd)
        # Ownership is released by closing the actual descriptor, not by deleting a marker.
        self.fixture.store.db.execute("UPDATE jobs SET state='superseded' WHERE kind='knowledge.verify'")
        result,data=self.run_host('run-once','--enable-model-network')
        self.assertEqual(result.returncode,0);self.assertEqual(data['state'],'idle')
        self.assertEqual(sorted(p.name for p in self.journal.parent.glob('*lock*')),[])

    def test_replaced_journal_inode_refuses_further_steps(self):
        from seraph_platform.verification_host import lock_journal,check_journal
        from seraph_platform.client import ClientError
        fd=lock_journal(self.journal)
        try:
            moved=self.journal.with_suffix('.old');self.journal.rename(moved)
            self.journal.write_bytes(b'');self.journal.chmod(0o600)
            with self.assertRaises(ClientError):check_journal(self.journal,fd)
        finally:os.close(fd)

    def test_status_does_not_initialize_an_empty_journal_left_before_startup(self):
        self.journal.touch(mode=0o600)
        result,data=self.run_host('status')
        self.assertEqual(result.returncode,3);self.assertEqual(data['reason'],'JOURNAL_UNINITIALIZED')
        self.assertEqual(self.journal.read_bytes(),b'')

def load_tests(loader,tests,pattern):return loader.loadTestsFromTestCase(VerificationHostTests)
