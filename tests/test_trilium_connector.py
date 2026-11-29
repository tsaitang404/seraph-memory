import hashlib
import json
import threading
import unittest
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

from seraph_platform.client import ClientError
from seraph_platform.trilium_connector import TriliumConnector
import test_trilium_html_observation as fixtures


class ConnectorTests(unittest.TestCase):
    def setUp(self):
        self.reply={'protocol':'seraph.trilium-cas/1','note_id':'fixtureNote','blob_id':'blob1','content':'<p>中文</p>'}
        self.status=200
        self.raw=None
        self.respond=None
        self.drop_write_reply=False
        self.calls=[]
        self.token='synthetic-fixture-token-123456789'
        owner=self
        class Handler(BaseHTTPRequestHandler):
            def do_POST(self):
                payload=json.loads(self.rfile.read(int(self.headers['Content-Length'])))
                owner.calls.append((self.path,self.headers['Authorization'],self.headers['Content-Type'],
                    payload))
                body=owner.raw if owner.raw is not None else json.dumps(owner.reply).encode()
                status=owner.status
                if owner.respond:
                    status,value=owner.respond(payload)
                    body=json.dumps(value).encode()
                if owner.drop_write_reply and payload['action']=='compare_replace':
                    owner.drop_write_reply=False;self.close_connection=True;return
                self.send_response(status)
                self.send_header('Content-Type','application/json')
                self.send_header('Content-Length',str(len(body)))
                if owner.status==307:self.send_header('Location','/stolen')
                self.end_headers();self.wfile.write(body)
            def log_message(self,*args):pass
        self.server=ThreadingHTTPServer(('127.0.0.1',0),Handler)
        self.thread=threading.Thread(target=self.server.serve_forever,kwargs={'poll_interval':.01},daemon=True)
        self.thread.start()
        self.endpoint=f'http://127.0.0.1:{self.server.server_port}/custom/seraph'
        self.client=TriliumConnector(self.endpoint,'instance','secret://trilium',lambda _:self.token)

    def tearDown(self):
        self.server.shutdown();self.thread.join(5);self.server.server_close()

    def test_read_only_transport_hash_and_live_credential_resolution(self):
        result=self.client.observe('fixtureNote')
        self.assertEqual(result.content_hash,hashlib.sha256(self.reply['content'].encode()).hexdigest())
        self.assertEqual(result.binding_id,self.client.binding_id)
        self.token='rotated-synthetic-fixture-token'
        self.client.observe('fixtureNote')
        self.assertEqual(self.calls[-1][1],'Bearer '+self.token)
        self.assertTrue(all(call[2]=='text/plain; charset=utf-8' and call[3]['action']=='observe' for call in self.calls))

    def test_redirect_auth_errors_and_bad_responses_fail_without_retry_or_body_leak(self):
        for status,expected in [(307,'TRILIUM_REMOTE_ERROR'),(401,'TRILIUM_AUTHENTICATION'),(404,'TRILIUM_NOTE_UNAVAILABLE')]:
            self.status=status
            with self.assertRaises(ClientError) as caught:self.client.observe('fixtureNote')
            self.assertEqual(str(caught.exception),expected)
        self.assertEqual(len(self.calls),3)
        self.status=200
        for reply in [{**self.reply,'note_id':'other'}, {**self.reply,'extra':True},
                      {**self.reply,'blob_id':'bad\nversion'}]:
            self.reply=reply
            with self.assertRaises(ClientError) as caught:self.client.observe('fixtureNote')
            self.assertEqual(caught.exception.code,'TRILIUM_RESPONSE_INVALID')
        self.raw=b'{"protocol":1,"protocol":2}'
        with self.assertRaises(ClientError):self.client.observe('fixtureNote')

    def test_endpoint_guards(self):
        for endpoint in ['http://example.com/custom/seraph',self.endpoint+'?token=secret',self.endpoint+'\n',
                         self.endpoint.replace('/custom/seraph','/%2e%2e/route')]:
            with self.assertRaises(ClientError):TriliumConnector(endpoint,'instance','secret://ref',lambda _:self.token)
        self.assertEqual(self.calls,[])

    def test_write_gate_capabilities_and_lost_reply_do_not_retry(self):
        args=dict(note_id='fixtureNote',expected_blob_id='blob1',expected_content=self.reply['content'],content='<p>Target</p>')
        with self.assertRaises(ClientError) as caught:self.client.compare_replace(**args)
        self.assertEqual(caught.exception.code,'TRILIUM_WRITES_DISABLED');self.assertEqual(self.calls,[])
        capabilities=dict(protocol='seraph.trilium-cas/1',write_enabled=True,atomic_observe=True,
            concurrency='synchronous_transaction',replay='desired_state',operation_ledger=False)
        def respond(payload):
            if payload['action']=='capabilities':return 200,capabilities
            if payload['action']=='observe':return 200,self.reply
            if self.reply['content']==payload['content']:
                return 200,dict(note_id='fixtureNote',blob_id=self.reply['blob_id'],state='already_current')
            if self.reply['content']!=payload['expected_content'] or self.reply['blob_id']!=payload['expected_blob_id']:
                return 409,dict(error='NOTE_CHANGED')
            self.reply.update(content=payload['content'],blob_id='newblob')
            return 200,dict(note_id='fixtureNote',blob_id='newblob',state='updated')
        self.respond=respond
        client=TriliumConnector(self.endpoint,'instance','secret://trilium',lambda _:self.token,allow_writes=True)
        self.drop_write_reply=True
        with self.assertRaises(ClientError) as caught:client.compare_replace(**args)
        self.assertEqual(caught.exception.code,'TRILIUM_TRANSPORT_ERROR')
        self.assertEqual(sum(call[3]['action']=='compare_replace' for call in self.calls),1)
        self.assertEqual(client.observe('fixtureNote').content,args['content'])
        self.assertEqual(client.compare_replace(**args)['state'],'already_current')
        capabilities['write_enabled']=False
        count=len(self.calls)
        with self.assertRaises(ClientError) as caught:client.compare_replace(**args)
        self.assertEqual(caught.exception.code,'TRILIUM_REMOTE_WRITES_DISABLED')
        self.assertEqual(len(self.calls),count+1)

    def test_observe_prepares_persistent_plan_without_applying_l3(self):
        fixture=fixtures.HTMLObservationTests()
        fixture.setUp()
        try:
            current=fixture.sync.get(fixture.session,fixture.scope,mapping_id=fixture.mapping)
            self.reply.update(note_id=current['note_id'],content=fixture.html())
            client=TriliumConnector(self.endpoint,current['instance_id'],'secret://trilium',lambda _:self.token)
            before=fixture.store.get_accepted(fixture.session,fixture.scope,fixture.fact)
            args=dict(mapping_id=fixture.mapping,expected_revision=current['revision'],operation_id='connector-observe')
            prepared=client.prepare_mapping(fixture.sync,fixture.session,fixture.scope,**args)
            self.assertEqual(prepared,client.prepare_mapping(fixture.sync,fixture.session,fixture.scope,**args))
            observed=fixture.sync.get_html_observation(fixture.session,fixture.scope,plan_id=prepared['plan_id'])
            self.assertEqual(observed['content'],self.reply['content'])
            self.assertEqual(before,fixture.store.get_accepted(fixture.session,fixture.scope,fixture.fact))
            count=len(self.calls)
            with self.assertRaises(ClientError):self.client.prepare_mapping(fixture.sync,fixture.session,fixture.scope,**args)
            self.assertEqual(len(self.calls),count)
        finally:
            fixture.tearDown()
            fixture.doCleanups()
