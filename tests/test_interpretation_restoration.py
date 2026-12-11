"""Compensating candidates select immutable historical meaning, not live aliases."""
import unittest
from unittest.mock import patch
from seraph_platform import PlatformError
from seraph_platform.core import digest
from seraph_platform.entity_redirects import EntityRedirects
from seraph_platform.identity_revision_batch import revise_candidates
from seraph_platform.evidence_inheritance import EvidenceInheritance
import test_identity_revision_batch as fixtures


class InterpretationRestorationTests(unittest.TestCase):
    def setUp(self):
        self.h=fixtures.IdentityRevisionBatchTests();self.addCleanup(self.h.doCleanups);self.h.setUp()
        self.f=self.h.f;self.store=self.h.store;self.h.apply();self.api=self.h.api
        with self.store.transaction():EntityRedirects(self.store)._append_in_transaction(self.f.admin,self.f.scope,
            source_id=self.h.ids[1],target_id=self.h.ids[3],state='active',expected_redirect_revision=0,
            expected_source_revision=1,expected_target_revision=1,reason='Synthetic later object alias',operation_id='restore-object-later-alias')

    def changes(self):
        return [dict(assertion_id=self.h.claims[i],expected_revision=2,body=self.h.bodies[i],interpretation_from_revision=1,
            revision_operation_id='restore-revision:'+str(i),attachment_operation_prefix='restore-edge:',registration_operation_id='restore-inheritance:'+str(i)) for i in (0,1)]
    def restore(self,changes=None):
        with self.store.transaction():return revise_candidates(self.store,self.f.admin,self.f.scope,
            self.changes() if changes is None else changes,reason='Synthetic checked historical identity restoration')

    def test_historical_fixed_target_is_copied_literally_even_after_it_becomes_alias(self):
        old=self.h.snapshot();parents={aid:EvidenceInheritance(self.store).plan(self.f.admin,self.f.scope,assertion_id=aid,from_revision=2) for aid in self.h.claims[:2]}
        result=self.restore();self.assertEqual([r['revision'] for r in result],[3,3])
        for aid,body in zip(self.h.claims,self.h.bodies):
            if aid not in parents:continue
            record=self.store.get_assertion(self.f.admin,self.f.scope,aid)
            self.assertEqual(record['body'],body)
            old_meaning=self.api.read(self.f.admin,self.f.scope,assertion_id=aid,assertion_revision=1)
            current=self.api.read(self.f.admin,self.f.scope,assertion_id=aid,assertion_revision=3)
            self.assertEqual(current['endpoints'],old_meaning['endpoints']);self.assertTrue(current['endpoints']['object_entity_id']['pinned'])
            self.assertEqual(current['endpoints']['object_entity_id']['interpreted_entity_id'],self.h.ids[1])
            expected={e['source_id']:e['roots'] for e in parents[aid]['edges']}
            for child,source in self.store.db.execute('SELECT id,source_id FROM evidence_contributions WHERE assertion_id=? AND assertion_revision=3',(aid,)):
                self.assertEqual(EvidenceInheritance(self.store).inspect(self.f.admin,self.f.scope,contribution_id=child)['roots'],expected[source])
        for table in ('assertion_revisions','assertion_interpretations','assertion_keys'):
            self.assertEqual(old[table],self.h.snapshot()[table][:len(old[table])])
        self.assertFalse(self.store.db.execute('PRAGMA foreign_key_check').fetchall())

    def test_ordinary_revision_still_resolves_changed_endpoint_and_cannot_select_history(self):
        aid=self.h.claims[0];record=self.store.get_assertion(self.f.admin,self.f.scope,aid);ref=record['evidence'][0]
        self.store.revise_assertion(self.f.admin,self.f.scope,aid,body=self.h.bodies[0],source_id=ref['source_id'],source_revision=ref['source_revision'],
            expected_revision=2,reason='Synthetic ordinary endpoint choice',operation_id='ordinary-restoration-control')
        current=self.api.read(self.f.admin,self.f.scope,assertion_id=aid,assertion_revision=3)
        self.assertFalse(current['endpoints']['object_entity_id']['pinned']);self.assertEqual(current['endpoints']['object_entity_id']['interpreted_entity_id'],self.h.ids[3])

    def test_changed_historical_stored_endpoint_is_rejected_instead_of_silently_losing_pin(self):
        changes=self.changes();changes[0]['body']=dict(changes[0]['body'],object_entity_id=self.h.ids[3]);before=self.h.snapshot()
        with self.assertRaises(PlatformError) as error:self.restore(changes)
        self.assertEqual(error.exception.code,'HISTORICAL_INTERPRETATION_REVIEW_REQUIRED');self.assertEqual(before,self.h.snapshot())

    def test_future_or_invalid_history_revision_cannot_be_selected(self):
        for version in (3,0,True,None):
            changes=self.changes();changes[1]['interpretation_from_revision']=version;before=self.h.snapshot()
            with self.assertRaises(PlatformError):self.restore(changes)
            self.assertEqual(before,self.h.snapshot())

    def test_late_pin_copy_failure_rolls_back_both_compensating_candidates(self):
        import seraph_platform.interpretation_revision as module
        original=module.carry;calls=[];before=self.h.snapshot()
        def late(*args,**kwargs):
            result=original(*args,**kwargs);calls.append(1)
            if len(calls)==2:raise RuntimeError('Synthetic failure after second historical pin copy')
            return result
        with patch.object(module,'carry',side_effect=late),self.assertRaises(RuntimeError):self.restore()
        self.assertEqual(len(calls),2);self.assertEqual(before,self.h.snapshot())

    def test_fact_text_change_cannot_adopt_historical_meaning_with_old_evidence(self):
        changes=self.changes();changes[0]['body']=dict(changes[0]['body'],text='Different factual statement');before=self.h.snapshot()
        with self.assertRaises(PlatformError) as error:self.restore(changes)
        self.assertEqual(error.exception.code,'EVIDENCE_INHERITANCE_NOT_IDENTITY_ONLY');self.assertEqual(before,self.h.snapshot())

    def test_nonadmin_cannot_select_historical_meaning_even_with_scope_permissions(self):
        aid=self.h.claims[0];ref=self.store.get_assertion(self.f.admin,self.f.scope,aid)['evidence'][0]
        self.store.set_grants(self.f.admin,self.f.agent.principal_id,self.f.scope,['read','write','accept']);before=self.h.snapshot()
        with self.assertRaises(PlatformError):self.store._revise_assertion(self.f.agent,self.f.scope,aid,body=self.h.bodies[0],
            source_id=ref['source_id'],source_revision=ref['source_revision'],expected_revision=2,_restore_revision=1,
            reason='Unprivileged synthetic restoration',operation_id='denied-historical-meaning')
        self.assertEqual(before,self.h.snapshot())

    def test_native_receipt_binds_history_selection_and_exact_retry_does_not_write(self):
        self.restore();aid=self.h.claims[0];ref=self.store.get_assertion(self.f.admin,self.f.scope,aid)['evidence'][0]
        kwargs=dict(body=self.h.bodies[0],source_id=ref['source_id'],source_revision=ref['source_revision'],expected_revision=2,
            reason='Synthetic checked historical identity restoration',operation_id='restore-revision:0')
        before=self.h.snapshot()
        self.assertEqual(self.store._revise_assertion(self.f.admin,self.f.scope,aid,**kwargs,_restore_revision=1),dict(assertion_id=aid,revision=3))
        self.assertEqual(before,self.h.snapshot())
        with self.assertRaises(PlatformError) as error:self.store.revise_assertion(self.f.admin,self.f.scope,aid,**kwargs)
        self.assertEqual(error.exception.code,'OPERATION_REUSED');self.assertEqual(before,self.h.snapshot())

    def test_stopped_historical_evidence_cannot_be_restored_using_a_fresh_current_source(self):
        from seraph_platform.forgetting_requests import ForgettingRequests
        from seraph_platform.forgetting_stop import ForgettingStop
        aid=self.h.claims[0];current=self.store.get_assertion(self.f.admin,self.f.scope,aid)
        fresh=self.store.record_source(self.f.admin,self.f.scope,system='synthetic.fresh',external_id='replacement',
            content='Synthetic new independent current observation',operation_id='restoration-fresh-source')
        self.store.revise_assertion(self.f.admin,self.f.scope,aid,body=current['body'],source_id=fresh['source_id'],source_revision=1,
            expected_revision=2,reason='Synthetic current independent support',operation_id='restoration-independent-current')
        for index,ref in enumerate(current['evidence']):
            requests=ForgettingRequests(self.store);review=requests.plans.preview(self.f.admin,self.f.scope,source_id=ref['source_id'])
            request=requests.record(self.f.admin,self.f.scope,review=review,reason='Synthetic historical stop',operation_id='record-historical-stop:'+str(index),confirm_record_only=True)
            ForgettingStop(requests).apply(self.f.admin,self.f.scope,request_id=request['receipt']['request_id'],expected_revision=1,review=review,
                reason='Synthetic historical stop',operation_id='apply-historical-stop:'+str(index),confirm_local_stop=True)
        self.assertFalse(self.store.get_assertion(self.f.admin,self.f.scope,aid).get('content_suppressed',False))
        before=self.h.snapshot()
        with self.assertRaises(PlatformError) as error:self.store._revise_assertion(self.f.admin,self.f.scope,aid,body=self.h.bodies[0],
            source_id=fresh['source_id'],source_revision=1,expected_revision=3,_restore_revision=1,
            reason='Synthetic forbidden stopped restoration',operation_id='blocked-historical-restoration')
        self.assertEqual(error.exception.code,'SOURCE_USE_BLOCKED');self.assertEqual(before,self.h.snapshot())


if __name__=='__main__':unittest.main()
