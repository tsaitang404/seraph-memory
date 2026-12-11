"""Authenticated queue listings retain stored-only semantics and exact paging."""
import copy,unittest
import test_mcp_knowledge_output as fixtures
from seraph_platform import PlatformError
from seraph_platform.review import KnowledgeReview
from seraph_platform.tool_outputs import validate,metadata

class VerificationOutputTests(unittest.TestCase):
    def setUp(self):
        self.h=fixtures.KnowledgeOutputTests();self.h.setUp();self.addCleanup(self.h.doCleanups);self.f=self.h.f
    def jobs(self):
        for index in range(3):
            key,_=self.h.fact('verification-output-'+str(index))
            KnowledgeReview(self.f.store).feedback(self.f.owner,self.f.scope,key,assertion_revision=1,
                kind='uncertain',reason='Synthetic check',operation_id='verify-output-'+str(index))
    def test_modern_and_legacy_pagination_are_readonly_stored_summaries(self):
        self.jobs();before=self.f.store.db.total_changes
        for version in ('2025-11-25','2025-03-26'):
            first=self.h.rpc('verification_list',dict(limit=2),version=version)
            self.assertTrue(first['has_more']);self.assertFalse(first['current_inputs_checked'])
            second=self.h.rpc('verification_list',dict(limit=2,after=first['next_after']),version=version)
            self.assertFalse(second['has_more']);self.assertIsNone(second['next_after'])
            keys=[v['id'] for v in first['items']+second['items']]
            self.assertEqual(len(keys),3);self.assertEqual(keys,sorted(set(keys)))
            self.assertTrue(all(v['state']=='queued' and v['attempts']==0 for v in first['items']))
        self.assertEqual(self.f.store.db.total_changes,before)
    def test_empty_filtered_result_is_not_a_claim_of_checked_inputs(self):
        self.jobs();value=self.h.rpc('verification_list',dict(stage='adjudicate',state='running'))
        self.assertEqual(value['items'],[]);self.assertFalse(value['current_inputs_checked'])
        self.assertFalse(value['has_more']);self.assertIsNone(value['next_after'])
    def test_bad_pagination_fields_or_authority_claims_fail_closed(self):
        self.jobs();value=self.h.rpc('verification_list',dict(limit=2))
        for update in ({'current_inputs_checked':True},{'next_after':'wrong'},{'items':value['items']*2},
                {'ordering':'confidence'},{'unexpected':'field'}):
            bad=copy.deepcopy(value);bad.update(update)
            with self.assertRaises(PlatformError):validate('verification_list',bad)
        for arguments in ({'limit':1},{'state':'running'},{'stage':'adjudicate'},
                {'after':value['items'][-1]['id']},{'assertion_id':'other'}):
            with self.assertRaises(PlatformError):validate('verification_list',value,arguments=arguments)
        bad=copy.deepcopy(value);bad['items'][0]['attempts']=True
        with self.assertRaises(PlatformError):validate('verification_list',bad)
    def test_descriptors_are_independent_and_do_not_grant_permissions(self):
        first=metadata('verification_list');first['outputSchema']['properties'].clear()
        self.assertIn('items',metadata('verification_list')['outputSchema']['properties'])
        self.assertTrue(first['annotations']['readOnlyHint']);self.assertFalse(first['annotations']['openWorldHint'])

    def test_positive_identity_filter_keeps_exact_task_without_report_body(self):
        self.jobs();all_rows=self.h.rpc('verification_list')['items'];target=all_rows[1]
        before=self.f.store.db.total_changes
        value=self.h.rpc('verification_list',dict(assertion_id=' '+target['assertion_id']+' ',stage='verify',state='queued'))
        self.assertEqual(value['items'],[target]);self.assertFalse(value['has_more'])
        self.assertNotIn('payload',value['items'][0]);self.assertNotIn('report',value['items'][0])
        self.assertEqual(self.f.store.db.total_changes,before)

    def test_invalid_output_is_blocked_at_authenticated_http_boundary(self):
        import test_mcp_record_output as records
        self.jobs();original,description=self.f.service.tools['verification_list']
        def broken(*args,**kwargs):
            value=original(*args,**kwargs);value['current_inputs_checked']=True;return value
        self.f.service.tools['verification_list']=(broken,description)
        result=records.RecordOutputTests.raw(self,'verification_list',{})
        self.assertTrue(result['isError']);self.assertNotIn('structuredContent',result)
        self.assertEqual(result['content'][0]['text'],'OUTPUT_CONTRACT_INVALID')

    def test_unassessed_structural_task_retains_zero_review_revision(self):
        from seraph_platform.queue import JobQueue
        key,_=self.h.fact('verification-unassessed')
        JobQueue(self.f.store).enqueue(self.f.owner,self.f.scope,kind='knowledge.verify',dedupe_key='unassessed-output',
            payload=dict(assertion_id=key,assertion_revision=1,review_revision=0,trigger='structural_conflict/v1'))
        value=self.h.rpc('verification_list')
        self.assertEqual(value['items'][0]['review_revision'],0)
        self.assertEqual(value['items'][0]['trigger'],'structural_conflict/v1')

    def test_summary_empty_and_due_tasks_preserve_stored_only_semantics(self):
        before=self.f.store.db.total_changes
        empty=self.h.rpc('verification_summary')
        self.assertEqual(empty['stages']['verify']['total'],0)
        self.assertIsNone(empty['stages']['verify']['oldest_due_at'])
        self.assertEqual(self.f.store.db.total_changes,before)
        self.jobs();before=self.f.store.db.total_changes
        for version in ('2025-11-25','2025-03-26'):
            value=self.h.rpc('verification_summary',version=version)
            self.assertEqual(value['stages']['verify']['due_waiting'],3)
            self.assertEqual(value['stages']['verify']['total'],3)
            self.assertEqual(value['stages']['verify']['oldest_due_age_seconds'],0)
            self.assertFalse(value['executor_observed']);self.assertFalse(value['current_inputs_checked'])
            self.assertTrue(value['stored_counts_only']);self.assertEqual(value['local_delivery_status'],'not_observed')
        self.assertEqual(self.f.store.db.total_changes,before)

    def test_summary_expired_lease_age_is_not_task_creation_age(self):
        self.jobs()
        original=self.f.store.clock;start=original()
        self.f.store.clock=lambda:start+10
        self.addCleanup(setattr,self.f.store,'clock',original)
        self.f.service.verification.claim(self.f.owner,self.f.scope,lease_seconds=60)
        self.f.store.clock=lambda:start+75
        before=self.f.store.db.total_changes
        value=self.h.rpc('verification_summary');stage=value['stages']['verify']
        self.assertEqual(stage['expired_leases'],1);self.assertEqual(stage['counts']['running'],1)
        self.assertEqual(stage['oldest_expired_lease_age_seconds'],5)
        self.assertEqual(stage['oldest_due_age_seconds'],75)
        self.assertEqual(self.f.store.db.total_changes,before)

    def test_summary_count_time_and_health_inconsistencies_are_rejected(self):
        self.jobs();value=self.h.rpc('verification_summary')
        for update in ({'total':4},{'due_waiting':4},{'expired_leases':1},
                {'oldest_due_at':None},{'oldest_due_age_seconds':1},{'oldest_expired_lease_at':0},
                {'total':True}):
            bad=copy.deepcopy(value);bad['stages']['verify'].update(update)
            with self.assertRaises(PlatformError):validate('verification_summary',bad)
        for update in ({'executor_observed':True},{'current_inputs_checked':True},{'stored_counts_only':False},
                {'local_delivery_status':'delivered'},{'observed_at':float('nan')}):
            bad=copy.deepcopy(value);bad.update(update)
            with self.assertRaises(PlatformError):validate('verification_summary',bad)

    def test_summary_invalid_counts_are_blocked_at_http_boundary(self):
        import test_mcp_record_output as records
        self.jobs();original,description=self.f.service.tools['verification_summary']
        def broken(*args,**kwargs):
            value=original(*args,**kwargs);value['stages']['verify']['total']+=1;return value
        self.f.service.tools['verification_summary']=(broken,description)
        result=records.RecordOutputTests.raw(self,'verification_summary',{})
        self.assertTrue(result['isError']);self.assertNotIn('structuredContent',result)
        self.assertEqual(result['content'][0]['text'],'OUTPUT_CONTRACT_INVALID')
