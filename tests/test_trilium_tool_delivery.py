"""Authenticated MCP delivery against a local CAS companion, never production."""
import hashlib
import http.client
import json
import threading
import unittest
from seraph_platform.service import ToolService,Credential,local_server
import test_trilium_delivery as fixtures


class ToolDeliveryTests(unittest.TestCase):
    def setUp(self):
        self.f=fixtures.DeliveryTests();self.f.setUp();self.addCleanup(self.f.doCleanups)
        self.token='synthetic-tool-delivery-token-123456789'
        self.credential=Credential(hashlib.sha256(self.token.encode()).hexdigest(),self.f.session.principal_id,
                                  frozenset([self.f.scope]),self.f.store.clock()+3600)

    def service(self,write=False):
        return ToolService(self.f.store,[self.credential],trilium_resolver=lambda _:self.f.remote.token,
                           trilium_read_enabled=True,trilium_write_enabled=write)

    def start(self,service):
        server=local_server(service)
        thread=threading.Thread(target=server.serve_forever,kwargs={'poll_interval':.01},daemon=True)
        thread.start()
        def stop():server.shutdown();thread.join(5);server.server_close()
        self.addCleanup(stop)
        self.server=server

    def call(self,name,**arguments):
        connection=http.client.HTTPConnection('127.0.0.1',self.server.server_port,timeout=5)
        try:
            connection.request('POST','/mcp',json.dumps({'jsonrpc':'2.0','id':1,'method':'tools/call',
                'params':{'name':name,'arguments':dict(scope_id=self.f.scope,**arguments)}}),
                {'Authorization':'Bearer '+self.token,'Content-Type':'application/json',
                 'Accept':'application/json, text/event-stream','MCP-Protocol-Version':'2025-11-25'})
            response=connection.getresponse();self.assertEqual(response.status,200)
            result=json.loads(response.read())['result']
            return result['isError'],result['content'][0]['text']
        finally:connection.close()

    def value(self,name,**args):
        error,text=self.call(name,**args);self.assertFalse(error,text);return json.loads(text)

    def test_mcp_stage_enqueue_delivery_confirmation_and_retry(self):
        self.start(self.service(write=True))
        staged=self.value('trilium_push_stage',plan_id=self.f.base.plan,configuration_revision=1,
                          reason='Reviewed local proposal',operation_id='stage')
        self.assertEqual(staged['intent_id'],self.f.intent)
        intent=self.value('trilium_push_get',intent_id=self.f.intent)
        self.assertEqual(intent['expected_content'],self.f.base.raw)
        job=self.value('trilium_push_enqueue',intent_id=self.f.intent,operation_id='tool-enqueue')
        done=self.value('trilium_push_run_one')
        self.assertEqual(done['id'],job['id']);self.assertEqual(done['state'],'succeeded')
        self.assertEqual(done['result']['state'],'confirmed');self.assertEqual(self.f.writes(),1)
        self.assertIsNone(self.value('trilium_push_run_one'))
        self.assertEqual(job,self.value('trilium_push_enqueue',intent_id=self.f.intent,operation_id='tool-enqueue'))
        self.assertEqual(self.call('trilium_push_confirm',intent_id=self.f.intent,operation_id='new-confirm'),
                         (True,'REVISION_CONFLICT'))
        self.assertEqual(self.f.writes(),1)

    def test_default_host_write_gate_keeps_queue_and_remote_unchanged(self):
        self.start(self.service())
        self.value('trilium_push_enqueue',intent_id=self.f.intent,operation_id='tool-enqueue')
        self.assertEqual(self.call('trilium_push_run_one'),(True,'TRILIUM_DELIVERY_DISABLED'))
        self.assertEqual(self.f.remote.calls,[])
        self.assertEqual(self.f.store.db.execute("SELECT state FROM jobs WHERE kind='trilium.push/1'").fetchone()[0],'queued')

    def test_human_remote_change_is_not_overwritten(self):
        self.start(self.service(write=True))
        original=self.f.remote.reply['content']+'<p>Manual concurrent edit</p>'
        self.f.remote.reply.update(content=original,blob_id='human-change')
        self.value('trilium_push_enqueue',intent_id=self.f.intent,operation_id='tool-enqueue')
        result=self.value('trilium_push_run_one')
        self.assertEqual(result['state'],'failed');self.assertEqual(self.f.writes(),1)
        self.assertEqual(self.f.remote.reply['content'],original)
        attempt=self.f.store.db.execute('SELECT id FROM trilium_push_attempts').fetchone()[0]
        self.assertEqual(self.value('trilium_push_reconcile',attempt_id=attempt)['state'],'conflict')
        self.assertEqual(self.f.writes(),1)

    def test_host_write_cannot_enable_without_read_resolver(self):
        with self.assertRaises(ValueError):ToolService(self.f.store,[self.credential],trilium_write_enabled=True)
        with self.assertRaises(ValueError):ToolService(self.f.store,[self.credential],trilium_read_enabled=True,trilium_write_enabled=True)

    def test_confirm_observed_target_without_sending_and_receipt_replay(self):
        self.start(self.service())
        intent=self.f.delivery.intents.get(self.f.session,self.f.scope,intent_id=self.f.intent)
        self.f.remote.reply.update(content=intent['target_content'],blob_id='externally-applied-target')
        confirmed=self.value('trilium_push_confirm',intent_id=self.f.intent,operation_id='tool-confirm')
        self.assertEqual(confirmed['state'],'confirmed')
        calls=len(self.f.remote.calls)
        self.assertEqual(confirmed,self.value('trilium_push_confirm',intent_id=self.f.intent,operation_id='tool-confirm'))
        self.assertEqual(len(self.f.remote.calls),calls)
        self.assertEqual(self.f.writes(),0)

    def test_all_network_tools_disabled_by_default(self):
        self.start(ToolService(self.f.store,[self.credential]))
        self.assertEqual(self.call('trilium_push_confirm',intent_id=self.f.intent,operation_id='disabled-confirm'),
                         (True,'TRILIUM_HOST_READ_DISABLED'))
        self.assertEqual(self.call('trilium_push_reconcile',attempt_id='missing-attempt'),
                         (True,'TRILIUM_HOST_READ_DISABLED'))
        self.assertEqual(self.call('trilium_push_run_one'),(True,'TRILIUM_DELIVERY_DISABLED'))
        self.assertEqual(self.f.remote.calls,[])

    def test_cli_write_gate_requires_read_gate_before_loading_credentials(self):
        from seraph_platform.service import main
        from unittest.mock import patch
        import contextlib,io
        with contextlib.redirect_stderr(io.StringIO()),patch('seraph_platform.service.load_credentials') as load:
            self.assertEqual(main(['--database',str(self.f.base.f.path),'--credentials','missing',
                                   '--enable-trilium-write']),1)
        load.assert_not_called()
