"""Certified grouped recall must preserve every managed promotion gate."""
import unittest
from unittest.mock import patch
from seraph_platform.retrieval import Retrieval
from seraph_platform.read_qualified_union import _ComparisonUnion,QualifiedUnion
from seraph_platform.review import KnowledgeReview
from seraph_platform.promotion import Promotion
import test_promotion as promotion_fixtures

class ManagedGroupedTests(unittest.TestCase):
 def setUp(self):
  f=self.f=promotion_fixtures.PromotionTests();f.setUp();self.addCleanup(f.doCleanups);f.ready()
  for number in range(3):
   body={**f.body,'text':'Service grouped managed '+str(number),'predicate':'observed_'+str(number)}
   for index,source in enumerate((f.a,f.b)):
    claim=f.store.create_assertion(f.admin,f.scope,body=body,source_id=source['source_id'],source_revision=1,operation_id=f'managed-group-{number}-{index}')
   KnowledgeReview(f.store).assess(f.admin,f.scope,claim['assertion_id'],assertion_revision=1,expected_review_revision=0,status='verified',confidence=.99,
    evidence=[{'source_id':source['source_id'],'source_revision':1} for source in (f.a,f.b)],reason='Synthetic',operation_id='managed-group-review-'+str(number))
  self.reader=f.store.open_reader();self.addCleanup(self.reader.close);self.reader.clock=lambda:1800000000.
 def read(self,grouped):
  return Retrieval(self.reader,grouped_structural=grouped).search(self.f.agent,self.f.scope,query='Service',layer='L3')
 def equal(self):
  actual=self.read(True);self.assertEqual(actual,self.read(False));self.assertEqual(self.reader.db.total_changes,0);return actual
 def test_managed_recall_reuses_union_but_still_checks_every_promotion(self):
  hits=[];native_take=QualifiedUnion._read_entry;native_check=Promotion.check
  def take(memo,*args,**kwargs):
   value=native_take(memo,*args,**kwargs)
   if value is not None:hits.append(True)
   return value
  with patch.object(QualifiedUnion,'_read_entry',take),patch.object(Promotion,'check',autospec=True,side_effect=native_check) as gate:
   actual=self.read(True);self.assertEqual(actual['total'],4);self.assertEqual(gate.call_count,4)
  self.assertTrue(hits);self.assertEqual(actual,self.read(False));self.assertEqual(self.reader.db.total_changes,0)
 def test_source_retraction_and_restoration_recheck_native_evidence(self):
  before=self.equal();self.assertEqual(before['total'],4)
  self.f.attest(self.f.a,'engineering',expected=1,status='retracted');self.assertEqual(self.equal()['total'],0)
  self.f.attest(self.f.a,'engineering',expected=2);self.assertEqual(self.equal()['items'],before['items'])
 def test_policy_and_identity_changes_are_not_cached(self):
  f=self.f;self.assertEqual(self.equal()['total'],4)
  values={**f.promotion._policy(f.scope)['values'],'min_confidence':1}
  f.promotion.policy_configure(f.admin,f.scope,values=values,expected_revision=0,reason='Synthetic',operation_id='managed-threshold')
  self.assertEqual(self.equal()['total'],0)
  f.promotion.policy_configure(f.admin,f.scope,values={**values,'min_confidence':.95},expected_revision=1,reason='Synthetic',operation_id='managed-threshold-restore')
  f.trust.identity_attest(f.admin,f.scope,f.entities[0],entity_revision=1,expected_attestation_revision=1,status='disputed',namespace='inventory',external_key='service',reason='Synthetic',operation_id='managed-identity-dispute')
  self.assertEqual(self.equal()['total'],0)
 def test_historical_accepted_revision_keeps_native_promotion_decision(self):
  f=self.f
  f.store.revise_assertion(f.admin,f.scope,f.id,body={**f.body,'text':'Unreviewed proposed revision'},source_id=f.a['source_id'],source_revision=1,expected_revision=1,reason='Synthetic',operation_id='managed-historical')
  self.equal()
 def test_failed_time_certificate_repeats_native_managed_checks(self):
  from seraph_platform.read_temporal_span import ReadTemporalSpan
  expected=self.read(False);native=Promotion.check
  with patch.object(ReadTemporalSpan,'safe_through',return_value=False),patch.object(Promotion,'check',autospec=True,side_effect=native) as gate:
   actual=self.read(True)
  self.assertEqual(actual,expected);self.assertEqual(gate.call_count,8)
  self.assertEqual(self.reader.db.total_changes,0)
 def test_subject_group_switches_clear_previous_comparisons(self):
  from seraph_platform.retrieval import _StructuralRows
  f=self.f
  for group in range(2):
   entity=f.store.create_entity(f.admin,f.scope,namespace='managed-switch',external_key=str(group),type_key='service',name='Service switch '+str(group),operation_id='managed-switch-entity-'+str(group))['entity_id']
   f.trust.identity_attest(f.admin,f.scope,entity,entity_revision=1,expected_attestation_revision=0,status='verified',namespace='managed-switch',external_key=str(group),reason='Synthetic',operation_id='managed-switch-identity-'+str(group))
   for number in range(3):
    body={**f.body,'subject_id':entity,'predicate':'observation_'+str(number),'text':f'Service switch {group} observation {number}'}
    for index,source in enumerate((f.a,f.b)):
     claim=f.store.create_assertion(f.admin,f.scope,body=body,source_id=source['source_id'],source_revision=1,operation_id=f'managed-switch-fact-{group}-{number}-{index}')
    KnowledgeReview(f.store).assess(f.admin,f.scope,claim['assertion_id'],assertion_revision=1,expected_review_revision=0,status='verified',confidence=.99,evidence=[{'source_id':s['source_id'],'source_revision':1} for s in (f.a,f.b)],reason='Synthetic',operation_id=f'managed-switch-review-{group}-{number}')
  expected=self.read(False);cleared=[];native=_ComparisonUnion._clear
  def clear(memo):cleared.append(memo.group);native(memo)
  with patch.object(_StructuralRows,'SUBJECTS',1),patch.object(_ComparisonUnion,'_clear',clear):actual=self.read(True)
  self.assertEqual(actual,expected);self.assertEqual(actual['total'],10)
  self.assertTrue(any(type(group) is int for group in cleared));self.assertEqual(self.reader.db.total_changes,0)
