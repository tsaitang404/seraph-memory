"""Cross-assertion support is retained, grouped and never counted as confidence."""
import unittest,sqlite3
from unittest.mock import patch
from seraph_platform import PlatformError
from seraph_platform.assertion_coalescence import AssertionCoalescence
import test_assertion_identity_links as fixtures

class AssertionCoalescenceTests(unittest.TestCase):
 def setUp(self):
  self.f=fixtures.AssertionIdentityLinkTests();self.f.setUp();self.addCleanup(self.f.doCleanups);self.api=AssertionCoalescence(self.f.store)
 def plan(self,aid=None):
  f=self.f
  return self.api.evidence_plan(f.f.admin,f.f.scope,assertion_id=aid or f.a)
 def test_distinct_support_and_same_source_cohort_do_not_duplicate_votes(self):
  f=self.f
  # Seed a second retained command attribution on an existing physical edge.
  # This is a storage fixture, not adoption through ambiguous ingestion.
  from seraph_platform.evidence_contributions import EvidenceContributions
  def effect():
   EvidenceContributions(f.store)._record(f.f.admin,f.f.scope,f.b,1,f.h.proof['source_id'],1,operation_id='extra-target-attribution',kind='assertion.create',edge_added=False)
   return dict(assertion_id=f.b,revision=1)
  f.store._command(f.f.admin,f.f.scope,'write','extra-target-attribution','assertion.create',{},effect)
  f.link();before=f.snapshot();value=self.plan();self.assertEqual(value,self.plan(f.b));self.assertEqual(value['member_count'],2);self.assertEqual(value['source_version_cohort_count'],3);self.assertEqual(value['contribution_count'],4);self.assertEqual(value['physical_edge_count'],3);self.assertFalse(value['executable']);self.assertFalse(value['independent_support_proven']);self.assertEqual(before,f.snapshot())
 def test_root_withdrawal_changes_plan_without_erasing_physical_evidence(self):
  f=self.f;f.link();old=self.plan();cid=old['groups'][0]['contribution_ids'][0];workspace=f.store._admin(f.f.admin)['workspace_id']
  # Native withdrawal storage fixture: no cleanup/deletion of the retained edge.
  with f.store.transaction():f.store.db.execute('INSERT INTO evidence_contribution_withdrawals VALUES (?,?,?,?,?,?,?,?)',(cid,workspace,f.f.scope,f.f.admin.principal_id,'identity-decision','0'*64,'Synthetic withdrawn original support',float(f.store.clock())))
  new=self.plan();self.assertNotEqual(old['plan_digest'],new['plan_digest']);self.assertEqual(old['physical_edge_count'],new['physical_edge_count']);self.assertEqual(old['contribution_count'],new['contribution_count']);self.assertEqual(sum(len(g['active_root_ids']) for g in new['groups']),sum(len(g['active_root_ids']) for g in old['groups'])-1)
 def test_missing_attribution_is_a_blocker_not_empty_support(self):
  f=self.f
  with f.store.transaction():f.store.db.execute('INSERT INTO assertion_evidence VALUES (?,?,?,?,?)',(f.a,1,f.f.scope,f.h.proof['source_id'],1))
  value=self.plan();self.assertTrue(value['scan_complete']);self.assertIn('EVIDENCE_ATTRIBUTION_MISSING',value['blockers']);self.assertFalse(value['executable'])
 def test_complete_edge_and_contribution_budgets_refuse_without_writes(self):
  f=self.f;f.link()
  for field in ('MAX_EDGES','MAX_CONTRIBUTIONS'):
   before=f.snapshot()
   with patch.object(self.api,field,1),self.assertRaises(PlatformError) as caught:self.plan()
   self.assertEqual(caught.exception.code,'ASSERTION_COALESCENCE_LIMIT');self.assertEqual(before,f.snapshot())
 def test_stale_component_cannot_supply_an_evidence_plan(self):
  f=self.f;f.link();record=f.store.get_assertion(f.f.admin,f.f.scope,f.a)
  f.store.revise_assertion(f.f.admin,f.f.scope,f.a,body=dict(record['body'],object_value={'type':'string','value':'changed'}),source_id=f.h.proof['source_id'],source_revision=1,expected_revision=1,reason='Synthetic stale knowledge',operation_id='coalescence-stale')
  with self.assertRaises(PlatformError) as caught:self.plan(f.b)
  self.assertEqual(caught.exception.code,'ASSERTION_IDENTITY_STALE')
 def test_admin_read_and_exact_snapshot_required(self):
  f=self.f
  with self.assertRaises(PlatformError):self.api.evidence_plan(f.f.agent,f.f.scope,assertion_id=f.a)
  with self.assertRaises(PlatformError):self.plan(' '+f.a)
  with f.store.transaction(),self.assertRaises(PlatformError):self.plan()

 def test_shared_source_across_distinct_assertions_is_one_cohort(self):
  f=self.f
  from seraph_platform.evidence_contributions import EvidenceContributions
  def effect():
   f.store.db.execute('INSERT INTO assertion_evidence VALUES (?,?,?,?,?)',(f.a,1,f.f.scope,f.h.proof['source_id'],1))
   EvidenceContributions(f.store)._record(f.f.admin,f.f.scope,f.a,1,f.h.proof['source_id'],1,operation_id='shared-source-fixture',kind='assertion.create',edge_added=True)
   return dict(assertion_id=f.a,revision=1)
  f.store._command(f.f.admin,f.f.scope,'write','shared-source-fixture','assertion.create',{},effect)
  f.link();value=self.plan();self.assertEqual(value['source_version_cohort_count'],3);self.assertEqual(value['physical_edge_count'],4)
  shared=next(g for g in value['groups'] if g['source_id']==f.h.proof['source_id']);self.assertEqual(len(shared['members']),2);self.assertEqual(len(shared['active_root_ids']),2);self.assertFalse(shared['independent_support_proven'])
 def test_storage_refuses_contribution_without_physical_edge(self):
  f=self.f
  from seraph_platform.evidence_contributions import EvidenceContributions
  def effect():
   EvidenceContributions(f.store)._record(f.f.admin,f.f.scope,f.a,1,f.h.proof['source_id'],1,operation_id='orphan-fixture',kind='assertion.create',edge_added=False)
   return dict(assertion_id=f.a,revision=1)
  before=f.snapshot()
  with self.assertRaises(sqlite3.IntegrityError):f.store._command(f.f.admin,f.f.scope,'write','orphan-fixture','assertion.create',{},effect)
  self.assertEqual(before,f.snapshot());self.assertTrue(self.plan()['scan_complete'])
 def test_native_derived_support_keeps_original_roots_not_child_votes(self):
  import test_evidence_inheritance as inheritance
  h=inheritance.EvidenceInheritanceTests();h.setUp();self.addCleanup(h.doCleanups)
  plan=h.plan()
  with h.f.store.transaction(),h.capture() as frame:frame.register(plan,contribution_id=h.revise())
  api=AssertionCoalescence(h.f.store);before=list(h.f.store.db.iterdump());value=api.evidence_plan(h.f.admin,h.f.scope,assertion_id=h.claim['assertion_id'])
  self.assertEqual(value['contribution_count'],1);self.assertEqual(value['source_version_cohort_count'],1);self.assertEqual(value['groups'][0]['original_root_ids'],h.roots);self.assertEqual(value['groups'][0]['active_root_ids'],h.roots);self.assertEqual(before,list(h.f.store.db.iterdump()))

 def test_unsealed_inheritance_cannot_be_reported_as_ordinary_support(self):
  import test_evidence_inheritance as inheritance
  h=inheritance.EvidenceInheritanceTests();h.setUp();self.addCleanup(h.doCleanups);child=h.revise()
  with h.f.store.transaction():h.f.store.db.execute('INSERT INTO evidence_identity_derivations VALUES (?,?,?,?,?,?,?)',(child,h.f.scope,1,h.f.admin.principal_id,'unsealed-fixture','Synthetic unsealed lineage',float(h.f.store.clock())))
  before=list(h.f.store.db.iterdump())
  with self.assertRaises(PlatformError) as caught:AssertionCoalescence(h.f.store).evidence_plan(h.f.admin,h.f.scope,assertion_id=h.claim['assertion_id'])
  self.assertEqual(caught.exception.code,'EVIDENCE_INHERITANCE_INCOMPLETE');self.assertEqual(before,list(h.f.store.db.iterdump()))
