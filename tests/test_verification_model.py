"""Local injected model outputs; real memory API, no external provider."""
import json,unittest
from test_verification_consumer import ConsumerTests
from test_model_transport import configuration
from seraph_platform.models import ModelConfiguration
from seraph_platform.verification_model import VerificationModelEvaluator,SCHEMA
from seraph_platform.verification_consumer import VerificationConsumer
from seraph_platform.client import ClientError

class VerificationModelTests(unittest.TestCase):
    def setUp(self):
        self.f=ConsumerTests();self.f.setUp();self.addCleanup(self.f.doCleanups)
        f=self.f.f.fixture;self.settings=ModelConfiguration(f.store)
        self.settings.configure(f.owner,f.scope,values=configuration(),expected_revision=0,reason='Synthetic metadata',operation_id='model')
        self.output={'schema':SCHEMA,'outcome':'uncertain','confidence':.2,'reason':'Only one fictional source','citations':[{**self.f.ref,'quote':'Fictional evidence'}]}
    def adapter(self,callback=None):
        outer=self
        class Fake:
            enabled=True
            def language(self,values,*,instructions,content):
                outer.request=json.loads(content)
                if callback:callback()
                return json.dumps(outer.output)
        return VerificationModelEvaluator(self.f.f.client,model_revision=1,transport=Fake())
    def context(self):
        job=self.f.f.client.call('verification_claim',{})
        return self.f.f.client.call('verification_context',{'job_id':job['id']}),[self.f.f.client.call('source_get',self.f.ref)]
    def test_model_proposal_runs_through_consumer_without_applying_assessment(self):
        adapter=self.adapter();consumer=VerificationConsumer(self.f.f.client,adapter)
        result=consumer.run_once();self.assertEqual(result['state'],'reported');self.assertFalse(result['assessment_applied'])
        self.assertEqual(adapter.last_run['citation_count'],1)
        report=self.f.f.client.call('verification_get',{'job_id':result['job_id']})
        self.assertIn('Fictional evidence',report['result']['submission']['reason'])
        self.assertEqual(self.f.f.fixture.store.db.execute('SELECT count(*) FROM acceptances').fetchone()[0],0)
    def test_invented_quotes_and_schema_extensions_are_rejected(self):
        context,evidence=self.context()
        self.output['citations'][0]['quote']='Invented proof'
        with self.assertRaises(ClientError):self.adapter()(context,evidence,lambda:None)
        self.output['citations'][0]['quote']='Fictional evidence';self.output['apply_assessment']=True
        with self.assertRaises(ClientError):self.adapter()(context,evidence,lambda:None)
    def test_configuration_changed_during_generation_rejects_output(self):
        context,evidence=self.context();f=self.f.f.fixture
        def change():self.settings.configure(f.owner,f.scope,values=configuration(),expected_revision=1,reason='New revision',operation_id='model-change')
        with self.assertRaises(ClientError):self.adapter(change)(context,evidence,lambda:None)
    def test_network_disabled_by_default(self):
        context,evidence=self.context()
        with self.assertRaises(ClientError) as error:VerificationModelEvaluator(self.f.f.client,model_revision=1)(context,evidence,lambda:None)
        self.assertEqual(error.exception.code,'MODEL_DISABLED')

    def test_real_model_transport_uses_local_synthetic_provider(self):
        import threading
        from http.server import HTTPServer,BaseHTTPRequestHandler
        from seraph_platform.models import ModelTransport
        outer=self
        class Handler(BaseHTTPRequestHandler):
            def log_message(self,*args):pass
            def do_POST(self):
                outer.model_request=json.loads(self.rfile.read(int(self.headers['Content-Length'])))
                content=json.dumps({'choices':[{'finish_reason':'stop','message':{'content':json.dumps(outer.output)}}]}).encode()
                self.send_response(200);self.send_header('Content-Type','application/json');self.send_header('Content-Length',str(len(content)));self.end_headers();self.wfile.write(content)
        server=HTTPServer(('127.0.0.1',0),Handler)
        thread=threading.Thread(target=server.serve_forever,kwargs={'poll_interval':.01},daemon=True);thread.start()
        f=self.f.f.fixture
        try:
            self.settings.configure(f.owner,f.scope,values=configuration(f'http://127.0.0.1:{server.server_port}/v1'),expected_revision=1,reason='Synthetic provider only',operation_id='local-provider')
            adapter=VerificationModelEvaluator(self.f.f.client,model_revision=2,transport=ModelTransport(enabled=True))
            result=VerificationConsumer(self.f.f.client,adapter).run_once()
            self.assertEqual(result['state'],'reported');self.assertFalse(result['assessment_applied'])
            self.assertEqual(self.model_request['messages'][0]['role'],'system')
            self.assertEqual(self.model_request['messages'][1]['role'],'user')
            self.assertFalse(self.model_request['stream'])
            self.assertEqual(f.store.db.execute('SELECT count(*) FROM acceptances').fetchone()[0],0)
        finally:server.shutdown();thread.join(timeout=5);server.server_close()

    def test_credential_lines_are_masked_before_model_input(self):
        context,evidence=self.context()
        evidence[0]['content']+='\npassword: synthetic-private-value\n'
        self.adapter()(context,evidence,lambda:None)
        self.assertNotIn('synthetic-private-value',json.dumps(self.request))
        self.output['citations'][0]['quote']='password: synthetic-private-value'
        with self.assertRaises(ClientError):self.adapter()(context,evidence,lambda:None)

def load_tests(loader,tests,pattern):return loader.loadTestsFromTestCase(VerificationModelTests)
