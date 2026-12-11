import unittest,json
from pathlib import Path
from unittest.mock import patch
from contextlib import ExitStack
from seraph_platform.retrieval import Retrieval
from seraph_platform.core import PlatformError
import seraph_platform.read_qualified_union as union_module
from seraph_platform.read_qualified_union import _ComparisonUnion as SelfFilledUnion
from seraph_platform.promotion_conflicts import PromotionConflicts
import test_grouped_structural as fixtures

class SelfFillContract(unittest.TestCase):
 setUp=fixtures.GroupedStructuralTests.setUp
 search=fixtures.GroupedStructuralTests.search
 def run_candidate(self,reject_self=False):
  expected=self.search(Retrieval(self.reader));counts={'full':0,'self':0}
  native=Retrieval._eligible
  def eligible(api,*args,**kwargs):
   if kwargs.get('_promotion_conflicts'):
    key='self' if kwargs.get('_assertion_id') is not None else 'full';counts[key]+=1
    if key=='self' and reject_self:raise PlatformError('INPUT_INVALID','Synthetic optional self failure')
   return native(api,*args,**kwargs)
  with patch.object(Retrieval,'_eligible',eligible):actual=self.search(Retrieval(self.reader,grouped_structural=True))
  self.assertEqual(actual,expected);self.assertEqual(self.reader.db.total_changes,0)
  return counts
 def test_one_complete_counterpart_pair_and_exact_self_pair(self):
  self.assertEqual(self.run_candidate(),{'full':2,'self':2})
 def test_optional_self_error_does_not_change_original_report(self):
  counts=self.run_candidate(True);self.assertGreater(counts['self'],0);self.assertEqual(counts['full'],8)

 def test_single_predicate_reports_every_counterpart(self):
  from seraph_platform.predicate_policy import PredicatePolicy
  f=self.f
  PredicatePolicy(f.store).configure(f.admin,f.scope,values={'predicates':{'value':'single'}},expected_revision=0,reason='Synthetic',operation_id='complete-self-single-policy')
  self.assertEqual(self.run_candidate(),{'full':2,'self':2})
 def test_completed_union_still_enforces_record_budget(self):
  from seraph_platform.read_qualified_union import QualifiedUnion
  expected=self.search(Retrieval(self.reader));retained=[];native=SelfFilledUnion._retain
  def retain(memo,*args,**kwargs):
   native(memo,*args,**kwargs)
   retained.append(sum(len(entry[1]) for entry in memo.entries.values()))
   self.assertTrue(all(len(entry[1])<=memo.RECORDS for entry in memo.entries.values()))
  with patch.object(QualifiedUnion,'RECORDS',1),patch.object(SelfFilledUnion,'_retain',retain):actual=self.search(Retrieval(self.reader,grouped_structural=True))
  self.assertEqual(actual,expected);self.assertTrue(retained);self.assertFalse(any(retained))
 def test_self_current_and_accepted_history_are_both_qualified(self):
  from seraph_platform.retrieval import _StructuralRows,_canonical_query
  from seraph_platform.read_temporal_span import ReadTemporalSpan
  from seraph_platform.core import digest
  from seraph_platform.relation_rules import context,target
  f=self.f
  fact,source=f.add('memory own history',subject_id=self.host,predicate='value',object_value={'type':'number','value':88},polarity='positive')
  own=fact['assertion_id']
  f.store.accept(f.admin,f.scope,own,assertion_revision=1,expected_assertion_revision=1,expected_acceptance_revision=0,reason='Synthetic',operation_id='self-history-accept')
  f.store.revise_assertion(f.admin,f.scope,own,body={'text':'memory current','subject_id':self.host,'predicate':'value','object_value':{'type':'number','value':0},'polarity':'negative'},source_id=source['source_id'],source_revision=1,expected_revision=1,reason='Synthetic',operation_id='self-history-current')
  api=Retrieval(self.reader)
  with self.reader.transaction(read_only=True),ReadTemporalSpan(_allow_union_reuse=True):
   raw=self.reader.db.execute(_canonical_query('L3'),(f.scope,)).fetchall()
   owner=_StructuralRows(self.reader,f.scope,raw,signatures=True);owner.rows('L2',self.host)
   memo=SelfFilledUnion(owner,f.agent,f.scope);rows={}
   for layer in ('L2','L3'):
    for row in api._eligible(f.agent,f.scope,layer,None,_promotion_conflicts=True,_subject_id=self.host,_exclude_assertion_id=own):rows[(row['assertion_id'],row['revision'])]=row
   memo._complete_self(f.agent,f.scope,self.host,own,rows,{})
   excluded=next(key[0] for key in rows)
   actual=memo.take(f.agent,f.scope,self.host,excluded)
   self.assertIn((own,1),actual);self.assertIn((own,2),actual)
   for layer,revision in (('L2',2),('L3',1)):
    expected=api._eligible(f.agent,f.scope,layer,None,_promotion_conflicts=True,_subject_id=self.host,_assertion_id=own)[0]
    self.assertEqual(actual[(own,revision)]['_comparison_hashes'],(digest(context(expected['body'])),digest(target(expected['body']))))
