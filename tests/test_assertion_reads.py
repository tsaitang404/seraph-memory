"""Borrowed canonical assertions never bypass suppression or request authority."""
import json
import unittest
from unittest.mock import patch
import test_promotion as fixtures
from seraph_platform import PlatformError,Session
from seraph_platform.core import request_authority
from seraph_platform.promotion import _AssertionReads
from seraph_platform.retrieval import _canonical_query,Retrieval
from seraph_platform.forgetting_requests import ForgettingRequests
from seraph_platform.forgetting_stop import ForgettingStop


class AssertionReadTests(unittest.TestCase):
    def setUp(self):
        self.f=fixtures.PromotionTests();self.f.setUp();self.addCleanup(self.f.doCleanups)
        self.f.ready()

    def capture(self,session=None):
        f=self.f;session=f.agent if session is None else session
        row=f.store.db.execute(_canonical_query('L3')+' AND a.id=?',(f.scope,f.id)).fetchone()
        refs=[dict(r) for r in f.store.db.execute('SELECT source_id,source_revision FROM active_assertion_evidence WHERE assertion_id=? AND assertion_revision=?',(f.id,row['revision']))]
        context=_AssertionReads(f.store,session,f.scope)
        return context,context.capture(row,json.loads(row['body_json']),refs)

    def stop(self,source,key):
        f=self.f;requests=ForgettingRequests(f.store)
        review=requests.plans.preview(f.admin,f.scope,source_id=source['source_id'])
        recorded=requests.record(f.admin,f.scope,review=review,reason='Synthetic source stop',operation_id='intent-'+key,confirm_record_only=True)
        ForgettingStop(requests).apply(f.admin,f.scope,request_id=recorded['receipt']['request_id'],expected_revision=1,
            review=review,reason='Synthetic source stop',operation_id='stop-'+key,confirm_local_stop=True)

    def test_complete_diagnostics_match_without_reloading_assertion(self):
        f=self.f
        with f.store.transaction(read_only=True):
            expected=f.promotion.check(f.agent,f.scope,f.id,assertion_revision=1)
            context,borrowed=self.capture();self.assertTrue(context.valid())
            with patch.object(f.store,'get_assertion',side_effect=AssertionError('Borrowed assertion reloaded')):
                self.assertEqual(f.promotion.check(f.agent,f.scope,f.id,assertion_revision=1,_read_record=borrowed),expected)
        with patch.object(f.store,'get_assertion',side_effect=AssertionError('Public recall reloaded assertion')):
            self.assertEqual(f.search('Service',layer='L3')['total'],1)

    def test_historical_l3_does_not_replace_current_l2_or_implicit_revision(self):
        f=self.f
        f.store.revise_assertion(f.admin,f.scope,f.id,body={**f.body,'text':'Service revised candidate'},
            source_id=f.a['source_id'],source_revision=1,expected_revision=1,reason='Synthetic revision',operation_id='new-candidate')
        with f.store.transaction(read_only=True):
            _,borrowed=self.capture()
            expected=f.promotion.check(f.agent,f.scope,f.id,assertion_revision=1)
            self.assertEqual(f.promotion.check(f.agent,f.scope,f.id,assertion_revision=1,_read_record=borrowed),expected)
            self.assertEqual(expected['assertion_revision'],1);self.assertEqual(expected['current_revision'],2)
            with patch.object(f.store,'get_assertion',wraps=f.store.get_assertion) as get:
                current=f.promotion.check(f.agent,f.scope,f.id,_read_record=borrowed)
                self.assertEqual(current['assertion_revision'],2);get.assert_called_once()

    def test_delegated_authority_is_rechecked_even_when_context_is_valid(self):
        f=self.f
        with f.store.transaction(read_only=True):
            _,borrowed=self.capture()
            with request_authority([f.scope],[]):
                with self.assertRaises(PlatformError) as error:
                    f.promotion.check(f.agent,f.scope,f.id,assertion_revision=1,_read_record=borrowed)
            self.assertEqual(error.exception.code,'INSUFFICIENT_SCOPE')

    def test_wrong_identity_scope_revision_and_old_transaction_fall_back(self):
        f=self.f
        with f.store.transaction(read_only=True):
            context,borrowed=self.capture()
            for scope,key,version,session in [('wrong-scope',f.id,1,f.agent),
                    (f.scope,'wrong-assertion',1,f.agent),(f.scope,f.id,True,f.agent),
                    (f.scope,f.id,2,f.agent),(f.scope,f.id,1,Session(f.agent.principal_id))]:
                self.assertIsNone(borrowed.resolve(f.store,session,scope,key,version))
        self.assertFalse(context.valid())
        with f.store.transaction(read_only=True),patch.object(f.store,'get_assertion',wraps=f.store.get_assertion) as get:
            result=f.promotion.check(f.agent,f.scope,f.id,assertion_revision=1,_read_record=borrowed)
            self.assertTrue(result['ready']);get.assert_called_once()

    def test_any_scoped_stop_disables_reuse_and_preserves_real_suppression(self):
        f=self.f;self.stop(f.a,'a')
        with f.store.transaction(read_only=True):
            context,borrowed=self.capture()
            self.assertFalse(context.valid());self.assertIsNone(borrowed)
            expected=f.promotion.check(f.agent,f.scope,f.id,assertion_revision=1)
            with patch.object(f.store,'get_assertion',wraps=f.store.get_assertion) as get:
                self.assertEqual(f.promotion.check(f.agent,f.scope,f.id,assertion_revision=1,_read_record=borrowed),expected)
                get.assert_called_once()
        self.stop(f.b,'b')
        record=f.store.get_assertion(f.agent,f.scope,f.id)
        self.assertTrue(record['content_suppressed'])
        with f.store.transaction(read_only=True):
            context,borrowed=self.capture();self.assertFalse(context.valid());self.assertIsNone(borrowed)
        self.assertEqual(f.search('Service',layer='L3')['total'],0)

    def test_unrelated_source_stop_also_retains_original_read_path(self):
        f=self.f
        unrelated=f.store.record_source(f.admin,f.scope,system='synthetic',external_id='unrelated',
            content='Synthetic unreferenced source',operation_id='unrelated-source')
        self.stop(unrelated,'unrelated')
        with f.store.transaction(read_only=True):
            context,borrowed=self.capture();self.assertFalse(context.valid());self.assertIsNone(borrowed)
        with patch.object(f.store,'get_assertion',wraps=f.store.get_assertion) as get:
            self.assertEqual(f.search('Service',layer='L3')['total'],1)
            get.assert_called_once()

    def test_same_connection_write_invalidates_borrow_before_source_stop_check(self):
        f=self.f
        with f.store.transaction():
            context,borrowed=self.capture()
            f.attest(f.a,'engineering',expected=1,status='retracted')
            self.assertFalse(context.valid())
            expected=f.promotion.check(f.agent,f.scope,f.id,assertion_revision=1)
            with patch.object(f.store,'get_assertion',wraps=f.store.get_assertion) as get:
                self.assertEqual(f.promotion.check(f.agent,f.scope,f.id,assertion_revision=1,_read_record=borrowed),expected)
                self.assertFalse(expected['ready']);get.assert_called_once()

    def test_nested_rollback_invalidates_borrow_created_after_uncommitted_write(self):
        f=self.f
        with f.store.transaction():
            with self.assertRaisesRegex(RuntimeError,'Synthetic rollback'):
                with f.store.transaction():
                    f.store.revise_assertion(f.admin,f.scope,f.id,body={**f.body,'text':'Uncommitted candidate'},
                        source_id=f.a['source_id'],source_revision=1,expected_revision=1,
                        reason='Synthetic nested write',operation_id='rolled-back-candidate')
                    context,borrowed=self.capture()
                    self.assertTrue(context.valid());self.assertEqual(borrowed.record['current_revision'],2)
                    changes=f.store.db.total_changes
                    raise RuntimeError('Synthetic rollback')
            # SQLite total_changes does not decrease when a savepoint rolls back.
            self.assertEqual(f.store.db.total_changes,changes)
            expected=f.promotion.check(f.agent,f.scope,f.id,assertion_revision=1)
            actual=f.promotion.check(f.agent,f.scope,f.id,assertion_revision=1,_read_record=borrowed)
            self.assertEqual(actual,expected);self.assertEqual(actual['current_revision'],1)
            self.assertFalse(context.valid())

    def test_native_readonly_connection_uses_same_guarded_reuse(self):
        f=self.f;reader=f.store.open_reader();self.addCleanup(reader.close)
        before=reader.db.total_changes
        with patch.object(reader,'get_assertion',side_effect=AssertionError('Readonly recall reloaded assertion')):
            result=Retrieval(reader).search(f.agent,f.scope,query='Service',layer='L3')
        self.assertEqual(result,f.search('Service',layer='L3'))
        self.assertEqual(reader.db.total_changes,before)

    def test_canonical_review_projection_matches_without_second_review_select(self):
        f=self.f
        with f.store.transaction(read_only=True):
            expected=f.promotion.check(f.agent,f.scope,f.id,assertion_revision=1)
            _,borrowed=self.capture();self.assertTrue(borrowed.review_loaded)
            statements=[];f.store.db.set_trace_callback(statements.append)
            try:actual=f.promotion.check(f.agent,f.scope,f.id,assertion_revision=1,_read_record=borrowed)
            finally:f.store.db.set_trace_callback(None)
            self.assertEqual(actual,expected)
            self.assertFalse(any('SELECT * FROM review_revisions' in sql for sql in statements))

    def test_older_projection_without_review_column_uses_canonical_fallback(self):
        f=self.f
        with f.store.transaction(read_only=True):
            context,borrowed=self.capture()
            borrowed.review_loaded=False;borrowed.review=None
            expected=f.promotion.check(f.agent,f.scope,f.id,assertion_revision=1)
            statements=[];f.store.db.set_trace_callback(statements.append)
            try:actual=f.promotion.check(f.agent,f.scope,f.id,assertion_revision=1,_read_record=borrowed)
            finally:f.store.db.set_trace_callback(None)
            self.assertEqual(actual,expected)
            self.assertTrue(any('SELECT * FROM review_revisions' in sql for sql in statements))

    def test_review_change_invalidates_borrowed_review(self):
        f=self.f
        with f.store.transaction():
            context,borrowed=self.capture()
            f.assess(expected_review_revision=1,status='needs_review',confidence=.2,operation_id='review-updated')
            self.assertFalse(context.valid())
            expected=f.promotion.check(f.agent,f.scope,f.id,assertion_revision=1)
            actual=f.promotion.check(f.agent,f.scope,f.id,assertion_revision=1,_read_record=borrowed)
            self.assertEqual(actual,expected);self.assertFalse(actual['ready'])

    def test_absent_review_is_borrowed_as_absence_not_previous_review(self):
        f=self.f
        claim,_=f.add('Synthetic unreviewed manual fact')
        f.id=claim['assertion_id']
        f.store.accept(f.admin,f.scope,f.id,assertion_revision=1,expected_assertion_revision=1,
            expected_acceptance_revision=0,status='accepted',reason='Synthetic manual acceptance',operation_id='manual-unreviewed')
        with f.store.transaction(read_only=True):
            expected=f.promotion.check(f.agent,f.scope,f.id,assertion_revision=1)
            _,borrowed=self.capture()
            self.assertTrue(borrowed.review_loaded);self.assertIsNone(borrowed.review)
            actual=f.promotion.check(f.agent,f.scope,f.id,assertion_revision=1,_read_record=borrowed)
            self.assertEqual(actual,expected);self.assertIn('REVIEW_REQUIRED',actual['reasons'])
