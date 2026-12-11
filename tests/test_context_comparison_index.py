import json,unittest
from pathlib import Path
from seraph_platform.retrieval import Retrieval,_StructuralRows,_canonical_query
from seraph_platform.read_temporal_span import ReadTemporalSpan
from seraph_platform.relation_rules import _FixedLeftConflict
from seraph_platform.core import request_authority
from seraph_platform.read_qualified_union import _ComparisonUnion as ContextUnion
import test_grouped_structural as fixtures

class ContextContract(unittest.TestCase):
 setUp=fixtures.GroupedStructuralTests.setUp
 def test_counts_order_truncation_types_history_and_fences(self):
  f=self.f
  for number,value in enumerate((1,1.0,True,'1',None)):
   f.add('memory typed '+str(number),subject_id=self.host,predicate='value',object_value={'type':'json','value':value},polarity='negative' if number%2 else 'positive',qualifiers={'site':'other' if number%2 else 'main'})
  for number in range(25):f.add('memory single '+str(number),subject_id=self.host,predicate='value',object_value={'type':'number','value':100+number})
  fact,source=f.add('memory history',subject_id=self.host,predicate='alternate',object_value={'type':'number','value':1},polarity='positive')
  f.store.accept(f.admin,f.scope,fact['assertion_id'],assertion_revision=1,expected_assertion_revision=1,expected_acceptance_revision=0,reason='Synthetic',operation_id='context-history-accept')
  f.store.revise_assertion(f.admin,f.scope,fact['assertion_id'],body={'text':'memory new','subject_id':self.host,'predicate':'value','object_value':{'type':'number','value':0},'polarity':'negative'},source_id=source['source_id'],source_revision=1,expected_revision=1,reason='Synthetic',operation_id='context-history-revise')
  api=Retrieval(self.reader)
  with self.reader.transaction(read_only=True),ReadTemporalSpan(_allow_union_reuse=True):
   raw=self.reader.db.execute(_canonical_query('L3'),(f.scope,)).fetchall()
   owner=_StructuralRows(self.reader,f.scope,raw,signatures=True);owner.rows('L2',self.host)
   all_rows={}
   for layer in ('L2','L3'):
    for row in api._eligible(f.agent,f.scope,layer,None,_promotion_conflicts=True,_subject_id=self.host):all_rows[(row['assertion_id'],row['revision'])]=row
   memo=ContextUnion(owner,f.agent,f.scope);own=next(iter(all_rows))[0]
   memo._complete_self(f.agent,f.scope,self.host,own,{k:v for k,v in all_rows.items() if k[0]!=own},{})
   self.assertEqual(len(memo.entries[self.host]),4);self.assertLessEqual(memo.accounted_bytes,memo.BYTES)
   saw_truncated=False
   for record in all_rows.values():
    selected,checked=memo._take_context(f.agent,f.scope,self.host,record)
    full={k:v for k,v in all_rows.items() if k[0]!=record['assertion_id']}
    self.assertEqual(checked,len(full));self.assertTrue(all(k[0]!=record['assertion_id'] for k in selected))
    for cardinality in ('single','multi','unspecified'):
     original=_FixedLeftConflict(record['body'],cardinality);indexed=_FixedLeftConflict(record['body'],cardinality)
     expected=[(key,reason) for key,row in sorted(full.items()) if (reason:=original.compare(row['body']))]
     actual=[(key,reason) for key,row in sorted(selected.items()) if (reason:=indexed.compare(row['body'],_hashes=row['_comparison_hashes']))]
     self.assertEqual(actual,expected);self.assertEqual(actual[:20],expected[:20]);saw_truncated|=len(actual)>20
   self.assertTrue(saw_truncated)
   with request_authority([f.scope],[]):self.assertIsNone(memo._take_context(f.agent,f.scope,self.host,record))
  self.assertIsNone(memo._take_context(f.agent,f.scope,self.host,record))
  self.assertEqual(self.reader.db.total_changes,0)

 def _qualified_entry(self,count=36,multiple_contexts=True):
  f=self.f
  with f.store.transaction():
   for number in range(count):f.add('memory budget '+str(number),subject_id=self.host,predicate='alternate' if multiple_contexts and number%2 else 'value',object_value={'type':'number','value':200+number})
  return f
 def _retention_fixture(self):
  f=self.f;api=Retrieval(self.reader)
  raw=self.reader.db.execute(_canonical_query('L3'),(f.scope,)).fetchall()
  owner=_StructuralRows(self.reader,f.scope,raw,signatures=True);owner.rows('L2',self.host)
  rows={}
  for layer in ('L2','L3'):
   for row in api._eligible(f.agent,f.scope,layer,None,_promotion_conflicts=True,_subject_id=self.host):rows[(row['assertion_id'],row['revision'])]=row
  memo=ContextUnion(owner,f.agent,f.scope);self.assertTrue(memo.valid(f.agent,f.scope,self.host));excluded=next(iter(rows))[0]
  return owner,memo,(excluded,memo._compact(f.scope,self.host,rows),True)
 def test_index_over_budget_retains_admissible_plain_union(self):
  from unittest.mock import patch
  from seraph_platform.read_qualified_union import QualifiedUnion
  f=self._qualified_entry()
  with self.reader.transaction(read_only=True),ReadTemporalSpan(_allow_union_reuse=True):
   owner,plain,entry=self._retention_fixture()
   QualifiedUnion._retain(plain,self.host,entry);budget=plain.accounted_bytes+512
   candidate=ContextUnion(owner,f.agent,f.scope);self.assertTrue(candidate.valid(f.agent,f.scope,self.host));attempts=[];native=QualifiedUnion._retain
   def retain(memo,subject,value):attempts.append(len(value));native(memo,subject,value)
   with patch.object(ContextUnion,'BYTES',budget),patch.object(QualifiedUnion,'_retain',retain):candidate._retain(self.host,entry)
   self.assertEqual(attempts,[4,3]);self.assertEqual(len(candidate.entries[self.host]),3)
   self.assertNotIn(self.host,candidate.disabled);self.assertLessEqual(candidate.accounted_bytes,budget)
   root=Retrieval(self.reader)._eligible(f.agent,f.scope,'L3',None,['memory'])[0]
   rows,checked=candidate._take_context(f.agent,f.scope,self.host,root)
   self.assertEqual(rows,plain.take(f.agent,f.scope,self.host,root['assertion_id']));self.assertEqual(checked,len(rows))
 def test_too_small_plain_budget_still_disables_retention(self):
  from unittest.mock import patch
  from seraph_platform.read_qualified_union import QualifiedUnion
  f=self._qualified_entry()
  with self.reader.transaction(read_only=True),ReadTemporalSpan(_allow_union_reuse=True):
   owner,memo,entry=self._retention_fixture()
   with patch.object(ContextUnion,'BYTES',QualifiedUnion.HEADER+1):memo._retain(self.host,entry)
   self.assertFalse(memo.entries);self.assertIn(self.host,memo.disabled)
   self.assertEqual(memo.accounted_bytes,QualifiedUnion.HEADER)
 def test_index_and_full_adapter_share_fresh_authorization_gate(self):
  from unittest.mock import patch
  f=self._qualified_entry()
  with self.reader.transaction(read_only=True),ReadTemporalSpan(_allow_union_reuse=True):
   owner,memo,entry=self._retention_fixture();memo._retain(self.host,entry)
   self.assertEqual(len(memo.entries[self.host]),4)
   root=Retrieval(self.reader)._eligible(f.agent,f.scope,'L3',None,['memory'])[0]
   with patch.object(self.reader,'_authorize',wraps=self.reader._authorize) as authorize:
    full=memo.take(f.agent,f.scope,self.host,root['assertion_id'])
    selected,checked=memo._take_context(f.agent,f.scope,self.host,root)
   self.assertEqual(authorize.call_count,2);self.assertEqual(checked,len(full));self.assertTrue(selected.keys()<=full.keys())
 def test_context_index_threshold_is_inclusive(self):
  f=self._qualified_entry(27)
  with self.reader.transaction(read_only=True),ReadTemporalSpan(_allow_union_reuse=True):
   owner,memo,entry=self._retention_fixture();self.assertEqual(len(entry[1]),31)
   memo._retain(self.host,entry);self.assertEqual(len(memo.entries[self.host]),3)
  f.add('memory threshold extra',subject_id=self.host,predicate='alternate',object_value={'type':'number','value':999})
  with self.reader.transaction(read_only=True),ReadTemporalSpan(_allow_union_reuse=True):
   owner,memo,entry=self._retention_fixture();self.assertEqual(len(entry[1]),32)
   memo._retain(self.host,entry);self.assertEqual(len(memo.entries[self.host]),4)
 def test_single_context_retains_plain_adapter_at_threshold(self):
  f=self._qualified_entry(28,multiple_contexts=False)
  with self.reader.transaction(read_only=True),ReadTemporalSpan(_allow_union_reuse=True):
   owner,memo,entry=self._retention_fixture();self.assertEqual(len(entry[1]),32)
   memo._retain(self.host,entry);self.assertEqual(len(memo.entries[self.host]),3)
