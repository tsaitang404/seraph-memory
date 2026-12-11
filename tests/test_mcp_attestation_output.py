"""Source derivation and stored entity identity do not become independent or transferred proof."""
import unittest
import test_mcp_knowledge_output as fixtures
import test_mcp_record_output as wire
from seraph_platform import PlatformError
from seraph_platform.service import ToolService,Credential
from seraph_platform.trust import EvidenceTrust
from seraph_platform.tool_outputs import validate,metadata

class AttestationOutputTests(unittest.TestCase):
 def setUp(self):
  self.h=fixtures.KnowledgeOutputTests();self.h.setUp();self.addCleanup(self.h.doCleanups);self.f=self.h.f;self.entity=self.h.entity
  self.key,self.source=self.h.fact('Synthetic attested evidence')
  self.f.store.set_grants(self.f.owner,self.f.agent.principal_id,self.f.scope,['read','accept'])
 def source_args(self,**kw):
  value=dict(source_id=self.source,source_revision=1,expected_attestation_revision=0,status='verified',origin_family='Primary-Docs',origin_ref='record://synthetic-primary',reason='Synthetic origin check',operation_id='attestation-output-source');value.update(kw);return value
 def identity_args(self,**kw):
  value=dict(entity_id=self.entity,entity_revision=1,expected_attestation_revision=0,status='verified',namespace='synthetic-output',external_key='host',reason='Synthetic identity check',operation_id='attestation-output-identity');value.update(kw);return value
 def snapshot(self):return list(self.f.store.db.iterdump())
 def test_unverified_reads_are_exact_readonly_in_both_protocols(self):
  before=self.snapshot()
  for protocol in ('2025-11-25','2025-03-26'):
   source=self.h.rpc('source_attestation_get',dict(source_id=self.source),version=protocol)
   identity=self.h.rpc('entity_identity_get',dict(entity_id=self.entity),version=protocol)
   self.assertEqual((source['status'],source['attestation_revision']),('unverified',0));self.assertNotIn('origin_ref',source)
   self.assertEqual((identity['status'],identity['attestation_revision']),('unverified',0));self.assertEqual(identity['keys'],[dict(namespace='synthetic-output',external_key='host')])
  self.assertEqual(self.snapshot(),before)
 def test_read_accept_without_write_can_attest_and_queues_rechecks_not_acceptance(self):
  source=self.h.rpc('source_attest',self.source_args());identity=self.h.rpc('entity_identity_attest',self.identity_args())
  self.assertEqual(source['origin_family'],'primary-docs');self.assertEqual(source['attestation_revision'],1)
  self.assertEqual(identity['attestation_revision'],1);self.assertEqual(identity['status'],'verified')
  self.assertEqual(self.f.store.db.execute('SELECT count(*) FROM acceptances').fetchone()[0],0)
  self.assertEqual(self.f.store.db.execute("SELECT count(*) FROM jobs WHERE kind IN ('promotion.source','promotion.entity')").fetchone()[0],2)
  before=self.snapshot();self.assertEqual(self.h.rpc('source_attest',self.source_args()),source);self.assertEqual(self.h.rpc('entity_identity_attest',self.identity_args()),identity);self.assertEqual(self.snapshot(),before)
 def test_new_content_or_entity_revision_invalidates_current_status_but_not_old_receipt(self):
  source=self.h.rpc('source_attest',self.source_args());identity=self.h.rpc('entity_identity_attest',self.identity_args())
  self.f.store.record_source(self.f.owner,self.f.scope,system='synthetic',external_id='Synthetic attested evidence',content='New source content',expected_revision=1,operation_id='attestation-output-new-source')
  self.f.store.revise_entity(self.f.owner,self.f.scope,self.entity,name='Renamed entity',description='Changed metadata',expected_revision=1,reason='Synthetic update',operation_id='attestation-output-new-entity')
  current=self.h.rpc('source_attestation_get',dict(source_id=self.source));self.assertEqual((current['status'],current['source_revision'],current['current_source_revision']),('stale',1,2))
  current_identity=self.h.rpc('entity_identity_get',dict(entity_id=self.entity));self.assertEqual((current_identity['status'],current_identity['attestation_revision']),('unverified',1))
  before=self.snapshot();self.assertEqual(self.h.rpc('source_attest',self.source_args(),version='2025-03-26'),source);self.assertEqual(self.h.rpc('entity_identity_attest',self.identity_args()),identity);self.assertEqual(self.snapshot(),before)
 def test_explicit_copy_parent_reuses_root_and_provenance_cycle_is_rejected(self):
  self.h.rpc('source_attest',self.source_args())
  child=self.f.store.record_source(self.f.owner,self.f.scope,system='attestation-copy',external_id='copy',content='Copy text',operation_id='attestation-output-child')['source_id']
  result=self.h.rpc('source_attest',self.source_args(source_id=child,parents=[dict(source_id=self.source,source_revision=1)],origin_family='mirror',operation_id='attestation-output-copy'))
  self.assertEqual(result['lineage']['roots'],sorted([self.source,child]));self.assertFalse(result['lineage']['model_derived'])
  self.f.store.create_assertion(self.f.owner,self.f.scope,body=dict(text='Synthetic attested evidence'),source_id=child,source_revision=1,operation_id='attestation-output-copy-evidence')
  self.h.rpc('knowledge_assess',dict(assertion_id=self.key,assertion_revision=1,expected_review_revision=0,status='verified',confidence=.99,
   evidence=[dict(source_id=s,source_revision=1) for s in (self.source,child)],reason='Synthetic origin comparison',operation_id='attestation-output-copy-review'))
  report=self.h.rpc('promotion_check',dict(assertion_id=self.key));self.assertEqual(len(report['eligible_sources']),2)
  self.assertEqual(report['independent_sources'],1);self.assertEqual(report['groups'],[sorted([self.source,child])])
  before=self.snapshot();value=wire.RecordOutputTests.raw(self,'source_attest',self.source_args(expected_attestation_revision=1,parents=[dict(source_id=child,source_revision=1)],operation_id='attestation-output-cycle'))
  self.assertTrue(value['isError']);self.assertEqual(value['content'][0]['text'],'PROVENANCE_CYCLE');self.assertEqual(self.snapshot(),before)
 def rollback(self,name,args,corrupt):
  original,description=self.f.service.tools[name]
  self.f.service.tools[name]=(lambda *a,**kw:corrupt(original(*a,**kw)),description);before=self.snapshot()
  try:
   value=wire.RecordOutputTests.raw(self,name,args);self.assertTrue(value['isError']);self.assertNotIn('structuredContent',value)
   self.assertEqual(value['content'][0]['text'],'OUTPUT_CONTRACT_INVALID');self.assertEqual(self.snapshot(),before)
  finally:self.f.service.tools[name]=(original,description)
  return self.h.rpc(name,args)
 def test_wrong_lineage_receipt_rolls_back_attestation_history_events_and_scope_work(self):
  def corrupt(value):value['lineage']['invalid_ancestor']=True;return value
  value=self.rollback('source_attest',self.source_args(),corrupt);self.assertFalse(value['lineage']['invalid_ancestor'])
  self.assertEqual(value['attestation_revision'],1)
 def test_invented_identity_key_result_rolls_back_attestation_and_promotion_work(self):
  def corrupt(value):
   value['keys']=sorted(value['keys']+[dict(namespace='invented',external_key='not-registered')],key=lambda row:(row['namespace'],row['external_key']));return value
  value=self.rollback('entity_identity_attest',self.identity_args(),corrupt)
  self.assertEqual(value['keys'],[dict(namespace='synthetic-output',external_key='host')])
 def test_verified_model_summary_still_reports_model_derivation(self):
  import test_memory_cache as cache_fixture
  f=cache_fixture.CacheTests();f.setUp();self.addCleanup(f.doCleanups)
  key=f.create()['cache_id'];self.assertEqual(f.compress()['state'],'succeeded')
  cache=f.cache.get(f.agent,f.scope,key)
  credential=Credential('c'*64,f.admin.principal_id,frozenset({f.scope}),f.store.clock()+3600)
  service=ToolService(f.store,[credential]);args=dict(scope_id=f.scope,source_id=cache['source_id'],source_revision=cache['source_revision'],expected_attestation_revision=0,status='verified',origin_family='synthetic-summary',origin_ref='record://synthetic-summary',reason='Origin verified as a derived summary',operation_id='attestation-output-derived')
  value=service.call(credential,'source_attest',args);self.assertEqual(value['status'],'verified');self.assertTrue(value['lineage']['model_derived'])
  validate('source_attestation_get',value,arguments=dict(source_id=cache['source_id']))
 def test_redirect_does_not_transfer_identity_verification_to_target(self):
  from seraph_platform.entity_redirects import EntityRedirects
  self.h.rpc('entity_identity_attest',self.identity_args())
  target=self.f.store.create_entity(self.f.owner,self.f.scope,namespace='attestation-target',external_key='host',type_key='host',name='Target host',operation_id='attestation-output-target')['entity_id']
  with self.f.store.transaction():EntityRedirects(self.f.store)._append_in_transaction(self.f.owner,self.f.scope,source_id=self.entity,target_id=target,state='active',expected_redirect_revision=0,expected_source_revision=1,expected_target_revision=1,reason='Synthetic alias',operation_id='attestation-output-alias')
  resolved=self.h.rpc('entity_resolve',dict(entity_id=self.entity));self.assertEqual(resolved['canonical_id'],target);self.assertFalse(resolved['identity_verification_transferred'])
  self.assertEqual(self.h.rpc('entity_identity_get',dict(entity_id=target))['status'],'unverified')
 def test_bad_attestation_metadata_missing_accept_and_unknown_key_never_commit(self):
  source=self.h.rpc('source_attestation_get',dict(source_id=self.source))
  bad=dict(source,status='verified')
  with self.assertRaises(PlatformError):validate('source_attestation_get',bad)
  before=self.snapshot();self.assertTrue(wire.RecordOutputTests.raw(self,'entity_identity_attest',self.identity_args(external_key='not-registered'))['isError']);self.assertEqual(self.snapshot(),before)
  self.f.store.set_grants(self.f.owner,self.f.agent.principal_id,self.f.scope,['read']);before=self.snapshot()
  self.assertTrue(wire.RecordOutputTests.raw(self,'source_attest',self.source_args())['isError']);self.assertEqual(self.snapshot(),before)
  for name in ('source_attestation_get','entity_identity_get'):self.assertTrue(metadata(name)['annotations']['readOnlyHint'])
  for name in ('source_attest','entity_identity_attest'):self.assertFalse(metadata(name)['annotations']['readOnlyHint'])
