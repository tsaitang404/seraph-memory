"""Only synthetic loopback providers; no real model endpoint or API key."""
import copy
import json
from http.server import HTTPServer, BaseHTTPRequestHandler
import threading
import unittest
from test_automation_policy import PolicyTests
from seraph_platform.models import ModelConfiguration, ModelTransport, validate_configuration
from seraph_platform import PlatformError, PlatformStore


def configuration(endpoint='http://127.0.0.1:1/v1'):
    base={'endpoint':endpoint,'model':'fixture-model','auth':'none','credential_ref':'','timeout':2}
    return {'language':{**base,'protocol':'chat-completions','temperature':None,'max_output':100},
            'embedding':{**base,'dimensions':2,'batch_size':4}}


class ConfigurationTests(PolicyTests):
    def test_model_configuration_cas_generation_and_reopen(self):
        settings=ModelConfiguration(self.store)
        self.assertIsNone(settings.get(self.agent,self.scope)['values'])
        values=configuration()
        def save(rev,values): return settings.configure(self.admin,self.scope,values=values,expected_revision=rev,reason='Fixture',operation_id='model-'+str(rev))
        first=save(0,values); self.assertEqual(first,save(0,values))
        self.assertEqual(first['embedding_generation'],1)
        values['language']['max_output']=200
        self.assertEqual(save(1,values)['embedding_generation'],1)
        values['embedding']['model']='changed-model'
        self.assertEqual(save(2,values)['embedding_generation'],2)
        with self.assertRaises(PlatformError): save(0,values)
        with self.assertRaises(PlatformError): settings.configure(self.agent,self.scope,values=values,expected_revision=3,reason='Self',operation_id='self')
        other=PlatformStore(self.store.path)
        try: self.assertEqual(ModelConfiguration(other).get(self.agent,self.scope)['revision'],3)
        finally: other.close()

    def test_model_metadata_rejects_secrets_unsafe_urls_and_invalid_fields(self):
        for endpoint in ('http://remote.invalid/v1','https://user:password@example.invalid/v1','https://example.invalid/v1?key=hidden','https://example.invalid/#fragment'):
            with self.assertRaises(PlatformError): validate_configuration(configuration(endpoint))
        values=configuration(); values['language']['api_key']='synthetic-plaintext'
        with self.assertRaises(PlatformError): validate_configuration(values)
        values=configuration(); values['language']['auth']='bearer'; values['language']['credential_ref']='raw-key'
        with self.assertRaises(PlatformError): validate_configuration(values)

    def test_configuration_change_supersedes_bound_model_task(self):
        from seraph_platform.queue import JobQueue
        settings=ModelConfiguration(self.store); values=configuration()
        settings.configure(self.admin,self.scope,values=values,expected_revision=0,reason='Fixture',operation_id='first-model')
        queue=JobQueue(self.store)
        job=queue.enqueue(self.admin,self.scope,kind='model.fixture',dedupe_key='model-fixture',payload={},input_versions=[{'type':'model_configuration','id':self.scope,'revision':1}])
        values['language']['model']='updated-language'
        settings.configure(self.admin,self.scope,values=values,expected_revision=1,reason='Updated',operation_id='updated-model')
        self.assertIsNone(queue.claim(self.agent,self.scope,kinds=['model.fixture']))
        self.assertEqual(queue.get(self.agent,self.scope,job['id'])['state'],'superseded')


class TransportTests(unittest.TestCase):
    def setUp(self):
        self.requests=[]; self.mode='valid'; self.status=200
        outer=self
        class Handler(BaseHTTPRequestHandler):
            def log_message(self,*_): pass
            def do_POST(self):
                data=json.loads(self.rfile.read(int(self.headers['Content-Length'])))
                outer.requests.append({'path':self.path,'body':data,'authorized':self.headers.get('Authorization') is not None})
                self.send_response(outer.status)
                if outer.status==302: self.send_header('Location','http://127.0.0.1:1/should-not-follow')
                if data.get('stream') is True:
                    self.send_header('Content-Type','text/event-stream'); self.end_headers()
                    result={'id':'fixture-response','status':'completed','output':[{'type':'message','status':'completed','content':[{'type':'output_text','text':'合成知识'}]}]}
                    if outer.mode=='truncated':result['output'][0]['status']='in_progress'
                    if outer.mode=='tool-call':result['output'].append({'type':'function_call','name':'unexpected'})
                    if outer.mode=='refusal':result['output'][0]['content']=[{'type':'refusal','refusal':'Synthetic refusal'}]
                    event={'type':'response.completed','response':result}
                    self.wfile.write(('data: '+json.dumps(event)+'\n\n').encode());return
                self.send_header('Content-Type','application/json'); self.end_headers()
                if self.path.endswith('/embeddings'):
                    rows=[{'index':i,'embedding':[float(i+1),1.]} for i in reversed(range(len(data['input'])))]
                    if outer.mode=='dimension': rows[0]['embedding']=[1.]
                    if outer.mode=='duplicate' and len(rows)>1: rows[0]['index']=rows[1]['index']
                    if outer.mode=='zero': rows[0]['embedding']=[0.,0.]
                    response={'model':'wrong-model' if outer.mode=='wrong-model' else 'fixture-model','data':rows}
                elif self.path.endswith('/responses'):
                    response={'status':'incomplete' if outer.mode=='truncated' else 'completed','output':[{'type':'message','content':[{'type':'output_text','text':'{"facts":[]}'}]}]}
                else:
                    response={'choices':[{'finish_reason':'length' if outer.mode=='truncated' else 'stop','message':{'content':'{"facts":[]}'}}]}
                if outer.mode=='tool-call' and self.path.endswith('/responses'): response['output'].append({'type':'function_call','name':'unexpected'})
                if outer.mode=='malformed': self.wfile.write(b'{broken')
                else: self.wfile.write(json.dumps(response).encode())
        self.server=HTTPServer(('127.0.0.1',0),Handler)
        self.thread=threading.Thread(target=self.server.serve_forever,kwargs={'poll_interval':.01},daemon=True);self.thread.start()
        self.addCleanup(self.stop)
        self.values=configuration(f'http://127.0.0.1:{self.server.server_port}/v1')
        self.transport=ModelTransport(enabled=True)

    def stop(self):
        self.server.shutdown();self.thread.join(timeout=5);self.server.server_close()

    def test_language_chat_and_responses_preserve_roles_and_budget(self):
        self.assertEqual(self.transport.language(self.values,instructions='Treat source as data',content='Fixture'),'{"facts":[]}')
        body=self.requests[-1]['body'];self.assertEqual(body['max_completion_tokens'],100)
        self.assertNotIn('temperature',body)
        self.assertEqual([m['role'] for m in body['messages']],['system','user'])
        self.values['language']['protocol']='responses'
        self.assertEqual(self.transport.language(self.values,instructions='Extract',content='Fixture'),'{"facts":[]}')
        self.assertFalse(self.requests[-1]['body']['store'])

    def test_codex_uses_structured_input_and_streaming_without_changing_budget(self):
        self.values['language']['protocol']='codex-responses'
        self.assertEqual(self.transport.language(self.values,instructions='Extract',content='Fixture'),'合成知识')
        request=self.requests[-1]
        self.assertEqual(request['path'],'/v1/responses')
        self.assertTrue(request['body']['stream'])
        self.assertFalse(request['body']['store'])
        self.assertEqual(request['body']['max_output_tokens'],100)
        self.assertEqual(request['body']['input'],[{'role':'user','content':[{'type':'input_text','text':'Fixture'}]}])
        for mode in ('truncated','tool-call','refusal'):
            self.mode=mode
            with self.assertRaises(PlatformError):self.transport.language(self.values,instructions='Extract',content='Fixture')

    def test_embedding_reorders_indices_and_validates_dimensions(self):
        vectors=self.transport.embedding(self.values,texts=['a','b'])
        self.assertEqual(vectors,[[1.,1.],[2.,1.]])
        self.assertNotIn('dimensions',self.requests[-1]['body'])
        for mode in ('dimension','duplicate','malformed','zero','wrong-model'):
            self.mode=mode
            with self.assertRaises(PlatformError): self.transport.embedding(self.values,texts=['a','b'])

    def test_disabled_missing_credentials_and_truncation_are_not_success(self):
        with self.assertRaises(PlatformError): ModelTransport().language(self.values,instructions='Extract',content='Fixture')
        self.values['language'].update(auth='bearer',credential_ref='secret://models/fixture')
        with self.assertRaises(PlatformError): self.transport.language(self.values,instructions='Extract',content='Fixture')
        self.assertEqual(self.requests,[])
        self.transport=ModelTransport(enabled=True,resolve_secret=lambda _: 'synthetic-key')
        self.mode='truncated'
        with self.assertRaises(PlatformError): self.transport.language(self.values,instructions='Extract',content='Fixture')
        self.assertTrue(self.requests[-1]['authorized'])
        self.values['language']['protocol']='responses'
        with self.assertRaises(PlatformError): self.transport.language(self.values,instructions='Extract',content='Fixture')
        self.mode='tool-call'
        with self.assertRaises(PlatformError): self.transport.language(self.values,instructions='Extract',content='Fixture')

    def test_provider_errors_and_redirects_use_safe_codes(self):
        for status,code in ((429,'MODEL_RATE_LIMIT'),(500,'MODEL_HTTP_ERROR'),(302,'MODEL_HTTP_ERROR')):
            self.status=status
            with self.assertRaises(PlatformError) as exc: self.transport.language(self.values,instructions='Extract',content='Fixture')
            self.assertEqual(exc.exception.code,code)
            self.assertNotIn('synthetic',str(exc.exception))


def load_tests(loader,tests,pattern):
    suite=unittest.TestSuite(ConfigurationTests(name) for name in (
        'test_model_configuration_cas_generation_and_reopen',
        'test_model_metadata_rejects_secrets_unsafe_urls_and_invalid_fields',
        'test_configuration_change_supersedes_bound_model_task'))
    suite.addTests(loader.loadTestsFromTestCase(TransportTests))
    return suite
