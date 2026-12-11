"""Resident projection wire states retain citation and generation provenance."""
import copy,hashlib,secrets,threading,unittest
import test_resident_summary as fixtures
import test_mcp_knowledge_output as rpc_fixture
from seraph_platform import PlatformError
from seraph_platform.service import Credential,ToolService,local_server
from seraph_platform.tool_outputs import validate

class ResidentOutputTests(unittest.TestCase):
    def setUp(self):
        self.h=fixtures.ResidentTests();self.h.setUp();self.addCleanup(self.h.doCleanups);self.f=self.h.f
        self.token=secrets.token_urlsafe(32)
        credential=Credential(hashlib.sha256(self.token.encode()).hexdigest(),self.f.agent.principal_id,
            frozenset({self.f.scope}),self.f.store.clock()+300,frozenset({'read'}))
        self.service=ToolService(self.f.store,[credential]);self.server=local_server(self.service)
        thread=threading.Thread(target=self.server.serve_forever,kwargs={'poll_interval':.01},daemon=True);thread.start()
        def cleanup():self.server.shutdown();thread.join(timeout=5);self.server.server_close()
        self.addCleanup(cleanup)
    def rpc(self,version='2025-11-25'):
        # Reuse the real transport assertion, without inheriting its test cases.
        h=rpc_fixture.KnowledgeOutputTests();h.f=self
        return h.rpc('resident_summary_get',version=version)
    @property
    def scope(self):return self.f.scope
    def generate(self):self.h.enqueue();self.assertEqual(self.h.process()['state'],'succeeded')
    def test_missing_pending_and_ready_keep_exact_reports_without_model_calls_on_read(self):
        self.assertEqual(self.rpc()['state'],'missing');self.h.enqueue();self.assertEqual(self.rpc()['state'],'pending')
        self.assertEqual(self.h.process()['state'],'succeeded');before=self.f.store.db.total_changes;calls=self.h.model.calls
        for version in ('2025-11-25','2025-03-26'):
            value=self.rpc(version);self.assertEqual(value['state'],'ready');self.assertEqual(value['content'],'stable')
            self.assertEqual(value['references'],[self.h.ref]);self.assertEqual(value['skill']['revision'],0)
            self.assertFalse(value['independent_evidence']);self.assertFalse(value['agent_load_confirmed'])
        self.assertEqual(self.f.store.db.total_changes,before);self.assertEqual(self.h.model.calls,calls)
    def test_current_ready_generation_can_remain_while_newer_request_is_pending(self):
        self.generate();first=self.rpc();request=self.h.enqueue(operation_id='resident-output-new')
        before=self.f.store.db.total_changes;value=self.rpc()
        self.assertEqual(value['state'],'ready');self.assertEqual(value['job_id'],first['job_id'])
        self.assertEqual(value['latest_request']['job_id'],request['job_id'])
        self.assertGreater(value['latest_request']['generation'],value['generation'])
        self.assertEqual(self.f.store.db.total_changes,before)
    def test_failed_request_without_projection_is_not_a_ready_draft(self):
        self.h.model.mode='bad-json';self.h.enqueue();self.assertEqual(self.h.process()['state'],'failed')
        value=self.rpc();self.assertEqual(value['state'],'failed');self.assertIsNone(value['content'])
        self.assertNotIn('report',value);self.assertNotIn('job_id',value)
    def test_changed_evidence_hides_existing_content_and_report(self):
        self.generate();f=self.f
        f.store.record_source(f.admin,f.scope,system='test',external_id='1',content='Changed evidence',expected_revision=1,
            operation_id='resident-output-source-change')
        before=f.store.db.total_changes;value=self.rpc();self.assertEqual(value['state'],'stale')
        self.assertIsNone(value['content']);self.assertNotIn('report',value);self.assertNotIn('references',value)
        self.assertEqual(f.store.db.total_changes,before)
    def test_invalid_report_reference_offsets_provenance_or_generation_is_rejected(self):
        self.generate();value=self.rpc();bad_values=[]
        for update in ({'content':'invented'},{'generation':value['generation']+1},{'references':value['references']*2},
                {'independent_evidence':True},{'agent_load_confirmed':True}):
            bad=copy.deepcopy(value);bad.update(update);bad_values.append(bad)
        for update in ({'end':0},{'quote':'wrong length'},{'knowledge_reference':dict(self.h.ref,acceptance_revision=2)}):
            bad=copy.deepcopy(value);bad['report']['items'][0]['evidence'][0].update(update);bad_values.append(bad)
        for bad in bad_values:
            with self.assertRaises(PlatformError):validate('resident_summary_get',bad)
    def test_invalid_result_has_no_partial_draft_at_authenticated_mcp_boundary(self):
        import http.client,json
        from seraph_platform.core import encode
        self.generate();original,description=self.service.tools['resident_summary_get']
        def broken(*args,**kwargs):
            value=original(*args,**kwargs);value['content']='invented';return value
        self.service.tools['resident_summary_get']=(broken,description)
        conn=http.client.HTTPConnection('127.0.0.1',self.server.server_port,timeout=10)
        try:
            body=dict(jsonrpc='2.0',id=1,method='tools/call',params=dict(name='resident_summary_get',arguments=dict(scope_id=self.scope)))
            conn.request('POST','/mcp',encode(body),{'Authorization':'Bearer '+self.token,'Content-Type':'application/json',
                'Accept':'application/json, text/event-stream','MCP-Protocol-Version':'2025-11-25'})
            response=conn.getresponse();self.assertEqual(response.status,200);value=json.loads(response.read())['result']
            self.assertTrue(value['isError']);self.assertNotIn('structuredContent',value)
            self.assertEqual(value['content'][0]['text'],'OUTPUT_CONTRACT_INVALID')
        finally:conn.close()

    def test_live_identity_warning_keeps_original_citation_and_never_grants_truth(self):
        from seraph_platform.entity_redirects import EntityRedirects
        f=self.f;ids=[f.store.create_entity(f.admin,f.scope,namespace='resident-output',external_key=str(i),type_key='host',
            name='Synthetic host',operation_id='resident-output-entity-'+str(i))['entity_id'] for i in range(2)]
        key=self.h.ref['assertion_id']
        f.store.revise_assertion(f.admin,f.scope,key,body=dict(text='memory stable knowledge',subject_id=ids[0],predicate='hosts',object_entity_id=ids[1]),
            source_id=self.h.source['source_id'],source_revision=1,expected_revision=1,reason='Synthetic',operation_id='resident-output-structured')
        f.store.accept(f.admin,f.scope,key,assertion_revision=2,expected_assertion_revision=2,expected_acceptance_revision=1,
            reason='Synthetic',operation_id='resident-output-structured-accept')
        ref=dict(assertion_id=key,assertion_revision=2,acceptance_revision=2)
        f.pins.set(f.agent,f.scope,references=[ref],expected_revision=1,reason='Synthetic',operation_id='resident-output-structured-pin')
        self.h.enqueue(expected_pin_revision=2);self.assertEqual(self.h.process()['state'],'succeeded')
        with f.store.transaction():EntityRedirects(f.store)._append_in_transaction(f.admin,f.scope,source_id=ids[0],target_id=ids[1],
            state='active',expected_redirect_revision=0,expected_source_revision=1,expected_target_revision=1,
            reason='Synthetic',operation_id='resident-output-redirect')
        before=f.store.db.total_changes;calls=self.h.model.calls;value=self.rpc()
        self.assertEqual(value['state'],'ready');self.assertTrue(value['needs_verification'])
        self.assertEqual(value['identity_reviews'][0]['knowledge_reference'],ref)
        self.assertFalse(value['identity_reviews'][0]['entity_resolution']['identity_verification_transferred'])
        self.assertFalse(value['independent_evidence']);self.assertEqual(f.store.db.total_changes,before)
        self.assertEqual(self.h.model.calls,calls)
        bad=copy.deepcopy(value);bad['identity_reviews'][0]['knowledge_reference']['assertion_revision']=1
        with self.assertRaises(PlatformError):validate('resident_summary_get',bad)
