"""Real native correction keeps private fixed context but refreshes identity warnings."""
import json,unittest
from unittest.mock import patch
from seraph_platform import PlatformError,JobQueue
from seraph_platform.context_pins import ContextPins
from seraph_platform.context import MemoryContext
from seraph_platform.resident_summary import ResidentSummary
from seraph_platform.resident_policy import ResidentPolicy
from seraph_platform.models import ModelConfiguration
from seraph_platform.fixed_context_retention import CONTEXT_TABLES,fixed_context_contract
from test_model_transport import configuration
import test_entity_merge_core as fixtures

class LocalDraft:
 def __init__(self):self.calls=0
 def language(self,values,*,instructions,content):
  self.calls+=1;request=json.loads(content);segment=request['segments'][0]
  return json.dumps({'schema':'seraph.compression/1','items':[{'text':'original claim','evidence':[{'segment_id':segment['id'],'quote':'original claim'}]}]})

class FixedContextRetentionTests(unittest.TestCase):
 def setUp(self):
  h=self.h=fixtures.CoreMergeTests();h.setUp();self.addCleanup(h.doCleanups)
  f=self.f=h.f;f.store.set_grants(f.admin,f.agent.principal_id,f.scope,['read','write','work'])
  self.pins=ContextPins(f.store);self.ref=dict(assertion_id=h.claim['assertion_id'],assertion_revision=1,acceptance_revision=1)
  self.pins.set(f.agent,f.scope,references=[self.ref],expected_revision=0,reason='Synthetic private fixed selection',operation_id='fixed-pin')
  ModelConfiguration(f.store).configure(f.admin,f.scope,values=configuration(),expected_revision=0,reason='Synthetic model metadata',operation_id='fixed-model')
  ResidentPolicy(f.store).configure(f.agent,f.scope,values={'enabled':False,'min_interval_seconds':300},expected_revision=0,reason='Synthetic private policy',operation_id='fixed-policy')
  self.model=LocalDraft();self.summary=ResidentSummary(f.store,transport=self.model)
  self.enqueue('fixed-summary');self.assertEqual(self.summary.run_one(f.agent,f.scope)['state'],'succeeded')
  h.plan=h.preview()
 def enqueue(self,operation):return self.summary.enqueue(self.f.agent,self.f.scope,expected_pin_revision=1,expected_model_revision=1,operation_id=operation,target_chars=64)
 def snapshot(self):return {table:[tuple(r) for r in self.f.store.db.execute('SELECT * FROM '+table+' ORDER BY rowid')] for table in sorted(CONTEXT_TABLES)}
 def undo(self):return self.h.api._compensate_local(self.f.admin,self.f.scope,original_operation_id='core-merge',reason='Synthetic fixed-context compensation',operation_id='fixed-undo')
 def test_merge_retains_history_and_live_read_marks_pins_and_summary_for_verification(self):
  f=self.f;before=self.snapshot();draft=self.summary.get(f.agent,f.scope);calls=self.model.calls
  self.assertEqual(draft['state'],'ready');self.assertFalse(draft['independent_evidence'])
  with patch.object(ContextPins,'get',side_effect=AssertionError('Mutation must not read private pins')),patch.object(ResidentSummary,'get',side_effect=AssertionError('Mutation must not read private draft')):
   self.assertTrue(self.h.preview()['scope_reference_contract']['supported']);self.h.apply()
  self.assertEqual(self.snapshot(),before)
  selected=self.pins.resolve(f.agent,f.scope)['items'][0]
  self.assertTrue(selected['requires_identity_review']);self.assertEqual(selected['entity_resolution']['endpoints']['subject_id']['canonical_id'],self.h.ids[1])
  current=self.summary.get(f.agent,f.scope);self.assertEqual(current['content'],draft['content']);self.assertEqual(current['report'],draft['report'])
  self.assertTrue(current['needs_verification']);self.assertEqual(current['identity_reviews'][0]['knowledge_reference'],self.ref);self.assertFalse(current['independent_evidence'])
  context=MemoryContext(f.store).build(f.agent,f.scope,task='nonmatching-fixed-query',include_resident_summary=True)
  item=next(x for x in context['items'] if x['section']=='resident_summary');self.assertTrue(item['requires_identity_review']);self.assertTrue(item['needs_verification'])
  self.undo();self.assertEqual(self.snapshot(),before);self.assertEqual(self.model.calls,calls)
 def test_later_pin_and_policy_changes_are_not_rolled_back_by_compensation(self):
  f=self.f;self.h.apply()
  self.pins.set(f.agent,f.scope,references=[],expected_revision=1,reason='Synthetic later unpin',operation_id='fixed-later-pin')
  ResidentPolicy(f.store).configure(f.agent,f.scope,values={'enabled':True,'min_interval_seconds':600},expected_revision=1,reason='Synthetic later policy',operation_id='fixed-later-policy')
  after=self.snapshot();self.undo();self.assertEqual(self.snapshot(),after);self.assertEqual(self.pins.get(f.agent,f.scope)['references'],[])
  current=self.summary.get(f.agent,f.scope);self.assertEqual(current['state'],'stale');self.assertIsNone(current['content']);self.assertEqual(self.model.calls,1)
 def test_later_completed_draft_is_kept_instead_of_restoring_the_old_summary_head(self):
  f=self.f;self.h.apply();job=self.enqueue('fixed-later-draft')
  self.assertEqual(self.summary.run_one(f.agent,f.scope)['state'],'succeeded')
  current=self.summary.get(f.agent,f.scope);self.assertEqual(current['job_id'],job['job_id']);self.assertTrue(current['requires_identity_review'])
  after=self.snapshot();self.undo();self.assertEqual(self.snapshot(),after)
  restored=self.summary.get(f.agent,f.scope);self.assertEqual(restored['job_id'],job['job_id']);self.assertEqual(restored['origin'],'model_candidate')
  self.assertFalse(restored['independent_evidence']);self.assertEqual(self.model.calls,2)
 def test_preview_never_reads_or_reveals_other_callers_private_context(self):
  f=self.f;value=self.h.preview();encoded=json.dumps(value)
  self.assertNotIn('original claim',encoded);self.assertNotIn(f.agent.principal_id,encoded)
  gate=value['scope_reference_contract']['fixed_context_reference_contract'];self.assertFalse(gate['private_selection_read']);self.assertFalse(gate['summary_text_read'])
  self.assertEqual(self.summary.get(f.admin,f.scope)['state'],'missing');self.assertEqual(self.pins.get(f.admin,f.scope)['references'],[])
 def test_pending_summary_request_remains_a_scope_blocker(self):
  f=self.f;job=self.enqueue('fixed-pending-summary');before=self.snapshot()
  self.assertFalse(self.h.preview()['scope_reference_contract']['supported'])
  with self.assertRaises(PlatformError) as error:self.h.apply()
  self.assertEqual(error.exception.code,'MERGE_SCOPE_UNSUPPORTED');self.assertEqual(self.snapshot(),before)
  JobQueue(f.store).cancel(f.agent,f.scope,job['job_id']);self.h.plan=self.h.preview();self.h.apply();self.assertEqual(self.snapshot(),before)
  self.assertEqual(self.model.calls,1)
 def test_new_reference_columns_are_not_silently_admitted(self):
  f=self.f;f.store.db.execute('ALTER TABLE context_pin_revisions ADD COLUMN unreviewed_entity_id TEXT')
  gate=self.h.preview()['scope_reference_contract'];self.assertFalse(gate['supported']);self.assertIn('FIXED_CONTEXT_REFERENCE_REVIEW_REQUIRED',gate['reason_codes'])
  with self.assertRaises(PlatformError):self.h.apply()
 def test_contract_requires_snapshot_and_public_execution_stays_unavailable(self):
  with self.assertRaises(PlatformError):fixed_context_contract(self.f.store)
  self.assertFalse(self.h.preview()['execution_available'])
