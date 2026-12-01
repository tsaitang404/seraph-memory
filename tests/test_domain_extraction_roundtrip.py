"""Complete synthetic HTTP extraction -> stable existing entity/relationship IDs."""
import json,threading
from http.server import HTTPServer,BaseHTTPRequestHandler
from test_platform_core import PlatformCase
from test_model_transport import configuration
from seraph_platform.models import ModelConfiguration,ModelTransport
from seraph_platform.worker import PipelineWorker,L1_SYSTEM
from seraph_platform.core import digest

class DomainExtractionRoundtripTests(PlatformCase):
    def test_rephrased_sources_share_relation_keep_quotes_and_preserve_polarity_and_time(self):
        ids={}
        for name in ('service.example','host.example'):
            ids[name]=self.store.create_entity(self.admin,self.scope,namespace='domain',external_key=name,type_key='domain',name=name,operation_id=self.op())['entity_id']
        requests=[]
        class Handler(BaseHTTPRequestHandler):
            def log_message(self,*_):pass
            def do_POST(self):
                raw=json.loads(self.rfile.read(int(self.headers['Content-Length'])))
                if self.path.endswith('/embeddings'):
                    response={'model':'fixture-model','data':[{'index':i,'embedding':[1.,1.]} for i in range(len(raw['input']))]}
                else:
                    request=json.loads(raw['messages'][1]['content']);requests.append(request)
                    entities={e['name']:e['id'] for e in request['entities']};quote=request['source'].strip()
                    body={'text':quote,'subject_id':entities['service.example'],'predicate':'runs_on','object_entity_id':entities['host.example']}
                    if 'does not' in quote:body['polarity']='negative'
                    if '2020' in quote:body['valid_from']='2020-01-01T00:00:00Z'
                    output={'schema':'seraph.extraction/1','facts':[{'body':body,'evidence':{'start':0,'end':len(quote),'quote':quote}}]}
                    response={'choices':[{'finish_reason':'stop','message':{'content':json.dumps(output)}}]}
                payload=json.dumps(response).encode();self.send_response(200);self.send_header('Content-Type','application/json');self.send_header('Content-Length',str(len(payload)));self.end_headers();self.wfile.write(payload)
        server=HTTPServer(('127.0.0.1',0),Handler);thread=threading.Thread(target=server.serve_forever,kwargs={'poll_interval':.01},daemon=True);thread.start()
        try:
            ModelConfiguration(self.store).configure(self.admin,self.scope,values=configuration(f'http://127.0.0.1:{server.server_port}/v1'),expected_revision=0,reason='Synthetic extraction provider',operation_id=self.op())
            worker=PipelineWorker(self.store,transport=ModelTransport(enabled=True))
            def ingest(external,quote):
                self.store.record_source(self.admin,self.scope,system=L1_SYSTEM,external_id=external,content=quote,operation_id=self.op())
                for _ in range(4):worker.step(self.admin,self.scope)
            ingest('one','service.example runs on host.example.')
            first=self.store.db.execute('SELECT id FROM assertions').fetchone()[0]
            ingest('two','host.example provides hosting for service.example.')
            self.assertEqual(self.store.db.execute('SELECT count(*) FROM entities').fetchone()[0],2)
            self.assertEqual(self.store.db.execute('SELECT count(*) FROM assertions').fetchone()[0],1)
            self.assertEqual(self.store.db.execute('SELECT count(*) FROM assertion_revisions').fetchone()[0],1)
            record=self.store.get_assertion(self.admin,self.scope,first)
            self.assertEqual(record['body']['subject_id'],ids['service.example'])
            self.assertEqual(record['body']['object_entity_id'],ids['host.example'])
            self.assertEqual(len(record['evidence']),2)
            self.assertEqual(self.store.db.execute('SELECT count(*) FROM extraction_claims WHERE assertion_id=?',(first,)).fetchone()[0],2)
            spans=self.store.db.execute('''SELECT c.span_start,c.span_end,c.quote_digest,r.content
                FROM extraction_claims c JOIN source_revisions r ON r.source_id=c.source_id
                AND r.revision=c.source_revision AND r.scope_id=c.scope_id WHERE c.assertion_id=?''',(first,)).fetchall()
            quotes={row['content'][row['span_start']:row['span_end']] for row in spans}
            self.assertEqual(quotes,{'service.example runs on host.example.','host.example provides hosting for service.example.'})
            for row in spans:self.assertEqual(row['quote_digest'],digest(row['content'][row['span_start']:row['span_end']]))
            calls=len(requests)
            for _ in range(3):worker.step(self.admin,self.scope)
            self.assertEqual(len(requests),calls)
            ingest('negative','service.example does not run on host.example.')
            self.assertEqual(self.store.db.execute('SELECT count(*) FROM assertions').fetchone()[0],2)
            ingest('historical','In 2020 service.example ran on host.example.')
            self.assertEqual(self.store.db.execute('SELECT count(*) FROM assertions').fetchone()[0],2)
            results=[json.loads(row[0]) for row in self.store.db.execute("SELECT result_json FROM jobs WHERE kind='knowledge.extract' AND state='succeeded'")]
            self.assertTrue(any(any(item['reason']=='IDENTITY_AMBIGUOUS' for item in result['review']) for result in results))
            self.assertEqual(len(self.store.get_assertion(self.admin,self.scope,first)['evidence']),2)
            self.assertEqual(self.store.db.execute('SELECT count(*) FROM acceptances').fetchone()[0],0)
            self.assertEqual({e['id'] for request in requests for e in request['entities']},set(ids.values()))
        finally:server.shutdown();thread.join(timeout=5);server.server_close()
