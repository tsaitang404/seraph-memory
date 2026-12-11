"""Real authenticated MCP root consumer; synthetic independent evaluator only."""
import unittest
from unittest.mock import patch
from seraph_platform.source_adjudication_consumer import SourceAdjudicationConsumer,SourceAdjudicationDelivery
from seraph_platform.source_adjudication_model import SourceAdjudicationModelEvaluator
from seraph_platform.client import ClientError
from seraph_platform.source_review_adjudication import SourceAdjudication
import test_source_adjudication_tasks as fixtures
import test_evidence_review_commands as wire
class SourceAdjudicationConsumerTests(unittest.TestCase):
 def setUp(self):
  self.h=fixtures.AdjudicationTaskTests();self.addCleanup(self.h.doCleanups);self.h.setUp();self.actor=self.h.h;self.actor.agent_permissions=frozenset({'read','work'});ctx=wire.ReviewCommandsTests.wire(self.actor);self.call=ctx.__enter__();self.addCleanup(ctx.__exit__,None,None,None);scope=self.h.scope;call=self.call
  class Client:
   scope_id=scope;binding_id='synthetic.source-adjudication-owner'
   def call(self,name,args):
    r=call(name,args)
    if isinstance(r,dict) and r.get('isError'):raise ClientError('CLIENT_REMOTE_ERROR')
    return r
  self.client=Client();self.count=0
 def evaluate(self,context,heartbeat):
  self.count+=1;self.assertEqual(context['schema'],'seraph.source-adjudication-context/1');self.assertEqual(context['source_review_job_id'],self.h.parent);self.assertIn('agent_observation',context);heartbeat();return dict(verdict='supports',quotes=['The host state is ready.'],reason='Synthetic independent source decision')
 def journal(self,client=None):
  d=SourceAdjudicationDelivery(self.h.store.path.parent/'source-owner-report.db',client or self.client);self.addCleanup(d.close);return d
 def test_actual_owner_consumes_and_reporter_lacks_claim_privilege(self):
  self.assertTrue(self.call('evidence_source_adjudication_task_claim',dict(job_id=self.h.job),agent=True)['isError']);before=self.actor.h.business();consumer=SourceAdjudicationConsumer(self.client,self.evaluate,delivery=self.journal());self.assertEqual(consumer.run_once()['state'],'reported');self.assertEqual(consumer.run_once()['state'],'idle');self.assertEqual(self.count,1);self.assertTrue(SourceAdjudication(self.h.store).get(self.h.agent,self.h.scope,source_review_job_id=self.h.parent)['eligible_for_preparation']);self.assertEqual(before,self.actor.h.business())
 def test_ambiguous_success_survives_restart_and_never_reevaluates(self):
  real=self.client
  class Lost:
   binding_id=real.binding_id;scope_id=real.scope_id
   def call(self,name,args):
    r=real.call(name,args)
    if name=='evidence_source_adjudication_task_report':raise ClientError('CLIENT_TRANSPORT_ERROR')
    return r
  client=Lost();d=self.journal(client);consumer=SourceAdjudicationConsumer(client,self.evaluate,delivery=d)
  with self.assertRaises(ClientError):consumer.run_once()
  self.assertEqual(consumer.run_once()['state'],'report_retry_required');d.close();restored=SourceAdjudicationConsumer(real,lambda *_:self.fail('must not reevaluate'),delivery=self.journal());self.assertEqual(restored.reconcile_report()['state'],'reported');self.assertEqual(self.count,1)
 def test_source_model_adapter_uses_fixed_independent_skill(self):
  outer=self
  class Transport:
   enabled=True
   def language(self,values,*,instructions,content):
    import json
    c=json.loads(content);outer.assertIn('not independent votes',instructions);outer.assertEqual(c['schema'],'seraph.source-adjudication-context/1');return json.dumps(dict(schema='seraph.extension-assessment-response/1',extension_id=c['extension_id'],source_id=c['source']['source_id'],source_revision=c['source']['source_revision'],verdict='insufficient',quotes=[],reason='Synthetic independent insufficient support'))
  evaluator=SourceAdjudicationModelEvaluator(self.client,model_revision=1,transport=Transport());consumer=SourceAdjudicationConsumer(self.client,evaluator);self.assertEqual(consumer.run_once()['state'],'reported');decision=SourceAdjudication(self.h.store).get(self.h.agent,self.h.scope,source_review_job_id=self.h.parent);self.assertEqual(decision['observation']['verdict'],'insufficient');self.assertFalse(decision['eligible_for_preparation'])
 def test_report_output_rejection_rolls_back_native_decision_and_queue(self):
  from seraph_platform.tool_outputs import validate as native
  from seraph_platform.core import fail
  def reject(name,value,**kwargs):
   native(name,value,**kwargs)
   if name=='evidence_source_adjudication_task_report':fail('OUTPUT_CONTRACT_INVALID','Synthetic owner task output rejection')
  consumer=SourceAdjudicationConsumer(self.client,self.evaluate,delivery=self.journal())
  with patch('seraph_platform.tool_outputs.validate',side_effect=reject),self.assertRaises(ClientError):consumer.run_once()
  self.assertIsNone(SourceAdjudication(self.h.store).get(self.h.agent,self.h.scope,source_review_job_id=self.h.parent));self.assertEqual(self.h.api.get(self.h.agent,self.h.scope,job_id=self.h.job)['state'],'running');self.assertEqual(consumer.retry_report()['state'],'reported');self.assertEqual(self.count,1)
 def test_attached_pipeline_prioritizes_owner_task_without_unrelated_model_work(self):
  from seraph_platform.worker import PipelineWorker
  consumer=SourceAdjudicationConsumer(self.client,self.evaluate);before=self.actor.h.business();value=PipelineWorker(self.h.store,verification_consumer=consumer).step(self.h.admin,self.h.scope);self.assertEqual(value['verification']['state'],'reported');self.assertFalse(value['pipeline_work_performed']);self.assertEqual(before,self.actor.h.business())
 def test_existing_host_selects_owner_stage_and_requires_explicit_model_network(self):
  import io,json
  from contextlib import redirect_stdout
  from seraph_platform.verification_host import main,consumer_types,configured_client
  root=self.h.store.path.parent;config=root/'owner-host.json';values=dict(stage='source-adjudicate',endpoint='http://127.0.0.1:1',scope_id=self.h.scope,credential_ref='secret://existing-owner',credential_file=str(root/'owner-credentials.json'),delivery_path=str(root/'owner-delivery.db'),model_revision=1);config.write_text(json.dumps(values));config.chmod(0o600)
  self.assertIs(consumer_types(values)[0],SourceAdjudicationConsumer)
  class Evaluator:
   def __init__(inner):inner.calls=0
   def __call__(inner,context,heartbeat):inner.calls+=1;return self.evaluate(context,heartbeat)
  evaluator=Evaluator()
  def run(*args):
   output=io.StringIO()
   with patch('seraph_platform.verification_host.configured_client',return_value=(self.client,evaluator)),redirect_stdout(output):code=main(['--config',str(config),*args])
   return code,json.loads(output.getvalue())
  code,result=run('run-once');self.assertEqual(code,2);self.assertEqual(evaluator.calls,0);self.assertFalse((root/'owner-delivery.db').exists());code,result=run('run-once','--enable-model-network');self.assertEqual(code,0,result);self.assertEqual(result['state'],'reported');self.assertEqual(evaluator.calls,1)
  with patch('seraph_platform.verification_host.PlatformClient',return_value=self.client):client,model=configured_client(values)
  self.assertIsInstance(model,SourceAdjudicationModelEvaluator);self.assertEqual(model.skill_id,'memory.source-adjudicate')
 def test_successful_pending_decision_reconciles_after_policy_close_without_quote_leak(self):
  real=self.client
  class Lost:
   binding_id=real.binding_id;scope_id=real.scope_id
   def call(self,name,args):
    value=real.call(name,args)
    if name=='evidence_source_adjudication_task_report':raise ClientError('CLIENT_TRANSPORT_ERROR')
    return value
  client=Lost();consumer=SourceAdjudicationConsumer(client,self.evaluate,delivery=self.journal(client))
  with self.assertRaises(ClientError):consumer.run_once()
  from seraph_platform.evidence_append_policy import DEFAULTS
  self.actor.h.policy.configure(self.h.admin,self.h.scope,values=DEFAULTS,expected_revision=1,reason='Synthetic close after owner report',operation_id='owner-report-close');status=self.h.api.get(self.h.agent,self.h.scope,job_id=self.h.job);self.assertIsNone(status['observation']);self.assertFalse(status['inputs_current']);consumer.client=real;self.assertEqual(consumer.reconcile_report()['state'],'reported');self.assertEqual(self.count,1)
