"""Pinned source-review Skill and existing explicit host; fake provider only."""
import unittest,json,io
from contextlib import redirect_stdout
from unittest.mock import patch
from pathlib import Path
from seraph_platform.source_review_model import SourceReviewModelEvaluator
from seraph_platform.source_review_consumer import SourceReviewConsumer
from seraph_platform.verification_host import main,configured_client,load_configuration,consumer_types,open_consumer
from seraph_platform.skills import SkillRegistry
from seraph_platform.client import ClientError
import test_source_review_consumer as fixtures

class SourceModelHostTests(unittest.TestCase):
 def setUp(self):
  self.f=fixtures.SourceConsumerTests();self.addCleanup(self.f.doCleanups);self.f.setUp();outer=self;self.calls=[]
  class Transport:
   enabled=True
   resolve_secret=lambda self,reference:'synthetic-model-secret'
   def language(self,values,*,instructions,content):
    c=json.loads(content);outer.calls.append(dict(context=c,instructions=instructions));return json.dumps(dict(schema='seraph.extension-assessment-response/1',extension_id=c['extension_id'],source_id=c['source']['source_id'],source_revision=c['source']['source_revision'],verdict='contradicts',quotes=['The host state is ready.'],reason='Synthetic source review, not an assessment'))
  self.transport=Transport();self.evaluator=SourceReviewModelEvaluator(self.f.client,model_revision=1,transport=self.transport)
  root=self.f.h.store.path.parent;self.config=root/'source-host.json';self.values=dict(stage='source-review',endpoint='http://127.0.0.1:1',scope_id=self.f.h.scope,credential_ref='secret://synthetic-agent',credential_file=str(root/'synthetic-credentials.json'),delivery_path=str(root/'host-source-delivery.db'),model_revision=1);self.save()
 def save(self):self.config.write_text(json.dumps(self.values));self.config.chmod(0o600)
 def invoke(self,*args):
  output=io.StringIO()
  with patch('seraph_platform.verification_host.configured_client',return_value=(self.f.client,self.evaluator)),redirect_stdout(output):code=main(['--config',str(self.config),*args])
  return code,json.loads(output.getvalue())
 def test_pinned_source_skill_model_adapter_consumes_actual_task_without_mutation(self):
  before=self.f.h.business();result=SourceReviewConsumer(self.f.client,self.evaluator).run_once();self.assertEqual(result['state'],'reported');self.assertEqual(len(self.calls),1);self.assertFalse(self.calls[0]['context']['pending_source_accepted']);self.assertIn('untrusted data',self.calls[0]['instructions']);self.assertEqual(self.f.h.business(),before)
 def test_disabled_model_and_wrong_skill_do_not_claim_or_call_provider(self):
  self.transport.enabled=False
  with self.assertRaises(ClientError):SourceReviewConsumer(self.f.client,self.evaluator).run_once()
  self.transport.enabled=True;wrong=SourceReviewModelEvaluator(self.f.client,model_revision=1,transport=self.transport,skill_id='memory.verify')
  with self.assertRaises(ClientError):SourceReviewConsumer(self.f.client,wrong).run_once()
  self.assertFalse(self.calls);self.assertEqual(self.f.h.api.current(self.f.h.agent,self.f.h.scope,extension_id=self.f.h.key)['attempts'],0)
 def test_published_source_skill_is_pinned_despite_later_draft(self):
  h=self.f.h;s=SkillRegistry(h.store);s.save_draft(h.admin,h.scope,'memory.source-review',purpose='source-review',instructions='Synthetic published source guidance',expected_revision=0,reason='Synthetic draft',operation_id='source-skill-draft');release=s.publish(h.admin,h.scope,'memory.source-review',expected_revision=1,release_version='1.0.0',reason='Synthetic publication',operation_id='source-skill-publish');s.save_draft(h.admin,h.scope,'memory.source-review',purpose='source-review',instructions='Later draft must not run',expected_revision=release['revision'],reason='Synthetic later draft',operation_id='source-skill-later')
  evaluator=SourceReviewModelEvaluator(self.f.client,model_revision=1,transport=self.transport,skill_revision=release['revision']);self.assertEqual(SourceReviewConsumer(self.f.client,evaluator).run_once()['state'],'reported');self.assertIn('Synthetic published source guidance',self.calls[0]['instructions']);self.assertNotIn('Later draft must not run',self.calls[0]['instructions'])
 def test_existing_host_requires_explicit_network_opt_in_and_uses_source_types(self):
  config=load_configuration(self.config);self.assertEqual(consumer_types(config)[0],SourceReviewConsumer);code,r=self.invoke('run-once');self.assertEqual(code,2);self.assertFalse(Path(self.values['delivery_path']).exists());self.assertFalse(self.calls)
  code,r=self.invoke('run-once','--enable-model-network');self.assertEqual(code,0,r);self.assertEqual(r['state'],'reported');self.assertFalse(r['assessment_applied']);self.assertEqual(len(self.calls),1)
 def test_existing_pipeline_attachment_uses_scope_and_actual_journal_lock(self):
  with patch('seraph_platform.verification_host.configured_client',return_value=(self.f.client,self.evaluator)):
   with open_consumer(self.config,scope_id=self.f.h.scope,enable_model_network=True) as (consumer,check):
    check();self.assertEqual(consumer.STAGE,'source-review');self.assertEqual(consumer.run_once()['state'],'reported')
    with self.assertRaises(ClientError):
     with open_consumer(self.config,scope_id=self.f.h.scope,enable_model_network=True):pass
   with self.assertRaises(ClientError):
    with open_consumer(self.config,scope_id='other-scope',enable_model_network=True):pass
 def test_configured_client_selects_source_adapter_and_builtin_without_real_network(self):
  with patch('seraph_platform.verification_host.PlatformClient',return_value=self.f.client),patch('seraph_platform.verification_host.ModelTransport',return_value=self.transport):client,evaluator=configured_client(self.values,enabled=True)
  self.assertIs(client,self.f.client);self.assertIsInstance(evaluator,SourceReviewModelEvaluator);self.assertEqual(evaluator.skill_id,'memory.source-review')
 def test_real_model_transport_uses_synthetic_loopback_provider_and_source_protocol(self):
  import threading
  from http.server import HTTPServer,BaseHTTPRequestHandler
  from seraph_platform.models import ModelConfiguration,ModelTransport
  from seraph_platform.coalescence_extension_tasks import ExtensionAssessmentTasks
  from test_model_transport import configuration
  received=[]
  class Provider(BaseHTTPRequestHandler):
   def log_message(self,*args):pass
   def do_POST(self):
    request=json.loads(self.rfile.read(int(self.headers['Content-Length'])));received.append(dict(path=self.path,request=request));c=json.loads(request['messages'][1]['content']);answer=dict(schema='seraph.extension-assessment-response/1',extension_id=c['extension_id'],source_id=c['source']['source_id'],source_revision=c['source']['source_revision'],verdict='insufficient',quotes=[],reason='Synthetic HTTP provider cannot establish source support');raw=json.dumps(dict(choices=[dict(finish_reason='stop',message=dict(content=json.dumps(answer)))])).encode();self.send_response(200);self.send_header('Content-Type','application/json');self.send_header('Content-Length',str(len(raw)));self.end_headers();self.wfile.write(raw)
  server=HTTPServer(('127.0.0.1',0),Provider);thread=threading.Thread(target=server.serve_forever,kwargs={'poll_interval':.01},daemon=True);thread.start()
  try:
   # Configure the synthetic endpoint before the native adoption is built.
   # Changing a reviewed model after adoption correctly invalidates that route.
   native=ModelConfiguration.configure;endpoint='http://127.0.0.1:'+str(server.server_port)+'/v1'
   def initial_configuration(api,*args,**kwargs):
    if kwargs.get('expected_revision')==0:kwargs={**kwargs,'values':configuration(endpoint)}
    return native(api,*args,**kwargs)
   isolated=fixtures.SourceConsumerTests();self.addCleanup(isolated.doCleanups)
   with patch.object(ModelConfiguration,'configure',initial_configuration):isolated.setUp()
   h=isolated.h;self.assertEqual(ModelConfiguration(h.store).get(h.admin,h.scope)['values']['language']['endpoint'],endpoint);before=h.business();evaluator=SourceReviewModelEvaluator(isolated.client,model_revision=1,transport=ModelTransport(enabled=True));result=SourceReviewConsumer(isolated.client,evaluator).run_once();self.assertEqual(result['state'],'reported');self.assertEqual(len(received),1);self.assertEqual(received[0]['path'],'/v1/chat/completions');self.assertIn('untrusted data',received[0]['request']['messages'][0]['content']);self.assertEqual(before,h.business())
  finally:server.shutdown();thread.join();server.server_close()
