"""Frozen weak extraction hints through actual loopback MCP protocols."""
import hashlib
import http.client
import json
import threading
import unittest
import test_extraction_alias_binding as fixtures
import test_mcp_record_output as raw_wire
from seraph_platform.service import ToolService, Credential, local_server
from seraph_platform.entity_aliases import SYSTEM


class ExtractionAliasWireTests(unittest.TestCase):
    def setUp(self):
        self.h=fixtures.ExtractionAliasBindingTests();self.h.setUp();self.addCleanup(self.h.doCleanups);self.f=self.h.f
        self.f.token='t'*43
        credential=Credential(hashlib.sha256(self.f.token.encode()).hexdigest(),self.f.agent.principal_id,frozenset({self.f.scope}),self.f.clock.now+600)
        self.f.service=ToolService(self.f.store,credentials=(credential,));self.f.service.extraction.transport=self.h.api.transport
        self.f.server=local_server(self.f.service);thread=threading.Thread(target=self.f.server.serve_forever,daemon=True);thread.start()
        def close():self.f.server.shutdown();thread.join(3);self.f.server.server_close()
        self.addCleanup(close)
    def args(self):return dict(source_id=self.h.h.source['source_id'],source_revision=1,model_revision=1)
    def rpc(self,name,args=None,version='2025-11-25'):
        from seraph_platform.core import encode
        connection=http.client.HTTPConnection('127.0.0.1',self.f.server.server_port,timeout=10)
        try:
            body=dict(jsonrpc='2.0',id=1,method='tools/call',params=dict(name=name,arguments=dict(scope_id=self.f.scope,**(args or {}))))
            connection.request('POST','/mcp',encode(body).encode(),{'Authorization':'Bearer '+self.f.token,'Content-Type':'application/json','Accept':'application/json, text/event-stream','MCP-Protocol-Version':version})
            response=connection.getresponse();self.assertEqual(response.status,200);result=json.loads(response.read())['result'];self.assertFalse(result['isError'],result['content']);value=json.loads(result['content'][0]['text'])
            # Existing extraction tools have no typed outputSchema and return
            # JSON text in both protocols; structuredContent is not required.
            if version=='2025-03-26':self.assertNotIn('structuredContent',result)
            elif 'structuredContent' in result:self.assertEqual(result['structuredContent'],value)
            return value
        finally:connection.close()
    def test_both_protocols_freeze_same_context_and_weak_endpoint_stays_held(self):
        outer=self
        class Language:
            def language(self,config,*,instructions,content):
                request=json.loads(content);outer.assertEqual(request['entities'],[]);hints=request['weak_entity_candidates'];outer.assertFalse(hints['identity_proven']);hint=hints['items'][0];segment=request['segments'][0];quote=segment['text']
                return json.dumps(dict(schema='seraph.extraction/1',facts=[dict(body=dict(text=quote,subject_id=hint['entity_id'],predicate='runs',object_value=dict(type='string',value='service')),evidence=dict(segment_id=segment['id'],quote=quote))]))
        self.f.service.extraction.transport=Language()
        job=self.rpc('extraction_enqueue',self.args());before=list(self.f.store.db.iterdump());self.assertEqual(self.rpc('extraction_enqueue',self.args(),version='2025-03-26'),job);self.assertEqual(list(self.f.store.db.iterdump()),before)
        result=self.rpc('extraction_run_one');self.assertEqual(result['state'],'succeeded');self.assertEqual(result['result']['ingested'],[]);self.assertEqual(result['result']['review'][0]['reason'],'ENTITY_ID_UNRESOLVED');self.assertEqual(self.f.store.db.execute('SELECT COUNT(*) FROM assertions').fetchone()[0],0)
        before=list(self.f.store.db.iterdump());saved=self.rpc('extraction_get',dict(job_id=job['id']));self.assertEqual(self.rpc('extraction_get',dict(job_id=job['id']),version='2025-03-26'),saved);self.assertEqual(saved['payload'],job['payload']);self.assertEqual(list(self.f.store.db.iterdump()),before)
    def test_alias_edit_supersedes_queued_job_without_model_call(self):
        job=self.rpc('extraction_enqueue',self.args());self.h.aliases(['Host B']);self.assertEqual(self.rpc('extraction_run_one'),dict(state='idle'));self.assertEqual(self.h.calls,[])
        saved=self.rpc('extraction_get',dict(job_id=job['id']));self.assertEqual(saved['state'],'superseded');self.assertEqual(saved['payload']['alias_context']['candidates']['items'][0]['display_alias'],'Host A')
    def test_stopped_alias_payload_cannot_be_read_via_mcp(self):
        from seraph_platform.forgetting_requests import ForgettingRequests
        from seraph_platform.forgetting_stop import ForgettingStop
        job=self.rpc('extraction_enqueue',self.args());self.rpc('extraction_run_one');f=self.f
        sid=f.store.db.execute('SELECT id FROM sources WHERE system=? AND external_id=?',(SYSTEM,self.h.entity)).fetchone()[0]
        requests=ForgettingRequests(f.store);review=requests.plans.preview(f.admin,f.scope,source_id=sid);record=requests.record(f.admin,f.scope,review=review,reason='Synthetic alias stop',operation_id='mcp-extract-alias-stop-record',confirm_record_only=True)
        ForgettingStop(requests).apply(f.admin,f.scope,request_id=record['receipt']['request_id'],expected_revision=1,review=review,reason='Synthetic stop',operation_id='mcp-extract-alias-stop',confirm_local_stop=True)
        before=list(f.store.db.iterdump());result=raw_wire.RecordOutputTests.raw(self,'extraction_get',dict(job_id=job['id']));self.assertTrue(result['isError']);self.assertEqual(result['content'][0]['text'],'SOURCE_USE_BLOCKED');self.assertNotIn('Host A',json.dumps(result));self.assertEqual(list(f.store.db.iterdump()),before)
        fresh=self.rpc('extraction_enqueue',self.args());self.assertNotEqual(fresh['id'],job['id']);self.assertEqual(fresh['payload']['alias_context']['candidates']['items'],[]);self.assertEqual(fresh['payload']['alias_context']['candidates']['inventory_scope'],'usable_alias_sources')
        self.assertEqual(self.rpc('extraction_run_one')['state'],'succeeded');self.assertEqual(self.rpc('extraction_get',dict(job_id=fresh['id']))['state'],'succeeded')
