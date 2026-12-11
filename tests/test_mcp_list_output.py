"""Audit lists keep precise revisions, unknown confidence and bounded previews."""
import copy,unittest
import test_mcp_knowledge_output as fixtures
from seraph_platform import PlatformError
from seraph_platform.review import KnowledgeReview
from seraph_platform.tool_outputs import validate

class ListOutputTests(unittest.TestCase):
    def setUp(self):
        self.h=fixtures.KnowledgeOutputTests();self.h.setUp();self.addCleanup(self.h.doCleanups);self.f=self.h.f
    def test_authenticated_paging_modern_and_legacy_is_readonly(self):
        for index in range(3):self.h.fact('list-output-'+str(index))
        before=self.f.store.db.total_changes
        for version in ('2025-11-25','2025-03-26'):
            first=self.h.rpc('knowledge_list',dict(limit=2),version=version)
            second=self.h.rpc('knowledge_list',dict(limit=2,after=first['next_after']),version=version)
            self.assertEqual(first['total'],3);self.assertIsNone(second['next_after'])
            keys=[item['assertion_id'] for item in first['items']+second['items']]
            self.assertEqual(len(keys),3);self.assertEqual(keys,sorted(set(keys)))
            self.assertTrue(first['audit_view']);self.assertIsNone(first['items'][0]['review']['confidence'])
        self.assertEqual(self.f.store.db.total_changes,before)
    def test_confidence_filter_excludes_unknown_and_old_acceptance_stays_separate(self):
        key,source=self.h.fact('list-output-assessed');self.h.fact('list-output-unknown')
        self.f.store.accept(self.f.owner,self.f.scope,key,assertion_revision=1,expected_assertion_revision=1,
            expected_acceptance_revision=0,reason='Synthetic',operation_id='list-output-accept')
        self.f.store.revise_assertion(self.f.owner,self.f.scope,key,body={'text':'list-output-candidate'},source_id=source,
            source_revision=1,expected_revision=1,reason='Synthetic',operation_id='list-output-revise')
        KnowledgeReview(self.f.store).assess(self.f.owner,self.f.scope,key,assertion_revision=2,expected_review_revision=0,
            status='verified',confidence=.8,evidence=[dict(source_id=source,source_revision=1)],reason='Synthetic',operation_id='list-output-assess')
        before=self.f.store.db.total_changes
        value=self.h.rpc('knowledge_list',dict(min_confidence=0,status='verified',kind='fact'))
        self.assertEqual(len(value['items']),1);item=value['items'][0]
        self.assertEqual((item['revision'],item['accepted_revision']),(2,1));self.assertEqual(item['review']['confidence'],.8)
        self.assertEqual(item['body']['text'],'list-output-candidate');self.assertEqual(self.f.store.db.total_changes,before)
    def test_preview_truncation_keeps_typed_json_and_detail_keeps_original(self):
        key,source=self.h.fact('list-output-long')
        self.f.store.revise_assertion(self.f.owner,self.f.scope,key,body=dict(text='长'*1200,subject_id=self.h.entity,
            predicate='metadata',object_value={'type':'json','value':{'nested':[None,False,4]}}),source_id=source,
            source_revision=1,expected_revision=1,reason='Synthetic',operation_id='list-output-long-revise')
        value=self.h.rpc('knowledge_list')['items'][0]
        self.assertTrue(value['text_truncated']);self.assertEqual(len(value['body']['text']),1000)
        self.assertEqual(value['body']['object_value']['value'],{'nested':[None,False,4]})
        detail=self.h.rpc('knowledge_detail',dict(assertion_id=key));self.assertEqual(len(detail['record']['body']['text']),1200)
    def test_protected_preview_omits_dependency_audits(self):
        self.h.fact('token: fictional-list-output-secret')
        value=self.h.rpc('knowledge_list')['items'][0]
        self.assertTrue(value['protected_content']);self.assertIsNone(value['endpoint_dependencies'])
        self.assertEqual(set(value['body']),{'kind','text'})
        self.assertEqual(value['body']['text'],'[凭据规则命中，内容已隐藏]')
    def test_bad_pagination_acceptance_and_review_metadata_are_rejected(self):
        self.h.fact('list-output-bad');value=self.h.rpc('knowledge_list');bad_values=[]
        for update in ({'total':0},{'next_after':'wrong'},{'items':value['items']*2},{'audit_view':False}):
            bad=copy.deepcopy(value);bad.update(update);bad_values.append(bad)
        for update in ({'acceptance_revision':1},{'accepted_revision':1},{'text_truncated':True},{'protected_content':True}):
            bad=copy.deepcopy(value);bad['items'][0].update(update);bad_values.append(bad)
        bad=copy.deepcopy(value);bad['items'][0]['review']['assertion_revision']=2;bad_values.append(bad)
        for bad in bad_values:
            with self.assertRaises(PlatformError):validate('knowledge_list',bad)
        for args in ({'after':value['items'][0]['assertion_id']},{'min_confidence':0},{'status':'verified'},{'kind':'decision'}):
            with self.assertRaises(PlatformError):validate('knowledge_list',value,arguments=args)
    def test_invalid_output_has_no_partial_list_at_http_boundary(self):
        import test_mcp_record_output as records
        self.h.fact('list-output-wire');original,description=self.f.service.tools['knowledge_list']
        def broken(*args,**kwargs):
            value=original(*args,**kwargs);value['audit_view']=False;return value
        self.f.service.tools['knowledge_list']=(broken,description)
        result=records.RecordOutputTests.raw(self,'knowledge_list',{})
        self.assertTrue(result['isError']);self.assertNotIn('structuredContent',result)
        self.assertEqual(result['content'][0]['text'],'OUTPUT_CONTRACT_INVALID')
    def test_stopped_source_stays_in_audit_list_with_only_placeholder_body(self):
        from seraph_platform.forgetting_requests import ForgettingRequests
        from seraph_platform.forgetting_stop import ForgettingStop
        from seraph_platform.core import encode
        source=self.f.store.record_source(self.f.owner,self.f.scope,system='list-output',external_id='stopped',
            content='Synthetic private stopped list body',operation_id='list-stop-source')['source_id']
        key=self.f.store.create_assertion(self.f.owner,self.f.scope,body={'text':'Synthetic private stopped list body'},
            source_id=source,source_revision=1,operation_id='list-stop-claim')['assertion_id']
        requests=ForgettingRequests(self.f.store);review=requests.plans.preview(self.f.owner,self.f.scope,source_id=source)
        receipt=requests.record(self.f.owner,self.f.scope,review=review,reason='Synthetic',operation_id='list-stop-request',confirm_record_only=True)
        ForgettingStop(requests).apply(self.f.owner,self.f.scope,request_id=receipt['receipt']['request_id'],expected_revision=1,
            review=review,reason='Synthetic',operation_id='list-stop-apply',confirm_local_stop=True)
        before=self.f.store.db.total_changes;value=self.h.rpc('knowledge_list');item=value['items'][0]
        self.assertEqual(item['assertion_id'],key);self.assertTrue(item['protected_content'])
        self.assertEqual(item['body']['text'],'[来源已停止使用]');self.assertIsNone(item['endpoint_dependencies'])
        self.assertNotIn('Synthetic private stopped list body',encode(value));self.assertEqual(self.f.store.db.total_changes,before)
