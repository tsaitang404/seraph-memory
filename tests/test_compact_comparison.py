import unittest,json,hashlib
from pathlib import Path
from seraph_platform.retrieval import Retrieval,_StructuralRows,_canonical_query
from seraph_platform.read_temporal_span import ReadTemporalSpan
from seraph_platform.relation_rules import _FixedLeftConflict,conflict_reason,context,target
from seraph_platform.core import digest
from seraph_platform.read_qualified_union import _ComparisonUnion as ComparisonUnion
import test_grouped_structural as fixtures

class ContractTests(unittest.TestCase):
 setUp=fixtures.GroupedStructuralTests.setUp
 def prepare(self):
  f=self.f;api=Retrieval(self.reader)
  raw=self.reader.db.execute(_canonical_query('L3'),(f.scope,)).fetchall()
  owner=_StructuralRows(self.reader,f.scope,raw,signatures=True);owner.rows('L2',self.host)
  memo=ComparisonUnion(owner,f.agent,f.scope)
  roots=api._eligible(f.agent,f.scope,'L3',None,['memory'])
  def scan(excluded):
   found=api._eligible(f.agent,f.scope,'L2',None,_promotion_conflicts=True,_subject_id=self.host,_exclude_assertion_id=excluded)
   return {(r['assertion_id'],r['revision']):r for r in found}
  return owner,memo,roots,scan
 def test_tuple_only_retention_and_exact_comparisons(self):
  f=self.f
  with self.reader.transaction(read_only=True),ReadTemporalSpan(_allow_union_reuse=True):
   owner,memo,roots,scan=self.prepare()
   for root in roots[:2]:memo.remember(f.agent,f.scope,self.host,root['assertion_id'],scan(root['assertion_id']))
   self.assertTrue(memo.entries[self.host][2])
   for value in memo.entries[self.host][1].values():
    self.assertIs(type(value),tuple)
    self.assertTrue(all(type(v) in (str,type(None)) for v in value))
   for root in roots:
    actual=memo.take(f.agent,f.scope,self.host,root['assertion_id']);expected=scan(root['assertion_id'])
    self.assertEqual(actual.keys(),expected.keys())
    for cardinality in ('single','multi','unspecified'):
     comparator=_FixedLeftConflict(root['body'],cardinality)
     for key,row in actual.items():
      self.assertEqual(row['_comparison_hashes'],(digest(context(expected[key]['body'])),digest(target(expected[key]['body']))))
      self.assertEqual(comparator.compare(row['body'],_hashes=row['_comparison_hashes']),conflict_reason(root['body'],expected[key]['body'],cardinality))
 def test_input_and_output_mutation_cannot_change_retained_comparison(self):
  f=self.f
  with self.reader.transaction(read_only=True),ReadTemporalSpan(_allow_union_reuse=True):
   owner,memo,roots,scan=self.prepare();rows=scan(roots[0]['assertion_id'])
   memo.remember(f.agent,f.scope,self.host,roots[0]['assertion_id'],rows)
   for row in rows.values():row['body']['qualifiers']['extra']='caller edit'
   memo.remember(f.agent,f.scope,self.host,roots[1]['assertion_id'],scan(roots[1]['assertion_id']))
   first=memo.take(f.agent,f.scope,self.host,roots[2]['assertion_id'])
   snapshot={k:dict(v['body']) for k,v in first.items()}
   for row in first.values():row['body']['subject_id']='edited';row['_comparison_hashes']=('bad','bad')
   again=memo.take(f.agent,f.scope,self.host,roots[2]['assertion_id'])
   self.assertEqual(snapshot,{k:v['body'] for k,v in again.items()})
 def test_preparation_failure_declines_cache_without_raising(self):
  from unittest.mock import patch
  from seraph_platform.core import PlatformError
  import seraph_platform.read_qualified_union as candidate
  f=self.f
  with self.reader.transaction(read_only=True),ReadTemporalSpan(_allow_union_reuse=True):
   owner,memo,roots,scan=self.prepare()
   with patch.object(candidate.rules,'digest',side_effect=PlatformError('INPUT_INVALID','Synthetic')):
    memo.remember(f.agent,f.scope,self.host,roots[0]['assertion_id'],scan(roots[0]['assertion_id']))
   self.assertFalse(memo.entries);self.assertIn(self.host,memo.disabled)
   self.assertIsNone(memo.take(f.agent,f.scope,self.host,roots[1]['assertion_id']))

