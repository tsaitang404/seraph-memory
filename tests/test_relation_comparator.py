"""Fixed-left calculation must retain the standalone canonical JSON rules."""
from copy import deepcopy
from itertools import product
from unittest.mock import patch
import unittest
from seraph_platform import PlatformError
from seraph_platform import relation_rules as rules

class RelationComparatorTests(unittest.TestCase):
    def body(self,**changes):
        return {'kind':'relation','subject_id':'synthetic-host','predicate':'value',
            'qualifiers':{'site':'测试','nested':[1,True,None]},'episode_id':None,
            'object_value':{'type':'number','value':1},'polarity':'positive',**changes}

    def outcome(self,call):
        try:return ('result',call())
        except PlatformError as error:return ('error',error.code)
        except (TypeError,ValueError,UnicodeError) as error:return ('exception',type(error).__name__)

    def test_json_types_contexts_polarity_and_cardinality_match_standalone(self):
        bodies=[self.body(**change) for change in ({},{'polarity':'negative'},
            {'object_value':{'type':'number','value':1.0}},
            {'object_value':{'type':'boolean','value':True}},
            {'object_value':{'type':'number','value':2}},
            {'object_entity_id':'other','object_value':None},
            {'qualifiers':{'nested':[1,True,None],'site':'测试'}},
            {'qualifiers':None},{'episode_id':'other'},
            {'predicate':'other'},{'subject_id':None},{'predicate':None})]
        for left,cardinality in product(bodies,('single','multi','unspecified',None)):
            comparator=rules._FixedLeftConflict(deepcopy(left),cardinality)
            for right in bodies:
                with self.subTest(left=left,cardinality=cardinality,right=right):
                    self.assertEqual(comparator.compare(deepcopy(right)),rules.conflict_reason(left,right,cardinality))

    def test_lazy_json_errors_and_early_rejections_match_standalone(self):
        invalid=[self.body(qualifiers={'bad':float('nan')}),
            self.body(object_value={'type':'number','value':float('inf')}),
            self.body(qualifiers={'bad':object()}),self.body(qualifiers={'large':'x'*1000001})]
        rights=[self.body(subject_id=None),self.body(subject_id='different'),self.body(),self.body()]
        for left in invalid:
            comparator=rules._FixedLeftConflict(left,'single')
            for right in rights:
                self.assertEqual(self.outcome(lambda:comparator.compare(right)),self.outcome(lambda:rules.conflict_reason(left,right,'single')))

    def test_only_two_left_digests_are_reused_and_rights_still_recompute(self):
        left=self.body();rights=[self.body(object_value={'type':'number','value':i}) for i in range(8)]
        native=rules.digest
        with patch.object(rules,'digest',wraps=native) as digest:
            expected=[rules.conflict_reason(left,right,'single') for right in rights]
            self.assertEqual(digest.call_count,32)
        with patch.object(rules,'digest',wraps=native) as digest:
            comparator=rules._FixedLeftConflict(left,'single')
            self.assertEqual([comparator.compare(right) for right in rights],expected)
            self.assertEqual(digest.call_count,18)
        # A later loop starts with new signatures, not a process-wide cache.
        with patch.object(rules,'digest',wraps=native) as digest:
            rules._FixedLeftConflict(left,'single').compare(rights[0])
            self.assertEqual(digest.call_count,4)

    def test_shared_revision_hashes_keep_json_type_and_lazy_error_semantics(self):
        bodies=[self.body(object_value={'type':'value','value':v}) for v in (1,1.,True,None,'1')]
        bodies += [self.body(qualifiers={'bad':float('nan')}),self.body(object_value={'bad':float('inf')})]
        hashes=[[None,None] for _ in bodies]
        for _ in range(2):
            for i,left in enumerate(bodies):
                comparator=rules._FixedLeftConflict(left,'single',_hashes=hashes[i])
                for j,right in enumerate(bodies):
                    self.assertEqual(self.outcome(lambda:comparator.compare(right,_hashes=hashes[j])),
                        self.outcome(lambda:rules.conflict_reason(left,right,'single')))

