"""Storage coverage is not evidence eligibility or provider execution proof."""
from copy import deepcopy
from contextlib import closing
import hashlib,http.client,json,secrets,threading,unittest
from unittest.mock import patch
from test_vector_index import VectorTests
from seraph_platform import PlatformError,PlatformStore
from seraph_platform.models import ModelConfiguration
from seraph_platform.service import Credential,ToolService,local_server
from seraph_platform.tool_outputs import validate,metadata
from seraph_platform.vector_status import VectorIndexStatus


class VectorIndexStatusTests(unittest.TestCase):
    def setUp(self):
        self.f=VectorTests();self.f.setUp();self.addCleanup(self.f.doCleanups)
        self.status=VectorIndexStatus(self.f.store)

    def get(self,scope=None):
        value=self.status.get(self.f.agent,scope or self.f.scope)
        validate('vector_index_status',value,arguments={'scope_id':scope or self.f.scope})
        return value

    def test_unconfigured_and_empty_storage_are_explicit_without_model(self):
        f=self.f;scope=f.store.create_scope(f.admin,'Unconfigured')
        f.store.set_grants(f.admin,f.agent.principal_id,scope,['read'])
        before=f.store.db.total_changes;calls=f.transport.calls
        result=self.get(scope)
        self.assertEqual(result['configuration'],{'configured':False,'model_revision':0,'embedding_generation':0,'dimensions':None})
        self.assertEqual(result['storage']['total_rows'],0)
        self.assertEqual(result['layers']['L2']['revision_heads'],0)
        configured=self.get();self.assertTrue(configured['configuration']['configured'])
        self.assertEqual(configured['layers']['L2'],{'revision_heads':2,'stored_vectors':0,'missing_vectors':2})
        self.assertEqual(f.store.db.total_changes,before);self.assertEqual(f.transport.calls,calls)

    def test_current_and_accepted_old_revisions_are_counted_separately(self):
        f=self.f;f.build()
        f.store.accept(f.admin,f.scope,f.dog['assertion_id'],assertion_revision=1,expected_assertion_revision=1,
                       expected_acceptance_revision=0,reason='Fixture',operation_id='accept')
        f.store.revise_assertion(f.admin,f.scope,f.dog['assertion_id'],body={'text':'dog revised'},
            source_id=f.source['source_id'],source_revision=1,expected_revision=1,reason='Fixture',operation_id='revise')
        result=self.get()
        self.assertEqual(result['layers']['L2']['stored_vectors'],0)
        self.assertEqual(result['layers']['L3'],{'revision_heads':1,'stored_vectors':1,'missing_vectors':0})
        f.build(expected_assertion_revision=2,operation='new-vector')
        self.assertEqual(self.get()['layers']['L2']['stored_vectors'],1)
        self.assertEqual(self.get()['storage']['total_rows'],2)

    def test_model_generation_change_retains_history_without_claiming_coverage(self):
        f=self.f;f.build()
        f.values['embedding']['model']='next-space'
        ModelConfiguration(f.store).configure(f.admin,f.scope,values=f.values,expected_revision=1,
            reason='Fixture',operation_id='new-model')
        result=self.get()
        self.assertEqual(result['configuration']['embedding_generation'],2)
        self.assertEqual(result['storage'],{'total_rows':1,'current_generation_rows':0,'other_generation_rows':1})
        self.assertEqual(result['layers']['L2']['missing_vectors'],2)

    def test_stopped_evidence_does_not_turn_storage_metadata_into_recall(self):
        from seraph_platform.trust import EvidenceTrust
        f=self.f;f.build()
        EvidenceTrust(f.store).source_attest(f.admin,f.scope,f.source['source_id'],source_revision=1,
            expected_attestation_revision=0,status='retracted',origin_family='fixture',origin_ref='synthetic',
            reason='Stop evidence',operation_id='stop')
        result=self.get()
        self.assertEqual(result['layers']['L2']['stored_vectors'],1)
        self.assertFalse(result['recall_eligibility_checked']);self.assertFalse(result['vector_integrity_checked'])
        self.assertEqual(f.index.search(f.agent,f.scope,query='dog')['total'],0)

    def test_scope_and_revocation_are_rechecked_and_bad_envelopes_rejected(self):
        f=self.f;private=f.store.create_scope(f.admin,'Private')
        with self.assertRaises(PlatformError):self.get(private)
        value=self.get()
        for mutate in (lambda v:v['layers']['L2'].update(stored_vectors=9),
                       lambda v:v['storage'].update(total_rows=3),
                       lambda v:v.update(scope_id=private),lambda v:v.update(recall_eligibility_checked=True)):
            invalid=deepcopy(value);mutate(invalid)
            with self.assertRaises(PlatformError):validate('vector_index_status',invalid,arguments={'scope_id':f.scope})
        f.store.set_grants(f.admin,f.agent.principal_id,f.scope,[])
        with self.assertRaises(PlatformError):self.get()

    def test_model_change_during_read_uses_one_consistent_snapshot(self):
        f=self.f;f.build();other=PlatformStore(f.store.path);self.addCleanup(other.close)
        original=ModelConfiguration._get;changed=[]
        def concurrent(api,scope):
            value=original(api,scope)
            if api.store is f.store and not changed:
                changed.append(True);values=deepcopy(f.values);values['embedding']['model']='concurrent-space'
                ModelConfiguration(other).configure(f.admin,f.scope,values=values,expected_revision=1,
                    reason='Concurrent fixture',operation_id='concurrent')
            return value
        with patch.object(ModelConfiguration,'_get',concurrent):result=self.get()
        self.assertEqual(result['configuration']['embedding_generation'],1)
        self.assertEqual(result['layers']['L2']['stored_vectors'],1)
        self.assertEqual(self.get()['configuration']['embedding_generation'],2)
        self.assertEqual(self.get()['layers']['L2']['stored_vectors'],0)

    def test_authenticated_mcp_and_catalog_expose_readonly_closed_world_status(self):
        from seraph_platform.mcp import VERSIONS
        f=self.f;token=secrets.token_urlsafe(32)
        credential=Credential(hashlib.sha256(token.encode()).hexdigest(),f.agent.principal_id,
                              frozenset({f.scope}),f.store.clock()+300,frozenset({'read'}))
        service=ToolService(f.store,[credential],model_transport=f.transport)
        descriptor=next(row for row in service.native_descriptors(credential,scope_id=f.scope) if row['name']=='vector_index_status')
        self.assertEqual(descriptor['outputSchema'],metadata('vector_index_status')['outputSchema'])
        self.assertTrue(descriptor['annotations']['readOnlyHint']);self.assertFalse(descriptor['annotations']['openWorldHint'])
        capabilities=service.call(credential,'memory_capabilities',{'scope_id':f.scope})
        self.assertIn('vector_index_status',{row['name'] for row in capabilities['groups']['L2']})
        server=local_server(service);thread=threading.Thread(target=server.serve_forever,kwargs={'poll_interval':.01},daemon=True);thread.start()
        expected=self.get();calls=f.transport.calls;before=f.store.db.total_changes
        try:
            for version in VERSIONS:
                with closing(http.client.HTTPConnection('127.0.0.1',server.server_port,timeout=10)) as connection:
                    connection.request('POST','/mcp',json.dumps({'jsonrpc':'2.0','id':'status','method':'tools/call',
                        'params':{'name':'vector_index_status','arguments':{'scope_id':f.scope}}}),
                        {'Authorization':'Bearer '+token,'Content-Type':'application/json','Accept':'application/json, text/event-stream','MCP-Protocol-Version':version})
                    response=connection.getresponse();result=json.loads(response.read())['result']
                    self.assertEqual(response.status,200);self.assertFalse(result['isError'],result)
                    self.assertEqual(json.loads(result['content'][0]['text']),expected)
        finally:server.shutdown();thread.join();server.server_close()
        self.assertEqual(f.transport.calls,calls);self.assertEqual(f.store.db.total_changes,before)


def load_tests(loader,tests,pattern):
    return loader.loadTestsFromTestCase(VectorIndexStatusTests)
