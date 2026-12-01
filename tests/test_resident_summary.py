"""Synthetic grounded resident model drafts, private queue metadata and atomic commits."""
import json,sqlite3
import unittest
import test_context_pins as fixtures
from test_model_transport import configuration
from seraph_platform import PlatformStore,PlatformError
from seraph_platform.resident_summary import ResidentSummary,KIND
from seraph_platform.models import ModelConfiguration
from seraph_platform.service import ToolService

class FakeModel:
    def __init__(self):self.calls=0;self.hook=None;self.mode='valid'
    def language(self,values,*,instructions,content):
        self.calls+=1;request=json.loads(content)
        if self.hook:self.hook()
        if self.mode=='bad-json':return '{broken'
        segment=request['segments'][0];quote='stable'
        evidence={'segment_id':segment['id'],'quote':quote}
        if self.mode=='bad-quote':evidence['quote']='invented quote'
        if self.mode=='cross-claim':evidence={'start':0,'end':len(request['source']),'quote':request['source']}
        return json.dumps({'schema':'seraph.compression/1','items':[{'text':quote,'evidence':[evidence]}]})
    def embedding(self,values,texts):return [[1.0,0.0] for _ in texts]

class ResidentTests(unittest.TestCase):
    def setUp(self):
        self.f=fixtures.PinTests();self.f.setUp();self.addCleanup(self.f.doCleanups)
        f=self.f;self.ref,self.source=f.accepted();f.save([self.ref])
        f.store.set_grants(f.admin,f.agent.principal_id,f.scope,['read','write','work'])
        ModelConfiguration(f.store).configure(f.admin,f.scope,values=configuration(),expected_revision=0,reason='Synthetic configuration',operation_id='resident-model')
        self.model=FakeModel();self.api=ResidentSummary(f.store,transport=self.model)
    def enqueue(self,**kwargs):
        args=dict(expected_pin_revision=1,expected_model_revision=1,operation_id='resident-request',target_chars=64);args.update(kwargs)
        return self.api.enqueue(self.f.agent,self.f.scope,**args)
    def process(self):return self.api.run_one(self.f.agent,self.f.scope)
    def get(self):return self.api.get(self.f.agent,self.f.scope)

    def test_success_replay_private_provenance_and_no_second_knowledge(self):
        f=self.f;counts=[f.store.db.execute('SELECT count(*) FROM '+t).fetchone()[0] for t in ('sources','assertions','entities')]
        job=self.enqueue();self.assertEqual(self.enqueue(),job)
        raw=f.store.db.execute('SELECT payload_json,input_versions_json FROM jobs WHERE id=?',(job['job_id'],)).fetchone()
        self.assertNotIn(self.ref['assertion_id'],str(tuple(raw)));self.assertNotIn('memory stable knowledge',str(tuple(raw)))
        self.assertEqual(self.get()['state'],'pending');result=self.process();self.assertEqual(result['state'],'succeeded')
        ready=self.get();self.assertEqual(ready['state'],'ready');self.assertEqual(ready['content'],'stable')
        self.assertFalse(ready['independent_evidence']);self.assertEqual(ready['report']['items'][0]['evidence'][0]['knowledge_reference'],self.ref)
        self.assertEqual(self.process()['state'],'idle');self.assertEqual(self.model.calls,1)
        self.assertEqual(self.api.get(f.admin,f.scope)['state'],'missing')
        self.assertEqual([f.store.db.execute('SELECT count(*) FROM '+t).fetchone()[0] for t in ('sources','assertions','entities')],counts)
        with self.assertRaises(sqlite3.IntegrityError):f.store.db.execute('DELETE FROM resident_summaries')
        before=f.store.db.total_changes;self.get();self.assertEqual(f.store.db.total_changes,before)

    def test_disabled_or_other_owner_worker_does_not_claim_or_call_model(self):
        f=self.f;job=self.enqueue()
        self.assertEqual(ResidentSummary(f.store).run_one(f.agent,f.scope)['reason'],'MODEL_DISABLED')
        self.assertEqual(self.api.run_one(f.admin,f.scope)['state'],'idle')
        row=f.store.db.execute('SELECT state,attempts FROM jobs WHERE id=?',(job['job_id'],)).fetchone()
        self.assertEqual(tuple(row),('queued',0));self.assertEqual(self.model.calls,0)

    def test_invalid_output_has_no_projection_or_ready_claim(self):
        for index,mode in enumerate(('bad-json','bad-quote')):
            self.model.mode=mode;self.enqueue(operation_id='bad-'+str(index))
            self.assertEqual(self.process()['state'],'failed');self.assertEqual(self.get()['state'],'failed')
        self.assertEqual(self.f.store.db.execute('SELECT count(*) FROM resident_summaries').fetchone()[0],0)

    def test_changed_pins_before_and_during_model_do_not_publish(self):
        f=self.f;self.enqueue()
        f.pins.set(f.agent,f.scope,references=[],expected_revision=1,reason='Synthetic clear',operation_id='resident-clear')
        self.assertEqual(self.process()['state'],'failed');self.assertEqual(self.model.calls,0)
        f.pins.set(f.agent,f.scope,references=[self.ref],expected_revision=2,reason='Synthetic reselect',operation_id='resident-reselect')
        self.enqueue(expected_pin_revision=3,operation_id='resident-new')
        self.model.hook=lambda:f.pins.set(f.agent,f.scope,references=[],expected_revision=3,reason='Concurrent clear',operation_id='resident-concurrent-clear')
        self.assertEqual(self.process()['state'],'failed');self.assertIsNone(self.get()['content'])
        self.assertEqual(f.store.db.execute('SELECT count(*) FROM resident_summaries').fetchone()[0],0)

    def test_model_configuration_change_supersedes_without_summary(self):
        f=self.f;self.enqueue()
        self.model.hook=lambda:ModelConfiguration(f.store).configure(f.admin,f.scope,values=configuration(),expected_revision=1,reason='Synthetic model change',operation_id='resident-model-change')
        self.assertEqual(self.process()['state'],'superseded');self.assertIsNone(self.get()['content'])

    def test_final_task_write_failure_rolls_back_content_head_and_event(self):
        f=self.f;self.enqueue()
        f.store.db.execute("CREATE TRIGGER fail_resident BEFORE UPDATE OF state ON jobs WHEN NEW.kind='memory.resident_summary' AND NEW.state='succeeded' BEGIN SELECT RAISE(ABORT,'synthetic'); END")
        with self.assertRaises(sqlite3.IntegrityError):self.process()
        self.assertEqual(f.store.db.execute('SELECT count(*) FROM resident_summaries').fetchone()[0],0)
        self.assertEqual(f.store.db.execute('SELECT count(*) FROM resident_summary_heads').fetchone()[0],0)
        self.assertFalse(f.store.db.execute("SELECT 1 FROM outbox WHERE event_type='resident.summary_created'").fetchall())

    def test_older_completion_never_replaces_newer_generation(self):
        self.enqueue();self.enqueue(operation_id='resident-second')
        def concurrent():
            self.model.hook=None
            self.assertEqual(self.process()['state'],'succeeded')
        self.model.hook=concurrent
        self.assertEqual(self.process()['state'],'succeeded');self.assertEqual(self.get()['generation'],2)
        self.assertEqual(self.model.calls,2)

    def test_stale_body_hidden_and_maintenance_impact_is_metadata_only(self):
        f=self.f;self.enqueue();self.process()
        f.store.record_source(f.admin,f.scope,system='test',external_id='1',content='Changed evidence',expected_revision=1,operation_id='resident-source-change')
        result=self.get();self.assertEqual(result['state'],'stale');self.assertIsNone(result['content']);self.assertNotIn('report',result)
        impact=self.api.source_impact(f.admin,f.scope,source_id=self.source['source_id'])
        self.assertEqual(impact['retained_generated_summaries'],1);self.assertFalse(impact['content_returned'])
        with self.assertRaises(PlatformError):self.api.source_impact(f.agent,f.scope,source_id=self.source['source_id'])

    def test_source_stop_hides_projection_and_fences_opaque_pending_job(self):
        f=self.f;self.enqueue();self.process();pending=self.enqueue(operation_id='resident-pending')
        service=ToolService(f.store,[]);plan=service.forgetting_plans.preview(f.admin,f.scope,source_id=self.source['source_id'])
        request=service.forgetting_requests.record(f.admin,f.scope,review=plan,reason='Synthetic local stop only',operation_id='resident-stop-intent',confirm_record_only=True)['receipt']
        service.forgetting_stop.apply(f.admin,f.scope,request_id=request['request_id'],expected_revision=1,review=plan,reason='Stop local use',operation_id='resident-local-stop',confirm_local_stop=True)
        self.assertEqual(self.get()['state'],'stale');self.assertIsNone(self.get()['content'])
        self.assertEqual(f.store.db.execute('SELECT state FROM jobs WHERE id=?',(pending['job_id'],)).fetchone()[0],'superseded')

    def test_quotes_cannot_span_two_knowledge_versions(self):
        f=self.f;fact,_=f.add('another stable memory claim')
        f.store.accept(f.admin,f.scope,fact['assertion_id'],assertion_revision=1,expected_assertion_revision=1,expected_acceptance_revision=0,reason='Synthetic acceptance',operation_id='resident-second-accept')
        second={'assertion_id':fact['assertion_id'],'assertion_revision':1,'acceptance_revision':1}
        f.pins.set(f.agent,f.scope,references=[self.ref,second],expected_revision=1,reason='Two fixed facts',operation_id='resident-two-pins')
        self.enqueue(expected_pin_revision=2);self.model.mode='cross-claim'
        self.assertEqual(self.process()['error_code'],'EVIDENCE_REQUIRED')

    def test_database_rejects_cross_scope_evidence_and_queue_bindings(self):
        f=self.f;job=self.enqueue();other=f.store.create_scope(f.admin,'Other resident scope')
        source=f.store.record_source(f.admin,other,system='fixture',external_id='other',content='Unrelated synthetic source',operation_id='other-resident-source')
        with self.assertRaises(sqlite3.IntegrityError):f.store.db.execute('INSERT INTO resident_summary_evidence VALUES (?,?,?,?)',(job['job_id'],other,source['source_id'],1))
        with f.store.transaction():
            external=self.api.queue._enqueue(other,kind=KIND,dedupe_key='wrong-scope',payload={'resident_summary_request':'wrong-key'},input_versions=[])
        row=list(f.store.db.execute('SELECT * FROM resident_summary_requests WHERE job_id=?',(job['job_id'],)).fetchone())
        row[0]=external['id'];row[1]='wrong-key';row[4]=2
        with self.assertRaises(sqlite3.IntegrityError):f.store.db.execute('INSERT INTO resident_summary_requests VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?)',row)

    def test_enqueue_failure_rolls_back_opaque_job_request_links_and_receipt(self):
        f=self.f;before=f.store.db.execute('SELECT count(*) FROM jobs').fetchone()[0]
        f.store.db.execute("CREATE TRIGGER fail_resident_link BEFORE INSERT ON resident_summary_evidence BEGIN SELECT RAISE(ABORT,'synthetic'); END")
        with self.assertRaises(sqlite3.IntegrityError):self.enqueue()
        self.assertEqual(f.store.db.execute('SELECT count(*) FROM jobs').fetchone()[0],before)
        self.assertEqual(f.store.db.execute('SELECT count(*) FROM resident_summary_requests').fetchone()[0],0)
        self.assertFalse(f.store.db.execute("SELECT 1 FROM operations WHERE operation_id='resident-request'").fetchall())

    def test_pipeline_consumes_only_explicit_owned_request(self):
        from seraph_platform.worker import PipelineWorker
        f=self.f;self.enqueue();step=PipelineWorker(f.store,transport=self.model).step(f.agent,f.scope)
        self.assertEqual(step['resident_summary']['state'],'succeeded')
        self.assertEqual(self.get()['state'],'ready')

    def test_real_authenticated_api_and_synthetic_http_model_complete_request(self):
        import hashlib,secrets,threading
        from http.server import BaseHTTPRequestHandler,HTTPServer
        from seraph_platform.models import ModelTransport
        from seraph_platform.service import Credential,local_server
        from seraph_platform.client import PlatformClient
        import time
        f=self.f;f.store.clock=time.time;received=[];fake=FakeModel()
        class Handler(BaseHTTPRequestHandler):
            def log_message(self,*args):pass
            def do_POST(self):
                data=json.loads(self.rfile.read(int(self.headers['Content-Length'])))
                if self.path.endswith('/embeddings'):
                    response={'model':'fixture-model','data':[{'index':i,'embedding':[1.0,0.0]} for i in range(len(data['input']))]}
                else:
                    content=data['messages'][-1]['content'];received.append(json.loads(content))
                    output=fake.language({},instructions='',content=content)
                    response={'choices':[{'message':{'content':output},'finish_reason':'stop'}]}
                raw=json.dumps(response).encode()
                self.send_response(200);self.send_header('Content-Type','application/json');self.send_header('Content-Length',str(len(raw)));self.end_headers();self.wfile.write(raw)
        provider=HTTPServer(('127.0.0.1',0),Handler);pt=threading.Thread(target=provider.serve_forever,kwargs={'poll_interval':.01},daemon=True);pt.start()
        token=secrets.token_urlsafe(32)
        service=ToolService(f.store,[Credential(hashlib.sha256(token.encode()).hexdigest(),f.agent.principal_id,frozenset({f.scope}),f.store.clock()+1000)],model_transport=ModelTransport(enabled=True))
        server=local_server(service);st=threading.Thread(target=server.serve_forever,kwargs={'poll_interval':.01},daemon=True);st.start()
        try:
            ModelConfiguration(f.store).configure(f.admin,f.scope,values=configuration('http://127.0.0.1:'+str(provider.server_port)+'/v1'),expected_revision=1,reason='Synthetic loopback model',operation_id='resident-http-model')
            client=PlatformClient('http://127.0.0.1:'+str(server.server_port),f.scope,'secret://synthetic-resident',lambda _:token)
            job=client.call('resident_summary_enqueue',{'expected_pin_revision':1,'expected_model_revision':2,'operation_id':'resident-http','target_chars':64})
            self.assertEqual(client.call('resident_summary_run_one',{})['state'],'succeeded')
            ready=client.call('resident_summary_get',{})
            self.assertEqual(ready['job_id'],job['job_id']);self.assertEqual(ready['content'],'stable')
            before=f.store.db.total_changes
            context=client.call('memory_context_build',{'task':'memory','include_resident_summary':True})
            self.assertEqual(context['schema'],'seraph.memory-context/2')
            self.assertEqual([item['section'] for item in context['items']],['resident_summary'])
            self.assertEqual(context['items'][0]['ref']['job_id'],job['job_id'])
            original=client.call('memory_context_build',{'task':'memory'})
            self.assertEqual(original['schema'],'seraph.memory-context/1')
            self.assertEqual(original['items'][0]['content'],'memory stable knowledge')
            self.assertEqual(f.store.db.total_changes,before)
            self.assertEqual(len(received),1);self.assertEqual(received[0]['source'],'memory stable knowledge')
            self.assertNotIn('profile',received[0]);self.assertNotIn('conversation',received[0])
            import subprocess
            from pathlib import Path
            from test_pipeline_worker import WorkerTests
            client.call('resident_summary_enqueue',{'expected_pin_revision':1,'expected_model_revision':2,'operation_id':'resident-cli-failure','target_chars':64})
            fake.mode='bad-json'
            completed=subprocess.run(WorkerTests.worker_command(self)+['--database',str(f.store.path),'--principal',f.agent.principal_id,'--scope',f.scope,'--once','--enable-model-network'],capture_output=True,text=True,timeout=10,cwd=Path(__file__).resolve().parents[1])
            self.assertEqual(completed.returncode,1,completed.stdout+completed.stderr)
            status=json.loads(completed.stdout);self.assertEqual(status['resident_summary'],'failed')
            self.assertNotIn('stable',completed.stdout)

        finally:
            server.shutdown();st.join();server.server_close();provider.shutdown();pt.join();provider.server_close()

    def test_model_call_releases_database_for_another_connection(self):
        f=self.f;self.enqueue();other=PlatformStore(f.store.path)
        try:
            self.model.hook=lambda:other.record_source(f.admin,f.scope,system='fixture',external_id='parallel',content='Independent synthetic write',operation_id='parallel-write')
            self.assertEqual(self.process()['state'],'succeeded')
        finally:other.close()
