"""Ordinary edits carry literal meaning, never silently follow a later alias."""
import unittest
from unittest.mock import patch
from seraph_platform import PlatformError
from seraph_platform.assertion_interpretation import AssertionInterpretation
from seraph_platform.entity_redirects import EntityRedirects
from seraph_platform.knowledge_views import KnowledgeViews
from seraph_platform.review import KnowledgeReview
import test_interpretation_readers as fixtures


class InterpretationRevisionTests(unittest.TestCase):
    def setUp(self):
        self.h=fixtures.InterpretationReaderTests();self.h.setUp();self.addCleanup(self.h.doCleanups)
        self.f=self.h.f;self.store=self.f.store;self.aid=self.h.h.incoming['assertion_id'];self.api=AssertionInterpretation(self.store)
        self.h.capture(self.aid);self.h.release()
        self.original=self.store.get_assertion(self.f.admin,self.f.scope,self.aid)
        self.source=self.store.record_source(self.f.admin,self.f.scope,system='synthetic.correction',external_id='new-observation',
            content='Synthetic fresh correction evidence',operation_id='new-observation')['source_id']

    def revise(self,body=None,expected=1,operation='revise-pinned',actor=None):
        return self.store.revise_assertion(actor or self.f.admin,self.f.scope,self.aid,
            body=body or dict(self.original['body'],text='Corrected text retaining endpoints'),source_id=self.source,source_revision=1,
            expected_revision=expected,reason='Synthetic ordinary correction',operation_id=operation)

    def read(self,version):return self.api.read(self.f.admin,self.f.scope,assertion_id=self.aid,assertion_revision=version)

    def snapshot(self):
        return {table:[tuple(r) for r in self.store.db.execute('SELECT * FROM '+table+' ORDER BY rowid')] for table in
            ('assertions','assertion_revisions','assertion_keys','assertion_interpretations','assertion_evidence','evidence_contributions',
             'review_revisions','review_heads','acceptances','acceptance_history','operations','outbox')}

    def test_text_only_edit_copies_retained_ids_not_live_canonical_ids(self):
        before=self.read(1);old_rows=self.snapshot()['assertion_interpretations'];result=self.revise();after=self.read(2)
        self.assertEqual(result,dict(assertion_id=self.aid,revision=2))
        self.assertEqual(after['endpoints'],before['endpoints'])
        self.assertEqual(after['endpoints']['object_entity_id']['interpreted_entity_id'],self.h.ids['root'])
        self.assertNotEqual(after['body_fingerprint'],before['body_fingerprint'])
        self.assertEqual(self.snapshot()['assertion_interpretations'][:len(old_rows)],old_rows)
        self.assertEqual(self.store.get_assertion(self.f.admin,self.f.scope,self.aid,2)['body']['object_entity_id'],self.h.ids['a'])

    def test_copied_literal_is_not_resolved_again_when_it_also_redirects(self):
        with self.store.transaction():EntityRedirects(self.store)._append_in_transaction(self.f.admin,self.f.scope,
            source_id=self.h.ids['root'],target_id=self.h.ids['target'],state='active',expected_redirect_revision=0,
            expected_source_revision=1,expected_target_revision=1,reason='Synthetic later identity change',operation_id='root-now-alias')
        self.revise();endpoint=self.read(2)['endpoints']['object_entity_id']
        self.assertEqual(endpoint['interpreted_entity_id'],self.h.ids['root']);self.assertTrue(endpoint['pinned'])

    def test_explicit_endpoint_change_uses_current_resolution_and_does_not_copy_old_pin(self):
        self.revise(dict(self.original['body'],object_entity_id=self.h.ids['root']))
        endpoint=self.read(2)['endpoints']['object_entity_id']
        self.assertFalse(endpoint['pinned']);self.assertEqual(endpoint['stored_entity_id'],self.h.ids['root'])
        self.assertTrue(self.read(1)['endpoints']['object_entity_id']['pinned'])

    def test_effective_retained_identity_collision_rolls_back_before_reserving_a_key(self):
        self.store.create_assertion(self.f.admin,self.f.scope,body=dict(self.original['body'],predicate='distinct',object_entity_id=self.h.ids['root']),
            source_id=self.source,source_revision=1,operation_id='other-semantic-owner')
        before=self.snapshot()
        with self.assertRaises(PlatformError) as error:self.revise(dict(self.original['body'],predicate='distinct'))
        self.assertEqual(error.exception.code,'IDENTITY_AMBIGUOUS');self.assertEqual(before,self.snapshot())

    def test_write_read_agent_can_preserve_meaning_without_accept_or_admin(self):
        self.store.set_grants(self.f.admin,self.f.agent.principal_id,self.f.scope,['read','write'])
        self.revise(actor=self.f.agent)
        rows=self.store.db.execute('SELECT principal_id FROM assertion_interpretations WHERE scope_id=? AND assertion_id=? AND assertion_revision=2',
            (self.f.scope,self.aid)).fetchall()
        self.assertTrue(rows);self.assertTrue(all(r[0]==self.f.agent.principal_id for r in rows))
        review=KnowledgeReview(self.store).get(self.f.admin,self.f.scope,self.aid)
        self.assertEqual(review['status'],'unassessed');self.assertIsNone(review['confidence'])
        self.assertFalse(self.store.db.execute('SELECT 1 FROM acceptances WHERE assertion_id=?',(self.aid,)).fetchone())

    def test_old_acceptance_and_exact_operation_retry_remain_unchanged(self):
        self.store.accept(self.f.admin,self.f.scope,self.aid,assertion_revision=1,expected_assertion_revision=1,
            expected_acceptance_revision=0,reason='Synthetic prior L3',operation_id='prior-l3')
        accepted=self.snapshot()['acceptances'];first=self.revise();after=self.snapshot()
        self.assertEqual(self.revise(),first);self.assertEqual(after,self.snapshot());self.assertEqual(self.snapshot()['acceptances'],accepted)
        self.assertEqual(self.store.get_accepted(self.f.admin,self.f.scope,self.aid)['revision'],1)

    def test_late_copy_failure_rolls_back_new_body_keys_evidence_pins_and_receipt(self):
        import seraph_platform.interpretation_revision as module
        original=module.carry;before=self.snapshot()
        def late(*args,**kwargs):original(*args,**kwargs);raise RuntimeError('Synthetic failure after pin copy')
        with patch.object(module,'carry',side_effect=late):
            with self.assertRaises(RuntimeError):self.revise()
        self.assertEqual(before,self.snapshot())

    def test_consecutive_text_revisions_preserve_the_same_literal_meaning(self):
        self.revise();current=self.store.get_assertion(self.f.admin,self.f.scope,self.aid)
        self.revise(dict(current['body'],text='Another correction'),expected=2,operation='revise-again')
        self.assertEqual(self.read(3)['endpoints'],self.read(1)['endpoints'])
        self.assertEqual(self.store.db.execute('SELECT count(*) FROM assertion_interpretations WHERE assertion_id=?',(self.aid,)).fetchone()[0],6)

    def test_knowledge_edit_accepts_expected_retained_meaning_and_does_not_rebind_it(self):
        result=KnowledgeViews(self.store).edit(self.f.admin,self.f.scope,assertion_id=self.aid,
            body=dict(self.original['body'],text='Edited through knowledge API'),evidence_text='New synthetic evidence',
            expected_assertion_revision=1,expected_acceptance_revision=0,layer='L2',reason='Synthetic view correction',operation_id='view-correction',
            expected_entity_ids={field:row['interpreted_entity_id'] for field,row in self.read(1)['endpoints'].items()})
        self.assertEqual(result['revision'],2);self.assertEqual(self.read(2)['endpoints'],self.read(1)['endpoints'])

    def test_stopped_source_cannot_supply_retained_meaning_to_fresh_source(self):
        from seraph_platform.forgetting_requests import ForgettingRequests
        from seraph_platform.forgetting_stop import ForgettingStop
        source=self.original['evidence'][0]['source_id'];requests=ForgettingRequests(self.store)
        review=requests.plans.preview(self.f.admin,self.f.scope,source_id=source)
        request=requests.record(self.f.admin,self.f.scope,review=review,reason='Synthetic stop',operation_id='forget-copy-source',confirm_record_only=True)
        ForgettingStop(requests).apply(self.f.admin,self.f.scope,request_id=request['receipt']['request_id'],expected_revision=1,review=review,
            reason='Synthetic stop',operation_id='stop-copy-source',confirm_local_stop=True)
        before=self.snapshot()
        with self.assertRaises(PlatformError) as error:self.revise()
        self.assertEqual(error.exception.code,'SOURCE_USE_BLOCKED');self.assertEqual(before,self.snapshot())
