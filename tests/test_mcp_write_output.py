"""Native write output failures roll back rows, receipts, effects and outbox atomically."""
import copy,sqlite3,unittest
from unittest.mock import patch
import test_mcp_knowledge_output as fixtures
import test_mcp_record_output as wire
from seraph_platform.tool_outputs import metadata,validate
from seraph_platform import PlatformError

class WriteOutputTests(unittest.TestCase):
    def setUp(self):
        self.h=fixtures.KnowledgeOutputTests();self.h.setUp();self.addCleanup(self.h.doCleanups);self.f=self.h.f
    def snapshot(self):return list(self.f.store.db.iterdump())
    def raw(self,name,args):return wire.RecordOutputTests.raw(self,name,args)
    def source_args(self):return dict(system='synthetic-write-output',external_id='source',content='Synthetic source 原文',operation_id='write-output-source')
    def test_source_success_replay_and_external_historical_revision_keep_native_semantics(self):
        args=self.source_args();args['external_revision']='version-one'
        first=self.h.rpc('source_record',args);self.assertEqual(first['revision'],1)
        changed=dict(args,content='Synthetic updated source',external_revision='version-two',expected_revision=1,operation_id='write-output-source-next')
        second=self.h.rpc('source_record',changed);self.assertEqual(second['source_id'],first['source_id']);self.assertEqual(second['revision'],2)
        before=self.snapshot()
        self.assertEqual(self.h.rpc('source_record',args),first)
        self.assertEqual(self.snapshot(),before)
        self.assertEqual(self.h.rpc('source_record',dict(args,operation_id='write-output-historical')),first)
        # A different operation records its own receipt, but creates no new source revision.
        self.assertEqual(self.f.store.db.execute('SELECT count(*) FROM source_revisions WHERE source_id=?',(first['source_id'],)).fetchone()[0],2)
        self.assertNotEqual(self.snapshot(),before)
    def test_entity_and_assertion_results_preserve_strong_identity_reuse(self):
        args=dict(namespace='write-output',external_key='host',type_key='host',name='Synthetic host',operation_id='write-output-entity')
        first=self.h.rpc('entity_create',args);self.assertEqual(self.h.rpc('entity_create',dict(args,operation_id='write-output-entity-reuse')),first)
        source=self.h.rpc('source_record',self.source_args())
        claim=dict(body={'text':'Synthetic candidate'},source_id=source['source_id'],source_revision=1,operation_id='write-output-assertion')
        accepted=self.h.rpc('assertion_create',claim)
        self.assertEqual(self.h.rpc('assertion_create',dict(claim,operation_id='write-output-assertion-reuse')),accepted)
        self.assertEqual(self.f.store.db.execute('SELECT count(*) FROM acceptances WHERE assertion_id=?',(accepted['assertion_id'],)).fetchone()[0],0)
        for name in ('source_record','entity_create','assertion_create'):
            annotation=metadata(name)['annotations'];self.assertFalse(annotation['readOnlyHint'])
            self.assertTrue(annotation['idempotentHint']);self.assertFalse(annotation['openWorldHint'])
    def test_invalid_source_output_rolls_back_all_tables_and_retry_can_commit(self):
        self.rollback_and_retry('source_record',self.source_args())
    def test_invalid_entity_output_rolls_back_all_tables_and_retry_can_commit(self):
        self.rollback_and_retry('entity_create',dict(namespace='write-output',external_key='rollback',type_key='host',
            name='Synthetic rollback host',operation_id='write-output-rollback-entity'))
    def test_invalid_assertion_output_rolls_back_evidence_and_effects_with_receipt(self):
        source=self.h.rpc('source_record',self.source_args())
        self.rollback_and_retry('assertion_create',dict(body={'text':'Synthetic rollback candidate'},source_id=source['source_id'],
            source_revision=1,operation_id='write-output-rollback-assertion'))
    def rollback_and_retry(self,name,args,probe=None,corrupt=None,expected_revision=1):
        original,description=self.f.service.tools[name]
        def broken(*pos,**kw):
            value=original(*pos,**kw)
            if probe is not None:probe()
            return corrupt(value) if corrupt is not None else dict(value,revision=True)
        self.f.service.tools[name]=(broken,description);before=self.snapshot()
        try:
            result=self.raw(name,args);self.assertTrue(result['isError']);self.assertNotIn('structuredContent',result)
            self.assertEqual(result['content'][0]['text'],'OUTPUT_CONTRACT_INVALID');self.assertEqual(self.snapshot(),before)
        finally:self.f.service.tools[name]=(original,description)
        result=self.h.rpc(name,args);self.assertEqual(result['revision'],expected_revision)
        after=self.snapshot();self.assertEqual(self.h.rpc(name,args,version='2025-03-26'),result)
        self.assertEqual(self.snapshot(),after)
    def test_validation_precedes_commit_and_other_connection_cannot_see_uncommitted_rows(self):
        original=validate;observed=[]
        # The existing low-level connection sees only committed business state.
        connection=sqlite3.connect(self.f.store.path,check_same_thread=False);self.addCleanup(connection.close)
        def checking(name,value,**kw):
            if name=='source_record':
                self.assertTrue(self.f.store.db.in_transaction);self.assertIsNotNone(self.f.store._transaction_token)
                self.assertEqual(self.f.store.db.execute('PRAGMA query_only').fetchone()[0],0)
                self.assertFalse(connection.execute('SELECT 1 FROM sources WHERE id=?',(value['source_id'],)).fetchone())
                observed.append(value['source_id'])
            return original(name,value,**kw)
        with patch('seraph_platform.tool_outputs.validate',side_effect=checking):value=self.h.rpc('source_record',self.source_args())
        self.assertEqual(observed,[value['source_id']]);self.assertTrue(connection.execute('SELECT 1 FROM sources WHERE id=?',(value['source_id'],)).fetchone())
    def test_closed_result_schemas_reject_unknown_fields_and_boolean_revisions(self):
        for name,key in [('source_record','source_id'),('entity_create','entity_id'),('assertion_create','assertion_id')]:
            for value in ({key:'id','revision':True},{key:'id','revision':0},{key:'id','revision':1,'accepted':True}):
                with self.assertRaises(PlatformError):validate(name,value)

    def test_invalid_exact_replay_keeps_existing_receipt_and_business_rows(self):
        args=self.source_args();self.h.rpc('source_record',args)
        self.rollback_and_retry('source_record',args)
    def test_invalid_evidence_attachment_rolls_back_real_job_fencing_and_requeue(self):
        from seraph_platform.review import KnowledgeReview
        key,_=self.h.fact('Synthetic pending evidence')
        KnowledgeReview(self.f.store).feedback(self.f.owner,self.f.scope,key,assertion_revision=1,kind='uncertain',
            reason='Synthetic pending verification',operation_id='write-output-feedback')
        source=self.h.rpc('source_record',self.source_args())
        jobs=lambda:[tuple(r) for r in self.f.store.db.execute('SELECT id,state FROM jobs ORDER BY id')]
        before=jobs();observed=[]
        self.rollback_and_retry('assertion_create',dict(body={'text':'Synthetic pending evidence'},source_id=source['source_id'],
            source_revision=1,operation_id='write-output-attach'),probe=lambda:observed.append(jobs()))
        self.assertEqual(len(observed),1);self.assertNotEqual(observed[0],before)
        self.assertNotEqual(jobs(),before)  # Only the successful retry publishes the new evidence generation.
    def test_failed_nested_write_preserves_callers_prior_uncommitted_work(self):
        original,description=self.f.service.tools['source_record']
        def broken(*pos,**kw):return dict(original(*pos,**kw),revision=True)
        self.f.service.tools['source_record']=(broken,description)
        credential=self.f.service.authenticate('Bearer '+self.f.token)
        try:
            with self.f.store.transaction():
                entity=self.f.store.create_entity(self.f.owner,self.f.scope,namespace='write-output',external_key='outer',
                    type_key='host',name='Synthetic prior outer work',operation_id='write-output-outer')['entity_id']
                before=self.snapshot()
                with self.assertRaises(PlatformError):self.f.service.call(credential,'source_record',dict(scope_id=self.f.scope,**self.source_args()))
                self.assertEqual(self.snapshot(),before)
            self.assertTrue(self.f.store.db.execute('SELECT 1 FROM entities WHERE id=?',(entity,)).fetchone())
        finally:self.f.service.tools['source_record']=(original,description)

    def test_well_typed_wrong_revision_cannot_commit_against_a_different_native_receipt(self):
        source_args=self.source_args()
        cases=[('source_record',source_args),('entity_create',dict(namespace='write-output',external_key='typed',type_key='host',
            name='Synthetic typed mismatch',operation_id='write-output-typed-entity'))]
        for name,args in cases:
            def corrupt(value):
                bad=dict(value,revision=value['revision']+1);validate(name,bad);return bad
            self.rollback_and_retry(name,args,corrupt=corrupt)
        source=self.h.rpc('source_record',source_args)
        def corrupt(value):
            bad=dict(value,assertion_id='synthetic-wrong-identity');validate('assertion_create',bad);return bad
        self.rollback_and_retry('assertion_create',dict(body={'text':'Synthetic typed mismatch'},source_id=source['source_id'],source_revision=1,
            operation_id='write-output-typed-assertion'),corrupt=corrupt)
