"""Exact inherited evidence stays on the adjacent retained candidate."""
import unittest
from contextlib import closing
from unittest.mock import patch
from seraph_platform import PlatformStore,PlatformError
from seraph_platform.core import digest
from seraph_platform.assertion_interpretation import AssertionInterpretation
from seraph_platform.entity_redirects import EntityRedirects
from seraph_platform.identity_evidence_revision import revise_candidate
from seraph_platform.inherited_evidence_target import attach,InheritedEvidenceTarget
from seraph_platform.evidence_inheritance import EvidenceInheritance,_Capture
import test_evidence_inheritance as fixtures


class InheritedEvidenceTargetTests(unittest.TestCase):
    def setUp(self):
        self.h=fixtures.EvidenceInheritanceTests();self.h.setUp();self.addCleanup(self.h.doCleanups)
        self.f=self.h.f;self.store=self.f.store;self.aid=self.h.claim['assertion_id'];self.api=self.h.api
        self.second=self.store.record_source(self.f.admin,self.f.scope,system='synthetic.second',external_id='evidence',
            content='Another synthetic original observation',operation_id='second-source')
        self.store.create_assertion(self.f.admin,self.f.scope,body=self.h.body,source_id=self.second['source_id'],source_revision=1,operation_id='second-edge')
        with self.store.transaction():
            AssertionInterpretation(self.store)._capture_in_transaction(self.f.admin,self.f.scope,assertion_id=self.aid,assertion_revision=1,
                expected_body_fingerprint=digest(self.h.body),basis_digest='synthetic-retention',operation_id='retain-before-redirect')
            EntityRedirects(self.store)._append_in_transaction(self.f.admin,self.f.scope,source_id=self.h.entities[0],target_id=self.h.entities[1],
                state='active',expected_redirect_revision=0,expected_source_revision=1,expected_target_revision=1,reason='Synthetic later alias',operation_id='later-alias')

    def snapshot(self):
        return {table:[tuple(r) for r in self.store.db.execute('SELECT * FROM '+table+' ORDER BY rowid')] for table in
            ('assertions','assertion_revisions','assertion_keys','assertion_interpretations','assertion_evidence','evidence_contributions',
             'evidence_identity_derivations','evidence_identity_roots','evidence_identity_seals','operations','outbox','acceptances')}

    def revise(self):
        with self.store.transaction():
            return revise_candidate(self.store,self.f.admin,self.f.scope,assertion_id=self.aid,body=self.h.body,
                evidence=self.store.get_assertion(self.f.admin,self.f.scope,self.aid)['evidence'],expected_revision=1,
                reason='Synthetic identity-only candidate',revision_operation_id='inherited-revision',attachment_operation_prefix='attached:',registration_operation_id='registered')

    def start(self,frame,plan):
        first=plan['edges'][0]
        result=self.store.revise_assertion(self.f.admin,self.f.scope,self.aid,body=self.h.body,
            source_id=first['source_id'],source_revision=first['source_revision'],expected_revision=1,reason='Synthetic candidate',operation_id='first-child')
        child=self.store.db.execute("SELECT id FROM evidence_contributions WHERE operation_id='first-child'").fetchone()[0]
        frame.register(plan,contribution_id=child);return result

    def test_multi_source_revision_preserves_literal_meaning_and_all_original_roots(self):
        old=self.snapshot();plan=self.h.plan();result=self.revise();self.assertEqual(result,dict(assertion_id=self.aid,revision=2))
        current=self.store.get_assertion(self.f.admin,self.f.scope,self.aid)
        self.assertEqual(current['body'],self.h.body);self.assertEqual(len(current['evidence']),2)
        interpretation=AssertionInterpretation(self.store).read(self.f.admin,self.f.scope,assertion_id=self.aid,assertion_revision=2)
        self.assertEqual(interpretation['endpoints']['subject_id']['interpreted_entity_id'],self.h.entities[0])
        children=self.store.db.execute('SELECT id,source_id FROM evidence_contributions WHERE assertion_id=? AND assertion_revision=2',(self.aid,)).fetchall()
        self.assertEqual(len(children),2)
        expected={e['source_id']:e['roots'] for e in plan['edges']}
        with closing(PlatformStore(self.store.path)) as reopened:
            for child in children:
                state=EvidenceInheritance(reopened).inspect(self.f.admin,self.f.scope,contribution_id=child['id'])
                self.assertTrue(state['derived']);self.assertEqual(state['roots'],expected[child['source_id']])
        self.assertEqual(old['assertion_revisions'],self.snapshot()['assertion_revisions'][:len(old['assertion_revisions'])])
        self.assertEqual(old['acceptances'],self.snapshot()['acceptances'])
        self.assertFalse(self.store.db.execute('PRAGMA foreign_key_check').fetchall())

    def test_ordinary_ingestion_cannot_select_the_retained_target_implicitly(self):
        self.revise();before=self.snapshot()
        with self.assertRaises(PlatformError) as error:
            self.store.create_assertion(self.f.admin,self.f.scope,body=self.h.body,source_id=self.second['source_id'],source_revision=1,operation_id='ordinary-ingestion')
        self.assertEqual(error.exception.code,'IDENTITY_AMBIGUOUS');self.assertEqual(before,self.snapshot())

    def test_late_attachment_failure_rolls_back_entire_composed_revision(self):
        before=self.snapshot();original=_Capture.register;calls=[]
        def fail_late(frame,*args,**kwargs):
            result=original(frame,*args,**kwargs);calls.append(1)
            if len(calls)==2:raise RuntimeError('Synthetic failure after second registration')
            return result
        with patch.object(_Capture,'register',fail_late),self.assertRaises(RuntimeError):self.revise()
        self.assertEqual(len(calls),2);self.assertEqual(before,self.snapshot())

    def test_exact_attachment_replay_creates_only_one_contribution(self):
        plan=self.h.plan()
        with self.store.transaction(),self.h.capture('target-replay') as frame:
            result=self.start(frame,plan);ref=plan['edges'][1]
            first=attach(frame,plan,result,ref,'exact-attachment');after=self.snapshot()
            self.assertEqual(attach(frame,plan,result,ref,'exact-attachment'),first);self.assertEqual(after,self.snapshot())
            child=self.store.db.execute("SELECT id FROM evidence_contributions WHERE operation_id='exact-attachment'").fetchone()[0]
            frame.register(plan,contribution_id=child)

    def test_unregistered_attachment_cannot_commit(self):
        before=self.snapshot();plan=self.h.plan()
        with self.assertRaises(PlatformError) as error,self.store.transaction(),self.h.capture('unregistered-attachment') as frame:
            result=self.start(frame,plan);attach(frame,plan,result,plan['edges'][1],'unregistered-edge')
        self.assertEqual(error.exception.code,'EVIDENCE_INHERITANCE_INCOMPLETE');self.assertEqual(before,self.snapshot())

    def test_unrelated_evidence_cannot_be_attached_to_inherited_candidate(self):
        source=self.store.record_source(self.f.admin,self.f.scope,system='synthetic.unrelated',external_id='unrelated',content='Unrelated source',operation_id='unrelated-source')
        before=self.snapshot();plan=self.h.plan()
        with self.assertRaises(PlatformError) as error,self.store.transaction(),self.h.capture('unrelated-attachment') as frame:
            result=self.start(frame,plan);attach(frame,plan,result,dict(source_id=source['source_id'],source_revision=1),'unrelated-edge')
        self.assertEqual(error.exception.code,'EVIDENCE_INHERITANCE_EDGE_MISMATCH');self.assertEqual(before,self.snapshot())

    def test_expired_frame_cannot_attach_after_commit(self):
        plan=self.h.plan()
        with self.store.transaction(),self.h.capture('expired-attachment') as frame:
            result=self.start(frame,plan)
        before=self.snapshot()
        with self.assertRaises(PlatformError) as error:attach(frame,plan,result,plan['edges'][1],'expired-edge')
        self.assertEqual(error.exception.code,'EVIDENCE_INHERITANCE_CONTEXT');self.assertEqual(before,self.snapshot())

    def test_body_mismatch_cannot_use_exact_revision_target(self):
        before=self.snapshot();plan=self.h.plan()
        with self.assertRaises(PlatformError) as error,self.store.transaction(),self.h.capture('body-mismatch') as frame:
            result=self.start(frame,plan);api=AssertionInterpretation(self.store)
            meaning=api.read(self.f.admin,self.f.scope,assertion_id=self.aid,assertion_revision=2)
            target=InheritedEvidenceTarget(frame,self.aid,2,plan['plan_digest'],digest(self.h.body),digest(meaning));ref=plan['edges'][1]
            self.store._create_assertion(self.f.admin,self.f.scope,body=dict(self.h.body,text='Changed factual text'),
                source_id=ref['source_id'],source_revision=ref['source_revision'],operation_id='wrong-body',_inheritance=target)
        self.assertEqual(error.exception.code,'REVISION_CONFLICT');self.assertEqual(before,self.snapshot())

    def test_advanced_head_cannot_receive_evidence_for_old_candidate(self):
        before=self.snapshot();plan=self.h.plan()
        with self.assertRaises(PlatformError) as error,self.store.transaction(),self.h.capture('advanced-head') as frame:
            result=self.start(frame,plan);ref=plan['edges'][0]
            self.store.revise_assertion(self.f.admin,self.f.scope,self.aid,body=self.h.body,
                source_id=ref['source_id'],source_revision=ref['source_revision'],expected_revision=2,reason='Synthetic advanced head',operation_id='advanced-head-revision')
            attach(frame,plan,result,plan['edges'][1],'stale-target-edge')
        self.assertEqual(error.exception.code,'REVISION_CONFLICT');self.assertEqual(before,self.snapshot())

    def test_attachment_requires_first_native_contribution_registration(self):
        before=self.snapshot();plan=self.h.plan()
        with self.assertRaises(PlatformError) as error,self.store.transaction(),self.h.capture('missing-first-registration') as frame:
            ref=plan['edges'][0]
            result=self.store.revise_assertion(self.f.admin,self.f.scope,self.aid,body=self.h.body,
                source_id=ref['source_id'],source_revision=ref['source_revision'],expected_revision=1,reason='Synthetic candidate',operation_id='unregistered-first')
            attach(frame,plan,result,plan['edges'][1],'missing-registration-edge')
        self.assertEqual(error.exception.code,'EVIDENCE_INHERITANCE_UNPROVEN');self.assertEqual(before,self.snapshot())

    def test_original_root_withdrawal_remains_blocked_with_complete_inherited_impact(self):
        from seraph_platform.evidence_withdrawals import EvidenceWithdrawals
        self.revise()
        root=self.store.db.execute('SELECT id FROM evidence_contributions WHERE assertion_id=? AND assertion_revision=1 AND source_id=?',
            (self.aid,self.second['source_id'])).fetchone()[0]
        api=EvidenceWithdrawals(self.store);preview=api.preview(self.f.admin,self.f.scope,contribution_id=root)
        before=self.snapshot();self.assertIn('INHERITED_EVIDENCE_RUNTIME_REQUIRED',preview['blockers'])
        self.assertEqual(preview['inheritance_impact']['derived_contributions'],1)
        self.assertEqual([e['assertion_revision'] for e in preview['inheritance_impact']['edges']],[1,2])
        self.assertTrue(all(not e['edge_active_after'] for e in preview['inheritance_impact']['edges']))
        with self.assertRaises(PlatformError) as error:
            api.apply(self.f.admin,self.f.scope,contribution_id=root,preview_digest=preview['preview_digest'],reason='Synthetic corrected original',operation_id='withdraw-original',confirm_withdraw=True)
        self.assertEqual(error.exception.code,'REVIEW_REQUIRED');self.assertEqual(before,self.snapshot())
        current=self.store.get_assertion(self.f.admin,self.f.scope,self.aid)
        self.assertEqual(len(current['evidence']),2)
        child=self.store.db.execute('SELECT id FROM evidence_contributions WHERE assertion_id=? AND assertion_revision=2 AND source_id=?',
            (self.aid,self.second['source_id'])).fetchone()[0]
        state=self.api.inspect(self.f.admin,self.f.scope,contribution_id=child)
        self.assertTrue(state['derived']);self.assertEqual(state['active_roots'],[root])
        self.assertEqual(self.store.db.execute('SELECT count(*) FROM assertion_evidence WHERE assertion_id=? AND assertion_revision=2',(self.aid,)).fetchone()[0],2)


if __name__=='__main__':unittest.main()
