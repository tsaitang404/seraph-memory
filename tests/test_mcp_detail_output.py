"""Authenticated exact knowledge audits preserve distinct review/acceptance versions."""
import copy,unittest
import test_mcp_knowledge_output as fixtures
from seraph_platform import PlatformError
from seraph_platform.tool_outputs import validate

class DetailOutputTests(unittest.TestCase):
    def setUp(self):
        self.h=fixtures.KnowledgeOutputTests();self.h.setUp();self.addCleanup(self.h.doCleanups);self.f=self.h.f
    def test_unassessed_and_historical_detail_preserve_all_native_fields(self):
        key,source=self.h.fact('detail-output-original',subject_id=self.h.entity,predicate='metadata',object_value={'type':'json','value':{'nested':[None,False,3]}})
        self.f.store.accept(self.f.owner,self.f.scope,key,assertion_revision=1,expected_assertion_revision=1,
            expected_acceptance_revision=0,reason='Synthetic accept',operation_id='detail-output-accept')
        self.f.store.revise_assertion(self.f.owner,self.f.scope,key,body={'text':'detail-output-new'},source_id=source,
            source_revision=1,expected_revision=1,reason='Synthetic new',operation_id='detail-output-revise')
        before=self.f.store.db.total_changes
        for protocol in ('2025-11-25','2025-03-26'):
            old=self.h.rpc('knowledge_detail',dict(assertion_id=key,assertion_revision=1),version=protocol)
            current=self.h.rpc('knowledge_detail',dict(assertion_id=key),version=protocol)
            self.assertEqual(old['record']['body']['object_value']['value'],{'nested':[None,False,3]})
            self.assertEqual(old['acceptance']['accepted_revision'],1);self.assertEqual(current['record']['revision'],2)
            self.assertEqual(old['review']['current_assertion_revision'],2);self.assertIsNone(old['review']['confidence'])
            self.assertEqual([item['revision'] for item in old['history']],[2,1])
            self.assertFalse(old['endpoint_review']['recorded']);self.assertTrue(old['endpoint_dependencies']['applicable'])
            self.assertEqual(old['evidence'][0]['preview'],'detail-output-original')
        self.assertEqual(self.f.store.db.total_changes,before)
    def test_inconsistent_nested_versions_and_audits_are_rejected(self):
        key,_=self.h.fact('detail-output-invalid');value=self.h.rpc('knowledge_detail',dict(assertion_id=key))
        bad_values=[]
        for field,update in (('review',{'assertion_revision':2}),('identity_interpretation',{'body_fingerprint':'0'*64}),
                ('endpoint_dependencies',{'applicable':False}),('endpoint_review',{'assertion_id':'other'})):
            bad=copy.deepcopy(value);bad[field].update(update);bad_values.append(bad)
        bad=copy.deepcopy(value);bad['evidence']=[];bad_values.append(bad)
        bad=copy.deepcopy(value);bad['protected_content']=True;bad_values.append(bad)
        bad=copy.deepcopy(value);bad['history']*=2;bad_values.append(bad)
        for bad in bad_values:
            with self.assertRaises(PlatformError):validate('knowledge_detail',bad)
    def test_native_endpoint_approval_and_dependency_audits_are_preserved(self):
        import test_interpretation_decision as fixture
        from seraph_platform.knowledge_views import KnowledgeViews
        h=fixture.InterpretationDecisionTests();h.setUp();self.addCleanup(h.doCleanups)
        h.apply(h.source());before=h.store.db.total_changes
        value=KnowledgeViews(h.store).detail(h.f.admin,h.f.scope,assertion_id=h.aid)
        validate('knowledge_detail',value,arguments=dict(scope_id=h.f.scope,assertion_id=h.aid))
        self.assertTrue(value['endpoint_review']['recorded']);self.assertTrue(value['endpoint_review']['native_binding_verified'])
        self.assertFalse(value['endpoint_review']['knowledge_accepted']);self.assertEqual(value['endpoint_dependencies']['bindings_checked'],1)
        self.assertEqual(h.store.db.total_changes,before)
    def test_credential_redacted_display_has_no_endpoint_audits(self):
        key,_=self.h.fact('token: fictional-credential-for-unit-test')
        before=self.f.store.db.total_changes
        value=self.h.rpc('knowledge_detail',dict(assertion_id=key))
        self.assertTrue(value['protected_content']);self.assertEqual(value['record']['body']['text'],'[凭据规则命中，内容已隐藏]')
        for field in ('identity_interpretation','endpoint_review','endpoint_dependencies'):self.assertIsNone(value[field])
        self.assertEqual(self.f.store.db.total_changes,before)
    def test_stopped_source_detail_keeps_only_native_placeholder_and_masks_history(self):
        from seraph_platform.forgetting_requests import ForgettingRequests
        from seraph_platform.forgetting_stop import ForgettingStop
        source=self.f.store.record_source(self.f.owner,self.f.scope,system='detail-output',external_id='private',
            content='Synthetic stopped private detail',operation_id='detail-stop-source')['source_id']
        key=self.f.store.create_assertion(self.f.owner,self.f.scope,body={'text':'Synthetic stopped private detail'},
            source_id=source,source_revision=1,operation_id='detail-stop-claim')['assertion_id']
        requests=ForgettingRequests(self.f.store);review=requests.plans.preview(self.f.owner,self.f.scope,source_id=source)
        receipt=requests.record(self.f.owner,self.f.scope,review=review,reason='Synthetic',operation_id='detail-stop-request',confirm_record_only=True)
        ForgettingStop(requests).apply(self.f.owner,self.f.scope,request_id=receipt['receipt']['request_id'],expected_revision=1,
            review=review,reason='Synthetic stop',operation_id='detail-stop-apply',confirm_local_stop=True)
        before=self.f.store.db.total_changes;value=self.h.rpc('knowledge_detail',dict(assertion_id=key))
        self.assertTrue(value['protected_content']);self.assertTrue(value['record']['content_suppressed'])
        self.assertEqual(value['history'][0]['reason'],'[来源已停止使用]')
        from seraph_platform.core import encode
        self.assertNotIn('Synthetic stopped private detail',encode(value))
        for field in ('identity_interpretation','endpoint_review','endpoint_dependencies'):self.assertIsNone(value[field])
        self.assertEqual(self.f.store.db.total_changes,before)
    def test_nested_contract_failure_has_no_partial_detail_at_mcp_boundary(self):
        import test_mcp_record_output as records
        key,_=self.h.fact('detail-output-error');original,description=self.f.service.tools['knowledge_detail']
        def broken(*args,**kwargs):
            value=original(*args,**kwargs);value['review']['confidence']=1;return value
        self.f.service.tools['knowledge_detail']=(broken,description)
        result=records.RecordOutputTests.raw(self,'knowledge_detail',dict(assertion_id=key))
        self.assertTrue(result['isError']);self.assertNotIn('structuredContent',result)
        self.assertEqual(result['content'][0]['text'],'OUTPUT_CONTRACT_INVALID')

    def test_protected_content_cannot_carry_extra_body_data(self):
        key,_=self.h.fact('token: fictional-detail-schema-test')
        value=self.h.rpc('knowledge_detail',dict(assertion_id=key))
        bad=copy.deepcopy(value)
        # This matches the ordinary canonical body branch, so the cross-field
        # protected-content invariant must still reject it.
        bad['record']['body']=dict(kind='fact',text='[凭据规则命中，内容已隐藏]',polarity='positive',
            qualifiers={'leaked':'hidden metadata'},episode_id=None,valid_from=None,valid_until=None)
        with self.assertRaises(PlatformError):validate('knowledge_detail',bad)
