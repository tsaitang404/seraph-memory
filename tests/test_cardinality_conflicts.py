import unittest
from seraph_platform.predicate_policy import PredicatePolicy
import test_knowledge_conflicts as fixtures


class CardinalityConflictTests(unittest.TestCase):
    def setUp(self):
        self.f=fixtures.KnowledgeConflictTests();self.f.setUp();self.addCleanup(self.f.doCleanups)
        self.policy=PredicatePolicy(self.f.store)
    def single(self,value='single',**kw):
        args=dict(values={'predicates':{'supports':value}},expected_revision=0,reason='Fictional cardinality',operation_id='predicate-config');args.update(kw)
        return self.policy.configure(self.f.owner,self.f.scope,**args)
    def test_only_explicit_single_values_produce_candidates_without_writes(self):
        a,_=self.f.add(object_value={'type':'string','value':'a'});b,_=self.f.add(object_value={'type':'string','value':'b'})
        self.assertEqual(self.f.find()['count'],0);self.single()
        before=self.f.store.db.total_changes;r=self.f.find();self.assertEqual(r['count'],1)
        pair=r['items'][0];self.assertEqual({pair['left']['assertion_id'],pair['right']['assertion_id']},{a,b})
        self.assertEqual(pair['reason'],'different_values_explicit_single_predicate');self.assertFalse(pair['verified_contradiction']);self.assertEqual(r['predicate_policy_revision'],1)
        self.assertEqual(self.f.store.db.total_changes,before)
    def test_multiple_policy_does_not_change_existing_opposite_polarity_check(self):
        self.f.add(object_value={'type':'number','value':1});self.f.add(object_value={'type':'number','value':2});self.single('multiple')
        self.assertEqual(self.f.find()['count'],0)
        self.f.add('negative',object_value={'type':'number','value':1});pair=self.f.find()['items'][0]
        self.assertEqual(pair['left'],pair['positive']);self.assertEqual(pair['right'],pair['negative'])
    def test_different_typed_values_are_distinct_but_same_value_is_not_a_pair(self):
        a,_=self.f.add(object_value={'type':'number','value':1});self.f.add(object_value={'type':'number','value':1})
        self.single();self.assertEqual(self.f.find()['count'],0)
        self.f.add(object_value={'type':'string','value':'1'});self.assertEqual(self.f.find()['count'],1)
    def test_qualifiers_episodes_kinds_and_other_predicates_do_not_cross_groups(self):
        self.single();self.f.add(object_value={'type':'string','value':'a'})
        for extra in ({'qualifiers':{'env':'test'}},{'episode_id':'next'},{'kind':'hypothesis'},{'predicate':'other'}):
            self.f.add(object_value={'type':'string','value':'b'},**extra)
        self.assertEqual(self.f.find()['count'],0)
    def test_negative_different_value_is_not_a_single_value_violation(self):
        self.single();self.f.add(object_value={'type':'string','value':'a'});self.f.add('negative',object_value={'type':'string','value':'b'})
        self.assertEqual(self.f.find()['count'],0)
    def test_entity_target_filter_keeps_other_side_instead_of_losing_pair(self):
        self.single();self.f.add();self.f.add(object_entity_id=self.f.subject)
        self.assertEqual(self.f.find(entity_id=self.f.target)['count'],1)
        other=self.f.f.entity(external_key='unrelated')['entity_id'];self.assertEqual(self.f.find(entity_id=other)['count'],0)
    def test_l3_accepted_versions_and_l2_candidates_remain_separate(self):
        self.single();a,source=self.f.add(object_value={'type':'string','value':'a'});b,_=self.f.add(object_value={'type':'string','value':'b'})
        self.assertEqual(self.f.find(layer='L3')['count'],0);self.f.accept(a);self.f.accept(b)
        self.f.store.revise_assertion(self.f.owner,self.f.scope,a,body={'text':'New candidate','subject_id':self.f.subject,'predicate':'other','object_value':{'type':'string','value':'a'}},source_id=source['source_id'],source_revision=1,expected_revision=1,reason='Fictional edit',operation_id='revise')
        self.assertEqual(self.f.find()['count'],0);r=self.f.find(layer='L3');self.assertEqual(r['count'],1)
        old=next(row for row in (r['items'][0]['left'],r['items'][0]['right']) if row['assertion_id']==a);self.assertEqual((old['revision'],old['current_revision']),(1,2))
    def test_limits_determinism_and_rule_removal_do_not_hide_truncation(self):
        self.single()
        for value in ('a','b','c','d'):self.f.add(object_value={'type':'string','value':value})
        r=self.f.find(limit=2);self.assertEqual(r,self.f.find(limit=2));self.assertTrue(r['truncated']);self.assertEqual(r['count'],2)
        self.single('multiple',expected_revision=1,operation_id='multiple');self.assertEqual(self.f.find()['count'],0)
    def test_unavailable_or_future_source_does_not_become_current_conflict(self):
        self.single();self.f.add();self.f.add(object_entity_id=self.f.subject,valid_from='2099-01-01T00:00:00Z')
        self.assertEqual(self.f.find()['count'],0)
