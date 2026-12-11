"""Read-only audit distinguishes command authorship from inherited provenance."""
import unittest
from unittest.mock import patch
from seraph_platform import PlatformError
from seraph_platform.evidence_contributions import EvidenceContributions
import test_entity_merge_evidence as merges
import test_evidence_runtime as runtime
import test_evidence_identity_storage as storage

class ContributionInheritanceTests(unittest.TestCase):
 def merged(self,unknown=False):
  h=merges.MergeEvidenceTests();h.setUp();self.addCleanup(h.doCleanups);f=h.f
  if unknown:
   with f.store.transaction():f.store.db.execute("""INSERT INTO evidence_contributions (id,workspace_id,scope_id,assertion_id,assertion_revision,source_id,source_revision,origin_kind)
    SELECT 'legacy:synthetic-audit-root',workspace_id,scope_id,assertion_id,assertion_revision,source_id,source_revision,'legacy_unknown'
    FROM evidence_contributions WHERE id=?""",(next(iter(h.roots)),))
   h.h.plan=h.h.preview()
  h.h.apply();return h
 def get(self,h,version=2,**kwargs):return EvidenceContributions(h.f.store).get(h.f.agent,h.f.scope,h.key,assertion_revision=version,**kwargs)
 def test_known_command_does_not_invent_known_original_attribution(self):
  h=self.merged(True);before=h.f.store.db.total_changes;page=self.get(h)
  self.assertEqual(h.f.store.db.total_changes,before);self.assertTrue(all(i['attribution_known'] for i in page['items']))
  inherited=[i['inheritance'] for i in page['items']];self.assertTrue(all(i['status']=='verified' for i in inherited))
  self.assertTrue(any(not i['original_attribution_known'] for i in inherited))
  self.assertTrue(all(i['original_assertion_revisions']==[1] for i in inherited))
  self.assertEqual(sum(i['original_root_count'] for i in inherited),3)
  self.assertTrue(page['inheritance_summary']['unknown_original_attribution_on_page']);self.assertFalse(page['has_unknown_attribution'])
 def test_original_records_unchanged_and_summary_is_page_bounded(self):
  h=self.merged();original=self.get(h,1)
  self.assertTrue(all(i['inheritance'] is None for i in original['items']))
  first=self.get(h,limit=1);second=self.get(h,limit=1,after_sequence=first['next_after_sequence'])
  for page in (first,second):
   self.assertEqual(page['inheritance_summary']['coverage'],'returned_page_only');self.assertEqual(page['inheritance_summary']['verified_items'],1)
   self.assertEqual(page['inheritance_summary']['unproven_items'],0)
  self.assertNotEqual(first['items'][0]['contribution_id'],second['items'][0]['contribution_id'])
 def test_withdrawn_original_support_is_not_reported_as_effective(self):
  h=runtime.EvidenceRuntimeTests();h.setUp();self.addCleanup(h.doCleanups);h.inherit();h.withdraw_input()
  page=EvidenceContributions(h.f.store).get(h.f.agent,h.f.scope,h.key,assertion_revision=2)
  item=page['items'][0];self.assertFalse(item['withdrawn']);self.assertTrue(item['attribution_known'])
  self.assertEqual(item['inheritance']['original_root_count'],1);self.assertEqual(item['inheritance']['effective_root_count'],0)
  self.assertFalse(item['inheritance']['source_eligibility_checked']);self.assertFalse(item['inheritance']['independent_support_proven'])
 def test_unsealed_and_budget_limited_ancestry_returns_unknown_counts_not_guesses(self):
  h=storage.EvidenceIdentityStorageTests();h.setUp();self.addCleanup(h.doCleanups);h.header()
  page=EvidenceContributions(h.f.store).get(h.f.admin,h.f.scope,h.claim['assertion_id'],assertion_revision=2)
  item=page['items'][0]['inheritance'];self.assertEqual(item['status'],'unproven');self.assertEqual(item['reason_code'],'EVIDENCE_INHERITANCE_INCOMPLETE')
  self.assertIsNone(item['original_root_count']);self.assertIsNone(item['original_attribution_known'])
  merged=self.merged()
  with patch('seraph_platform.evidence_inheritance.MAX_ROWS',2):page=self.get(merged)
  self.assertTrue(all(i['inheritance']['status']=='unproven' for i in page['items']))
  self.assertEqual(page['inheritance_summary']['unproven_items'],2)
 def test_foreign_scope_cannot_expose_ancestry(self):
  h=self.merged();other=h.f.store.create_scope(h.f.admin,'Other audit scope')
  with self.assertRaises(PlatformError) as error:EvidenceContributions(h.f.store).get(h.f.admin,other,h.key,assertion_revision=2)
  self.assertEqual(error.exception.code,'NOT_FOUND')
