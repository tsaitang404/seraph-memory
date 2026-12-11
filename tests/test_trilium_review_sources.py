"""Local source selection cannot confer verification or expose source content."""
import json,unittest
from seraph_platform import PlatformError
from seraph_platform.core import request_authority
from seraph_platform.trilium_identity_review import TriliumIdentityReview
from seraph_platform.trust import EvidenceTrust
import test_trilium_identity_review as fixtures

class ReviewSourceTests(unittest.TestCase):
 def setUp(self):
  h=self.h=fixtures.IdentityReviewTests();h.setUp();self.addCleanup(h.doCleanups)
  self.store,self.session,self.scope=h.store,h.session,h.scope
  self.api=TriliumIdentityReview(self.store)
 def page(self,**changes):
  args=dict(mapping_id=self.h.mapping,expected_revision=1);args.update(changes)
  return self.api.sources(self.session,self.scope,**args)
 def test_inventory_is_readonly_paginated_metadata_and_current_verified_proof_is_selectable(self):
  before=self.store.db.total_changes;items=[];after=''
  while True:
   result=self.page(after=after,limit=1);items+=result['items']
   if not result['has_more']:break
   self.assertNotEqual(after,result['next_after']);after=result['next_after']
  self.assertEqual(len({x['source_id'] for x in items}),len(items))
  self.assertEqual(len(items),self.store.db.execute('SELECT COUNT(*) FROM sources WHERE scope_id=?',(self.scope,)).fetchone()[0])
  proof=next(x for x in items if x['source_id']==self.h.f.proof['source_id'])
  self.assertTrue(proof['eligible']);self.assertEqual(proof['source_revision'],1)
  self.assertEqual(set(proof),{'source_id','source_revision','status','eligible','reasons'})
  self.assertNotIn('Synthetic manual',json.dumps(items));self.assertEqual(before,self.store.db.total_changes)
 def test_new_source_revision_invalidates_old_verified_proof(self):
  self.store.record_source(self.session,self.scope,system='manual.identity',external_id='import-merge',content='Changed proof',expected_revision=1,operation_id='picker-proof-change')
  proof=next(x for x in self.page(limit=100)['items'] if x['source_id']==self.h.f.proof['source_id'])
  self.assertEqual(proof['source_revision'],2);self.assertFalse(proof['eligible']);self.assertIn('SOURCE_NOT_VERIFIED',proof['reasons'])
 def test_verified_descendant_of_retracted_parent_is_not_independent(self):
  parent=self.h.f.proof['source_id'];child=self.store.record_source(self.session,self.scope,system='test',external_id='picker-child',content='Derived observation',operation_id='picker-child')
  trust=EvidenceTrust(self.store)
  trust.source_attest(self.session,self.scope,child['source_id'],source_revision=1,expected_attestation_revision=0,status='verified',origin_family='manual-review',origin_ref='record://child',reason='Synthetic parent linkage',operation_id='picker-child-attest',parents=[dict(source_id=parent,source_revision=1)])
  trust.source_attest(self.session,self.scope,parent,source_revision=1,expected_attestation_revision=1,status='retracted',origin_family='manual-review',origin_ref='record://parent',reason='Synthetic retraction',operation_id='picker-parent-retract')
  row=next(x for x in self.page(limit=100)['items'] if x['source_id']==child['source_id'])
  self.assertEqual(row['status'],'verified');self.assertFalse(row['eligible']);self.assertIn('SOURCE_NOT_INDEPENDENT',row['reasons'])
 def test_mapping_scope_revision_and_page_validation(self):
  for changes in (dict(mapping_id='missing'),dict(expected_revision=2),dict(limit=True),dict(limit=101),dict(after='missing'),dict(after=' spaced ')):
   with self.subTest(changes=changes),self.assertRaises(PlatformError):self.page(**changes)
  with request_authority([self.scope],['read']),self.assertRaises(PlatformError):self.page()
  with self.assertRaises(PlatformError):self.api.sources(self.session,self.h.f.f.private,mapping_id=self.h.mapping,expected_revision=1)
