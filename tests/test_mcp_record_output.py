"""Real authenticated by-ID knowledge/source reads, with no model or remote notes."""
import copy,http.client,json,unittest
import test_mcp_knowledge_output as fixtures
from seraph_platform import PlatformError
from seraph_platform.tool_outputs import metadata,validate
from seraph_platform.core import encode

class RecordOutputTests(unittest.TestCase):
    def setUp(self):
        self.h=fixtures.KnowledgeOutputTests();self.h.setUp();self.addCleanup(self.h.doCleanups);self.f=self.h.f
    def raw(self,name,args):
        c=http.client.HTTPConnection('127.0.0.1',self.f.server.server_port,timeout=10)
        try:
            body=dict(jsonrpc='2.0',id=1,method='tools/call',params=dict(name=name,arguments=dict(scope_id=self.f.scope,**args)))
            c.request('POST','/mcp',encode(body).encode('utf-8'),{'Authorization':'Bearer '+self.f.token,'Content-Type':'application/json',
                'Accept':'application/json, text/event-stream','MCP-Protocol-Version':'2025-11-25'})
            response=c.getresponse();self.assertEqual(response.status,200);return json.loads(response.read())['result']
        finally:c.close()
    def test_source_exact_unicode_bytes_hash_and_version_are_preserved(self):
        source=self.f.store.record_source(self.f.owner,self.f.scope,system='record-output',external_id='unicode',content='原文\n  空格保留\n',
            external_revision='synthetic-version',observed_at='2026-01-01T00:00:00Z',operation_id='record-source')
        before=self.f.store.db.total_changes
        value=self.h.rpc('source_get',dict(source_id=' '+source['source_id']+' ',source_revision=1))
        self.assertEqual(value['content'],'原文\n  空格保留\n');self.assertEqual(value['external_revision'],'synthetic-version')
        self.assertEqual(self.f.store.db.total_changes,before)
        for change in ({'content':'corrupt'},{'content_hash':'0'*64}):
            bad=copy.deepcopy(value);bad.update(change)
            with self.assertRaises(PlatformError):validate('source_get',bad)
    def test_l3_accepted_old_revision_does_not_become_latest_candidate(self):
        key,source=self.h.fact('record accepted original')
        self.f.store.accept(self.f.owner,self.f.scope,key,assertion_revision=1,expected_assertion_revision=1,
            expected_acceptance_revision=0,reason='Synthetic',operation_id='record-accept')
        self.f.store.revise_assertion(self.f.owner,self.f.scope,key,body={'text':'record new candidate'},source_id=source,
            source_revision=1,expected_revision=1,reason='Synthetic candidate',operation_id='record-revise')
        before=self.f.store.db.total_changes
        accepted=self.h.rpc('accepted_get',dict(assertion_id=key));current=self.h.rpc('assertion_get',dict(assertion_id=key))
        old=self.h.rpc('assertion_get',dict(assertion_id=key,assertion_revision=1))
        self.assertEqual((accepted['revision'],accepted['current_revision'],accepted['acceptance_revision']),(1,2,1))
        self.assertEqual(accepted['body'],old['body']);self.assertEqual(current['revision'],2)
        self.assertEqual(self.f.store.db.total_changes,before)
    def test_typed_json_and_legacy_text_keep_all_user_data(self):
        data={'$ref':'https://untrusted.invalid/not-a-schema','deep':[None,False,{'任意字段':3.25}]}
        key,_=self.h.fact('record typed json',subject_id=self.h.entity,predicate='metadata',object_value={'type':'json','value':data})
        for version in ('2025-11-25','2025-03-26'):
            value=self.h.rpc('assertion_get',dict(assertion_id=key),version=version)
            self.assertEqual(value['body']['object_value']['value'],data)
    def test_bad_versions_scope_evidence_or_missing_acceptance_are_rejected(self):
        key,_=self.h.fact('record consistency');value=self.h.rpc('assertion_get',dict(assertion_id=key))
        for change in ({'revision':2},{'current_revision':True},{'unexpected':1},{'evidence':value['evidence']*2}):
            bad=copy.deepcopy(value);bad.update(change)
            with self.assertRaises(PlatformError):validate('assertion_get',bad)
        with self.assertRaises(PlatformError):validate('assertion_get',value,arguments=dict(scope_id='other',assertion_id=key))
        with self.assertRaises(PlatformError):validate('accepted_get',value)
    def test_unaccepted_or_retracted_knowledge_never_returns_partial_accepted_result(self):
        key,_=self.h.fact('record not accepted')
        result=self.raw('accepted_get',dict(assertion_id=key))
        self.assertTrue(result['isError']);self.assertNotIn('structuredContent',result)
        self.assertEqual(result['content'][0]['text'],'NOT_FOUND')
        self.f.store.accept(self.f.owner,self.f.scope,key,assertion_revision=1,expected_assertion_revision=1,
            expected_acceptance_revision=0,reason='Synthetic',operation_id='record-before-retract')
        self.f.store.accept(self.f.owner,self.f.scope,key,assertion_revision=1,expected_assertion_revision=1,
            expected_acceptance_revision=1,reason='Synthetic withdrawal',operation_id='record-retract',status='retracted')
        result=self.raw('accepted_get',dict(assertion_id=key))
        self.assertTrue(result['isError']);self.assertNotIn('structuredContent',result)
        self.assertEqual(result['content'][0]['text'],'NOT_FOUND')
    def test_stopped_source_masks_assertion_and_cannot_return_original_source(self):
        from seraph_platform.forgetting_requests import ForgettingRequests
        from seraph_platform.forgetting_stop import ForgettingStop
        source=self.f.store.record_source(self.f.owner,self.f.scope,system='record-output',external_id='stopped',
            content='record synthetic private original',operation_id='record-stopped-source')['source_id']
        key=self.f.store.create_assertion(self.f.owner,self.f.scope,body={'text':'record synthetic private original'},
            source_id=source,source_revision=1,operation_id='record-stopped-claim')['assertion_id']
        self.f.store.accept(self.f.owner,self.f.scope,key,assertion_revision=1,expected_assertion_revision=1,
            expected_acceptance_revision=0,reason='Synthetic',operation_id='record-stop-accept')
        requests=ForgettingRequests(self.f.store);review=requests.plans.preview(self.f.owner,self.f.scope,source_id=source)
        receipt=requests.record(self.f.owner,self.f.scope,review=review,reason='Synthetic stop request',operation_id='record-stop-request',confirm_record_only=True)
        ForgettingStop(requests).apply(self.f.owner,self.f.scope,request_id=receipt['receipt']['request_id'],expected_revision=1,
            review=review,reason='Synthetic local stop',operation_id='record-local-stop',confirm_local_stop=True)
        before=self.f.store.db.total_changes
        for name in ('assertion_get','accepted_get'):
            value=self.h.rpc(name,dict(assertion_id=key));self.assertTrue(value['content_suppressed'])
            self.assertEqual(value['body']['text'],'[来源已停止使用]');self.assertNotIn('private original',encode(value))
            bad=copy.deepcopy(value);bad['body']['text']='leaked text'
            with self.assertRaises(PlatformError):validate(name,bad)
        result=self.raw('source_get',dict(source_id=source,source_revision=1))
        self.assertTrue(result['isError']);self.assertNotIn('structuredContent',result)
        self.assertEqual(result['content'][0]['text'],'SOURCE_USE_BLOCKED')
        self.assertEqual(self.f.store.db.total_changes,before)

    def test_last_withdrawn_evidence_keeps_auditable_body_and_empty_active_evidence(self):
        import test_evidence_withdrawals as fixtures
        from seraph_platform.service import ToolService,Credential
        from seraph_platform.retrieval import Retrieval
        h=fixtures.WithdrawalTests();h.setUp();self.addCleanup(h.doCleanups)
        _,key,contribution=h.auto();h.apply(contribution);f=h.f
        credential=Credential('5'*64,f.agent.principal_id,frozenset({f.scope}),f.store.clock()+300,frozenset({'read'}))
        service=ToolService(f.store,[credential]);before=f.store.db.total_changes
        value=service.call(credential,'assertion_get',dict(scope_id=f.scope,assertion_id=key))
        self.assertEqual(value['evidence'],[]);self.assertNotIn('content_suppressed',value)
        self.assertTrue(value['body']['text']);self.assertEqual(value['source_revision'],1)
        self.assertEqual(Retrieval(f.store).search(f.agent,f.scope,query='Service')['total'],0)
        self.assertEqual(f.store.db.total_changes,before)

    def test_invalid_source_hash_is_blocked_at_real_mcp_boundary(self):
        _,source=self.h.fact('record hash boundary')
        original,description=self.f.service.tools['source_get']
        def broken(*args,**kwargs):
            value=original(*args,**kwargs);value['content_hash']='0'*64;return value
        self.f.service.tools['source_get']=(broken,description)
        value=self.raw('source_get',dict(source_id=source,source_revision=1))
        self.assertTrue(value['isError']);self.assertNotIn('structuredContent',value)
        self.assertEqual(value['content'][0]['text'],'OUTPUT_CONTRACT_INVALID')
        self.assertNotIn('hash boundary',encode(value))

    def test_review_unknown_confidence_and_feedback_are_not_acceptance(self):
        from seraph_platform.review import KnowledgeReview
        key,_=self.h.fact('review-output-unknown');before=self.f.store.db.total_changes
        value=self.h.rpc('knowledge_review_get',dict(assertion_id=key))
        self.assertIsNone(value['confidence']);self.assertEqual(value['review_revision'],0)
        self.assertEqual(value['status'],'unassessed');self.assertEqual(self.f.store.db.total_changes,before)
        KnowledgeReview(self.f.store).feedback(self.f.owner,self.f.scope,key,assertion_revision=1,
            kind='uncertain',reason='Synthetic feedback',operation_id='review-output-feedback')
        before=self.f.store.db.total_changes
        value=self.h.rpc('knowledge_review_get',dict(assertion_id=key))
        self.assertIsNone(value['confidence']);self.assertEqual(value['status'],'needs_review')
        self.assertEqual(value['review_revision'],1);self.assertEqual(self.f.store.db.total_changes,before)
        self.assertEqual(self.f.store.db.execute('SELECT count(*) FROM acceptances WHERE assertion_id=?',(key,)).fetchone()[0],0)

    def test_selected_historical_review_keeps_global_cas_separate(self):
        from seraph_platform.review import KnowledgeReview
        key,source=self.h.fact('review-output-old');review=KnowledgeReview(self.f.store)
        def assess(revision,expected,confidence,operation):
            review.assess(self.f.owner,self.f.scope,key,assertion_revision=revision,expected_review_revision=expected,
                status='verified',confidence=confidence,evidence=[dict(source_id=source,source_revision=1)],
                reason='Synthetic evidence check',operation_id=operation)
        assess(1,0,.8,'review-output-assess-old')
        self.f.store.revise_assertion(self.f.owner,self.f.scope,key,body={'text':'review-output-new'},
            source_id=source,source_revision=1,expected_revision=1,reason='Synthetic edit',operation_id='review-output-new')
        unknown=self.h.rpc('knowledge_review_get',dict(assertion_id=key,assertion_revision=2))
        self.assertEqual((unknown['review_revision'],unknown['selected_review_revision']),(1,0))
        self.assertIsNone(unknown['confidence'])
        assess(2,1,.9,'review-output-assess-new');before=self.f.store.db.total_changes
        for version in ('2025-11-25','2025-03-26'):
            old=self.h.rpc('knowledge_review_get',dict(assertion_id=key,assertion_revision=1),version=version)
            current=self.h.rpc('knowledge_review_get',dict(assertion_id=key),version=version)
            self.assertEqual((old['review_revision'],old['selected_review_revision']),(2,1))
            self.assertEqual(old['current_assertion_revision'],2);self.assertEqual(old['confidence'],.8)
            self.assertEqual(current['confidence'],.9);self.assertNotIn('selected_review_revision',current)
        self.assertEqual(self.f.store.db.total_changes,before)

    def test_review_invalid_status_confidence_versions_and_shape_are_rejected(self):
        key,_=self.h.fact('review-output-invalid')
        value=self.h.rpc('knowledge_review_get',dict(assertion_id=key,assertion_revision=1))
        for update in ({'confidence':0},{'status':'verified'},{'review_revision':True},
                {'selected_review_revision':1},{'current_assertion_revision':0},{'unexpected':1}):
            bad=copy.deepcopy(value);bad.update(update)
            with self.assertRaises(PlatformError):validate('knowledge_review_get',bad)
        for args in (dict(assertion_id='other',assertion_revision=1),dict(assertion_id=key),
                dict(assertion_id=key,assertion_revision=2)):
            with self.assertRaises(PlatformError):validate('knowledge_review_get',value,arguments=args)

    def test_review_invalid_confidence_fails_at_mcp_boundary(self):
        key,_=self.h.fact('review-output-wire');original,description=self.f.service.tools['knowledge_review_get']
        def broken(*args,**kwargs):
            value=original(*args,**kwargs);value['confidence']=1;return value
        self.f.service.tools['knowledge_review_get']=(broken,description)
        result=self.raw('knowledge_review_get',dict(assertion_id=key))
        self.assertTrue(result['isError']);self.assertNotIn('structuredContent',result)
        self.assertEqual(result['content'][0]['text'],'OUTPUT_CONTRACT_INVALID')
