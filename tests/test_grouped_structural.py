"""Optional grouped L3 must certify time inside its native transaction."""
import unittest
from datetime import datetime,timezone
from unittest.mock import patch
import test_retrieval as fixtures
from seraph_platform.retrieval import Retrieval
from seraph_platform.read_temporal_span import ReadTemporalSpan

class GroupedStructuralTests(unittest.TestCase):
    def setUp(self):
        self.f=fixtures.RetrievalTests();self.f.setUp();self.addCleanup(self.f.doCleanups)
        f=self.f
        self.host=f.store.create_entity(f.admin,f.scope,namespace='grouped',external_key='host',type_key='host',name='Host',operation_id='grouped-host')['entity_id']
        for i in range(4):
            fact,_=f.add('memory grouped '+str(i),subject_id=self.host,predicate='value',object_value={'type':'number','value':i},polarity='positive')
            f.store.accept(f.admin,f.scope,fact['assertion_id'],assertion_revision=1,expected_assertion_revision=1,expected_acceptance_revision=0,reason='Synthetic',operation_id='grouped-accept-'+str(i))
        self.reader=f.store.open_reader();self.addCleanup(self.reader.close)
        self.reader.clock=lambda:1800000000.

    def search(self,api,**kwargs):
        return api.search(self.f.agent,self.f.scope,query='memory',layer='L3',**kwargs)

    def test_full_responses_and_all_cursor_pages_equal_native(self):
        native=Retrieval(self.reader);grouped=Retrieval(self.reader,grouped_structural=True)
        cursor=None
        for _ in range(5):
            a=self.search(native,limit=1,cursor=cursor);b=self.search(grouped,limit=1,cursor=cursor)
            self.assertEqual(a,b);cursor=a['next_cursor']
            if cursor is None:break
        self.assertIsNone(cursor);self.assertEqual(a['total'],4)
        self.assertEqual(self.reader.db.total_changes,0)

    def test_uncertified_result_falls_back_once_in_same_transaction(self):
        api=Retrieval(self.reader,grouped_structural=True);native=Retrieval._eligible;calls=[]
        def observe(instance,*args,**kwargs):
            if not kwargs.get('_promotion_conflicts'):calls.append((kwargs.get('_grouped',False),instance.store._transaction_token))
            return native(instance,*args,**kwargs)
        with patch.object(ReadTemporalSpan,'safe_through',return_value=False),patch.object(Retrieval,'_eligible',observe):
            actual=self.search(api)
        self.assertEqual([v[0] for v in calls],[True,False])
        self.assertIsNotNone(calls[0][1]);self.assertIs(calls[0][1],calls[1][1])
        self.assertEqual(actual,self.search(Retrieval(self.reader)))

    def test_errors_propagate_without_retry(self):
        api=Retrieval(self.reader,grouped_structural=True)
        with patch.object(api,'_eligible',side_effect=RuntimeError('synthetic')) as call:
            with self.assertRaisesRegex(RuntimeError,'synthetic'):self.search(api)
        self.assertEqual(call.call_count,1)
        self.assertFalse(self.reader.db.in_transaction)

    def test_default_and_l2_do_not_open_temporal_spans(self):
        with patch.object(ReadTemporalSpan,'__enter__',side_effect=AssertionError('unexpected span')):
            self.search(Retrieval(self.reader))
            Retrieval(self.reader,grouped_structural=True).search(self.f.agent,self.f.scope,query='memory',layer='L2')

    def test_constructor_rejects_writer_nonboolean_and_candidate_index(self):
        with self.assertRaises(ValueError):Retrieval(self.f.store,grouped_structural=True)
        with self.assertRaises(ValueError):Retrieval(self.reader,grouped_structural=1)
        with self.assertRaises(ValueError):Retrieval(self.reader,grouped_structural=True,candidate_index=object())

    def test_real_activation_expiry_and_rollback_fall_back(self):
        f=self.f;native=Retrieval._eligible
        for number,mode in enumerate(('activation','expiry','rollback')):
            with self.subTest(mode=mode):
                start,end=(1800000000.,1800000002.) if mode!='rollback' else (1800000002.,1800000000.)
                field='valid_until' if mode=='expiry' else 'valid_from'
                f.add('timed challenger '+mode,subject_id=self.host,predicate='value',object_value={'type':'number','value':number},polarity='negative',**{field:datetime.fromtimestamp(1800000001.,timezone.utc).isoformat()})
                now=[start];calls=[];self.reader.clock=lambda:now[0]
                def observe(instance,*args,**kwargs):
                    result=native(instance,*args,**kwargs)
                    if not kwargs.get('_promotion_conflicts'):
                        calls.append(kwargs.get('_grouped',False))
                        if kwargs.get('_grouped'):now[0]=end
                    return result
                with patch.object(Retrieval,'_eligible',observe):
                    actual=self.search(Retrieval(self.reader,grouped_structural=True))
                self.assertEqual(calls,[True,False])
                self.assertEqual(actual,self.search(Retrieval(self.reader)))
        self.assertEqual(self.reader.db.total_changes,0)

    def test_changed_delegation_cannot_return_grouped_result(self):
        from seraph_platform.core import _authority,PlatformError
        original=ReadTemporalSpan.safe_through;markers=[]
        def narrow(span,timestamp):
            result=original(span,timestamp)
            markers.append(_authority.set((frozenset({self.f.scope}),frozenset())))
            return result
        try:
            with patch.object(ReadTemporalSpan,'safe_through',narrow):
                with self.assertRaises(PlatformError) as error:
                    self.search(Retrieval(self.reader,grouped_structural=True))
            self.assertEqual(error.exception.code,'INSUFFICIENT_SCOPE')
        finally:
            for marker in reversed(markers):_authority.reset(marker)

    def test_cursor_stales_when_accepted_knowledge_expires(self):
        from seraph_platform.core import PlatformError
        f=self.f;expiry=datetime.fromtimestamp(1800000001.,timezone.utc).isoformat()
        fact,_=f.add('memory expiring',subject_id=self.host,predicate='value',object_value={'type':'number','value':9},polarity='positive',valid_until=expiry)
        f.store.accept(f.admin,f.scope,fact['assertion_id'],assertion_revision=1,expected_assertion_revision=1,expected_acceptance_revision=0,reason='Synthetic',operation_id='grouped-expiring')
        api=Retrieval(self.reader,grouped_structural=True)
        first=self.search(api,limit=1);self.assertEqual(first['total'],5)
        self.reader.clock=lambda:1800000001.
        with self.assertRaises(PlatformError) as error:self.search(api,limit=1,cursor=first['next_cursor'])
        self.assertEqual(error.exception.code,'CURSOR_STALE')
        current=self.search(api,limit=1)
        self.assertEqual(current['total'],4);self.assertEqual(current['watermark'],first['watermark'])

    def test_denied_delegation_never_enters_grouped_computation(self):
        from seraph_platform.core import request_authority,PlatformError
        api=Retrieval(self.reader,grouped_structural=True)
        with request_authority([self.f.scope],[]),patch.object(ReadTemporalSpan,'__enter__',side_effect=AssertionError('unauthorized grouping')):
            with self.assertRaises(PlatformError) as error:self.search(api)
        self.assertEqual(error.exception.code,'INSUFFICIENT_SCOPE')

    def test_promotion_time_checks_contribute_both_temporal_bounds(self):
        from seraph_platform.promotion import Promotion
        f=self.f
        for number,(field,at,expected) in enumerate((('valid_from',1800000000.,'NOT_YET_VALID'),('valid_until',1800000000.,None),('valid_until',1800000002.,'EXPIRED'))):
            with self.subTest(field=field,at=at):
                fact,_=f.add('promotion timed '+str(number),subject_id=self.host,predicate='timed_'+str(number),object_value={'type':'number','value':number},**{field:datetime.fromtimestamp(1800000001.,timezone.utc).isoformat()})
                self.reader.clock=lambda:at
                with ReadTemporalSpan() as span:
                    report=Promotion(self.reader).check(f.agent,f.scope,fact['assertion_id'])
                self.assertGreater(span.evaluations,0)
                self.assertEqual(expected in report['reasons'] if expected else 'EXPIRED' not in report['reasons'],True)
                self.assertTrue(span.safe_through(at))
                if at<1800000001.:self.assertFalse(span.safe_through(1800000001.))

    def test_committed_writer_does_not_mix_snapshots_or_results(self):
        f=self.f;api=Retrieval(self.reader,grouped_structural=True)
        original=Retrieval._eligible;committed=[]
        before=self.search(Retrieval(self.reader))
        def write_after_read(instance,*args,**kwargs):
            result=original(instance,*args,**kwargs)
            if kwargs.get('_grouped') and not committed:
                fact,_=f.add('memory concurrent',subject_id=self.host,predicate='value',object_value={'type':'number','value':77},polarity='positive')
                f.store.accept(f.admin,f.scope,fact['assertion_id'],assertion_revision=1,expected_assertion_revision=1,expected_acceptance_revision=0,reason='Synthetic',operation_id='grouped-concurrent')
                committed.append(True)
            return result
        with patch.object(Retrieval,'_eligible',write_after_read):actual=self.search(api)
        self.assertEqual(actual,before);self.assertEqual(committed,[True])
        after=self.search(api);self.assertEqual(after,self.search(Retrieval(self.reader)))
        self.assertEqual(after['total'],5);self.assertGreater(after['watermark'],before['watermark'])
        self.assertEqual(self.reader.db.total_changes,0)

    def test_managed_l3_promotion_clock_rollback_requires_fallback(self):
        from test_promotion import PromotionTests
        f=PromotionTests();f.setUp();self.addCleanup(f.doCleanups);f.ready()
        reader=f.store.open_reader();self.addCleanup(reader.close)
        ticks=iter((1800000002.,1800000000.))
        reader.clock=lambda:next(ticks,1800000002.)
        native=Retrieval._eligible;calls=[]
        def observe(instance,*args,**kwargs):
            if not kwargs.get('_promotion_conflicts'):calls.append(kwargs.get('_grouped',False))
            return native(instance,*args,**kwargs)
        with patch.object(Retrieval,'_eligible',observe):
            actual=Retrieval(reader,grouped_structural=True).search(f.agent,f.scope,query='Service',layer='L3')
        self.assertEqual(calls,[True,False]);self.assertEqual(actual['total'],1)
        self.assertEqual(actual,Retrieval(reader).search(f.agent,f.scope,query='Service',layer='L3'))
        self.assertEqual(reader.db.total_changes,0)

    def test_revision_signatures_reduce_only_digest_work(self):
        from seraph_platform import relation_rules as rules
        counts=[];results=[]
        for enabled in (False,True):
            with patch.object(rules,'digest',wraps=rules.digest) as calls:
                results.append(self.search(Retrieval(self.reader,grouped_structural=enabled)))
                counts.append(calls.call_count)
        self.assertEqual(results[0],results[1]);self.assertEqual(counts,[32,8])

    def test_signature_membership_budget_and_snapshot_lifetime(self):
        from seraph_platform.retrieval import _StructuralRows,_canonical_query
        record=self.search(Retrieval(self.reader))['items'][0]
        with self.reader.transaction(read_only=True):
            raw=self.reader.db.execute(_canonical_query('L3'),(self.f.scope,)).fetchall()
            with patch.object(_StructuralRows,'HASH_ENTRIES',2):
                rows=_StructuralRows(self.reader,self.f.scope,raw,signatures=True)
                self.assertIsNone(rows.comparison_hashes(self.reader,self.f.scope,record))
                rows.rows('L2',self.host)
            self.assertEqual(len(rows.hashes),2)
            key=next(iter(rows.hashes));known={**record,'assertion_id':key[0],'revision':key[1]}
            self.assertIsNotNone(rows.comparison_hashes(self.reader,self.f.scope,known))
            self.assertIsNone(rows.comparison_hashes(self.reader,self.f.scope,{**known,'revision':999}))
            self.assertIsNone(rows.comparison_hashes(self.f.store,self.f.scope,known))
            self.assertIsNone(rows.comparison_hashes(self.reader,'another',known))
        with self.reader.transaction(read_only=True):
            self.assertIsNone(rows.comparison_hashes(self.reader,self.f.scope,known))

    def test_historical_revisions_and_failed_batches_keep_native_result(self):
        from seraph_platform.retrieval import _StructuralRows
        f=self.f
        fact,source=f.add('memory historical',subject_id=self.host,predicate='value',object_value={'type':'number','value':88},polarity='positive')
        f.store.accept(f.admin,f.scope,fact['assertion_id'],assertion_revision=1,expected_assertion_revision=1,expected_acceptance_revision=0,reason='Synthetic',operation_id='signature-history-accept')
        f.store.revise_assertion(f.admin,f.scope,fact['assertion_id'],body={'text':'memory changed','subject_id':self.host,'predicate':'value','object_value':{'type':'number','value':0},'polarity':'negative'},source_id=source['source_id'],source_revision=1,expected_revision=1,reason='Synthetic',operation_id='signature-history-revise')
        expected=self.search(Retrieval(self.reader))
        self.assertEqual(self.search(Retrieval(self.reader,grouped_structural=True)),expected)
        with patch.object(_StructuralRows,'BODY_BYTES',1):
            self.assertEqual(self.search(Retrieval(self.reader,grouped_structural=True)),expected)
