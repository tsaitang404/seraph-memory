"""Reverse membership is complete and read-only before any evidence coalescence."""
import unittest
from unittest.mock import patch
from types import SimpleNamespace
from seraph_platform import PlatformError
import test_assertion_identity_links as fixtures

class AssertionIdentityComponentTests(unittest.TestCase):
 def setUp(self):
  self.f=fixtures.AssertionIdentityLinkTests();self.f.setUp();self.addCleanup(self.f.doCleanups)
 def component(self,aid=None):
  f=self.f
  return f.api.component(f.f.agent,f.f.scope,assertion_id=aid or f.a)
 def test_singleton_and_linked_component_preserve_database(self):
  f=self.f;before=f.snapshot();single=self.component();self.assertEqual(len(single['members']),1);self.assertEqual(before,f.snapshot())
  f.link();before=f.snapshot();value=self.component();self.assertEqual(value,self.component(f.b));self.assertEqual({v['assertion_id'] for v in value['members']},{f.a,f.b});self.assertEqual(value['canonical_id'],f.b);self.assertFalse(value['coalescence_complete']);self.assertEqual(before,f.snapshot())
 def test_released_link_is_not_an_active_member(self):
  f=self.f;f.link();f.link(target_id=None,state='released',expected_link_revision=1,expected_target_revision=None,identity_digest=None,operation_id='release-component')
  self.assertEqual([v['assertion_id'] for v in self.component(f.b)['members']],[f.b]);self.assertEqual(self.component()['canonical_id'],f.a)
 def test_stale_inbound_link_prevents_partial_component_from_root(self):
  f=self.f;f.link();record=f.store.get_assertion(f.f.admin,f.f.scope,f.a)
  f.store.revise_assertion(f.f.admin,f.f.scope,f.a,body=dict(record['body'],object_value={'type':'string','value':'later'}),source_id=f.h.proof['source_id'],source_revision=1,expected_revision=1,reason='Synthetic changed inbound member',operation_id='changed-component')
  before=f.snapshot()
  with self.assertRaises(PlatformError) as caught:self.component(f.b)
  self.assertEqual(caught.exception.code,'ASSERTION_IDENTITY_STALE');self.assertEqual(before,f.snapshot())
 def test_checkpoint_changes_for_knowledge_revision(self):
  f=self.f;before=self.component();record=f.store.get_assertion(f.f.admin,f.f.scope,f.a)
  f.store.revise_assertion(f.f.admin,f.f.scope,f.a,body=dict(record['body'],object_value={'type':'string','value':'distinct-later'}),source_id=f.h.proof['source_id'],source_revision=1,expected_revision=1,reason='Synthetic explanation',operation_id='component-revision')
  after=self.component();self.assertNotEqual(before['knowledge_snapshot_digest'],after['knowledge_snapshot_digest']);self.assertNotEqual(before['input_digest'],after['input_digest'])
 def test_read_scope_exact_id_and_snapshot_context_enforced(self):
  f=self.f
  with self.assertRaises(PlatformError):self.component(' '+f.a)
  with f.store.transaction(),self.assertRaises(PlatformError):self.component()
  from seraph_platform.core import request_authority
  with request_authority([f.f.scope],[]),self.assertRaises(PlatformError):self.component()
 def test_reverse_edge_budget_fails_before_partial_result(self):
  f=self.f;db=f.store.db
  class Wrapper:
   def __getattr__(self,name):return getattr(db,name)
   def execute(self,sql,*args,**kwargs):
    if sql.startswith('SELECT r.source_id,r.scope_id FROM assertion_identity_link_heads'):return SimpleNamespace(fetchall=lambda:[{}]*1001)
    return db.execute(sql,*args,**kwargs)
  f.store.db=Wrapper()
  try:
   with self.assertRaises(PlatformError) as caught:self.component()
   self.assertEqual(caught.exception.code,'ASSERTION_IDENTITY_LIMIT')
  finally:f.store.db=db

 def test_multihop_component_from_every_member_is_identical(self):
  f=self.f
  # Existing chain fixture creates a third exact structured identity and two
  # native links; its final expected hop-limit refusal does not change storage.
  f.test_chain_and_hop_budget_never_return_a_partial_identity();f.api.MAX_HOPS=32
  value=self.component();self.assertEqual(len(value['members']),3)
  for member in value['members']:self.assertEqual(value,self.component(member['assertion_id']))
