"""Readiness packets explain evidence gates without executing or authorizing acceptance."""
import copy,unittest
import test_mcp_knowledge_output as fixtures
import test_mcp_record_output as wire
from seraph_platform import PlatformError
from seraph_platform.promotion import Promotion
from seraph_platform.review import KnowledgeReview
from seraph_platform.trust import EvidenceTrust
from seraph_platform.tool_outputs import validate,metadata

class PromotionOutputTests(unittest.TestCase):
 def setUp(self):
  self.h=fixtures.KnowledgeOutputTests();self.h.setUp();self.addCleanup(self.h.doCleanups);self.f=self.h.f
  self.key,self.source=self.h.fact('Synthetic promotion readiness')
 def rpc(self,**kw):return self.h.rpc('promotion_check',dict(assertion_id=self.key,**kw))
 def policy(self,enabled=True,minimum=1):
  Promotion(self.f.store).policy_configure(self.f.owner,self.f.scope,values=dict(enabled=enabled,min_confidence=.95,min_independent_sources=minimum,require_structured=False),expected_revision=0,reason='Explicit synthetic policy',operation_id='promotion-output-policy')
 def assess(self,evidence=None):
  KnowledgeReview(self.f.store).assess(self.f.owner,self.f.scope,self.key,assertion_revision=1,expected_review_revision=0,status='verified',confidence=.99,evidence=evidence or [dict(source_id=self.source,source_revision=1)],reason='Synthetic explicit review',operation_id='promotion-output-assess')
 def attest(self,source,family='synthetic-primary'):
  EvidenceTrust(self.f.store).source_attest(self.f.owner,self.f.scope,source,source_revision=1,expected_attestation_revision=0,status='verified',origin_family=family,origin_ref='record://'+source,reason='Synthetic origin review',operation_id='promotion-output-attest-'+source)
 def ready(self,enabled=True):
  self.policy(enabled);self.assess();self.attest(self.source)
 def invalid(self,value,args=None):
  with self.assertRaises(PlatformError) as error:validate('promotion_check',value,arguments=args)
  self.assertEqual(error.exception.code,'OUTPUT_CONTRACT_INVALID')
 def test_unready_packet_keeps_sorted_reasons_and_does_not_write_in_both_protocols(self):
  before=self.f.store.db.total_changes;value=self.rpc()
  self.assertFalse(value['ready']);self.assertIn('REVIEW_REQUIRED',value['reasons']);self.assertIn('STRUCTURE_REQUIRED',value['reasons'])
  self.assertEqual(value['independent_sources'],0);self.assertEqual(value['groups'],[])
  self.assertEqual(self.h.rpc('promotion_check',dict(assertion_id=self.key),version='2025-03-26'),value)
  self.assertEqual(self.f.store.db.total_changes,before);self.assertTrue(metadata('promotion_check')['annotations']['readOnlyHint'])
 def test_ready_check_does_not_process_queued_source_promotion_or_accept(self):
  self.ready();before=self.f.store.db.total_changes;value=self.rpc()
  self.assertTrue(value['ready']);self.assertTrue(value['enabled']);self.assertEqual(value['reasons'],[])
  self.assertEqual(value['independent_sources'],1);self.assertEqual(value['eligible_sources'][0]['source_id'],self.source)
  self.assertEqual(self.f.store.db.execute('SELECT count(*) FROM acceptances').fetchone()[0],0)
  self.assertEqual(self.f.store.db.total_changes,before)
 def test_disabled_policy_and_ready_conditions_remain_separate_flags(self):
  self.ready(enabled=False);value=self.rpc();self.assertTrue(value['ready']);self.assertFalse(value['enabled'])
  self.assertEqual(value['reasons'],[]);self.assertEqual(self.f.store.db.execute('SELECT count(*) FROM acceptances').fetchone()[0],0)
 def test_same_origin_sources_are_grouped_as_one_independent_origin(self):
  extra=self.f.store.record_source(self.f.owner,self.f.scope,system='promotion-output',external_id='extra',content='Different source body',operation_id='promotion-output-extra')
  self.f.store.create_assertion(self.f.owner,self.f.scope,body=dict(text='Synthetic promotion readiness'),source_id=extra['source_id'],source_revision=1,operation_id='promotion-output-evidence')
  self.policy(minimum=2);self.assess([dict(source_id=s,source_revision=1) for s in (self.source,extra['source_id'])]);self.attest(self.source);self.attest(extra['source_id'])
  value=self.rpc();self.assertEqual(len(value['eligible_sources']),2);self.assertEqual(value['groups'],[sorted([self.source,extra['source_id']])])
  self.assertEqual(value['independent_sources'],1);self.assertFalse(value['ready']);self.assertIn('INDEPENDENT_EVIDENCE_REQUIRED',value['reasons'])
 def test_historical_revision_is_not_replaced_by_current_candidate(self):
  self.assess();self.f.store.revise_assertion(self.f.owner,self.f.scope,self.key,body=dict(text='New promotion candidate'),source_id=self.source,source_revision=1,expected_revision=1,reason='Synthetic edit',operation_id='promotion-output-new-candidate')
  old=self.rpc(assertion_revision=1);current=self.rpc()
  self.assertEqual((old['assertion_revision'],old['current_revision']),(1,2));self.assertEqual(old['review_revision'],1)
  self.assertEqual(current['assertion_revision'],2);self.assertIn('REVIEW_REQUIRED',current['reasons'])
 def test_readiness_does_not_override_explicit_manual_retraction(self):
  self.ready();self.f.store.accept(self.f.owner,self.f.scope,self.key,assertion_revision=1,expected_assertion_revision=1,expected_acceptance_revision=0,status='retracted',reason='Explicit synthetic hold',operation_id='promotion-output-retract')
  before=self.f.store.db.total_changes;value=self.rpc();self.assertTrue(value['ready'])
  self.assertEqual(self.f.store.db.execute('SELECT status FROM acceptances WHERE assertion_id=?',(self.key,)).fetchone()[0],'retracted')
  self.assertEqual(self.f.store.db.total_changes,before)
 def test_native_revision_bound_endpoint_review_dependencies_are_retained(self):
  import test_interpretation_decision as fixture
  h=fixture.InterpretationDecisionTests();h.setUp();self.addCleanup(h.doCleanups);h.apply(h.source())
  before=h.store.db.total_changes;value=Promotion(h.store).check(h.f.admin,h.f.scope,h.aid)
  validate('promotion_check',value,arguments=dict(scope_id=h.f.scope,assertion_id=h.aid))
  self.assertEqual(value['endpoint_reviews']['required_revisions'],[2]);self.assertTrue(value['endpoint_reviews']['metadata_only'])
  self.assertEqual(h.store.db.total_changes,before)
 def test_bad_group_counts_readiness_reasons_and_dependency_metadata_fail_closed(self):
  self.ready();value=self.rpc()
  for changes in ({'independent_sources':2},{'ready':False},{'enabled':False},{'assertion_revision':2}):
   bad=copy.deepcopy(value);bad.update(changes);self.invalid(bad)
  bad=copy.deepcopy(value);bad['groups']=[];self.invalid(bad)
  bad=copy.deepcopy(value);bad['endpoint_reviews']['bindings_checked']=1;self.invalid(bad)
  self.invalid(value,dict(assertion_id='wrong'))
 def test_wire_error_and_revoked_read_return_no_partial_report(self):
  original,description=self.f.service.tools['promotion_check']
  self.f.service.tools['promotion_check']=(lambda *a,**kw:dict(original(*a,**kw),ready=True),description)
  try:
   value=wire.RecordOutputTests.raw(self,'promotion_check',dict(assertion_id=self.key));self.assertTrue(value['isError']);self.assertNotIn('structuredContent',value)
   self.assertEqual(value['content'][0]['text'],'OUTPUT_CONTRACT_INVALID')
  finally:self.f.service.tools['promotion_check']=(original,description)
  self.f.store.set_grants(self.f.owner,self.f.agent.principal_id,self.f.scope,[]);before=self.f.store.db.total_changes
  self.assertTrue(wire.RecordOutputTests.raw(self,'promotion_check',dict(assertion_id=self.key))['isError']);self.assertEqual(self.f.store.db.total_changes,before)
