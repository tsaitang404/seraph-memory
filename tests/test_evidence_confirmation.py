"""Low native confidence requests existing canonical verification, never new-source trust."""
import unittest
from seraph_platform import PlatformError
from seraph_platform.evidence_confirmation import EvidenceConfirmation,TRIGGER
from seraph_platform.verification import Verification
from seraph_platform.evidence_append_scanner import EvidenceAppendScanner
import test_automatic_evidence_append as fixtures

class ConfirmationTests(unittest.TestCase):
 def setUp(self):
  self.h=fixtures.AutomaticEvidenceTests();self.addCleanup(self.h.doCleanups);self.h.setUp();self.h.ready(.8);self.h.configure(confirm_below=.85);self.store=self.h.store;self.admin=self.h.admin;self.agent=self.h.agent;self.scope=self.h.scope;self.api=EvidenceConfirmation(self.store);self.decision=self.h.preview()
 def request(self,**changes):return self.api.request(self.admin,self.scope,**(dict(extension_id=self.h.key,expected_digest=self.decision['input_digest'],operation_id='canonical-confirmation')|changes))
 def test_request_reuses_one_canonical_job_and_does_not_change_score_or_append(self):
  before=self.store.db.execute('SELECT count(*) FROM evidence_contributions').fetchone()[0];first=self.request();second=self.request(operation_id='canonical-confirmation-again');self.assertEqual(first['job_id'],second['job_id']);self.assertTrue(second['reused']);self.assertFalse(first['pending_source_accepted']);self.assertEqual(before,self.store.db.execute('SELECT count(*) FROM evidence_contributions').fetchone()[0]);self.assertEqual(self.h.preview()['confidence'],.8)
 def test_scanner_dispatches_and_agent_can_claim_context_report_proposal(self):
  scanned=EvidenceAppendScanner(self.store).step(self.admin,self.scope);self.assertEqual(scanned['confirmations'],1);jobid=next(i['verification_job_id'] for i in scanned['items'] if i.get('verification_job_id'));api=Verification(self.store);job=api.claim(self.agent,self.scope);self.assertEqual(job['id'],jobid);self.assertEqual(job['payload']['trigger'],TRIGGER);ctx=api.context(self.agent,self.scope,jobid);self.assertTrue(ctx['task_versions_current']);self.assertNotIn(self.h.h.h.source,[r['source_id'] for r in ctx['assertion']['evidence']]);result=api.report(self.agent,self.scope,jobid,job['fencing_token'],outcome='verified',confidence=.96,evidence=ctx['assertion']['evidence'],reason='Synthetic canonical-only Agent proposal');self.assertEqual(result['state'],'succeeded');self.assertFalse(result['result']['applied']);self.assertTrue(result['result']['adjudication_job_id']);self.assertEqual(self.h.preview()['confidence'],.8)
 def test_policy_disable_supersedes_running_request_without_applying_report(self):
  requested=self.request();api=Verification(self.store);job=api.claim(self.agent,self.scope);ctx=api.context(self.agent,self.scope,job['id']);self.h.configure(1,enabled=False);result=api.report(self.agent,self.scope,job['id'],job['fencing_token'],outcome='verified',confidence=.99,evidence=ctx['assertion']['evidence'],reason='Synthetic stale canonical proposal');self.assertEqual(result['state'],'superseded');self.assertIsNone(result['result']);self.assertEqual(self.h.preview()['confidence'],.8);binding=api.evidence_status(self.agent,self.scope,requested['job_id'])['confirmation_binding'];self.assertFalse(binding['inputs_current']);self.assertEqual(binding['current_policy_revision'],2)
 def test_existing_privileged_adjudication_is_reused_instead_of_another_agent_call(self):
  self.request();api=Verification(self.store);job=api.claim(self.agent,self.scope);ctx=api.context(self.agent,self.scope,job['id']);reported=api.report(self.agent,self.scope,job['id'],job['fencing_token'],outcome='verified',confidence=.96,evidence=ctx['assertion']['evidence'],reason='Synthetic canonical proposal waiting for adjudication');again=self.request(operation_id='reuse-adjudication');self.assertTrue(again['reused']);self.assertEqual(again['job_kind'],'knowledge.adjudicate');self.assertEqual(again['job_id'],reported['result']['adjudication_job_id'])
 def test_disabled_global_auto_verify_prevents_queueing_and_readonly_cannot_upgrade(self):
  from seraph_platform.automation import AutomationPolicy
  before=self.h.h.h.snapshot()
  with self.store.transaction(read_only=True),self.assertRaises(PlatformError):self.request()
  self.assertEqual(before,self.h.h.h.snapshot());AutomationPolicy(self.store).configure(self.admin,self.scope,values=dict(auto_verify=False,verify_below=.65),expected_revision=0,reason='Synthetic global verification disabled',operation_id='confirmation-disable-global');before=self.h.h.h.snapshot()
  with self.assertRaises(PlatformError):self.request()
  self.assertEqual(before,self.h.h.h.snapshot())
 def test_late_request_event_failure_rolls_back_new_task_and_receipt(self):
  from unittest.mock import patch
  before=self.h.h.h.snapshot()
  with patch.object(self.store,'_event',side_effect=RuntimeError('synthetic dispatch audit failure')),self.assertRaises(RuntimeError):self.request()
  self.assertEqual(before,self.h.h.h.snapshot())
 def test_new_unassessed_canonical_uses_zero_review_reference_and_existing_agent_protocol(self):
  # Separate default fixture has a valid unassessed native candidate/adoption.
  import test_evidence_review_inbox as raw
  from seraph_platform.evidence_append_policy import EvidenceAppendPolicy,DEFAULTS
  from seraph_platform.automatic_evidence_append import AutomaticEvidenceAppend
  fixture=raw.InboxTests();self.addCleanup(fixture.doCleanups);fixture.setUp();store=fixture.store;EvidenceAppendPolicy(store).configure(fixture.admin,fixture.scope,values=DEFAULTS|dict(enabled=True),expected_revision=0,reason='Synthetic unassessed delegation',operation_id='confirmation-unassessed-policy');decision=AutomaticEvidenceAppend(store).preview(fixture.agent,fixture.scope,extension_id=fixture.key);result=EvidenceConfirmation(store).request(fixture.admin,fixture.scope,extension_id=fixture.key,expected_digest=decision['input_digest'],operation_id='confirmation-unassessed');job=Verification(store).claim(fixture.agent,fixture.scope);self.assertEqual(job['id'],result['job_id']);self.assertEqual(job['payload']['review_revision'],0);self.assertTrue(Verification(store).context(fixture.agent,fixture.scope,job['id'])['task_versions_current'])
 def test_periodic_sweep_does_not_count_historical_request_receipt_as_new_work(self):
  from unittest.mock import patch
  scanner=EvidenceAppendScanner(self.store);first=scanner.step(self.admin,self.scope);self.assertEqual(first['confirmations'],1);now=self.store.clock()
  with patch.object(self.store,'clock',return_value=now+31):second=scanner.step(self.admin,self.scope)
  self.assertEqual(second['confirmations'],0);jobs=[i['verification_job_id'] for i in second['items'] if i['action']=='verification_pending'];self.assertTrue(jobs);self.assertEqual(len(set(jobs)),1)
 def test_exact_request_retry_after_policy_disable_returns_safe_historical_reference(self):
  first=self.request();self.h.configure(1,enabled=False);before=self.h.h.h.snapshot();self.assertEqual(self.request(),first);self.assertTrue(first['current_recheck_required']);self.assertEqual(before,self.h.h.h.snapshot())
 def test_advanced_lease_supersession_retires_local_report_only_with_exact_binding(self):
  from unittest.mock import patch
  from seraph_platform.verification_consumer import VerificationConsumer
  requested=self.request();api=Verification(self.store);first=api.claim(self.agent,self.scope,lease_seconds=1);now=self.store.clock()
  with patch.object(self.store,'clock',return_value=now+2):second=api.claim(self.admin,self.scope,lease_seconds=60)
  self.assertGreater(second['fencing_token'],first['fencing_token']);context=api.context(self.admin,self.scope,second['id']);self.h.configure(1,enabled=False);api.report(self.admin,self.scope,second['id'],second['fencing_token'],outcome='verified',confidence=.99,evidence=context['assertion']['evidence'],reason='Synthetic obsolete newer lease');outer=self
  class Client:
   scope_id=outer.scope;binding_id='synthetic-confirmation-client'
   def call(self,name,args):return api.evidence_status(outer.agent,outer.scope,args['job_id'])
  consumer=VerificationConsumer(Client(),lambda *a:None);pending=dict(job_id=requested['job_id'],fencing_token=first['fencing_token'],outcome='verified',confidence=.95,evidence=context['assertion']['evidence'],reason='Synthetic old local report',apply_assessment=False);consumer._pending=pending.copy();snapshot=api.evidence_status(self.agent,self.scope,requested['job_id']);snapshot['confirmation_binding']['bound_policy_revision']=999
  with patch.object(consumer.client,'call',return_value=snapshot):self.assertEqual(consumer.reconcile_evidence_change()['state'],'unconfirmed')
  self.assertIsNotNone(consumer._pending);self.assertEqual(consumer.reconcile_evidence_change()['state'],'superseded');self.assertIsNone(consumer._pending);self.assertEqual(self.h.preview()['confidence'],.8)
 def test_actual_pipeline_dispatch_and_unprivileged_agent_wire_report(self):
  import test_evidence_review_commands as wire
  self.agent_permissions=frozenset({'read','work'})
  with wire.ReviewCommandsTests.wire(self) as call:
   dispatched=call('pipeline_run_once',dict(limit=10));self.assertEqual(dispatched['automatic_evidence']['confirmations'],1);listing=call('verification_list',dict(stage='verify'),agent=True);self.assertTrue(any(r['trigger']==TRIGGER for r in listing['items']));job=call('verification_claim',dict(stage='verify'),agent=True);self.assertEqual(job['payload']['trigger'],TRIGGER);context=call('verification_context',dict(job_id=job['id']),agent=True);args=dict(job_id=job['id'],fencing_token=job['fencing_token'],outcome='verified',confidence=.97,evidence=context['assertion']['evidence'],reason='Synthetic unprivileged canonical confirmation');before=self.h.h.h.snapshot();self.assertTrue(call('verification_report',args|dict(apply_assessment=True),agent=True)['isError']);self.assertEqual(before,self.h.h.h.snapshot());reported=call('verification_report',args,agent=True);self.assertEqual(reported['state'],'succeeded');self.assertFalse(reported['result']['applied']);self.assertEqual(self.h.preview()['confidence'],.8)
