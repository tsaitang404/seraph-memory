"""Accepted peer expansion must include unreturned and historical challengers."""
import unittest
import test_grouped_structural as fixtures
from seraph_platform.core import PlatformError
from seraph_platform.read_source_impact import SourceEvidenceDependencies
from seraph_platform.read_l3_source_impact import L3SourceImpact

class L3SourceImpactTests(unittest.TestCase):
    def setUp(self):
        fixtures.GroupedStructuralTests.setUp(self)
        self.other=self.f.store.create_entity(self.f.admin,self.f.scope,namespace='impact',external_key='other',type_key='host',name='Other',operation_id='impact-other')['entity_id']
        self.challenger,self.source=self.f.add('not returned challenger',subject_id=self.host,predicate='value',object_value={'type':'number','value':0},polarity='negative')
        unrelated,_=self.f.add('unrelated accepted',subject_id=self.other,predicate='value',object_value={'type':'number','value':9},polarity='positive')
        self.accept(unrelated,'unrelated');self.unrelated=unrelated['assertion_id']

    def accept(self,fact,label):
        f=self.f
        return f.store.accept(f.admin,f.scope,fact['assertion_id'],assertion_revision=1,expected_assertion_revision=1,expected_acceptance_revision=0,reason='Synthetic',operation_id='impact-accept-'+label)

    def capture(self):return SourceEvidenceDependencies.capture(self.reader,self.f.agent,self.f.scope)
    def before(self):
        with self.reader.transaction(read_only=True):return self.capture()
    def advance(self,source=None):
        f=self.f;source=source or self.source
        external=f.store.db.execute('SELECT external_id FROM sources WHERE id=?',(source['source_id'],)).fetchone()[0]
        f.store.record_source(f.admin,f.scope,system='test',external_id=external,content='changed synthetic source',expected_revision=1,operation_id='impact-update-'+external)
    def impact(self,old,**kwargs):
        return L3SourceImpact.between(self.capture(),old,self.f.agent,**kwargs)

    def test_unaccepted_challenger_expands_to_all_accepted_same_subject(self):
        old=self.before();self.advance()
        with self.reader.transaction(read_only=True):
            impact=self.impact(old)
            self.assertEqual(impact.direct_assertion_ids,(self.challenger['assertion_id'],))
            self.assertEqual(impact.subject_ids,(self.host,))
            self.assertEqual(len(impact.accepted_assertion_ids),4)
            self.assertNotIn(self.unrelated,impact.accepted_assertion_ids)
            self.assertNotIn(self.challenger['assertion_id'],impact.accepted_assertion_ids)
        self.assertEqual(self.reader.db.total_changes,0)

    def test_current_and_historical_accepted_subjects_are_both_expanded(self):
        self.accept(self.challenger,'challenger')
        f=self.f
        f.store.revise_assertion(f.admin,f.scope,self.challenger['assertion_id'],body={'text':'new subject','subject_id':self.other,'predicate':'value','object_value':{'type':'number','value':99},'polarity':'negative'},source_id=self.source['source_id'],source_revision=1,expected_revision=1,reason='Synthetic',operation_id='impact-revise')
        old=self.before();self.advance()
        with self.reader.transaction(read_only=True):
            impact=self.impact(old)
            self.assertEqual(set(impact.subject_ids),{self.host,self.other})
            self.assertEqual(len(impact.accepted_assertion_ids),6)
            self.assertIn(self.unrelated,impact.accepted_assertion_ids)
            self.assertIsNone(self.impact(old,max_subjects=1))

    def test_direct_scalar_without_subject_is_not_lost(self):
        fact,source=self.f.add('accepted scalar');self.accept(fact,'scalar')
        old=self.before();self.advance(source)
        with self.reader.transaction(read_only=True):
            impact=self.impact(old)
            self.assertEqual(impact.subject_ids,())
            self.assertEqual(impact.accepted_assertion_ids,(fact['assertion_id'],))

    def test_budgets_return_no_partial_candidates(self):
        old=self.before();self.advance()
        with self.reader.transaction(read_only=True):
            self.assertIsNone(self.impact(old,max_assertions=2))
            self.assertIsNone(self.impact(old,max_bytes=512))
            with self.assertRaises(ValueError):self.impact(old,max_subjects=0)

    def test_unproven_mutation_inactive_snapshot_and_revocation_reject(self):
        old=self.before();current=None
        with self.reader.transaction(read_only=True):current=self.capture()
        self.assertIsNone(L3SourceImpact.between(current,old,self.f.agent))
        self.f.store.db.execute('UPDATE scopes SET name=? WHERE id=?',('changed',self.f.scope))
        with self.reader.transaction(read_only=True):self.assertIsNone(self.impact(old))
        self.f.store.set_grants(self.f.admin,self.f.agent.principal_id,self.f.scope,[])
        with self.reader.transaction(read_only=True):
            with self.assertRaises(PlatformError):L3SourceImpact.between(current,old,self.f.agent)

    def test_no_source_change_returns_empty_candidates(self):
        old=self.before()
        with self.reader.transaction(read_only=True):
            impact=self.impact(old)
            self.assertEqual(impact.direct_assertion_ids,());self.assertEqual(impact.accepted_assertion_ids,())
            self.assertEqual(impact.revision_steps,0)

    def test_actual_native_result_changes_are_inside_expanded_candidates(self):
        from seraph_platform.retrieval import Retrieval
        f=self.f;api=Retrieval(self.reader)
        with self.reader.transaction(read_only=True):
            old=self.capture()
            before=api.search(f.agent,f.scope,query='memory',layer='L3')
        self.advance()
        with self.reader.transaction(read_only=True):
            impact=self.impact(old)
            after=api.search(f.agent,f.scope,query='memory',layer='L3')
        left={r['assertion_id']:r for r in before['items']}
        right={r['assertion_id']:r for r in after['items']}
        changed={key for key in left.keys()|right.keys() if left.get(key)!=right.get(key)}
        self.assertTrue(changed)
        self.assertTrue(changed<=set(impact.accepted_assertion_ids))
        self.assertFalse(changed<=set(impact.direct_assertion_ids))
