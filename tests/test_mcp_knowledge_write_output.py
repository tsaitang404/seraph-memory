"""Corrections and explicit guarded promotion commit local effects only after receipt validation."""
import unittest
from unittest.mock import patch
import test_mcp_knowledge_output as fixtures
import test_mcp_promotion_output as promotion_fixtures
import test_mcp_record_output as wire
from seraph_platform.service import ToolService,Credential
from seraph_platform import PlatformError
from seraph_platform.trust import EvidenceTrust

class KnowledgeEditOutputTests(unittest.TestCase):
 def setUp(self):
  self.h=fixtures.KnowledgeOutputTests();self.h.setUp();self.addCleanup(self.h.doCleanups);self.f=self.h.f
  self.key,self.source=self.h.fact('Original corrected knowledge')
 def args(self,**kw):
  args=dict(assertion_id=self.key,body=dict(text='修正后的知识🙂'),evidence_text='用户明确修正证据\n  保留原文',expected_assertion_revision=1,expected_acceptance_revision=0,layer='L2',reason='Synthetic correction',operation_id='knowledge-output-edit');args.update(kw);return args
 def accept(self):self.f.store.accept(self.f.owner,self.f.scope,self.key,assertion_revision=1,expected_assertion_revision=1,expected_acceptance_revision=0,reason='Synthetic acceptance',operation_id='knowledge-output-accept')
 def snapshot(self):return list(self.f.store.db.iterdump())
 def test_l2_correction_keeps_accepted_old_version_and_replays_without_new_evidence(self):
  self.accept();args=self.args();value=self.h.rpc('knowledge_edit',args);self.assertEqual(value,dict(assertion_id=self.key,revision=2,layer='L2'))
  accepted=self.h.rpc('accepted_get',dict(assertion_id=self.key));self.assertEqual((accepted['revision'],accepted['current_revision']),(1,2))
  current=self.h.rpc('assertion_get',dict(assertion_id=self.key));source=self.h.rpc('source_get',dict(source_id=current['source_id'],source_revision=current['source_revision']))
  self.assertEqual(source['content'],args['evidence_text'].strip())
  before=self.snapshot();self.assertEqual(self.h.rpc('knowledge_edit',args,version='2025-03-26'),value);self.assertEqual(self.snapshot(),before)
 def test_l3_correction_updates_same_identity_acceptance_and_preserves_old_body(self):
  self.accept();self.f.store.set_grants(self.f.owner,self.f.agent.principal_id,self.f.scope,['read','write','accept'])
  with patch('seraph_platform.models.ModelTransport.language',side_effect=AssertionError('No model during correction')):
   value=self.h.rpc('knowledge_edit',self.args(layer='L3',expected_acceptance_revision=1))
  self.assertEqual(value['layer'],'L3');accepted=self.h.rpc('accepted_get',dict(assertion_id=self.key));self.assertEqual((accepted['revision'],accepted['acceptance_revision']),(2,2))
  self.assertEqual(self.h.rpc('assertion_get',dict(assertion_id=self.key,assertion_revision=1))['body']['text'],'Original corrected knowledge')
 def rollback(self,args):
  original,description=self.f.service.tools['knowledge_edit']
  self.f.service.tools['knowledge_edit']=(lambda *a,**kw:dict(original(*a,**kw),assertion_id='typed-wrong-identity'),description);before=self.snapshot()
  try:
   value=wire.RecordOutputTests.raw(self,'knowledge_edit',args);self.assertTrue(value['isError']);self.assertNotIn('structuredContent',value)
   self.assertEqual(value['content'][0]['text'],'OUTPUT_CONTRACT_INVALID');self.assertEqual(self.snapshot(),before)
  finally:self.f.service.tools['knowledge_edit']=(original,description)
  return self.h.rpc('knowledge_edit',args)
 def test_bad_l2_result_rolls_back_correction_source_revision_receipt_and_events(self):
  self.assertEqual(self.rollback(self.args())['revision'],2)
  self.assertEqual(self.f.store.db.execute("SELECT count(*) FROM sources WHERE system='user.correction/1'").fetchone()[0],1)
 def test_bad_l3_result_also_rolls_back_acceptance_and_nested_operations(self):
  self.accept();self.f.store.set_grants(self.f.owner,self.f.agent.principal_id,self.f.scope,['read','write','accept'])
  self.assertEqual(self.rollback(self.args(layer='L3',expected_acceptance_revision=1))['revision'],2)
  self.assertEqual(self.f.store.db.execute('SELECT revision FROM acceptances WHERE assertion_id=?',(self.key,)).fetchone()[0],2)
 def test_l3_cannot_bypass_accept_grant_or_overwrite_newer_l2_candidate(self):
  self.accept();before=self.snapshot();self.assertTrue(wire.RecordOutputTests.raw(self,'knowledge_edit',self.args(layer='L3',expected_acceptance_revision=1))['isError']);self.assertEqual(self.snapshot(),before)
  self.h.rpc('knowledge_edit',self.args());self.f.store.set_grants(self.f.owner,self.f.agent.principal_id,self.f.scope,['read','write','accept']);before=self.snapshot()
  self.assertTrue(wire.RecordOutputTests.raw(self,'knowledge_edit',self.args(layer='L3',expected_assertion_revision=2,expected_acceptance_revision=1,operation_id='knowledge-output-stale-l3'))['isError']);self.assertEqual(self.snapshot(),before)
 def test_migration_hold_never_becomes_fresh_correction_evidence(self):
  before=self.snapshot()
  with patch('seraph_platform.knowledge_views.source_held',return_value=True):
   value=wire.RecordOutputTests.raw(self,'knowledge_edit',self.args());self.assertTrue(value['isError']);self.assertEqual(value['content'][0]['text'],'MIGRATION_REVIEW_REQUIRED')
  self.assertEqual(self.snapshot(),before)

class KnowledgePromotionOutputTests(unittest.TestCase):
 def setUp(self):
  self.h=promotion_fixtures.PromotionOutputTests();self.h.setUp();self.addCleanup(self.h.doCleanups);self.f=self.h.f;self.key=self.h.key
 def args(self,**kw):
  value=dict(assertion_id=self.key,expected_assertion_revision=1,expected_acceptance_revision=0,operation_id='knowledge-output-promote');value.update(kw);return value
 def authorize(self):self.f.store.set_grants(self.f.owner,self.f.agent.principal_id,self.f.scope,['read','accept'])
 def rpc(self,args=None,**kw):return self.h.h.rpc('knowledge_promote',args or self.args(),**kw)
 def snapshot(self):return list(self.f.store.db.iterdump())
 def test_unmet_conditions_return_blocked_without_accepting(self):
  self.authorize();value=self.rpc();self.assertEqual(value['action'],'blocked');self.assertFalse(value['report']['ready'])
  self.assertNotIn('acceptance',value);self.assertEqual(self.f.store.db.execute('SELECT count(*) FROM acceptances').fetchone()[0],0)
 def test_disabled_policy_keeps_ready_and_execution_separate(self):
  self.h.ready(enabled=False);self.authorize();value=self.rpc();self.assertEqual(value['action'],'disabled');self.assertTrue(value['report']['ready'])
  self.assertEqual(value['verification'],dict(state='not_requested',reason='PROMOTION_DISABLED'))
 def test_manual_retraction_hold_is_preserved(self):
  self.h.ready();self.f.store.accept(self.f.owner,self.f.scope,self.key,assertion_revision=1,expected_assertion_revision=1,expected_acceptance_revision=0,status='retracted',reason='Explicit synthetic hold',operation_id='knowledge-output-hold')
  self.authorize();value=self.rpc(self.args(expected_acceptance_revision=1));self.assertEqual(value['action'],'manual_hold');self.assertNotIn('acceptance',value)
  self.assertEqual(self.f.store.db.execute('SELECT status FROM acceptances WHERE assertion_id=?',(self.key,)).fetchone()[0],'retracted')
 def test_read_accept_without_write_can_promote_then_report_unchanged(self):
  self.h.ready();self.authorize();value=self.rpc();self.assertEqual(value['action'],'accepted');self.assertEqual(value['acceptance']['acceptance_revision'],1)
  again=self.rpc(self.args(expected_acceptance_revision=1,operation_id='knowledge-output-unchanged'));self.assertEqual(again['action'],'unchanged');self.assertNotIn('acceptance',again)
  before=self.snapshot();self.assertEqual(self.rpc(version='2025-03-26'),value);self.assertEqual(self.snapshot(),before)
 def test_typed_wrong_policy_receipt_rolls_back_actual_l3_and_retries(self):
  self.h.ready();self.authorize();original,description=self.f.service.tools['knowledge_promote']
  def broken(*a,**kw):
   value=original(*a,**kw);value['report']['policy_revision']+=1;return value
  self.f.service.tools['knowledge_promote']=(broken,description);before=self.snapshot()
  try:
   value=wire.RecordOutputTests.raw(self,'knowledge_promote',self.args());self.assertTrue(value['isError']);self.assertNotIn('structuredContent',value)
   self.assertEqual(value['content'][0]['text'],'OUTPUT_CONTRACT_INVALID');self.assertEqual(self.snapshot(),before)
  finally:self.f.service.tools['knowledge_promote']=(original,description)
  self.assertEqual(self.rpc()['action'],'accepted');self.assertEqual(self.f.store.db.execute('SELECT count(*) FROM promotion_records').fetchone()[0],1)
 def test_managed_knowledge_can_be_disputed_and_old_receipt_is_historical(self):
  self.h.ready();self.authorize();old=self.rpc()
  EvidenceTrust(self.f.store).source_attest(self.f.owner,self.f.scope,self.h.source,source_revision=1,expected_attestation_revision=1,status='retracted',origin_family='synthetic-primary',origin_ref='record://'+self.h.source,reason='Synthetic source withdrawn',operation_id='knowledge-output-revoke-source')
  value=self.rpc(self.args(expected_acceptance_revision=1,operation_id='knowledge-output-dispute'));self.assertEqual(value['action'],'disputed');self.assertEqual(value['acceptance']['accepted_revision'],1)
  before=self.snapshot();self.assertEqual(self.rpc(),old);self.assertEqual(self.snapshot(),before)
  self.assertEqual(self.f.store.db.execute('SELECT status FROM acceptances WHERE assertion_id=?',(self.key,)).fetchone()[0],'disputed')
 def test_native_endpoint_hold_and_recheck_effects_share_the_commit_guard(self):
  import test_endpoint_review_lifecycle as fixture
  h=fixture.EndpointReviewLifecycleTests();h.setUp();self.addCleanup(h.doCleanups);h.automated();h.h.revoke()
  row=h.store.db.execute('SELECT revision FROM acceptances WHERE assertion_id=?',(h.aid,)).fetchone()
  args=dict(scope_id=h.f.scope,assertion_id=h.aid,expected_assertion_revision=2,expected_acceptance_revision=row[0] if row else 0,operation_id='knowledge-output-endpoint-recheck')
  credential=Credential('b'*64,h.f.admin.principal_id,frozenset({h.f.scope}),h.store.clock()+3600)
  service=ToolService(h.store,[credential]);original,description=service.tools['knowledge_promote']
  def broken(*a,**kw):
   value=original(*a,**kw);value['endpoint_revalidation']['items'][0]['fenced_jobs']+=1;return value
  service.tools['knowledge_promote']=(broken,description);before=list(h.store.db.iterdump())
  try:
   with self.assertRaises(PlatformError) as error:service.call(credential,'knowledge_promote',args)
   self.assertEqual(error.exception.code,'OUTPUT_CONTRACT_INVALID');self.assertEqual(list(h.store.db.iterdump()),before)
  finally:service.tools['knowledge_promote']=(original,description)
  value=service.call(credential,'knowledge_promote',args);self.assertTrue(value['endpoint_revalidation']['original_reviews_retained'])
  self.assertFalse(value['endpoint_revalidation']['manual_assessments_changed']);self.assertEqual(value['endpoint_revalidation']['items'][0]['reason'],'CURRENT_VERIFY')
