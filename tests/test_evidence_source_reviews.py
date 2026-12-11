"""Agent source observations remain separate from evidence, trust and confidence."""
import unittest
from unittest.mock import patch
from seraph_platform import PlatformError
from seraph_platform.core import request_authority
from seraph_platform.evidence_source_reviews import EvidenceSourceReviews,KIND
from seraph_platform.evidence_append_policy import EvidenceAppendPolicy,DEFAULTS
from seraph_platform.coalescence_extension_tasks import ExtensionAssessmentTasks
from seraph_platform.queue import JobQueue
from seraph_platform.tool_outputs import validate
import test_evidence_review_inbox as fixtures
class SourceReviewTests(unittest.TestCase):
 def setUp(self):
  self.h=fixtures.InboxTests();self.addCleanup(self.h.doCleanups);self.h.setUp();self.store=self.h.store;self.admin=self.h.admin;self.agent=self.h.agent;self.scope=self.h.scope;self.key=self.h.key;outer=self.h.h.h;native=outer.response;outer.response=lambda c:native(c)|dict(verdict='contradicts',reason='Synthetic contradictory source observation');job=self.h.get()['assessment']['job_id'];ExtensionAssessmentTasks(self.store,transport=outer.transport).run_one(self.admin,self.scope,job_id=job);self.policy=EvidenceAppendPolicy(self.store);self.policy.configure(self.admin,self.scope,values=DEFAULTS|dict(enabled=True),expected_revision=0,reason='Synthetic enable source review',operation_id='source-agent-policy');self.api=EvidenceSourceReviews(self.store)
 def request(self):return self.api.enqueue(self.admin,self.scope,extension_id=self.key)
 def claim(self):return self.api.claim(self.agent,self.scope,job_id=self.request()['job_id'])
 def report(self,lease,**changes):return self.api.report(self.agent,self.scope,job_id=lease['job_id'],fencing_token=lease['fencing_token'],**(dict(verdict='insufficient',quotes=[],reason='Synthetic source needs independent verification')|changes))
 def business(self):return {t:[tuple(r) for r in self.store.db.execute('SELECT * FROM '+t)] for t in ('assertions','assertion_revisions','assertion_evidence','evidence_contributions','review_heads','review_revisions','acceptances','coalescence_adoptions','coalescence_adoption_states')}
 def test_exact_shared_task_claim_context_and_report_do_not_modify_knowledge(self):
  before=self.business();first=self.request();self.assertTrue(first['created']);self.assertFalse(self.request()['created']);lease=self.claim();context=self.api.context(self.agent,self.scope,job_id=lease['job_id']);validate('evidence_source_review_context',context,arguments=dict(job_id=lease['job_id']));self.assertFalse(context['pending_source_accepted']);self.assertEqual(context['source']['source_id'],self.h.h.source);self.assertEqual(context['prior_observation']['verdict'],'contradicts');calls=len(self.h.h.h.calls)
  value=self.report(lease);validate('evidence_source_review_report',value,arguments=dict(job_id=lease['job_id']));self.assertEqual(value['observation']['verdict'],'insufficient');self.assertEqual(self.business(),before);self.assertEqual(len(self.h.h.h.calls),calls);self.assertEqual(self.h.get()['assessment']['observation']['verdict'],'contradicts');snapshot=list(self.store.db.iterdump());self.assertEqual(value,self.report(lease));self.assertEqual(snapshot,list(self.store.db.iterdump()))
 def test_source_quote_required_and_invented_or_credential_content_rolls_back(self):
  lease=self.claim();before=list(self.store.db.iterdump())
  for changes in [dict(verdict='supports'),dict(verdict='contradicts',quotes=['invented quote']),dict(reason='password=synthetic-private')]:
   with self.assertRaises(PlatformError):self.report(lease,**changes)
   self.assertEqual(before,list(self.store.db.iterdump()))
  value=self.report(lease,verdict='supports',quotes=['The host state is ready.']);self.assertEqual(value['observation']['verdict'],'supports');self.assertFalse(value['evidence_approved']);self.assertEqual(self.h.get()['assessment']['observation']['verdict'],'contradicts')
 def test_policy_disable_supersedes_live_report_without_retaining_quote(self):
  lease=self.claim();self.policy.configure(self.admin,self.scope,values=DEFAULTS,expected_revision=1,reason='Synthetic disable source review',operation_id='source-agent-disabled');value=self.report(lease);self.assertEqual(value['state'],'superseded');self.assertIsNone(value['observation']);self.assertFalse(value['stored_result_present'])
  with self.assertRaises(PlatformError):self.api.context(self.agent,self.scope,job_id=lease['job_id'])
 def test_stopped_source_hides_saved_observation_and_generic_history_cannot_leak(self):
  from seraph_platform.forgetting_requests import ForgettingRequests
  from seraph_platform.forgetting_stop import ForgettingStop
  lease=self.claim();self.report(lease,verdict='supports',quotes=['The host state is ready.']);requests=ForgettingRequests(self.store);review=requests.plans.preview(self.admin,self.scope,source_id=self.h.h.source);r=requests.record(self.admin,self.scope,review=review,reason='Synthetic stop',operation_id='agent-source-stop-request',confirm_record_only=True);ForgettingStop(requests).apply(self.admin,self.scope,request_id=r['receipt']['request_id'],expected_revision=1,review=review,reason='Synthetic stop source',operation_id='agent-source-stop',confirm_local_stop=True);value=self.api.get(self.agent,self.scope,job_id=lease['job_id']);self.assertFalse(value['inputs_current']);self.assertIsNone(value['observation']);self.assertTrue(value['stored_result_present']);self.assertIsNone(self.report(lease,verdict='supports',quotes=['The host state is ready.'])['observation'])
  with self.assertRaises(PlatformError):JobQueue(self.store).get(self.agent,self.scope,lease['job_id'])
  with self.assertRaises(PlatformError):JobQueue(self.store).cancel(self.admin,self.scope,lease['job_id'])
 def test_read_only_cannot_claim_or_request_and_wrong_scope_is_rejected(self):
  before=list(self.store.db.iterdump())
  with request_authority([self.scope],['read']),self.assertRaises(PlatformError):self.request()
  with request_authority([self.scope],['read']),self.assertRaises(PlatformError):self.api.claim(self.agent,self.scope)
  self.assertEqual(before,list(self.store.db.iterdump()))
  with request_authority([],['read']),self.assertRaises(PlatformError):self.api.current(self.agent,self.scope,extension_id=self.key)
 def test_late_report_audit_failure_rolls_back_result_and_preserves_original_lease(self):
  lease=self.claim();before=list(self.store.db.iterdump());native=self.store._event
  def fail_event(*args,**kwargs):
   native(*args,**kwargs)
   if args[4]=='assertion.evidence_source_review_reported':raise RuntimeError('Synthetic late audit failure')
  with patch.object(self.store,'_event',side_effect=fail_event),self.assertRaises(RuntimeError):self.report(lease)
  self.assertEqual(before,list(self.store.db.iterdump()));self.assertEqual(self.report(lease)['state'],'succeeded')
 def test_existing_scanner_dispatches_one_source_specific_task_and_deduplicates(self):
  from seraph_platform.evidence_append_scanner import EvidenceAppendScanner
  scanner=EvidenceAppendScanner(self.store);value=scanner.step(self.admin,self.scope);item=next(x for x in value['items'] if x['extension_id']==self.key);self.assertEqual(item['action'],'source_review_requested');self.assertEqual(self.store.db.execute('SELECT count(*) FROM jobs WHERE kind=?',(KIND,)).fetchone()[0],1);self.assertEqual(self.api.current(self.agent,self.scope,extension_id=self.key)['job_id'],item['source_review_job_id']);self.assertFalse(self.request()['created'])
 def test_authenticated_mcp_read_work_agent_can_inspect_report_and_cannot_approve(self):
  import test_evidence_review_commands as wire
  self.agent_permissions=frozenset({'read','work'});job=self.request()['job_id'];before=self.business()
  with wire.ReviewCommandsTests.wire(self) as call:
   lease=call('evidence_source_review_claim',dict(job_id=job),agent=True);self.assertEqual(lease['job_id'],job);context=call('evidence_source_review_context',dict(job_id=job),agent=True);self.assertFalse(context['pending_source_accepted']);identity=dict(job_id=job,fencing_token=lease['fencing_token']);heartbeat=call('evidence_source_review_heartbeat',identity,agent=True);self.assertEqual(heartbeat['state'],'running');report=call('evidence_source_review_report',identity|dict(verdict='contradicts',quotes=['The host state is ready.'],reason='Synthetic exact source review'),agent=True);self.assertEqual(report['state'],'succeeded');self.assertFalse(report['evidence_approved']);self.assertTrue(call('evidence_source_review_request',dict(extension_id=self.key),agent=True)['isError']);self.assertEqual(before,self.business())
 def test_retry_reuses_same_task_without_resetting_budget(self):
  lease=self.claim();value=self.api.retry(self.agent,self.scope,job_id=lease['job_id'],fencing_token=lease['fencing_token'],error_code='SYNTHETIC_DEFER');self.assertEqual(value['state'],'retry_wait');self.assertEqual(value['attempts'],1);self.assertEqual(value,self.api.retry(self.agent,self.scope,job_id=lease['job_id'],fencing_token=lease['fencing_token'],error_code='SYNTHETIC_DEFER'))
 def test_public_output_contract_failure_rolls_back_request_and_report(self):
  self.agent_permissions=frozenset({'read','work'})
  import test_evidence_review_commands as wire
  from seraph_platform.tool_outputs import validate as native
  from seraph_platform.core import fail
  def reject(target):
   def checked(name,value,**kwargs):
    native(name,value,**kwargs)
    if name==target:fail('OUTPUT_CONTRACT_INVALID','Synthetic source review output rejection')
   return checked
  with wire.ReviewCommandsTests.wire(self) as call:
   before=list(self.store.db.iterdump())
   with patch('seraph_platform.tool_outputs.validate',side_effect=reject('evidence_source_review_request')):self.assertTrue(call('evidence_source_review_request',dict(extension_id=self.key))['isError'])
   self.assertEqual(before,list(self.store.db.iterdump()));lease=self.claim();before=list(self.store.db.iterdump());args=dict(job_id=lease['job_id'],fencing_token=lease['fencing_token'],verdict='insufficient',quotes=[],reason='Synthetic output-boundary report')
   with patch('seraph_platform.tool_outputs.validate',side_effect=reject('evidence_source_review_report')):self.assertTrue(call('evidence_source_review_report',args,agent=True)['isError'])
   self.assertEqual(before,list(self.store.db.iterdump()));self.assertEqual(call('evidence_source_review_report',args,agent=True)['state'],'succeeded')
 def test_actual_pipeline_mcp_dispatches_source_review_with_no_model_call(self):
  import test_evidence_review_commands as wire
  with wire.ReviewCommandsTests.wire(self) as call:
   value=call('pipeline_run_once',dict(limit=10));self.assertEqual(value['state'],'stepped');self.assertFalse(value['model_called']);item=next(x for x in value['automatic_evidence']['items'] if x['extension_id']==self.key);self.assertEqual(item['action'],'source_review_requested');self.assertEqual(call('evidence_source_review_current',dict(extension_id=self.key),agent=True)['job_id'],item['source_review_job_id'])
