"""Actual worker subprocess plus authenticated API and synthetic local model."""
import json,os,subprocess,sys,threading,unittest
from http.server import HTTPServer,BaseHTTPRequestHandler
from pathlib import Path
import test_verification_host as host_fixture
from test_model_transport import configuration
from seraph_platform.verification_host import open_consumer
from seraph_platform.verification_delivery import VerificationDelivery

class PipelineVerificationCliTests(unittest.TestCase):
    def setUp(self):
        self.h=host_fixture.VerificationHostTests();self.h.setUp();self.addCleanup(self.h.doCleanups)
        self.native=self.h.fixture;self.root=Path(__file__).resolve().parents[1]
    def run_worker(self,*options):
        result=subprocess.run(self.worker_command(*options),
            cwd=self.root,capture_output=True,text=True,timeout=20,env={**os.environ,'PYTHONDONTWRITEBYTECODE':'1'})
        self.assertNotIn(self.native.token,result.stdout+result.stderr)
        return result
    def worker_command(self,*options,once=True):
        site=os.environ.get('SERAPH_PLATFORM_TEST_SITE')
        code="import sys,runpy;from pathlib import Path;site=Path(sys.argv.pop(1)).resolve();sys.path.insert(0,str(site));import seraph_platform;assert Path(seraph_platform.__file__).resolve().is_relative_to(site);runpy.run_module('seraph_platform.worker',run_name='__main__')"
        command=[sys.executable,'-I','-B','-c',code,site] if site else [sys.executable,'-B','-m','seraph_platform.worker']
        return command+['--database',str(self.native.store.path),'--principal',self.native.owner.principal_id,
            '--scope',self.native.scope,*(['--once'] if once else []),'--verification-config',str(self.h.config),*options]
    def test_no_network_opt_in_refuses_without_journal_or_database_changes(self):
        before=self.native.store.db.total_changes
        result=self.run_worker();self.assertEqual(result.returncode,2)
        self.assertEqual(json.loads(result.stdout)['reason'],'MODEL_DISABLED')
        self.assertFalse(self.h.journal.exists());self.assertEqual(self.native.store.db.total_changes,before)
    def test_existing_journal_lock_blocks_other_worker_then_releases(self):
        with open_consumer(self.h.config,scope_id=self.native.scope,enable_model_network=True):
            result=self.run_worker('--enable-model-network');self.assertEqual(result.returncode,3)
            self.assertEqual(json.loads(result.stdout)['reason'],'VERIFICATION_HOST_BUSY')
        with open_consumer(self.h.config,scope_id=self.native.scope,enable_model_network=True) as (_,check):check()
    def test_pending_report_stops_before_pipeline_and_keeps_original_intent(self):
        real=self.h.f.f.f.client;job=real.call('verification_claim',{})
        journal=VerificationDelivery(self.h.journal,real)
        try:journal.enqueue_report({'job_id':job['id'],'fencing_token':job['fencing_token'],'outcome':'uncertain',
            'confidence':.2,'evidence':[self.h.f.f.ref],'reason':'Synthetic pending proposal','apply_assessment':False})
        finally:journal.close()
        before=self.native.store.db.execute('SELECT count(*) FROM outbox').fetchone()[0]
        result=self.run_worker('--enable-model-network');self.assertEqual(result.returncode,3,result.stderr)
        self.assertEqual(json.loads(result.stdout)['reason'],'VERIFICATION_REPORT_PENDING')
        self.assertEqual(self.native.store.db.execute('SELECT count(*) FROM outbox').fetchone()[0],before)
        journal=VerificationDelivery(self.h.journal,real)
        try:self.assertEqual(journal.pending_report()['job_id'],job['id'])
        finally:journal.close()
    def test_real_subprocess_runs_pipeline_and_submits_only_proposal(self):
        outer=self;requests=[]
        class Handler(BaseHTTPRequestHandler):
            def log_message(self,*_):pass
            def do_POST(self):
                data=json.loads(self.rfile.read(int(self.headers['Content-Length'])));requests.append(self.path)
                response=({'model':'fixture-model','data':[{'index':i,'embedding':[1.,1.]} for i in range(len(data['input']))]}
                    if self.path.endswith('/embeddings') else {'choices':[{'finish_reason':'stop','message':{'content':json.dumps(outer.h.f.output)}}]})
                body=json.dumps(response).encode();self.send_response(200);self.send_header('Content-Type','application/json');self.send_header('Content-Length',str(len(body)));self.end_headers();self.wfile.write(body)
        server=HTTPServer(('127.0.0.1',0),Handler);thread=threading.Thread(target=server.serve_forever,kwargs={'poll_interval':.01},daemon=True);thread.start()
        try:
            self.h.f.settings.configure(self.native.owner,self.native.scope,values=configuration(f'http://127.0.0.1:{server.server_port}/v1'),expected_revision=1,reason='Synthetic worker provider',operation_id='worker-provider')
            self.h.values['model_revision']=2;self.h.save()
            result=self.run_worker('--enable-model-network');self.assertEqual(result.returncode,0,result.stdout+result.stderr)
            outcome=json.loads(result.stdout);self.assertEqual(outcome['verification']['state'],'reported')
            self.assertFalse(outcome['verification']['assessment_applied'])
            self.assertIn('/v1/chat/completions',requests)
            self.assertEqual(self.native.store.db.execute('SELECT count(*) FROM acceptances').fetchone()[0],0)
        finally:server.shutdown();thread.join(timeout=5);server.server_close()

    def test_sigterm_drains_inflight_report_releases_lock_and_leaves_next_task_unclaimed(self):
        outer=self;entered=threading.Event();release=threading.Event();requests=[]
        class Handler(BaseHTTPRequestHandler):
            def log_message(self,*_):pass
            def do_POST(self):
                data=json.loads(self.rfile.read(int(self.headers['Content-Length'])));requests.append(self.path)
                if self.path.endswith('/embeddings'):
                    response={'model':'fixture-model','data':[{'index':i,'embedding':[1.,1.]} for i in range(len(data['input']))]}
                else:
                    entered.set();release.wait(5)
                    response={'choices':[{'finish_reason':'stop','message':{'content':json.dumps(outer.h.f.output)}}]}
                body=json.dumps(response).encode();self.send_response(200);self.send_header('Content-Type','application/json');self.send_header('Content-Length',str(len(body)));self.end_headers();self.wfile.write(body)
        server=HTTPServer(('127.0.0.1',0),Handler);thread=threading.Thread(target=server.serve_forever,kwargs={'poll_interval':.01},daemon=True);thread.start();process=None
        try:
            values=configuration(f'http://127.0.0.1:{server.server_port}/v1');values['language']['timeout']=10
            self.h.f.settings.configure(self.native.owner,self.native.scope,values=values,expected_revision=1,reason='Synthetic drain provider',operation_id='drain-provider')
            self.h.values['model_revision']=2;self.h.save()
            process=subprocess.Popen(self.worker_command('--enable-model-network','--poll-seconds','.1',once=False),
                cwd=self.root,stdout=subprocess.PIPE,stderr=subprocess.PIPE,text=True,env={**os.environ,'PYTHONDONTWRITEBYTECODE':'1'})
            self.assertTrue(entered.wait(5),'Worker must reach actual model request')
            real=self.h.f.f.f.client
            source=real.call('source_record',{'system':'consumer','external_id':'next-task','content':'Second fictional source','operation_id':'next-source'})
            claim=real.call('assertion_create',{'body':{'text':'Second fictional claim'},'source_id':source['source_id'],'source_revision':1,'operation_id':'next-claim'})
            real.call('knowledge_feedback',{'assertion_id':claim['assertion_id'],'assertion_revision':1,'kind':'uncertain','reason':'Independent task','operation_id':'next-feedback'})
            result,status=self.h.run_host('status');self.assertEqual(result.returncode,3);self.assertEqual(status['reason'],'VERIFICATION_HOST_BUSY')
            process.terminate();release.set();stdout,stderr=process.communicate(timeout=10)
            self.assertEqual(process.returncode,0,stderr);self.assertNotIn(self.native.token,stdout+stderr)
            self.assertEqual(requests.count('/v1/chat/completions'),1)
            rows=real.call('verification_list',{'assertion_id':claim['assertion_id']})['items']
            self.assertEqual(len(rows),1);self.assertEqual(rows[0]['state'],'queued');self.assertEqual(rows[0]['attempts'],0)
            original=real.call('verification_list',{'assertion_id':self.h.f.f.claim['assertion_id'],'stage':'verify'})['items']
            self.assertEqual(original[0]['state'],'succeeded')
            _,status=self.h.run_host('status');self.assertEqual(status['state'],'no_pending_report')
            self.assertEqual(self.native.store.db.execute('SELECT count(*) FROM acceptances').fetchone()[0],0)
        finally:
            release.set()
            if process is not None and process.poll() is None:process.kill();process.communicate(timeout=5)
            server.shutdown();thread.join(timeout=5);server.server_close()
