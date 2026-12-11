"""Privileged acceptance transitions retain exact versions and atomic native receipts."""
import copy,unittest
from dataclasses import replace
import test_mcp_write_output as fixtures
from seraph_platform import PlatformError
from seraph_platform.tool_outputs import validate,metadata

class AcceptanceOutputTests(unittest.TestCase):
    def setUp(self):
        self.h=fixtures.WriteOutputTests();self.h.setUp();self.addCleanup(self.h.doCleanups);self.f=self.h.f
        self.key,self.source=self.h.h.fact('Synthetic acceptance output')
        # Acceptance deliberately does not require a generic write delegation.
        self.f.store.set_grants(self.f.owner,self.f.agent.principal_id,self.f.scope,['read','accept'])
        self.f.service.credentials=tuple(replace(c,permissions=frozenset({'read','accept'})) if c.principal_id==self.f.agent.principal_id else c
            for c in self.f.service.credentials)
    def args(self,**kw):
        value=dict(assertion_id=self.key,assertion_revision=1,expected_assertion_revision=1,expected_acceptance_revision=0,
            reason='Synthetic independent editor choice',operation_id='acceptance-output-first');value.update(kw);return value
    def rpc(self,args,**kw):return self.h.h.rpc('assertion_accept',args,**kw)
    def test_three_status_transitions_use_read_accept_without_write_and_preserve_history(self):
        first=self.rpc(self.args());self.assertEqual(first,dict(assertion_id=self.key,accepted_revision=1,acceptance_revision=1,status='accepted'))
        disputed=self.rpc(self.args(status='disputed',expected_acceptance_revision=1,operation_id='acceptance-output-dispute'))
        retracted=self.rpc(self.args(status='retracted',expected_acceptance_revision=2,operation_id='acceptance-output-retract'))
        self.assertEqual(disputed['acceptance_revision'],2);self.assertEqual(retracted['acceptance_revision'],3)
        self.assertEqual(self.rpc(self.args(),version='2025-03-26'),first)
        rows=self.f.store.db.execute('SELECT revision,status FROM acceptance_history WHERE assertion_id=? ORDER BY revision',(self.key,)).fetchall()
        self.assertEqual([tuple(r) for r in rows],[(1,'accepted'),(2,'disputed'),(3,'retracted')])
        self.assertEqual(self.f.store.get_assertion(self.f.owner,self.f.scope,self.key)['revision'],1)
        annotations=metadata('assertion_accept')['annotations'];self.assertFalse(annotations['readOnlyHint'])
        self.assertTrue(annotations['destructiveHint']);self.assertTrue(annotations['idempotentHint'])
    def test_accepting_exact_old_revision_does_not_replace_current_candidate(self):
        self.f.store.revise_assertion(self.f.owner,self.f.scope,self.key,body={'text':'Synthetic current candidate'},source_id=self.source,
            source_revision=1,expected_revision=1,reason='Synthetic',operation_id='acceptance-output-new-candidate')
        value=self.rpc(self.args(expected_assertion_revision=2));self.assertEqual(value['accepted_revision'],1)
        accepted=self.h.h.rpc('accepted_get',dict(assertion_id=self.key));self.assertEqual(accepted['revision'],1)
        self.assertEqual(accepted['current_revision'],2)
    def test_invalid_result_rolls_back_acceptance_head_history_outbox_and_receipt(self):
        self.rollback(self.args())
    def test_invalid_retraction_rolls_back_task_fencing_and_acceptance(self):
        from seraph_platform.review import KnowledgeReview
        self.rpc(self.args())
        KnowledgeReview(self.f.store).feedback(self.f.owner,self.f.scope,self.key,assertion_revision=1,kind='uncertain',
            reason='Synthetic verification pending',operation_id='acceptance-output-feedback')
        before=[tuple(r) for r in self.f.store.db.execute('SELECT id,state FROM jobs ORDER BY id')]
        self.assertTrue(before)
        self.rollback(self.args(status='retracted',expected_acceptance_revision=1,operation_id='acceptance-output-retract-rollback'))
        after=[tuple(r) for r in self.f.store.db.execute('SELECT id,state FROM jobs ORDER BY id')]
        self.assertNotEqual(after,before)
    def rollback(self,args,corrupt=None):
        original,description=self.f.service.tools['assertion_accept']
        def broken(*pos,**kw):
            value=original(*pos,**kw)
            return corrupt(value) if corrupt else dict(value,acceptance_revision=True)
        self.f.service.tools['assertion_accept']=(broken,description);before=self.h.snapshot()
        try:
            result=self.h.raw('assertion_accept',args);self.assertTrue(result['isError']);self.assertNotIn('structuredContent',result)
            self.assertEqual(result['content'][0]['text'],'OUTPUT_CONTRACT_INVALID');self.assertEqual(self.h.snapshot(),before)
        finally:self.f.service.tools['assertion_accept']=(original,description)
        value=self.rpc(args);self.assertEqual(value['acceptance_revision'],args['expected_acceptance_revision']+1)
        after=self.h.snapshot();self.assertEqual(self.rpc(args),value);self.assertEqual(self.h.snapshot(),after)
    def test_typed_wrong_status_or_accepted_revision_is_rejected(self):
        value=self.rpc(self.args())
        for update in ({'status':'retracted'},{'accepted_revision':2},{'acceptance_revision':2},{'assertion_id':'other'}):
            bad=copy.deepcopy(value);bad.update(update)
            with self.assertRaises(PlatformError):validate('assertion_accept',bad,arguments=self.args())
    def test_native_review_hold_and_missing_accept_grant_still_block_without_writes(self):
        from seraph_platform.review import KnowledgeReview
        KnowledgeReview(self.f.store).feedback(self.f.owner,self.f.scope,self.key,assertion_revision=1,kind='uncertain',
            reason='Synthetic pending review',operation_id='acceptance-output-hold')
        before=self.h.snapshot();result=self.h.raw('assertion_accept',self.args())
        self.assertTrue(result['isError']);self.assertEqual(result['content'][0]['text'],'REVIEW_REQUIRED');self.assertEqual(self.h.snapshot(),before)
        self.f.store.set_grants(self.f.owner,self.f.agent.principal_id,self.f.scope,['read'])
        before=self.h.snapshot();result=self.h.raw('assertion_accept',self.args(status='disputed'))
        self.assertTrue(result['isError']);self.assertNotIn('structuredContent',result);self.assertEqual(self.h.snapshot(),before)
    def test_well_typed_wrong_status_rolls_back_before_native_receipt_commits(self):
        self.rollback(self.args(),corrupt=lambda value:dict(value,status='disputed'))
    def test_stopped_source_blocks_new_acceptance_but_allows_explicit_retraction(self):
        from seraph_platform.forgetting_requests import ForgettingRequests
        from seraph_platform.forgetting_stop import ForgettingStop
        self.rpc(self.args());requests=ForgettingRequests(self.f.store)
        review=requests.plans.preview(self.f.owner,self.f.scope,source_id=self.source)
        receipt=requests.record(self.f.owner,self.f.scope,review=review,reason='Synthetic local stop',
            operation_id='acceptance-output-stop-request',confirm_record_only=True)
        ForgettingStop(requests).apply(self.f.owner,self.f.scope,request_id=receipt['receipt']['request_id'],expected_revision=1,
            review=review,reason='Synthetic',operation_id='acceptance-output-stop',confirm_local_stop=True)
        before=self.h.snapshot();result=self.h.raw('assertion_accept',self.args(expected_acceptance_revision=1,operation_id='acceptance-output-blocked'))
        self.assertTrue(result['isError']);self.assertEqual(result['content'][0]['text'],'SOURCE_USE_BLOCKED')
        self.assertNotIn('structuredContent',result);self.assertEqual(self.h.snapshot(),before)
        result=self.rpc(self.args(status='retracted',expected_acceptance_revision=1,operation_id='acceptance-output-stopped-retract'))
        self.assertEqual(result['status'],'retracted');self.assertEqual(result['acceptance_revision'],2)
