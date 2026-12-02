"""Native absence is sufficient only when no other current/accepted ID exists."""
import unittest
from unittest.mock import patch
import test_promotion_conflicts as fixtures
from seraph_platform import PlatformError
from seraph_platform.core import request_authority
from seraph_platform.retrieval import Retrieval
from seraph_platform.promotion_conflicts import PromotionConflicts


class StructuralAbsenceTests(unittest.TestCase):
    def setUp(self):
        self.h=fixtures.PromotionConflictTests();self.h.setUp();self.addCleanup(self.h.doCleanups)
        self.f=self.h.f;self.f.ready()
        self.record=self.f.store.get_assertion(self.f.agent,self.f.scope,self.f.id)
        self.checker=PromotionConflicts(self.f.store)

    def reference(self):
        with patch.object(self.f.store,'_read_authority',None):
            return self.checker.check(self.f.agent,self.f.scope,self.record)

    def test_no_other_raw_id_skips_generic_qualification_without_changing_report(self):
        f=self.f
        with f.store.transaction(read_only=True):
            expected=self.reference();before=f.store.db.total_changes
            with patch.object(Retrieval,'_eligible',side_effect=AssertionError('Empty counterpart set scanned')):
                actual=self.checker.check(f.agent,f.scope,self.record)
            self.assertEqual(actual,expected);self.assertTrue(actual['complete'])
            self.assertEqual(actual['checked_counterparts'],0);self.assertEqual(f.store.db.total_changes,before)

    def test_current_counterpart_still_uses_both_original_scans(self):
        f=self.f;self.h.counterpart(f,polarity='negative')
        original=Retrieval._eligible
        with f.store.transaction(read_only=True):
            expected=self.reference()
            with patch.object(Retrieval,'_eligible',autospec=True,side_effect=original) as scan:
                actual=self.checker.check(f.agent,f.scope,self.record)
            self.assertEqual(actual,expected);self.assertEqual(scan.call_count,2)
            self.assertEqual(actual['conflicting_counterpart_count'],1)

    def move_counterpart(self,accepted):
        f=self.f;key=self.h.counterpart(f,polarity='negative')
        if accepted:
            f.store.accept(f.admin,f.scope,key,assertion_revision=1,expected_assertion_revision=1,
                expected_acceptance_revision=0,reason='Synthetic historical acceptance',operation_id='historical-counterpart')
        new=f.store.create_entity(f.admin,f.scope,namespace='synthetic',external_key='moved',type_key='service',name='Moved subject',operation_id='moved-subject')['entity_id']
        f.store.revise_assertion(f.admin,f.scope,key,body={**f.body,'subject_id':new,'polarity':'negative','text':'Moved current counterpart'},
            source_id=f.a['source_id'],source_revision=1,expected_revision=1,reason='Synthetic move',operation_id='move-counterpart')
        return key

    def test_historical_accepted_counterpart_cannot_be_missed_by_current_subject(self):
        f=self.f;key=self.move_counterpart(True)
        with f.store.transaction(read_only=True):
            report=self.checker.check(f.agent,f.scope,self.record)
            self.assertEqual(report,self.reference())
            self.assertEqual(report['conflicting_counterpart_count'],1)
            self.assertEqual(report['conflicts'][0]['assertion_id'],key)
            self.assertEqual(report['conflicts'][0]['assertion_revision'],1)

    def test_unselected_history_does_not_prevent_actual_absence_proof(self):
        f=self.f;self.move_counterpart(False)
        with f.store.transaction(read_only=True):
            expected=self.reference()
            with patch.object(Retrieval,'_eligible',side_effect=AssertionError('Nonhead history became counterpart')):
                report=self.checker.check(f.agent,f.scope,self.record)
            self.assertEqual(report,expected);self.assertEqual(report['checked_counterparts'],0)

    def test_future_unqualified_rows_still_count_toward_original_scan_budget(self):
        f=self.f
        with f.store.transaction():
            for number in range(499):
                f.store.create_assertion(f.admin,f.scope,
                    body={'text':'Synthetic future '+str(number),'subject_id':f.entities[0],'predicate':'future_value',
                          'object_value':{'type':'number','value':number},'valid_from':'2099-01-01T00:00:00Z'},
                    source_id=f.a['source_id'],source_revision=1,operation_id='future-'+str(number))
        with f.store.transaction(read_only=True):
            report=self.checker.check(f.agent,f.scope,self.record)
            self.assertEqual(report,self.reference());self.assertTrue(report['complete'])
            self.assertEqual(report['checked_counterparts'],0)
        f.store.create_assertion(f.admin,f.scope,
            body={'text':'Synthetic future overflow','subject_id':f.entities[0],'predicate':'future_value',
                  'object_value':{'type':'number','value':499},'valid_from':'2099-01-01T00:00:00Z'},
            source_id=f.a['source_id'],source_revision=1,operation_id='future-overflow')
        with f.store.transaction(read_only=True):
            report=self.checker.check(f.agent,f.scope,self.record)
            self.assertEqual(report,self.reference());self.assertFalse(report['complete'])
            self.assertEqual(report['blocker'],'PROMOTION_CONFLICT_SCAN_LIMIT')

    def test_authority_is_checked_before_native_probe_and_writers_keep_old_path(self):
        f=self.f
        with f.store.transaction(read_only=True),request_authority([],['read']):
            with patch.object(self.checker,'_raw_counterpart_exists',side_effect=AssertionError('Unauthorized probe')):
                with self.assertRaises(PlatformError) as error:self.checker.check(f.agent,f.scope,self.record)
            self.assertEqual(error.exception.code,'NOT_FOUND')
        with f.store.transaction(),patch.object(self.checker,'_raw_counterpart_exists',side_effect=AssertionError('Writer used read-only shortcut')):
            self.assertEqual(self.checker.check(f.agent,f.scope,self.record)['checked_counterparts'],0)

    def test_native_query_uses_subject_index_with_unrelated_work_bounded(self):
        f=self.f
        def measured():
            statements=[];steps=[0]
            with f.store.transaction(read_only=True):
                f.store.db.set_trace_callback(statements.append)
                f.store.db.set_progress_handler(lambda:steps.__setitem__(0,steps[0]+1) or 0,1)
                try:self.assertFalse(self.checker._raw_counterpart_exists(f.scope,f.entities[0],f.id))
                finally:f.store.db.set_trace_callback(None);f.store.db.set_progress_handler(None,0)
                sql=next(s for s in statements if 'CROSS JOIN assertions a' in s)
                plan=[r[3] for r in f.store.db.execute('EXPLAIN QUERY PLAN '+sql)]
                self.assertTrue(any('assertion_subject_revisions' in p and '<expr>=?' in p for p in plan),plan)
            return steps[0]
        before=measured()
        with f.store.transaction():
            for number in range(300):f.add('Unrelated native absence '+str(number))
        self.assertLessEqual(measured(),before+50)
