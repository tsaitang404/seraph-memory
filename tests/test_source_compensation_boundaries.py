"""Native multi-author adoptions and complete bounded compensation plans."""
import unittest
from seraph_platform import Session,PlatformError
from seraph_platform.coalescence_candidate_semantics import CoalescenceCandidateSemantics
from seraph_platform.coalescence_adoptions import CoalescenceAdoptions
from seraph_platform.coalescence_adoption_states import CoalescenceAdoptionStates
import test_source_compensation_execution as fixtures
class BoundaryTests(unittest.TestCase):
 def setUp(self):
  self.h=fixtures.ExecutionTests();self.addCleanup(self.h.doCleanups);self.h.setUp();h=self.h;self.store=h.store;self.admin=h.admin;self.scope=h.scope;self.job=h.job;self.api=h.api
 def test_foreign_active_adoption_blocks_without_borrowing_its_author(self):
  other=Session(self.store.provision_principal(self.admin,'Synthetic related adoption author',admin=True));label='foreign-source-descendant';child=self.h.native_descendant(label=label,actor=other);semantic=CoalescenceCandidateSemantics(self.store).preview(other,self.scope,operation_id=label+'-candidate');adoption=CoalescenceAdoptions(self.store).adopt(other,self.scope,candidate_operation_id=label+'-candidate',semantic_digest=semantic['semantic_digest'],reason='Synthetic dependent routing under another author',operation_id='foreign-source-adoption',confirm_adopt=True);p=self.api.preview(self.admin,self.scope,source_review_job_id=self.job);self.assertFalse(p['executable']);self.assertIn('ADOPTION_OWNER_REQUIRED',p['blockers']);self.assertEqual({a['adoption_id'] for a in p['adoptions']},{self.h.h.h.plan['adoption_id'],adoption['id']});before=list(self.store.db.iterdump())
  with self.assertRaises(PlatformError):self.api.apply(self.admin,self.scope,source_review_job_id=self.job,expected_digest=p['preview_digest'],reason='Synthetic blocked cross-author compensation',operation_id='blocked-foreign-compensation',confirm_compensate=True)
  self.assertEqual(before,list(self.store.db.iterdump()))
 def test_foreign_author_can_pause_its_own_adoption_then_compensation_leaves_it_untouched(self):
  other=Session(self.store.provision_principal(self.admin,'Synthetic paused dependent author',admin=True));label='paused-foreign-descendant';self.h.native_descendant(label=label,actor=other);semantic=CoalescenceCandidateSemantics(self.store).preview(other,self.scope,operation_id=label+'-candidate');a=CoalescenceAdoptions(self.store).adopt(other,self.scope,candidate_operation_id=label+'-candidate',semantic_digest=semantic['semantic_digest'],reason='Synthetic dependent foreign adoption',operation_id='paused-foreign-adoption',confirm_adopt=True);state=CoalescenceAdoptionStates(self.store).set(other,self.scope,adoption_id=a['id'],expected_revision=0,state='paused',reason='Synthetic original author pauses before compensation',operation_id='foreign-author-paused',confirm_state=True);before=[tuple(r) for r in self.store.db.execute('SELECT * FROM coalescence_adoption_states WHERE adoption_id=?',(a['id'],))];p=self.api.preview(self.admin,self.scope,source_review_job_id=self.job);self.assertTrue(p['executable']);r=self.api.apply(self.admin,self.scope,source_review_job_id=self.job,expected_digest=p['preview_digest'],reason='Synthetic compensation without foreign-author writes',operation_id='compensate-after-foreign-pause',confirm_compensate=True);self.assertNotIn(a['id'],[v['adoption_id'] for v in r['adoptions_paused']]);self.assertEqual(before,[tuple(v) for v in self.store.db.execute('SELECT * FROM coalescence_adoption_states WHERE adoption_id=?',(a['id'],))]);self.assertEqual(CoalescenceAdoptionStates(self.store).get(other,self.scope,adoption_id=a['id'])['revision'],state['revision'])
 def test_oversized_retained_record_is_rejected_before_payload_read_or_json_decode(self):
  from unittest.mock import patch
  from seraph_platform.source_compensation_execution import record_key,KIND
  from seraph_platform.source_review_adjudication import SourceAdjudication
  with self.store.transaction(read_only=True):decision=SourceAdjudication(self.store)._native(self.admin,self.scope,self.job)
  key=record_key(self.scope,decision);self.store._command(self.admin,self.scope,'accept',key,KIND,{},lambda:{'untrusted':'x'*524289});before=list(self.store.db.iterdump());reads=[]
  def trace(sql):
   if key in sql and sql.lstrip().upper().startswith('SELECT'):reads.append('SELECT input_digest,result_json' in sql)
  self.store.db.set_trace_callback(trace)
  try:
   with patch('seraph_platform.source_compensation_execution.strict_json',side_effect=AssertionError('oversized JSON must not be decoded')),self.assertRaises(PlatformError) as error:self.api.get(self.admin,self.scope,source_review_job_id=self.job)
  finally:self.store.db.set_trace_callback(None)
  self.assertEqual(error.exception.code,'SOURCE_COMPENSATION_LIMIT');self.assertTrue(reads);self.assertFalse(any(reads));self.assertEqual(before,list(self.store.db.iterdump()))
 def test_plan_budget_exhaustion_rolls_back_and_restores_native_query_mode(self):
  from unittest.mock import patch
  p=self.api.preview(self.admin,self.scope,source_review_job_id=self.job);before=list(self.store.db.iterdump())
  with patch('seraph_platform.source_compensation_execution.MAX_PLAN_BYTES',1),self.assertRaises(PlatformError) as error:self.api.apply(self.admin,self.scope,source_review_job_id=self.job,expected_digest=p['preview_digest'],reason='Synthetic complete plan over configured internal budget',operation_id='over-budget-compensation',confirm_compensate=True)
  self.assertEqual(error.exception.code,'SOURCE_COMPENSATION_LIMIT');self.assertEqual(self.store.db.execute('PRAGMA query_only').fetchone()[0],0);self.assertEqual(before,list(self.store.db.iterdump()));self.assertTrue(self.api.apply(self.admin,self.scope,source_review_job_id=self.job,expected_digest=p['preview_digest'],reason='Synthetic exact retry after internal budget restored',operation_id='over-budget-compensation',confirm_compensate=True)['root_withdrawn'])
 def test_corrupted_original_report_never_turns_into_zero_impact_or_partial_compensation(self):
  from seraph_platform.core import encode,digest
  from seraph_platform.models import strict_json
  p=self.api.preview(self.admin,self.scope,source_review_job_id=self.job);row=self.store.db.execute('SELECT result_json FROM jobs WHERE id=?',(self.job,)).fetchone();value=strict_json(row[0]);value['reported_by']=self.admin.principal_id
  with self.store.transaction():self.store.db.execute('UPDATE jobs SET result_json=?,completion_digest=? WHERE id=?',(encode(value),digest(value['observation']),self.job))
  before=list(self.store.db.iterdump())
  with self.assertRaises(PlatformError):self.api.apply(self.admin,self.scope,source_review_job_id=self.job,expected_digest=p['preview_digest'],reason='Synthetic changed reporter cannot authorize compensation',operation_id='corrupt-report-compensation',confirm_compensate=True)
  self.assertEqual(before,list(self.store.db.iterdump()))
