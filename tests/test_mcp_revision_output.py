"""Revision results preserve immutable history, acceptance and native permissions."""
import unittest
import test_mcp_write_output as fixtures
from seraph_platform import PlatformError
from seraph_platform.tool_outputs import validate

class RevisionOutputTests(unittest.TestCase):
    def setUp(self):
        self.h=fixtures.WriteOutputTests();self.h.setUp();self.addCleanup(self.h.doCleanups);self.f=self.h.f
        self.entity=self.h.h.entity
    def rpc(self,name,args,**kw):return self.h.h.rpc(name,args,**kw)
    def entity_args(self):return dict(entity_id=self.entity,name='新名称',description='Synthetic revised description',expected_revision=1,
        reason='Synthetic correction',operation_id='revision-output-entity')
    def assertion_args(self):
        key,source=self.h.h.fact('Synthetic revision original')
        return dict(assertion_id=key,body={'text':'Synthetic revised candidate'},source_id=source,source_revision=1,
            expected_revision=1,reason='Synthetic correction',operation_id='revision-output-assertion')
    def test_entity_revision_preserves_history_and_old_receipt_after_newer_edit(self):
        args=self.entity_args();first=self.rpc('entity_revise',args);self.assertEqual(first,dict(entity_id=self.entity,revision=2))
        self.rpc('entity_revise',dict(args,name='Later name',expected_revision=2,operation_id='revision-output-later'))
        before=self.h.snapshot();self.assertEqual(self.rpc('entity_revise',args,version='2025-03-26'),first)
        self.assertEqual(self.h.snapshot(),before)
        self.assertEqual(self.rpc('entity_get',dict(entity_id=self.entity,entity_revision=1))['name'],'Synthetic host')
    def test_entity_type_noop_and_change_report_accurate_revisions(self):
        args=dict(entity_id=self.entity,type_key='host',expected_revision=1,reason='Synthetic',operation_id='revision-output-noop')
        first=self.rpc('entity_retype',args);self.assertEqual(first,dict(entity_id=self.entity,revision=1,changed=False))
        changed=self.rpc('entity_retype',dict(args,type_key='service',operation_id='revision-output-type'))
        self.assertEqual(changed,dict(entity_id=self.entity,revision=2,changed=True))
        self.assertEqual(self.rpc('entity_retype',args),first)
        self.assertEqual(self.rpc('entity_get',dict(entity_id=self.entity,entity_revision=1))['type_key'],'host')
        self.assertEqual(self.rpc('entity_get',dict(entity_id=self.entity))['type_key'],'service')
    def test_candidate_revision_does_not_replace_accepted_old_knowledge(self):
        args=self.assertion_args();key=args['assertion_id']
        self.f.store.accept(self.f.owner,self.f.scope,key,assertion_revision=1,expected_assertion_revision=1,
            expected_acceptance_revision=0,reason='Synthetic',operation_id='revision-output-accept')
        result=self.rpc('assertion_revise',args);self.assertEqual(result['revision'],2)
        accepted=self.rpc('accepted_get',dict(assertion_id=key));current=self.rpc('assertion_get',dict(assertion_id=key))
        self.assertEqual(accepted['revision'],1);self.assertEqual(current['revision'],2)
        self.assertEqual(accepted['body']['text'],'Synthetic revision original')
        self.assertEqual(current['body']['text'],'Synthetic revised candidate')
    def test_invalid_entity_revision_result_rolls_back_history_and_operation(self):
        self.h.rollback_and_retry('entity_revise',self.entity_args(),expected_revision=2)
    def test_invalid_type_result_rolls_back_nested_revision_and_type_history(self):
        self.h.rollback_and_retry('entity_retype',dict(entity_id=self.entity,type_key='service',expected_revision=1,reason='Synthetic',
            operation_id='revision-output-type-rollback'),expected_revision=2)
    def test_invalid_candidate_revision_rolls_back_keys_evidence_and_history(self):
        self.h.rollback_and_retry('assertion_revise',self.assertion_args(),expected_revision=2)
    def test_stale_baseline_and_accepted_entity_permission_still_fail_without_writes(self):
        args=self.entity_args();self.rpc('entity_revise',args);before=self.h.snapshot()
        result=self.h.raw('entity_revise',dict(args,operation_id='revision-output-stale'))
        self.assertTrue(result['isError']);self.assertEqual(result['content'][0]['text'],'REVISION_CONFLICT')
        self.assertEqual(self.h.snapshot(),before)
        key,_=self.h.h.fact('Synthetic accepted endpoint',subject_id=self.entity,predicate='metadata',object_value={'type':'string','value':'value'})
        self.f.store.accept(self.f.owner,self.f.scope,key,assertion_revision=1,expected_assertion_revision=1,expected_acceptance_revision=0,
            reason='Synthetic',operation_id='revision-output-accepted-endpoint')
        before=self.h.snapshot();result=self.h.raw('entity_retype',dict(entity_id=self.entity,type_key='service',expected_revision=2,
            reason='Synthetic',operation_id='revision-output-restricted-type'))
        self.assertTrue(result['isError']);self.assertNotIn('structuredContent',result);self.assertEqual(self.h.snapshot(),before)
    def test_well_typed_wrong_id_or_increment_is_rejected_before_commit(self):
        self.h.rollback_and_retry('entity_revise',self.entity_args(),expected_revision=2,
            corrupt=lambda value:dict(value,entity_id='synthetic-wrong-identity'))
        for value,args in [(dict(entity_id='id',revision=2,changed=False),dict(entity_id='id',expected_revision=1)),
                (dict(entity_id='id',revision=1,changed=True),dict(entity_id='id',expected_revision=1))]:
            with self.assertRaises(PlatformError):validate('entity_retype',value,arguments=args)
    def test_noop_type_result_failure_rolls_back_only_new_receipt(self):
        self.h.rollback_and_retry('entity_retype',dict(entity_id=self.entity,type_key='host',expected_revision=1,reason='Synthetic',
            operation_id='revision-output-noop-rollback'),expected_revision=1)
    def test_two_requests_at_same_baseline_commit_only_one_revision(self):
        import threading
        from concurrent.futures import ThreadPoolExecutor
        barrier=threading.Barrier(2)
        def request(index):
            barrier.wait(timeout=10)
            return self.h.raw('entity_revise',dict(self.entity_args(),name='Synthetic contender '+str(index),
                operation_id='revision-output-cas-'+str(index)))
        with ThreadPoolExecutor(max_workers=2) as pool:results=list(pool.map(request,range(2)))
        self.assertEqual(sum(not r['isError'] for r in results),1)
        failed=next(r for r in results if r['isError']);self.assertEqual(failed['content'][0]['text'],'REVISION_CONFLICT')
        self.assertNotIn('structuredContent',failed)
        rows=self.f.store.db.execute('SELECT revision FROM entity_revisions WHERE entity_id=? ORDER BY revision',(self.entity,)).fetchall()
        self.assertEqual([r[0] for r in rows],[1,2])
        operations=self.f.store.db.execute('SELECT count(*) FROM operations WHERE operation_id IN (?,?)',
            ('revision-output-cas-0','revision-output-cas-1')).fetchone()[0]
        self.assertEqual(operations,1)
