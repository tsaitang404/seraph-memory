"""Qualified union previews are usable only within explicitly certified reads."""
from contextvars import copy_context
from threading import Thread
from unittest.mock import patch
import unittest,weakref
import test_grouped_structural as fixtures
from seraph_platform.core import Session,request_authority
from seraph_platform.retrieval import Retrieval,_StructuralRows,_canonical_query
from seraph_platform.read_qualified_union import QualifiedUnion,memo_for
from seraph_platform.read_temporal_span import ReadTemporalSpan
from seraph_platform.retrieval_time import TemporalEligibility

class QualifiedUnionTests(unittest.TestCase):
 def setUp(self):
  fixtures.GroupedStructuralTests.setUp(self)
 def prepare(self):
  f=self.f;api=Retrieval(self.reader)
  raw=self.reader.db.execute(_canonical_query('L3'),(f.scope,)).fetchall()
  owner=_StructuralRows(self.reader,f.scope,raw,signatures=True);owner.rows('L2',self.host)
  memo=QualifiedUnion(owner,f.agent,f.scope)
  roots=api._eligible(f.agent,f.scope,'L3',None,['memory']);ids=[r['assertion_id'] for r in roots]
  def scan(excluded):
   found=api._eligible(f.agent,f.scope,'L2',None,_promotion_conflicts=True,_subject_id=self.host,_exclude_assertion_id=excluded)
   return {(r['assertion_id'],r['revision']):r for r in found}
  memo.remember(f.agent,f.scope,self.host,ids[0],scan(ids[0]))
  self.assertIsNone(memo.take(f.agent,f.scope,self.host,ids[1]))
  memo.remember(f.agent,f.scope,self.host,ids[0],scan(ids[0]))
  self.assertIsNone(memo.take(f.agent,f.scope,self.host,ids[1]))
  memo.remember(f.agent,f.scope,self.host,ids[1],scan(ids[1]))
  return owner,memo,ids,scan
 def test_two_distinct_exclusions_required_and_complete_union_equals_native(self):
  with self.reader.transaction(read_only=True),ReadTemporalSpan(_allow_union_reuse=True) as span:
   owner,memo,ids,scan=self.prepare()
   self.assertEqual(memo.take(self.f.agent,self.f.scope,self.host,ids[2]),scan(ids[2]))
   self.assertLessEqual(memo.accounted_bytes,memo.BYTES)
  self.assertTrue(span.safe_through(1800000000.))
 def test_factory_requires_explicit_certifying_frame(self):
  f=self.f
  with self.reader.transaction(read_only=True):
   raw=self.reader.db.execute(_canonical_query('L3'),(f.scope,)).fetchall()
   owner=_StructuralRows(self.reader,f.scope,raw,signatures=True);owner.rows('L2',self.host)
   self.assertIsNone(memo_for(owner,self.reader,f.agent,f.scope))
   with ReadTemporalSpan():self.assertIsNone(memo_for(owner,self.reader,f.agent,f.scope))
   with ReadTemporalSpan(_allow_union_reuse=True):
    self.assertIsInstance(memo_for(owner,self.reader,f.agent,f.scope),QualifiedUnion)
  with self.assertRaises(ValueError):ReadTemporalSpan(_allow_union_reuse=1)
 def test_historical_current_and_accepted_versions_keep_complete_report(self):
  f=self.f
  before=Retrieval(self.reader).search(f.agent,f.scope,query='memory',layer='L3')
  target=next(row for row in before['items'] if row['body']['object_value']['value']==2)
  source=self.reader.db.execute('SELECT source_id FROM assertion_revisions WHERE assertion_id=? AND revision=1',(target['assertion_id'],)).fetchone()[0]
  f.store.revise_assertion(f.admin,f.scope,target['assertion_id'],body={'text':'memory current changed','subject_id':self.host,'predicate':'value','object_value':{'type':'number','value':0},'polarity':'negative'},source_id=source,source_revision=1,expected_revision=1,reason='Synthetic',operation_id='qualified-union-history')
  expected=Retrieval(self.reader).search(f.agent,f.scope,query='memory',layer='L3')
  hits=[];native=QualifiedUnion._read_entry
  def take(memo,*args,**kwargs):
   value=native(memo,*args,**kwargs)
   if value is not None:hits.append(value[1])
   return value
  with patch.object(QualifiedUnion,'_read_entry',take):
   actual=Retrieval(self.reader,grouped_structural=True).search(f.agent,f.scope,query='memory',layer='L3')
  self.assertTrue(hits);self.assertEqual(actual,expected)
  self.assertTrue(any(len({key[1] for key in value if key[0]==target['assertion_id']})==2 for value in hits))
 def test_scope_principal_ceiling_and_token_changes_reject(self):
  with self.reader.transaction(read_only=True),ReadTemporalSpan(_allow_union_reuse=True):
   owner,memo,ids,_=self.prepare();f=self.f
   self.assertIsNone(memo.take(f.agent,'other',self.host,ids[2]))
   self.assertIsNone(memo.take(Session('other'),f.scope,self.host,ids[2]))
   with request_authority([f.scope],[]):self.assertIsNone(memo.take(f.agent,f.scope,self.host,ids[2]))
   token=self.reader._transaction_token
   try:
    self.reader._transaction_token=object()
    self.assertIsNone(memo.take(f.agent,f.scope,self.host,ids[2]))
   finally:self.reader._transaction_token=token
 def test_ended_span_new_transaction_and_foreign_thread_reject(self):
  with self.reader.transaction(read_only=True),ReadTemporalSpan(_allow_union_reuse=True):
   owner,memo,ids,_=self.prepare();context=copy_context();got=[]
   thread=Thread(target=lambda:got.append(context.run(memo.take,self.f.agent,self.f.scope,self.host,ids[2])))
   thread.start();thread.join(2);self.assertFalse(thread.is_alive());self.assertEqual(got,[None])
  with self.reader.transaction(read_only=True),ReadTemporalSpan(_allow_union_reuse=True):
   self.assertIsNone(memo.take(self.f.agent,self.f.scope,self.host,ids[2]))
 def test_no_temporal_frame_and_invalid_frame_never_hit(self):
  with self.reader.transaction(read_only=True):
   owner,memo,ids,_=self.prepare();self.assertIsNone(memo.take(self.f.agent,self.f.scope,self.host,ids[2]))
  with self.reader.transaction(read_only=True),ReadTemporalSpan(_allow_union_reuse=True) as span:
   owner,memo,ids,_=self.prepare()
   TemporalEligibility(1800000002.);TemporalEligibility(1800000001.)
   self.assertIsNone(memo.take(self.f.agent,self.f.scope,self.host,ids[2]))
  self.assertFalse(span.safe_through(1800000002.))
 def test_group_switch_clears_completed_subject_and_owner_is_weak(self):
  f=self.f
  other=f.store.create_entity(f.admin,f.scope,namespace='memo',external_key='other',type_key='host',name='Other',operation_id='memo-other')['entity_id']
  fact,_=f.add('memory other',subject_id=other,predicate='value',object_value={'type':'number','value':99})
  f.store.accept(f.admin,f.scope,fact['assertion_id'],assertion_revision=1,expected_assertion_revision=1,expected_acceptance_revision=0,reason='Synthetic',operation_id='memo-other-accept')
  with self.reader.transaction(read_only=True),ReadTemporalSpan(_allow_union_reuse=True),patch.object(_StructuralRows,'SUBJECTS',1):
   owner,memo,ids,_=self.prepare();owner.rows('L2',other)
   self.assertIsNone(memo.take(f.agent,f.scope,self.host,ids[2]))
   ref=weakref.ref(owner);del owner;self.assertIsNone(ref())
   self.assertIsNone(memo.take(f.agent,f.scope,self.host,ids[2]))
 def test_tiny_budget_declines_retention_without_changing_full_result(self):
  f=self.f;api=Retrieval(self.reader,grouped_structural=True)
  expected=Retrieval(self.reader).search(f.agent,f.scope,query='memory',layer='L3')
  with patch.object(QualifiedUnion,'BYTES',QualifiedUnion.HEADER+1):
   actual=api.search(f.agent,f.scope,query='memory',layer='L3')
   with self.reader.transaction(read_only=True),ReadTemporalSpan(_allow_union_reuse=True):
    owner,memo,ids,_=self.prepare()
    self.assertIsNone(memo.take(f.agent,f.scope,self.host,ids[2]))
    self.assertFalse(memo.entries);self.assertLessEqual(memo.accounted_bytes,memo.BYTES)
  self.assertEqual(actual,expected)
 def test_501_raw_rows_never_form_completed_cache(self):
  f=self.f
  with f.store.transaction():
   for number in range(497):f.add('unaccepted raw '+str(number),subject_id=self.host,predicate='value',object_value={'type':'number','value':100+number})
  api=Retrieval(self.reader,grouped_structural=True)
  expected=Retrieval(self.reader).search(f.agent,f.scope,query='memory',layer='L3')
  with patch.object(QualifiedUnion,'_retain',side_effect=AssertionError('incomplete scans cannot be retained')):actual=api.search(f.agent,f.scope,query='memory',layer='L3')
  self.assertEqual(actual,expected)
  self.assertTrue(all(not r['structural_conflicts']['complete'] for r in actual['items']))
 def test_l3_501_rows_reject_even_after_l2_499_rows_succeed(self):
  f=self.f
  with self.reader.transaction(read_only=True):
   ids=tuple(row['assertion_id'] for row in Retrieval(self.reader)._eligible(f.agent,f.scope,'L3',None,['memory']))[:3]
  other=f.store.create_entity(f.admin,f.scope,namespace='memo-budget',external_key='other',type_key='host',name='Other',operation_id='memo-budget-other')['entity_id']
  extras=[]
  with f.store.transaction():
   for number in range(497):
    fact,source=f.add('extra budget '+str(number),subject_id=self.host,predicate='value',object_value={'type':'number','value':100+number})
    f.store.accept(f.admin,f.scope,fact['assertion_id'],assertion_revision=1,expected_assertion_revision=1,expected_acceptance_revision=0,reason='Synthetic',operation_id='memo-budget-accept-'+str(number))
    extras.append((fact,source))
   for number,(fact,source) in enumerate(extras[-2:]):
    f.store.revise_assertion(f.admin,f.scope,fact['assertion_id'],body={'text':'moved','subject_id':other,'predicate':'value','object_value':{'type':'number','value':999+number}},source_id=source['source_id'],source_revision=1,expected_revision=1,reason='Synthetic',operation_id='memo-budget-move-'+str(number))
  api=Retrieval(self.reader)
  with self.reader.transaction(read_only=True):
   expected=api._eligible(f.agent,f.scope,'L3',None,['memory'],_assertion_ids=ids)
   with ReadTemporalSpan(_allow_union_reuse=True) as span,patch.object(QualifiedUnion,'_retain',side_effect=AssertionError('L3 failed after L2; do not retain')):
    actual=api._eligible(f.agent,f.scope,'L3',None,['memory'],_assertion_ids=ids,_grouped=True)
  self.assertTrue(span.safe_through(1800000000.))
  self.assertEqual(sorted(actual,key=lambda r:r['assertion_id']),sorted(expected,key=lambda r:r['assertion_id']))
  self.assertEqual(len(actual),3)
  self.assertTrue(all(not row['structural_conflicts']['complete'] for row in actual))

 def test_transition_after_actual_memo_hit_falls_back_to_fresh_native(self):
  from datetime import datetime,timezone
  f=self.f
  for number,field in enumerate(('valid_from','valid_until')):
   with self.subTest(field=field):
    stamp=datetime.fromtimestamp(1800000001.,timezone.utc).isoformat()
    f.add('timed union challenger '+field,subject_id=self.host,predicate='value',object_value={'type':'number','value':number},polarity='negative',**{field:stamp})
    self.reader.clock=lambda:1800000000.;changed=[];calls=[]
    native_take=QualifiedUnion._read_entry;native_eligible=Retrieval._eligible
    def take(memo,*args,**kwargs):
     value=native_take(memo,*args,**kwargs)
     if value is not None and not changed:self.reader.clock=lambda:1800000002.;changed.append(True)
     return value
    def eligible(api,*args,**kwargs):
     if not kwargs.get('_promotion_conflicts'):calls.append(kwargs.get('_grouped',False))
     return native_eligible(api,*args,**kwargs)
    with patch.object(QualifiedUnion,'_read_entry',take),patch.object(Retrieval,'_eligible',eligible):
     actual=Retrieval(self.reader,grouped_structural=True).search(f.agent,f.scope,query='memory',layer='L3')
    expected=Retrieval(self.reader).search(f.agent,f.scope,query='memory',layer='L3')
    self.assertTrue(changed)
    self.assertEqual(actual,expected);self.assertEqual(calls,[True,False])
