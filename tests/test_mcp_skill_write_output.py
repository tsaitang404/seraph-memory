"""Skill writes atomically commit exact versions without changing task publication semantics."""
import copy,unittest
from dataclasses import replace
from unittest.mock import patch
import test_mcp_knowledge_output as fixtures
import test_mcp_record_output as wire
from seraph_platform.core import digest
from seraph_platform.tool_outputs import metadata,validate
from seraph_platform import PlatformError

class SkillWriteOutputTests(unittest.TestCase):
 def setUp(self):
  self.h=fixtures.KnowledgeOutputTests();self.h.setUp();self.addCleanup(self.h.doCleanups);self.f=self.h.f
 def draft_args(self,**kw):
  args=dict(skill_id='memory.extract',purpose='extract',instructions='  原文🙂\n  Preserve uncertainty.  ',expected_revision=0,reason='Synthetic',operation_id='skill-write-draft');args.update(kw);return args
 def publish_args(self):return dict(skill_id='memory.extract',expected_revision=1,release_version='1.0.0',reason='Synthetic',operation_id='skill-write-publish')
 def restore_args(self):return dict(skill_id='memory.extract',target_revision=0,expected_revision=2,reason='Synthetic restore',operation_id='skill-write-restore')
 def owner(self):return patch.object(self.f.service,'credentials',tuple(replace(c,principal_id=self.f.owner.principal_id) for c in self.f.service.credentials))
 def snapshot(self):return list(self.f.store.db.iterdump())
 def publish(self):
  with self.owner():return self.h.rpc('skill_publish',self.publish_args())
 def test_adjustment_skill_uses_existing_mcp_write_and_read_contracts(self):
  args=self.draft_args(skill_id='team.adjust',purpose='adjust',instructions='Propose changes with cited evidence.',operation_id='mcp-adjust-draft')
  first=self.h.rpc('skill_save_draft',args)
  self.assertEqual(first['manifest']['purpose'],'adjust');self.assertEqual(first['manifest']['input_contract'],'seraph.adjustment-context/3')
  with self.owner():published=self.h.rpc('skill_publish',dict(skill_id='team.adjust',expected_revision=1,release_version='1.0.0',reason='Synthetic adjustment publication',operation_id='mcp-adjust-publish'))
  self.assertEqual(published['revision'],2);self.assertEqual(self.h.rpc('skill_get',dict(skill_id='team.adjust'))['manifest'],published['manifest'])
  before=self.snapshot();legacy=self.h.rpc('skill_save_draft',args,version='2025-03-26')
  self.assertEqual(legacy,first);self.assertEqual(self.snapshot(),before)
 def test_save_normalized_unicode_draft_and_historical_replay(self):
  first=self.h.rpc('skill_save_draft',self.draft_args());self.assertEqual(first['revision'],1);self.assertEqual(first['state'],'draft')
  self.assertEqual(first['manifest']['instructions'],self.draft_args()['instructions'].strip());self.assertIsNone(first['release_version'])
  self.h.rpc('skill_save_draft',self.draft_args(expected_revision=1,operation_id='skill-write-next',instructions='New draft'))
  before=self.snapshot();self.assertEqual(self.h.rpc('skill_save_draft',self.draft_args(),version='2025-03-26'),first);self.assertEqual(self.snapshot(),before)
 def test_publish_requires_admin_and_keeps_builtin_historical_revision(self):
  self.h.rpc('skill_save_draft',self.draft_args());before=self.snapshot()
  self.assertTrue(wire.RecordOutputTests.raw(self,'skill_publish',self.publish_args())['isError']);self.assertEqual(self.snapshot(),before)
  value=self.publish();self.assertEqual((value['revision'],value['head_revision'],value['state']),(2,2,'published'))
  self.assertEqual(self.h.rpc('skill_get',dict(skill_id='memory.extract',skill_revision=0))['state'],'builtin')
  for name in ('skill_save_draft','skill_restore_draft','skill_publish'):
   self.assertFalse(metadata(name)['annotations']['readOnlyHint']);self.assertTrue(metadata(name)['annotations']['idempotentHint'])
 def test_restore_appends_draft_without_replacing_active_publication(self):
  self.h.rpc('skill_save_draft',self.draft_args());published=self.publish();args=self.restore_args()
  restored=self.h.rpc('skill_restore_draft',args);self.assertEqual(restored['revision'],3);self.assertEqual(restored['state'],'draft');self.assertEqual(restored['restored_from_revision'],0)
  active=self.h.rpc('skill_get',dict(skill_id='memory.extract'));self.assertEqual(active['revision'],2);self.assertEqual(active['manifest'],published['manifest']);self.assertEqual(active['head_revision'],3)
  before=self.snapshot();self.assertEqual(self.h.rpc('skill_restore_draft',args),restored);self.assertEqual(self.snapshot(),before)
 def rollback(self,name,args,corrupt):
  original,description=self.f.service.tools[name]
  def broken(*a,**kw):return corrupt(original(*a,**kw))
  self.f.service.tools[name]=(broken,description);before=self.snapshot()
  try:
   result=wire.RecordOutputTests.raw(self,name,args);self.assertTrue(result['isError']);self.assertNotIn('structuredContent',result)
   self.assertEqual(result['content'][0]['text'],'OUTPUT_CONTRACT_INVALID');self.assertEqual(self.snapshot(),before)
  finally:self.f.service.tools[name]=(original,description)
  return self.h.rpc(name,args)
 def test_invalid_draft_result_rolls_back_history_receipt_and_outbox(self):
  result=self.rollback('skill_save_draft',self.draft_args(),lambda value:dict(value,revision=True));self.assertEqual(result['revision'],1)
 def test_publish_receipt_guard_rolls_back_legacy_cache_pinning_too(self):
  with patch('seraph_platform.processing.CacheProcessing.ensure',return_value=None):
   key=self.h.rpc('memory_cache_create',dict(name='memory/OLD.md',content='Synthetic old working cache',auto_compress=False,operation_id='skill-write-old-cache'))['cache_id']
  self.h.rpc('skill_save_draft',self.draft_args())
  def corrupt(value):
   value['manifest']['instructions']='Typed but not the actual publication';value['content_digest']=digest(value['manifest']);return value
  with self.owner():result=self.rollback('skill_publish',self.publish_args(),corrupt)
  self.assertEqual(result['revision'],2)
  binding=self.h.rpc('cache_processing_get',dict(cache_id=key));self.assertTrue(binding['fixed']);self.assertEqual(binding['skills']['extract']['revision'],0)
 def test_restore_failure_rolls_back_nested_draft_command_and_retries_once(self):
  self.h.rpc('skill_save_draft',self.draft_args());self.publish()
  result=self.rollback('skill_restore_draft',self.restore_args(),lambda value:dict(value,restored_from_revision=1));self.assertEqual(result['revision'],3)
  self.assertEqual(self.f.store.db.execute("SELECT count(*) FROM skill_revisions WHERE skill_id='memory.extract'").fetchone()[0],3)
 def test_exact_version_state_and_content_checks_reject_invalid_packets(self):
  args=self.draft_args();value=self.h.rpc('skill_save_draft',args)
  for changes in ({'state':'builtin'},{'head_revision':2},{'skill_id':'other.extract'}):
   bad=copy.deepcopy(value);bad.update(changes)
   with self.assertRaises(PlatformError) as error:validate('skill_save_draft',bad,arguments=args)
   self.assertEqual(error.exception.code,'OUTPUT_CONTRACT_INVALID')
  bad=copy.deepcopy(value);bad['manifest']['instructions']='Different';bad['content_digest']=digest(bad['manifest'])
  with self.assertRaises(PlatformError):validate('skill_save_draft',bad,arguments=args)
 def test_stale_and_missing_write_preserve_all_state(self):
  self.h.rpc('skill_save_draft',self.draft_args());before=self.snapshot()
  self.assertTrue(wire.RecordOutputTests.raw(self,'skill_save_draft',self.draft_args(operation_id='skill-write-stale'))['isError']);self.assertEqual(self.snapshot(),before)
  self.f.store.set_grants(self.f.owner,self.f.agent.principal_id,self.f.scope,['read']);before=self.snapshot()
  self.assertTrue(wire.RecordOutputTests.raw(self,'skill_save_draft',self.draft_args(expected_revision=1,operation_id='skill-write-denied'))['isError']);self.assertEqual(self.snapshot(),before)

 def test_old_adjustment_contract_reads_and_exact_retries_survive_context_upgrade(self):
  from seraph_platform.skills import CONTRACTS
  args=self.draft_args(skill_id='legacy.adjust',purpose='adjust',instructions='Historical context guidance',operation_id='wire-old-adjust-draft')
  publish=dict(skill_id='legacy.adjust',expected_revision=1,release_version='1.0.0',reason='Old contract publication',operation_id='wire-old-adjust-publish')
  with patch.dict(CONTRACTS,adjust=('seraph.adjustment-context/1','seraph.adjustment-proposal/1')):
   draft=self.h.rpc('skill_save_draft',args)
   with self.owner():published=self.h.rpc('skill_publish',publish)
  before=self.snapshot();self.assertEqual(self.h.rpc('skill_get',dict(skill_id='legacy.adjust'))['manifest'],published['manifest']);self.assertEqual(self.h.rpc('skill_save_draft',args),draft)
  with self.owner():self.assertEqual(self.h.rpc('skill_publish',publish),published)
  self.assertEqual(self.snapshot(),before)
