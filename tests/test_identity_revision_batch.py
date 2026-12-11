"""Native multi-candidate revisions preserve pinned meaning and key owners."""
import sqlite3,unittest
from unittest.mock import patch
from seraph_platform import PlatformError
from seraph_platform.core import digest
from seraph_platform.assertion_interpretation import AssertionInterpretation
from seraph_platform.entity_redirects import EntityRedirects
from seraph_platform.identity_revision_batch import revise_candidates
from seraph_platform.evidence_inheritance import EvidenceInheritance
import test_retrieval as fixtures


class IdentityRevisionBatchTests(unittest.TestCase):
    def setUp(self):
        self.f=fixtures.RetrievalTests();self.addCleanup(self.f.doCleanups);self.f.setUp()
        f=self.f;self.store=f.store;self.ids=[]
        for index in range(4):self.ids.append(self.store.create_entity(f.admin,f.scope,namespace='batch',external_key=str(index),
            type_key='host',name='Synthetic batch host',operation_id='batch-entity:'+str(index))['entity_id'])
        self.claims=[];self.bodies=[];self.api=AssertionInterpretation(self.store)
        extra=self.store.record_source(f.admin,f.scope,system='synthetic.batch',external_id='second-source',content='Synthetic independent observation',operation_id='batch-second-source')
        for index,(predicate,target) in enumerate((('uses',self.ids[1]),('owns',self.ids[1]),('uses',self.ids[2]))):
            claim,_=f.add('Synthetic preserved relationship',subject_id=self.ids[0],predicate=predicate,object_entity_id=target)
            self.claims.append(claim['assertion_id']);body=self.store.get_assertion(f.admin,f.scope,self.claims[-1])['body'];self.bodies.append(body)
            self.store.create_assertion(f.admin,f.scope,body=body,source_id=extra['source_id'],source_revision=1,operation_id='batch-extra-edge:'+str(index))
            with self.store.transaction():self.api._capture_in_transaction(f.admin,f.scope,assertion_id=self.claims[-1],assertion_revision=1,
                expected_body_fingerprint=digest(body),basis_digest='synthetic-batch',operation_id='batch-pin:'+str(index))
        with self.store.transaction():EntityRedirects(self.store)._append_in_transaction(f.admin,f.scope,source_id=self.ids[0],target_id=self.ids[2],
            state='active',expected_redirect_revision=0,expected_source_revision=1,expected_target_revision=1,reason='Synthetic later alias',operation_id='batch-later-alias')

    def changes(self,indices=(0,1)):
        return [dict(assertion_id=self.claims[i],expected_revision=1,body=dict(self.bodies[i],object_entity_id=self.ids[3]),
            revision_operation_id='batch-revision:'+str(i),attachment_operation_prefix='batch-edge:',registration_operation_id='batch-inheritance:'+str(i)) for i in indices]

    def apply(self,changes=None,actor=None):
        with self.store.transaction():return revise_candidates(self.store,actor or self.f.admin,self.f.scope,
            self.changes() if changes is None else changes,reason='Synthetic reviewed identity endpoint changes')

    def snapshot(self):
        return {table:[tuple(r) for r in self.store.db.execute('SELECT * FROM '+table+' ORDER BY rowid')] for table in
            ('assertions','assertion_revisions','assertion_keys','assertion_interpretations','assertion_evidence','evidence_contributions',
             'evidence_identity_derivations','evidence_identity_roots','evidence_identity_seals','operations','outbox',
             'acceptances','acceptance_history','review_revisions','review_heads')}

    def test_complete_batch_keeps_fixed_subjects_all_sources_and_original_key_owners(self):
        old=self.snapshot();expected={aid:EvidenceInheritance(self.store).plan(self.f.admin,self.f.scope,assertion_id=aid,from_revision=1) for aid in self.claims[:2]}
        result=self.apply();self.assertEqual(result,[dict(assertion_id=aid,revision=2) for aid in self.claims[:2]])
        for aid in self.claims[:2]:
            record=self.store.get_assertion(self.f.admin,self.f.scope,aid);self.assertEqual(len(record['evidence']),2)
            meaning=self.api.read(self.f.admin,self.f.scope,assertion_id=aid,assertion_revision=2)
            self.assertTrue(meaning['endpoints']['subject_id']['pinned']);self.assertEqual(meaning['endpoints']['subject_id']['interpreted_entity_id'],self.ids[0])
            self.assertFalse(meaning['endpoints']['object_entity_id']['pinned']);self.assertEqual(record['body']['object_entity_id'],self.ids[3])
            roots={e['source_id']:e['roots'] for e in expected[aid]['edges']}
            for child,source in self.store.db.execute('SELECT id,source_id FROM evidence_contributions WHERE assertion_id=? AND assertion_revision=2',(aid,)):
                self.assertEqual(EvidenceInheritance(self.store).inspect(self.f.admin,self.f.scope,contribution_id=child)['roots'],roots[source])
        self.assertEqual(old['assertion_keys'],self.snapshot()['assertion_keys'][:len(old['assertion_keys'])])
        self.assertEqual(old['assertion_interpretations'],self.snapshot()['assertion_interpretations'][:len(old['assertion_interpretations'])])
        self.assertEqual(old['acceptances'],self.snapshot()['acceptances']);self.assertFalse(self.store.db.execute('PRAGMA foreign_key_check').fetchall())

    def test_cross_batch_key_collision_is_rejected_before_any_write(self):
        before=self.snapshot();writes=self.store.db.total_changes
        with self.assertRaises(PlatformError) as error:self.apply(self.changes((0,2)))
        self.assertEqual(error.exception.code,'IDENTITY_AMBIGUOUS');self.assertEqual(before,self.snapshot());self.assertEqual(writes,self.store.db.total_changes)

    def test_stale_second_version_is_rejected_before_first_write(self):
        changes=self.changes();changes[1]['expected_revision']=2;before=self.snapshot();writes=self.store.db.total_changes
        with self.assertRaises(PlatformError) as error:self.apply(changes)
        self.assertEqual(error.exception.code,'REVISION_CONFLICT');self.assertEqual(before,self.snapshot());self.assertEqual(writes,self.store.db.total_changes)

    def test_late_second_failure_rolls_back_complete_batch_even_when_parent_catches(self):
        import seraph_platform.identity_revision_batch as module
        native=module.revise_candidate;before=self.snapshot();calls=[]
        def late(*args,**kwargs):
            result=native(*args,**kwargs);calls.append(1)
            if len(calls)==2:raise RuntimeError('Synthetic failure after second full revision')
            return result
        with self.store.transaction():
            with patch.object(module,'revise_candidate',side_effect=late),self.assertRaises(RuntimeError):
                revise_candidates(self.store,self.f.admin,self.f.scope,self.changes(),reason='Synthetic outer catches')
            self.assertEqual(before,self.snapshot())
            self.store.create_entity(self.f.admin,self.f.scope,namespace='batch',external_key='outer',type_key='host',name='Outer survives',operation_id='batch-outer-survives')
        self.assertEqual(len(calls),2);self.assertEqual(self.store.get_assertion(self.f.admin,self.f.scope,self.claims[0])['revision'],1)
        self.assertIsNotNone(self.store.db.execute("SELECT 1 FROM operations WHERE operation_id='batch-outer-survives'").fetchone())

    def test_duplicate_assertions_or_internal_operations_never_write(self):
        for duplicate in ('assertion','operation'):
            changes=self.changes();before=self.snapshot()
            if duplicate=='assertion':changes[1]['assertion_id']=changes[0]['assertion_id']
            else:changes[1]['revision_operation_id']=changes[0]['revision_operation_id']
            with self.assertRaises(PlatformError):self.apply(changes)
            self.assertEqual(before,self.snapshot())

    def test_fact_changes_cannot_inherit_old_support_as_identity_only(self):
        changes=self.changes();changes[1]['body']['text']='Different factual claim';before=self.snapshot()
        with self.assertRaises(PlatformError) as error:self.apply(changes)
        self.assertEqual(error.exception.code,'EVIDENCE_INHERITANCE_NOT_IDENTITY_ONLY');self.assertEqual(before,self.snapshot())

    def test_plain_receipt_cannot_be_adopted_as_new_batch_revision(self):
        with self.store.transaction():self.store._command(self.f.admin,self.f.scope,'write','batch-revision:1','synthetic.existing',{},lambda:{'old':True})
        before=self.snapshot();writes=self.store.db.total_changes
        with self.assertRaises(PlatformError) as error:self.apply()
        self.assertEqual(error.exception.code,'EVIDENCE_INHERITANCE_REUSED');self.assertEqual(before,self.snapshot());self.assertEqual(writes,self.store.db.total_changes)

    def test_nonadmin_and_unmanaged_calls_cannot_write(self):
        with self.assertRaises(PlatformError) as error:revise_candidates(self.store,self.f.admin,self.f.scope,self.changes(),reason='Outside transaction')
        self.assertEqual(error.exception.code,'IDENTITY_BATCH_CONTEXT')
        self.store.set_grants(self.f.admin,self.f.agent.principal_id,self.f.scope,['read','write','accept']);before=self.snapshot()
        with self.assertRaises(PlatformError):self.apply(actor=self.f.agent)
        self.assertEqual(before,self.snapshot())

    def test_existing_l3_and_review_confidence_are_not_transferred_to_new_candidates(self):
        from seraph_platform.review import KnowledgeReview
        aid=self.claims[0];record=self.store.get_assertion(self.f.admin,self.f.scope,aid)
        KnowledgeReview(self.store).assess(self.f.admin,self.f.scope,aid,assertion_revision=1,expected_review_revision=0,
            status='verified',confidence=.9,evidence=record['evidence'],reason='Synthetic prior assessment',operation_id='batch-prior-review')
        self.store.accept(self.f.admin,self.f.scope,aid,assertion_revision=1,expected_assertion_revision=1,expected_acceptance_revision=0,
            reason='Synthetic prior L3 acceptance',operation_id='batch-prior-l3')
        before=self.snapshot();self.apply();after=self.snapshot()
        for table in ('review_revisions','review_heads','acceptances','acceptance_history'):self.assertEqual(before[table],after[table])
        current=KnowledgeReview(self.store).get(self.f.admin,self.f.scope,aid,assertion_revision=2)
        self.assertEqual(current['status'],'unassessed');self.assertIsNone(current['confidence'])
        self.assertEqual(self.store.get_accepted(self.f.admin,self.f.scope,aid)['revision'],1)

    def test_native_immutable_keys_reject_reassignment_and_roll_back_batch(self):
        import seraph_platform.identity_revision_batch as module
        native=module.revise_candidate;before=self.snapshot();calls=[]
        def corrupt(*args,**kwargs):
            result=native(*args,**kwargs);calls.append(1)
            if len(calls)==2:
                from seraph_platform.assertion_interpretation_identity import revision_identity
                body=self.store.get_assertion(self.f.admin,self.f.scope,self.claims[0])['body']
                key=revision_identity(self.store,self.f.scope,self.claims[0],2,body)[1]
                self.store.db.execute('UPDATE assertion_keys SET assertion_id=? WHERE scope_id=? AND identity_key=?',(self.claims[2],self.f.scope,key))
            return result
        with patch.object(module,'revise_candidate',side_effect=corrupt),self.assertRaises(sqlite3.IntegrityError):self.apply()
        self.assertEqual(before,self.snapshot())


if __name__=='__main__':unittest.main()
