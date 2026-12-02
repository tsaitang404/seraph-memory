"""Bounded native structural rows; canonical eligibility still runs per check."""
import json
from pathlib import Path
import unittest
from unittest.mock import patch
import test_retrieval as fixtures
from seraph_platform import PlatformStore
from seraph_platform.retrieval import Retrieval,_StructuralRows
from seraph_platform.promotion_conflicts import PromotionConflicts


class StructuralReadTests(unittest.TestCase):
    def setUp(self):
        self.f=fixtures.RetrievalTests();self.f.setUp();self.addCleanup(self.f.doCleanups)

    def host(self,key):
        f=self.f
        return f.store.create_entity(f.admin,f.scope,namespace='batch.synthetic',external_key=key,
            type_key='host',name='Synthetic '+key,operation_id='host-'+key)['entity_id']

    def accept(self,fact,key):
        f=self.f
        f.store.accept(f.admin,f.scope,fact['assertion_id'],assertion_revision=1,
            expected_assertion_revision=1,expected_acceptance_revision=0,reason='Synthetic',operation_id='accept-'+key)

    def batch(self,*subjects):
        f=self.f
        return _StructuralRows(f.store,f.scope,[{'body_json':json.dumps({'subject_id':s})} for s in subjects])

    def test_opt_in_and_default_have_identical_complete_public_results(self):
        f=self.f
        for number in range(9):
            host=self.host('public-'+str(number))
            fact,_=f.add('memory public '+str(number),subject_id=host,predicate='online',object_value={'type':'boolean','value':True})
            self.accept(fact,'public-'+str(number))
            f.add('auxiliary '+str(number),subject_id=host,predicate='other_online',object_value={'type':'boolean','value':True})
        before=f.store.db.total_changes;statements=[]
        expected=f.search('memory',layer='L3',limit=2)
        fast=Retrieval(f.store,structural_batch=True)
        f.store.db.set_trace_callback(statements.append)
        try:actual=fast.search(f.agent,f.scope,query='memory',layer='L3',limit=2)
        finally:f.store.db.set_trace_callback(None)
        self.assertEqual(actual,expected)
        self.assertTrue(any('UNION ALL' in sql for sql in statements))
        self.assertEqual(f.store.db.total_changes,before)
        self.assertEqual(fast.search(f.agent,f.scope,query='memory',layer='L3',limit=2,cursor=actual['next_cursor']),
            f.search('memory',layer='L3',limit=2,cursor=expected['next_cursor']))
        with self.assertRaises(ValueError):Retrieval(f.store,structural_batch=1)

    def test_opt_in_runs_on_native_readonly_connection(self):
        f=self.f;host=self.host('reader')
        fact,_=f.add('memory readonly prototype',subject_id=host,predicate='online',object_value={'type':'boolean','value':True})
        self.accept(fact,'reader')
        expected=f.search('memory',layer='L3')
        reader=f.store.open_reader();self.addCleanup(reader.close)
        self.assertTrue(reader._reader)
        before=reader.db.total_changes
        result=Retrieval(reader,structural_batch=True).search(f.agent,f.scope,query='memory',layer='L3')
        self.assertEqual(result,expected)
        self.assertEqual(reader.db.total_changes,before)
        self.assertIsNone(reader._transaction_token)

    def test_native_layers_keep_historical_subject_and_exact_revision(self):
        f=self.f;old=self.host('old');new=self.host('new')
        fact,source=f.add('memory original',subject_id=old,predicate='value',object_value={'type':'number','value':1})
        self.accept(fact,'original')
        f.store.revise_assertion(f.admin,f.scope,fact['assertion_id'],
            body={'text':'memory revised','subject_id':new,'predicate':'value','object_value':{'type':'number','value':2}},
            source_id=source['source_id'],source_revision=1,expected_revision=1,reason='Synthetic',operation_id='revise-subject')
        before=f.store.db.total_changes
        with f.store.transaction(read_only=True):
            cache=self.batch(old,new)
            for subject in (old,new):
                for layer in ('L2','L3'):
                    expected=f.retrieval._eligible(f.agent,f.scope,layer,None,_promotion_conflicts=True,_subject_id=subject)
                    actual=f.retrieval._eligible(f.agent,f.scope,layer,None,_promotion_conflicts=True,
                        _subject_id=subject,_structural_rows=cache)
                    self.assertEqual(actual,expected)
            self.assertEqual(cache.rows('L2',old),[])
            self.assertEqual(cache.rows('L3',old)[0]['revision'],1)
            self.assertEqual(cache.rows('L2',new)[0]['revision'],2)
            self.assertEqual(cache.rows('L3',new),[])
            wrong_scope='not-this-scope'
            wrong=_StructuralRows(f.store,wrong_scope,[{'body_json':json.dumps({'subject_id':old})}])
            self.assertEqual(f.retrieval._eligible(f.agent,f.scope,'L3',None,_promotion_conflicts=True,
                _subject_id=old,_structural_rows=wrong),f.retrieval._eligible(f.agent,f.scope,'L3',None,
                _promotion_conflicts=True,_subject_id=old))
        self.assertEqual(f.store.db.total_changes,before)
        self.assertIsNone(cache.rows('L3',old))

    def test_sixteen_subjects_use_two_bounded_queries_for_both_layers(self):
        f=self.f;subjects=[]
        for number in range(16):
            subject=self.host(str(number));subjects.append(subject)
            f.add('memory batch '+str(number),subject_id=subject,predicate='value',object_value={'type':'number','value':number})
        statements=[]
        with f.store.transaction(read_only=True):
            cache=self.batch(*subjects);f.store.db.set_trace_callback(statements.append)
            try:
                for subject in subjects:
                    self.assertEqual(len(cache.rows('L2',subject)),1)
                    self.assertEqual(cache.rows('L3',subject),[])
            finally:f.store.db.set_trace_callback(None)
        self.assertEqual(len([sql for sql in statements if 'UNION ALL' in sql]),2)

    def test_body_budget_discards_entire_group_and_falls_back_without_retry(self):
        f=self.f;subject=self.host('large')
        fact,_=f.add('memory large body',subject_id=subject,predicate='online',object_value={'type':'boolean','value':True})
        self.accept(fact,'large');record=f.store.get_assertion(f.agent,f.scope,fact['assertion_id'])
        checker=PromotionConflicts(f.store);statements=[]
        with f.store.transaction(read_only=True):
            expected=checker.check(f.agent,f.scope,record)
            with patch.object(_StructuralRows,'BODY_BYTES',1):
                cache=self.batch(subject);f.store.db.set_trace_callback(statements.append)
                try:
                    self.assertIsNone(cache.rows('L2',subject))
                    self.assertIsNone(cache.rows('L3',subject))
                    self.assertIsNone(cache.cached)
                    self.assertEqual(checker.check(f.agent,f.scope,record,_structural_rows=cache),expected)
                finally:f.store.db.set_trace_callback(None)
        self.assertEqual(len([sql for sql in statements if 'UNION ALL' in sql]),1)

    def test_failed_large_group_is_not_retried_after_another_group(self):
        f=self.f;subjects=[self.host('retry-'+str(n)) for n in range(9)]
        f.add('memory too large for synthetic bound',subject_id=subjects[0],predicate='value',object_value={'type':'number','value':1})
        statements=[]
        with f.store.transaction(read_only=True),patch.object(_StructuralRows,'BODY_BYTES',1):
            cache=self.batch(*subjects);f.store.db.set_trace_callback(statements.append)
            try:
                self.assertIsNone(cache.rows('L2',subjects[0]))
                self.assertEqual(cache.rows('L2',subjects[8]),[])
                self.assertIsNone(cache.rows('L2',subjects[0]))
            finally:f.store.db.set_trace_callback(None)
        self.assertEqual(len([sql for sql in statements if 'UNION ALL' in sql]),2)

    def test_reused_batch_rejects_new_transaction_and_same_connection_writes(self):
        f=self.f;subject=self.host('epoch')
        fact,_=f.add('memory epoch positive',subject_id=subject,predicate='online',object_value={'type':'boolean','value':True})
        self.accept(fact,'epoch')
        with f.store.transaction(read_only=True):
            cache=self.batch(subject);self.assertEqual(len(cache.rows('L2',subject)),1)
        with f.store.transaction(read_only=True):
            self.assertIsNone(cache.rows('L2',subject))
        with f.store.transaction():
            current=self.batch(subject);self.assertEqual(len(current.rows('L2',subject)),1)
            f.add('memory epoch negative',subject_id=subject,predicate='online',
                object_value={'type':'boolean','value':True},polarity='negative')
            self.assertIsNone(current.rows('L2',subject))
            record=f.store.get_assertion(f.agent,f.scope,fact['assertion_id'])
            report=PromotionConflicts(f.store).check(f.agent,f.scope,record,_structural_rows=current)
            self.assertEqual(report['conflicting_counterpart_count'],1)
        self.assertIsNone(f.store._transaction_token)

    def test_nested_rollback_cannot_hide_existing_counterpart_with_cached_revision(self):
        f=self.f;subject=self.host('rollback')
        positive,_=f.add('memory positive rollback',subject_id=subject,predicate='online',object_value={'type':'boolean','value':True})
        negative,source=f.add('memory negative rollback',subject_id=subject,predicate='online',object_value={'type':'boolean','value':True},polarity='negative')
        record=f.store.get_assertion(f.agent,f.scope,positive['assertion_id'])
        with f.store.transaction():
            with self.assertRaisesRegex(RuntimeError,'Synthetic rollback'):
                with f.store.transaction():
                    f.store.revise_assertion(f.admin,f.scope,negative['assertion_id'],
                        body={'text':'Uncommitted unrelated predicate','subject_id':subject,'predicate':'other',
                              'object_value':{'type':'boolean','value':True},'polarity':'negative'},
                        source_id=source['source_id'],source_revision=1,expected_revision=1,
                        reason='Synthetic nested write',operation_id='rollback-counterpart')
                    cache=self.batch(subject)
                    self.assertIn(2,[r['revision'] for r in cache.rows('L2',subject)])
                    changes=f.store.db.total_changes
                    raise RuntimeError('Synthetic rollback')
            self.assertEqual(f.store.db.total_changes,changes)
            checker=PromotionConflicts(f.store)
            expected=checker.check(f.agent,f.scope,record)
            actual=checker.check(f.agent,f.scope,record,_structural_rows=cache)
            self.assertEqual(actual,expected);self.assertEqual(actual['conflicting_counterpart_count'],1)
            self.assertIsNone(cache.rows('L2',subject))

    def test_dense_subject_preserves_self_in_500_501_limit(self):
        f=self.f;subject=self.host('dense');target=None
        for number in range(500):
            fact,_=f.add('memory dense '+str(number),subject_id=subject,predicate='value',object_value={'type':'number','value':number})
            if number==0:target=fact
        record=f.store.get_assertion(f.agent,f.scope,target['assertion_id']);checker=PromotionConflicts(f.store)
        with f.store.transaction(read_only=True):
            report=checker.check(f.agent,f.scope,record,_structural_rows=self.batch(subject))
            self.assertTrue(report['complete']);self.assertEqual(report['checked_counterparts'],499)
        f.add('memory dense overflow',subject_id=subject,predicate='value',object_value={'type':'number','value':500})
        with f.store.transaction(read_only=True):
            cache=self.batch(subject)
            self.assertEqual(len(cache.rows('L2',subject)),501)
            report=checker.check(f.agent,f.scope,record,_structural_rows=cache)
            self.assertFalse(report['complete']);self.assertEqual(report['blocker'],'PROMOTION_CONFLICT_SCAN_LIMIT')

    def test_concurrent_counterpart_is_visible_only_to_next_snapshot(self):
        f=self.f;subject=self.host('concurrent')
        fact,_=f.add('memory live positive',subject_id=subject,predicate='online',object_value={'type':'boolean','value':True})
        self.accept(fact,'live');record=f.store.get_assertion(f.agent,f.scope,fact['assertion_id'])
        other=PlatformStore(Path(f.temp.name)/'db',clock=lambda:1800000000);self.addCleanup(other.close)
        checker=PromotionConflicts(f.store)
        with f.store.transaction(read_only=True):
            cache=self.batch(subject);self.assertEqual(len(cache.rows('L2',subject)),1)
            source=other.record_source(f.admin,f.scope,system='batch.synthetic',external_id='negative',content='Synthetic other evidence',operation_id='live-source')
            other.create_assertion(f.admin,f.scope,
                body={'text':'memory negative','subject_id':subject,'predicate':'online','object_value':{'type':'boolean','value':True},'polarity':'negative'},
                source_id=source['source_id'],source_revision=1,operation_id='live-negative')
            self.assertEqual(checker.check(f.agent,f.scope,record,_structural_rows=cache)['checked_counterparts'],0)
        result=Retrieval(f.store,structural_batch=True).search(f.agent,f.scope,query='memory',layer='L3')
        self.assertEqual(result['total'],1)
        self.assertTrue(result['items'][0]['requires_conflict_review'])
        self.assertEqual(result['items'][0]['structural_conflicts']['conflicting_counterpart_count'],1)
