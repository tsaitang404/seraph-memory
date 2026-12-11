"""Source changes invalidate canonical support plans without changing knowledge."""
import unittest
from unittest.mock import patch
from seraph_platform import PlatformError
from seraph_platform.assertion_coalescence import AssertionCoalescence
from seraph_platform.trust import EvidenceTrust
import test_assertion_identity_links as fixtures

class AssertionSourceGateTests(unittest.TestCase):
 def setUp(self):
  self.f=fixtures.AssertionIdentityLinkTests();self.f.setUp();self.addCleanup(self.f.doCleanups);self.api=AssertionCoalescence(self.f.store)
 def plan(self):
  f=self.f
  return self.api.evidence_plan(f.f.admin,f.f.scope,assertion_id=f.a)
 def attest(self,source,*,status='verified',parents=None):
  f=self.f;head=f.store.db.execute('SELECT max(revision) FROM source_attestations WHERE scope_id=? AND source_id=?',(f.f.scope,source)).fetchone()[0] or 0
  return EvidenceTrust(f.store).source_attest(f.f.admin,f.f.scope,source,source_revision=1,expected_attestation_revision=head,status=status,origin_family='synthetic',origin_ref='record://source-gate',reason='Synthetic source gate review',operation_id='gate-attest-'+source+'-'+str(head),parents=parents)
 def test_current_sources_read_only_and_not_truth_or_merge_authority(self):
  f=self.f;f.link();before=f.snapshot();value=self.plan();self.assertTrue(value['source_eligibility_checked']);self.assertTrue(all(g['source_eligible'] for g in value['groups']));self.assertEqual(value['source_version_cohort_count'],value['active_source_version_cohort_count']);self.assertFalse(value['source_evaluation']['truth_verified']);self.assertFalse(value['executable']);self.assertEqual(before,f.snapshot());self.assertEqual(value,self.plan())
 def test_direct_source_revision_invalidates_plan_and_retains_old_evidence(self):
  f=self.f;old=self.plan();sid=f.h.evidence['source_id'];row=f.store.db.execute('SELECT system,external_id FROM sources WHERE id=?',(sid,)).fetchone()
  f.store.record_source(f.f.admin,f.f.scope,system=row[0],external_id=row[1],content='Synthetic replacement source content',expected_revision=1,operation_id='source-gate-revision')
  new=self.plan();self.assertNotEqual(old['plan_digest'],new['plan_digest']);self.assertIn('ACTIVE_SOURCE_UNUSABLE',new['blockers']);item=next(v for v in new['source_evaluation']['items'] if v['source_id']==sid);self.assertIn('SOURCE_REVISION_CHANGED',item['reason_codes']);self.assertEqual(item['source_revision'],1);self.assertEqual(item['current_source_revision'],2);self.assertEqual(old['physical_edge_count'],new['physical_edge_count'])
 def test_disputed_parent_propagates_to_child_evidence_and_digest(self):
  f=self.f;sid=f.h.evidence['source_id'];parent=f.h.proof['source_id'];self.attest(sid,parents=[dict(source_id=parent,source_revision=1)]);old=self.plan();self.attest(parent,status='disputed');new=self.plan();self.assertNotEqual(old['plan_digest'],new['plan_digest']);item=next(v for v in new['source_evaluation']['items'] if v['source_id']==sid);self.assertFalse(item['eligible']);self.assertIn('SOURCE_LINEAGE_UNUSABLE',item['reason_codes'])
 def test_parent_review_correction_invalidates_even_when_eligibility_unchanged(self):
  f=self.f;sid=f.h.evidence['source_id'];parent=f.h.proof['source_id'];self.attest(sid,parents=[dict(source_id=parent,source_revision=1)]);old=self.plan();self.attest(parent);new=self.plan();self.assertNotEqual(old['plan_digest'],new['plan_digest']);self.assertTrue(all(v['eligible'] for v in new['source_evaluation']['items']))
 def test_scope_or_ordinary_observer_loss_refuses_without_partial_plan(self):
  for prefix in ('scope_mutation_track_sources_update','read_mutation_track_sources_update'):
   with self.subTest(prefix=prefix):
    f=fixtures.AssertionIdentityLinkTests();f.setUp();self.addCleanup(f.doCleanups);f.store.db.execute('DROP TRIGGER '+prefix);before=f.snapshot()
    with self.assertRaises(PlatformError):AssertionCoalescence(f.store).evidence_plan(f.f.admin,f.f.scope,assertion_id=f.a)
    self.assertEqual(before,f.snapshot())
 def test_lineage_budget_refuses_without_writes(self):
  f=self.f;before=f.snapshot()
  with patch('seraph_platform.assertion_source_gate.MAX_LINEAGE_VISITS',0),self.assertRaises(PlatformError) as caught:self.plan()
  self.assertEqual(caught.exception.code,'ASSERTION_COALESCENCE_LIMIT');self.assertEqual(before,f.snapshot())
 def test_no_source_content_or_origin_reference_in_gate(self):
  value=self.plan()['source_evaluation'];self.assertNotIn('record://',str(value));self.assertNotIn('Synthetic decision:',str(value));self.assertTrue(all(len(v['lineage_digest'])==64 for v in value['items']))

 def test_real_local_stop_protocol_removes_source_eligibility(self):
  import test_forgetting_stop as stops
  h=stops.ForgettingStopTests();h.setUp();self.addCleanup(h.doCleanups)
  api=AssertionCoalescence(h.f.store);old=api.evidence_plan(h.f.owner,h.f.scope,assertion_id=h.f.claim)
  key,review=h.prepare();h.apply(key,review)
  new=api.evidence_plan(h.f.owner,h.f.scope,assertion_id=h.f.claim)
  self.assertNotEqual(old['plan_digest'],new['plan_digest']);self.assertIn('NO_USABLE_ATTRIBUTED_SUPPORT',new['blockers']);self.assertFalse(new['groups'][0]['source_eligible']);self.assertFalse(new['groups'][0]['usable_attributed_support']);self.assertEqual(old['physical_edge_count'],new['physical_edge_count'])
 def test_real_quarantine_protocol_keeps_imported_source_unusable(self):
  import test_migration_quarantine as quarantine
  h=quarantine.QuarantineTests();h.setUp();self.addCleanup(h.doCleanups)
  claim=h.store.create_assertion(h.owner,h.scope,body=dict(kind='fact',text='Synthetic imported assertion'),source_id=h.source,source_revision=1,operation_id='quarantine-source-gate-claim')['assertion_id']
  api=AssertionCoalescence(h.store);old=api.evidence_plan(h.owner,h.scope,assertion_id=claim);h.apply();new=api.evidence_plan(h.owner,h.scope,assertion_id=claim)
  self.assertNotEqual(old['plan_digest'],new['plan_digest']);self.assertFalse(new['groups'][0]['source_eligible']);self.assertIn('ACTIVE_SOURCE_UNUSABLE',new['blockers'])
