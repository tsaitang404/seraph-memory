"""A bounded L3 root selector must never narrow its conflict dependencies."""
from datetime import datetime,timezone
from types import SimpleNamespace
from unittest.mock import patch
import unittest
import test_grouped_structural as fixtures
from seraph_platform.retrieval import Retrieval
from seraph_platform.core import PlatformError,request_authority

class L3RevalidationTests(unittest.TestCase):
    def setUp(self):
        fixtures.GroupedStructuralTests.setUp(self)
        self.api=Retrieval(self.reader)
        with self.reader.transaction(read_only=True):self.ids=tuple(r['assertion_id'] for r in self.records())
    def records(self,ids=None,terms=None,**kwargs):
        return self.api._eligible(self.f.agent,self.f.scope,'L3',None,['memory'] if terms is None else terms,_assertion_ids=ids,**kwargs)
    def equivalent(self,ids,terms=None):
        full=self.records(terms=terms);actual=self.records(ids,terms=terms)
        expected=[r for r in full if r['assertion_id'] in ids]
        self.assertEqual(sorted(actual,key=lambda r:r['assertion_id']),sorted(expected,key=lambda r:r['assertion_id']))
        return actual

    def test_noncontiguous_empty_missing_and_large_json_selection(self):
        with self.reader.transaction(read_only=True):
            self.assertEqual(len(self.equivalent((self.ids[0],self.ids[2],'missing'))),2)
            self.assertEqual(self.equivalent(()),[])
            self.assertEqual(len(self.equivalent(tuple('missing-'+str(i) for i in range(1200))+self.ids)),4)
        self.assertEqual(self.reader.db.total_changes,0)

    def test_unselected_unaccepted_challenger_still_changes_selected_report(self):
        f=self.f
        f.add('unselected challenger',subject_id=self.host,predicate='value',object_value={'type':'number','value':0},polarity='negative')
        with self.reader.transaction(read_only=True):
            selected=next(r for r in self.records() if r['body']['object_value']['value']==0)['assertion_id']
            actual=self.equivalent((selected,))
            self.assertTrue(actual[0]['requires_conflict_review'])
            self.assertEqual(actual[0]['structural_conflicts']['conflicting_counterpart_count'],1)

    def test_historical_accepted_body_uses_its_own_entity_names(self):
        f=self.f;selected=self.ids[0]
        source=self.reader.db.execute('SELECT source_id FROM assertion_revisions WHERE assertion_id=? AND revision=1',(selected,)).fetchone()[0]
        new=f.store.create_entity(f.admin,f.scope,namespace='l3-selected',external_key='new',type_key='service',name='Different',operation_id='l3-selected-new')['entity_id']
        f.store.revise_assertion(f.admin,f.scope,selected,body={'text':'new current observation','subject_id':new,'predicate':'value','object_value':{'type':'number','value':999}},source_id=source,source_revision=1,expected_revision=1,reason='Synthetic',operation_id='l3-selected-revise')
        with self.reader.transaction(read_only=True):
            actual=self.equivalent((selected,),terms=['host'])
            self.assertEqual(len(actual),1);self.assertEqual(actual[0]['revision'],1)
            self.assertEqual(actual[0]['body']['subject_id'],self.host)

    def test_expiry_and_source_revision_gates_remain_native(self):
        f=self.f;stamp=datetime.fromtimestamp(1800000001.,timezone.utc).isoformat()
        fact,source=f.add('memory expiring selected',valid_until=stamp)
        f.store.accept(f.admin,f.scope,fact['assertion_id'],assertion_revision=1,expected_assertion_revision=1,expected_acceptance_revision=0,reason='Synthetic',operation_id='l3-selected-expiry')
        ids=(fact['assertion_id'],)
        with self.reader.transaction(read_only=True):self.assertEqual(len(self.equivalent(ids)),1)
        self.reader.clock=lambda:1800000001.
        with self.reader.transaction(read_only=True):self.assertEqual(self.equivalent(ids),[])
        self.reader.clock=lambda:1800000000.
        external=f.store.db.execute('SELECT external_id FROM sources WHERE id=?',(source['source_id'],)).fetchone()[0]
        f.store.record_source(f.admin,f.scope,system='test',external_id=external,content='changed',expected_revision=1,operation_id='l3-selected-source')
        with self.reader.transaction(read_only=True):self.assertEqual(self.equivalent(ids),[])

    def test_managed_acceptance_runs_promotion_gate(self):
        from test_promotion import PromotionTests
        from seraph_platform.promotion import Promotion
        f=PromotionTests();f.setUp();self.addCleanup(f.doCleanups);f.ready()
        reader=f.store.open_reader();self.addCleanup(reader.close)
        api=Retrieval(reader);native=Promotion.check
        with reader.transaction(read_only=True),patch.object(Promotion,'check',autospec=True,side_effect=native) as check:
            actual=api._eligible(f.agent,f.scope,'L3',None,['service'],_assertion_ids=(f.id,))
            self.assertEqual(len(actual),1);self.assertGreater(check.call_count,0)
            expected=api._eligible(f.agent,f.scope,'L3',None,['service'])
            self.assertEqual(actual,expected)

    def test_validation_and_authority_precede_native_selection(self):
        with self.assertRaises(ValueError):self.records(self.ids)
        with self.reader.transaction(read_only=True):
            for invalid in ([self.ids[0]],(self.ids[0],self.ids[0]),('x'*801,)):
                with self.assertRaises(ValueError):self.records(invalid)
            with self.assertRaises(ValueError):self.records(self.ids,_promotion_conflicts=True)
            indexed=Retrieval(self.reader,candidate_index=SimpleNamespace(store=self.reader))
            with self.assertRaises(ValueError):indexed._eligible(self.f.agent,self.f.scope,'L3',None,['memory'],_assertion_ids=self.ids)
            with request_authority([self.f.scope],[]),self.assertRaises(PlatformError):self.records(())
        self.f.store.set_grants(self.f.admin,self.f.agent.principal_id,self.f.scope,[])
        with self.reader.transaction(read_only=True),self.assertRaises(PlatformError):self.records(())
