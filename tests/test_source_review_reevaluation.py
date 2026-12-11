"""A cancelled decision can produce one fresh source round without resetting it."""
import unittest
from unittest.mock import patch
from seraph_platform import PlatformError
from seraph_platform.core import request_authority,fail,digest
from seraph_platform.source_review_reevaluation import SourceReviewReevaluation
from seraph_platform.source_adjudication_withdrawal import SourceAdjudicationWithdrawal
from seraph_platform.source_adjudication_tasks import SourceAdjudicationTasks
from seraph_platform.evidence_review_commands import EvidenceReviewCommands
import test_source_review_adjudication as fixtures

class ReevaluationTests(unittest.TestCase):
 def setUp(self):
  self.h=fixtures.SourceAdjudicationTests();self.addCleanup(self.h.doCleanups);self.h.setUp();self.h.decide();self.store=self.h.store;self.admin=self.h.admin;self.agent=self.h.agent;self.scope=self.h.scope;self.job=self.h.job;self.api=SourceReviewReevaluation(self.store);self.cancel(self.job)
 def cancel(self,job):
  api=SourceAdjudicationWithdrawal(self.store);p=api.preview(self.admin,self.scope,source_review_job_id=job);return api.apply(self.admin,self.scope,source_review_job_id=job,expected_digest=p['preview_digest'],reason='Synthetic cancellation before new round',operation_id='cancel:'+job,confirm_withdraw=True)
 def args(self,job=None):
  job=job or self.job;p=self.api.preview(self.admin,self.scope,source_review_job_id=job);return dict(source_review_job_id=job,expected_digest=p['preview_digest'],reason='Synthetic explicit fresh source inspection',operation_id='reevaluate:'+job,confirm_request=True)
 def test_successor_fresh_source_then_independent_owner_prepares_without_restoring_old(self):
  args=self.args();before=self.h.h.business();value=self.api.request(self.admin,self.scope,**args);child=value['job_id'];self.assertNotEqual(child,self.job);self.assertEqual(before,self.h.h.business());self.assertEqual(self.h.h.api.current(self.agent,self.scope,extension_id=self.h.h.key)['job_id'],child);self.assertEqual(self.h.h.api.enqueue(self.admin,self.scope,extension_id=self.h.h.key)['job_id'],child)
  snapshot=list(self.store.db.iterdump());self.assertEqual(value,self.api.request(self.admin,self.scope,**args));self.assertEqual(snapshot,list(self.store.db.iterdump()));self.assertFalse(self.api.preview(self.admin,self.scope,source_review_job_id=self.job)['executable'])
  with self.assertRaises(PlatformError):self.api.request(self.admin,self.scope,**(self.args()|dict(operation_id='must-not-fork')))
  lease=self.h.h.api.claim(self.agent,self.scope,job_id=child);context=self.h.h.api.context(self.agent,self.scope,job_id=child);self.assertEqual(context['binding_digest'],value['generation_digest']);self.h.h.api.report(self.agent,self.scope,job_id=child,fencing_token=lease['fencing_token'],verdict='supports',quotes=['The host state is ready.'],reason='Synthetic fresh Agent source report')
  decisions=SourceAdjudicationTasks(self.store);task=decisions.enqueue(self.admin,self.scope,source_review_job_id=child);lease=decisions.claim(self.admin,self.scope,job_id=task['job_id']);decisions.report(self.admin,self.scope,job_id=lease['job_id'],fencing_token=lease['fencing_token'],verdict='supports',quotes=['The host state is ready.'],reason='Synthetic independent new-round judgement')
  self.assertTrue(self.h.api.get(self.agent,self.scope,source_review_job_id=child)['eligible_for_preparation']);self.assertFalse(self.h.api.get(self.agent,self.scope,source_review_job_id=self.job)['eligible_for_preparation']);self.assertEqual(EvidenceReviewCommands(self.store).prepare(self.agent,self.scope,extension_id=self.h.h.key,job_id=child)['job_id'],child);self.assertEqual(before,self.h.h.business())
 def test_wrong_authority_stale_preview_and_unconfirmed_request_do_not_write(self):
  from seraph_platform import Session
  other=Session(self.store.provision_principal(self.admin,'Synthetic other generation administrator',admin=True))
  args=self.args();before=list(self.store.db.iterdump())
  with self.assertRaises(PlatformError) as error:self.api.request(other,self.scope,**args)
  self.assertEqual(error.exception.code,'EXTENSION_ADOPTION_ACTOR_REQUIRED')
  with request_authority([self.scope],['read','write','work']),self.assertRaises(PlatformError):self.api.request(self.admin,self.scope,**args)
  with self.assertRaises(PlatformError):self.api.request(self.agent,self.scope,**args)
  with self.assertRaises(PlatformError):self.api.request(self.admin,self.scope,**(args|dict(expected_digest='0'*64)))
  with self.assertRaises(PlatformError):self.api.request(self.admin,self.scope,**(args|dict(confirm_request=False)))
  self.assertEqual(before,list(self.store.db.iterdump()))
 def test_enqueue_and_audit_failure_roll_back_manifest_task_and_outer_receipt(self):
  from seraph_platform.queue import JobQueue
  args=self.args();before=list(self.store.db.iterdump());enqueue=JobQueue._enqueue
  def refuse(queue,*a,**kw):enqueue(queue,*a,**kw);raise RuntimeError('Synthetic post-enqueue failure')
  with patch.object(JobQueue,'_enqueue',refuse),self.assertRaises(RuntimeError):self.api.request(self.admin,self.scope,**args)
  self.assertEqual(before,list(self.store.db.iterdump()));self.assertEqual(self.api.request(self.admin,self.scope,**args)['state'],'queued')
 def test_public_output_failure_is_atomic_then_original_retry_works(self):
  import test_evidence_review_commands as wire
  from seraph_platform.tool_outputs import validate
  args=self.args();self.agent_permissions=frozenset({'read','work'})
  def refuse(name,value,**kwargs):
   validate(name,value,**kwargs)
   if name=='evidence_source_review_reevaluate':fail('OUTPUT_CONTRACT_INVALID','Synthetic generation output rejection')
  with wire.ReviewCommandsTests.wire(self) as call:
   p=call('evidence_source_review_reevaluation_preview',dict(source_review_job_id=self.job));self.assertTrue(p['executable']);before=list(self.store.db.iterdump())
   with patch('seraph_platform.tool_outputs.validate',side_effect=refuse):self.assertTrue(call('evidence_source_review_reevaluate',args)['isError'])
   self.assertEqual(before,list(self.store.db.iterdump()));value=call('evidence_source_review_reevaluate',args);self.assertTrue(value['created']);self.assertEqual(call('evidence_source_review_current',dict(extension_id=self.h.h.key),agent=True)['job_id'],value['job_id'])
 def test_new_round_policy_stop_supersedes_owned_report_without_new_judgement(self):
  from seraph_platform.evidence_append_policy import DEFAULTS
  child=self.api.request(self.admin,self.scope,**self.args())['job_id'];lease=self.h.h.api.claim(self.agent,self.scope,job_id=child);self.h.h.policy.configure(self.admin,self.scope,values=DEFAULTS,expected_revision=1,reason='Synthetic close during next observation',operation_id='reevaluation-policy-off');before=self.h.h.business();result=self.h.h.report(lease);self.assertEqual(result['state'],'superseded');self.assertFalse(result['inputs_current']);self.assertIsNone(result['observation']);self.assertEqual(before,self.h.h.business());self.assertFalse(self.h.api.get(self.agent,self.scope,source_review_job_id=self.job)['eligible_for_preparation'])
 def test_two_generations_retain_linear_history_and_bound_round_budget(self):
  from seraph_platform.source_review_reevaluation import head
  child=self.api.request(self.admin,self.scope,**self.args())['job_id'];lease=self.h.h.api.claim(self.agent,self.scope,job_id=child);self.h.h.report(lease);p=self.h.api.preview(self.admin,self.scope,source_review_job_id=child);self.h.api.decide(self.admin,self.scope,source_review_job_id=child,expected_digest=p['preview_digest'],verdict='insufficient',quotes=[],reason='Synthetic another uncertain decision',operation_id='child-decision',confirm_decide=True)
  with self.assertRaises(PlatformError) as error:self.api.preview(self.admin,self.scope,source_review_job_id=child)
  self.assertEqual(error.exception.code,'SOURCE_REEVALUATION_WITHDRAWAL_REQUIRED');self.cancel(child)
  with patch('seraph_platform.source_review_reevaluation.MAX_ROUNDS',2):
   p=self.api.preview(self.admin,self.scope,source_review_job_id=child);self.assertEqual(p['rounds'],2);self.assertFalse(p['executable']);before=list(self.store.db.iterdump())
   with self.assertRaises(PlatformError):self.api.request(self.admin,self.scope,**self.args(child))
   self.assertEqual(before,list(self.store.db.iterdump()))
  grandchild=self.api.request(self.admin,self.scope,**self.args(child))['job_id'];self.assertNotIn(grandchild,(self.job,child));self.assertEqual(self.h.h.api.current(self.agent,self.scope,extension_id=self.h.h.key)['job_id'],grandchild);self.assertEqual(self.api.preview(self.admin,self.scope,source_review_job_id=child)['rounds'],3);self.assertFalse(self.h.api.get(self.agent,self.scope,source_review_job_id=child)['eligible_for_preparation']);self.assertFalse(self.h.api.get(self.agent,self.scope,source_review_job_id=self.job)['eligible_for_preparation'])
