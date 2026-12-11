"""Opt-in privileged host mode; actual CLI and two local authenticated boundaries."""
import json,threading,unittest
from http.server import HTTPServer,BaseHTTPRequestHandler
import test_verification_host as fixtures
from test_model_transport import configuration
from seraph_platform.verification_consumer import VerificationConsumer

class AdjudicationHostTests(unittest.TestCase):
 def setUp(self):
  self.h=fixtures.VerificationHostTests();self.addCleanup(self.h.doCleanups);self.h.setUp();self.f=self.h.fixture
  first=VerificationConsumer(self.h.f.f.f.client,self.h.f.f.evaluator).run_once();self.assertEqual(first['state'],'reported')
  self.h.values['stage']='adjudicate';self.h.save();self.model_calls=0
 def provider(self):
  outer=self
  class Handler(BaseHTTPRequestHandler):
   def log_message(self,*args):pass
   def do_POST(self):
    outer.model_calls+=1;self.rfile.read(int(self.headers['Content-Length']))
    output=dict(outer.h.f.output,outcome='verified',confidence=.9,reason='Synthetic independent second-stage inspection')
    body=json.dumps({'choices':[{'finish_reason':'stop','message':{'content':json.dumps(output)}}]}).encode()
    self.send_response(200);self.send_header('Content-Type','application/json');self.send_header('Content-Length',str(len(body)));self.end_headers();self.wfile.write(body)
  server=HTTPServer(('127.0.0.1',0),Handler);thread=threading.Thread(target=server.serve_forever,kwargs={'poll_interval':.01},daemon=True);thread.start()
  self.addCleanup(lambda:(server.shutdown(),thread.join(timeout=5),server.server_close()))
  self.h.f.settings.configure(self.f.owner,self.f.scope,values=configuration(f'http://127.0.0.1:{server.server_port}/v1'),expected_revision=1,reason='Synthetic adjudication model',operation_id='adjudication-host-model')
  self.h.values['model_revision']=2;self.h.save()
 def test_actual_explicit_host_applies_only_adjudication_task(self):
  self.f.store.set_grants(self.f.owner,self.f.agent.principal_id,self.f.scope,['read','write','work','accept']);self.provider()
  result,data=self.h.run_host('run-once','--enable-model-network');self.assertEqual(result.returncode,0,result.stderr)
  self.assertEqual(data['state'],'reported');self.assertTrue(data['assessment_applied']);self.assertEqual(self.model_calls,1)
  review=self.h.f.f.f.client.call('knowledge_review_get',{'assertion_id':self.h.f.f.claim['assertion_id']})
  self.assertEqual((review['status'],review['confidence']),('verified',.9));self.assertEqual(self.f.store.db.execute('SELECT count(*) FROM acceptances').fetchone()[0],0)
  _,status=self.h.run_host('status');self.assertEqual(status['state'],'no_pending_report')
 def test_explicit_stage_still_requires_accept_before_any_model_request(self):
  self.provider();before=list(self.f.store.db.iterdump())
  result,data=self.h.run_host('run-once','--enable-model-network');self.assertEqual(result.returncode,1);self.assertEqual(data['state'],'failed')
  self.assertEqual(self.model_calls,0);self.assertEqual(list(self.f.store.db.iterdump()),before)
 def test_invalid_stage_rejected_before_journal_or_task_changes(self):
  self.h.values['stage']='auto';self.h.save();before=list(self.f.store.db.iterdump())
  result,data=self.h.run_host('status');self.assertEqual(result.returncode,1);self.assertFalse(self.h.journal.exists())
  self.assertEqual(list(self.f.store.db.iterdump()),before)

 def test_stage_preflight_does_not_claim_that_accept_permission_was_verified(self):
  before=list(self.f.store.db.iterdump());result,data=self.h.run_host('check')
  self.assertEqual(result.returncode,0,result.stderr);self.assertEqual(data['stage'],'adjudicate');self.assertFalse(data['accept_permission_verified'])
  self.assertFalse(data['model_network_called']);self.assertFalse(self.h.journal.exists());self.assertEqual(list(self.f.store.db.iterdump()),before)
