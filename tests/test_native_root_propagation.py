"""Reuse cross-version withdrawal for attributed native original commands."""
import json,sqlite3,unittest
from unittest.mock import patch
from seraph_platform import PlatformError
from seraph_platform.core import digest
from seraph_platform.evidence_propagation import EvidencePropagation
from seraph_platform.evidence_root_authority import native_original
from seraph_platform.evidence_tasks import enqueue
from seraph_platform.queue import JobQueue
from seraph_platform.review import KnowledgeReview
import test_inherited_evidence_target as fixtures


class NativeRootPropagationTests(unittest.TestCase):
    def setUp(self):
        self.h=fixtures.InheritedEvidenceTargetTests();self.h.setUp();self.addCleanup(self.h.doCleanups)
        self.f=self.h.f;self.store=self.h.store;self.h.revise();self.aid=self.h.aid
        self.root=self.store.db.execute('SELECT id FROM evidence_contributions WHERE assertion_id=? AND assertion_revision=1 AND source_id=?',
            (self.aid,self.h.second['source_id'])).fetchone()[0]
        self.api=EvidencePropagation(self.store)

    def plan(self):return self.api.preview(self.f.admin,self.f.scope,contribution_id=self.root)
    def apply(self,plan=None):return self.api.apply(self.f.admin,self.f.scope,contribution_id=self.root,
        preview_digest=(plan or self.plan())['preview_digest'],reason='Synthetic correction of original contribution',operation_id='propagate-native',confirm_withdraw=True)
    def authority(self,key=None):
        with self.store.transaction(read_only=True):return native_original(self.store,self.f.scope,key or self.root)
    def snapshot(self):
        return {table:[tuple(r) for r in self.store.db.execute('SELECT * FROM '+table+' ORDER BY rowid')] for table in
            ('evidence_contribution_withdrawals','operations','outbox','jobs','review_revisions','review_heads','knowledge_feedback',
             'acceptances','acceptance_history','assertion_interpretations','assertion_revisions','assertion_evidence')}
    def task(self,version):
        with self.store.transaction():return enqueue(self.store,self.f.scope,kind='knowledge.verify',dedupe_key='before-native:'+str(version),
            payload=dict(assertion_id=self.aid,assertion_revision=version,review_revision=0),input_versions=[])

    def test_native_original_authority_does_not_claim_truth_or_exclusive_ownership(self):
        before=self.store.db.total_changes;authority=self.authority();plan=self.plan()
        self.assertTrue(authority['supported']);self.assertFalse(authority['truth_verified']);self.assertFalse(authority['exclusive_ownership_proven'])
        self.assertTrue(plan['executable']);self.assertEqual(plan['root_authority']['kind'],'native_original')
        self.assertEqual([t['assertion_revision'] for t in plan['targets']],[1,2]);self.assertEqual(before,self.store.db.total_changes)
        self.assertNotIn('Another synthetic original observation',str(authority))

    def test_withdrawal_fences_versions_pauses_l3_and_preserves_other_source(self):
        self.store.accept(self.f.admin,self.f.scope,self.aid,assertion_revision=2,expected_assertion_revision=2,
            expected_acceptance_revision=0,reason='Synthetic prior L3',operation_id='native-root-accepted')
        queue=JobQueue(self.store);jobs=[self.task(v) for v in (1,2)]
        running=queue.claim(self.f.admin,self.f.scope,job_id=jobs[1]['id'])
        old_bodies=self.snapshot()['assertion_revisions'];old_pins=self.snapshot()['assertion_interpretations']
        receipt=self.apply()
        self.assertEqual([h['assertion_revision'] for h in receipt['holds']],[1,2]);self.assertIsNotNone(receipt['acceptance_disputed'])
        self.assertIsNone(receipt['holds'][0]['verification_job_id']);self.assertIsNotNone(receipt['holds'][1]['verification_job_id'])
        for job in jobs:self.assertEqual(queue.get(self.f.admin,self.f.scope,job['id'])['state'],'superseded')
        with self.assertRaises(PlatformError):queue.complete(self.f.admin,self.f.scope,running['id'],running['fencing_token'],result={'late':True})
        for version in (1,2):
            record=self.store.get_assertion(self.f.admin,self.f.scope,self.aid,version)
            self.assertEqual(len(record['evidence']),1);self.assertNotEqual(record['evidence'][0]['source_id'],self.h.second['source_id'])
            review=KnowledgeReview(self.store).get(self.f.admin,self.f.scope,self.aid,assertion_revision=version)
            self.assertEqual(review['status'],'needs_review');self.assertIsNone(review['confidence'])
        self.assertEqual(self.snapshot()['assertion_revisions'],old_bodies);self.assertEqual(self.snapshot()['assertion_interpretations'],old_pins)
        self.assertEqual(self.store.db.execute('SELECT count(*) FROM assertion_evidence WHERE assertion_id=?',(self.aid,)).fetchone()[0],4)
        self.assertFalse(self.store.db.execute('PRAGMA foreign_key_check').fetchall())

    def test_idempotent_replay_does_not_repeat_holds_jobs_or_withdrawal(self):
        plan=self.plan();receipt=self.apply(plan);after=self.snapshot();self.assertEqual(self.apply(plan),receipt);self.assertEqual(after,self.snapshot())

    def test_late_hold_failure_rolls_back_all_versions_and_withdrawal(self):
        self.task(1);self.task(2);plan=self.plan();before=self.snapshot();original=self.api._hold;calls=[]
        def late(*args,**kwargs):
            result=original(*args,**kwargs);calls.append(1)
            if len(calls)==2:raise RuntimeError('Synthetic late second hold')
            return result
        with patch.object(self.api,'_hold',side_effect=late),self.assertRaises(RuntimeError):self.apply(plan)
        self.assertEqual(len(calls),2);self.assertEqual(before,self.snapshot())

    def test_changed_native_receipt_invalidates_preview_and_cannot_be_withdrawn(self):
        plan=self.plan()
        with self.store.transaction():
            self.store.db.execute('DROP TRIGGER immutable_operations_update')
            self.store.db.execute("UPDATE operations SET result_json=? WHERE operation_id='second-edge'",(json.dumps(dict(assertion_id='wrong',revision=1)),))
        self.assertFalse(self.authority()['supported']);self.assertFalse(self.plan()['executable']);before=self.snapshot()
        with self.assertRaises(PlatformError) as error:self.apply(plan)
        self.assertEqual(error.exception.code,'REVISION_CONFLICT');self.assertEqual(before,self.snapshot())

    def test_invalid_boolean_duplicate_or_deep_receipt_remains_unproven(self):
        with self.store.transaction():self.store.db.execute('DROP TRIGGER immutable_operations_update')
        values=[json.dumps(dict(assertion_id=self.aid,revision=True)),
            '{"assertion_id":"wrong","assertion_id":'+json.dumps(self.aid)+',"revision":1}',
            '['*1100+'0'+']'*1100,'not json','x'*16385]
        for raw in values:
            with self.store.transaction():self.store.db.execute("UPDATE operations SET result_json=? WHERE operation_id='second-edge'",(raw,))
            self.assertFalse(self.authority()['supported']);self.assertFalse(self.plan()['executable'])

    def test_derived_contribution_cannot_be_used_as_original_authority(self):
        child=self.store.db.execute('SELECT id FROM evidence_contributions WHERE assertion_id=? AND assertion_revision=2 AND source_id=?',
            (self.aid,self.h.second['source_id'])).fetchone()[0]
        authority=self.authority(child);self.assertFalse(authority['supported']);self.assertIn('DERIVED_CONTRIBUTION_IS_NOT_ORIGINAL',authority['reason_codes'])

    def test_unknown_legacy_contribution_stays_unproven(self):
        row=self.store.db.execute('SELECT * FROM evidence_contributions WHERE id=?',(self.root,)).fetchone()
        with self.store.transaction():self.store.db.execute('''INSERT INTO evidence_contributions
            (id,workspace_id,scope_id,assertion_id,assertion_revision,source_id,source_revision,origin_kind) VALUES (?,?,?,?,?,?,?,'legacy_unknown')''',
            ('legacy:synthetic-original',row['workspace_id'],self.f.scope,self.aid,1,row['source_id'],row['source_revision']))
        authority=self.authority('legacy:synthetic-original');self.assertFalse(authority['supported']);self.assertIn('ORIGINAL_ATTRIBUTION_UNKNOWN',authority['reason_codes'])

    def test_authority_requires_managed_snapshot_and_admin_public_boundary(self):
        with self.assertRaises(PlatformError) as error:native_original(self.store,self.f.scope,self.root)
        self.assertEqual(error.exception.code,'EVIDENCE_INHERITANCE_CONTEXT')
        self.store.set_grants(self.f.admin,self.f.agent.principal_id,self.f.scope,['read','write','accept'])
        with self.assertRaises(PlatformError):self.api.preview(self.f.agent,self.f.scope,contribution_id=self.root)

    def test_native_database_guard_rejects_nonadmin_even_with_scope_permissions(self):
        self.store.set_grants(self.f.admin,self.f.agent.principal_id,self.f.scope,['read','write','accept'])
        before=self.snapshot();principal=self.store._principal(self.f.agent)
        def insert():
            self.store.db.execute('INSERT INTO evidence_contribution_withdrawals VALUES (?,?,?,?,?,?,?,?)',
                (self.root,principal['workspace_id'],self.f.scope,self.f.agent.principal_id,'invalid-direct-withdrawal','0'*64,'Synthetic direct guard test',self.store.clock()))
            return {'withdrawn':True}
        with self.assertRaises(sqlite3.IntegrityError):
            self.store._command(self.f.agent,self.f.scope,'accept','invalid-direct-withdrawal','synthetic.invalid',{},insert)
        self.assertEqual(before,self.snapshot())

    def test_native_database_guard_rejects_derived_target_even_for_admin(self):
        child=self.store.db.execute('SELECT id FROM evidence_contributions WHERE assertion_id=? AND assertion_revision=2 AND source_id=?',
            (self.aid,self.h.second['source_id'])).fetchone()[0]
        before=self.snapshot();principal=self.store._principal(self.f.admin)
        def insert():
            self.store.db.execute('INSERT INTO evidence_contribution_withdrawals VALUES (?,?,?,?,?,?,?,?)',
                (child,principal['workspace_id'],self.f.scope,self.f.admin.principal_id,'invalid-derived-withdrawal','0'*64,'Synthetic derived guard test',self.store.clock()))
            return {'withdrawn':True}
        with self.assertRaises(sqlite3.IntegrityError):
            self.store._command(self.f.admin,self.f.scope,'accept','invalid-derived-withdrawal','synthetic.invalid',{},insert)
        self.assertEqual(before,self.snapshot())


if __name__=='__main__':unittest.main()
