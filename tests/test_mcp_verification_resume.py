"""Explicit failed-task control over actual MCP; synthetic existing credentials."""
import copy,http.client,json,unittest
import test_verification_resume as fixtures
from seraph_platform import PlatformError
from seraph_platform.tool_outputs import validate,metadata,TRANSACTIONAL_WRITES

class VerificationResumeMCPTests(unittest.TestCase):
 def setUp(self):
  self.h=fixtures.VerificationResumeTests();self.addCleanup(self.h.doCleanups);self.h.setUp();self.f=self.h.f
 def raw(self,args,version='2025-11-25'):
  conn=http.client.HTTPConnection('127.0.0.1',self.f.server.server_port,timeout=10)
  try:
   body=dict(jsonrpc='2.0',id='verification-resume',method='tools/call',params=dict(name='verification_resume',arguments=dict(scope_id=self.f.scope,**args)))
   conn.request('POST','/mcp',json.dumps(body),{'Authorization':'Bearer '+self.f.token,'Content-Type':'application/json','Accept':'application/json, text/event-stream','MCP-Protocol-Version':version})
   response=conn.getresponse();self.assertEqual(response.status,200);return json.loads(response.read())['result']
  finally:conn.close()
 def test_modern_structured_receipt_and_legacy_exact_replay_preserve_original_task(self):
  args=self.h.args();modern=self.raw(args);self.assertFalse(modern['isError']);receipt=modern['structuredContent'];self.assertEqual(json.loads(modern['content'][0]['text']),receipt)
  before=list(self.f.store.db.iterdump());old=self.raw(args,'2025-03-26');self.assertNotIn('structuredContent',old);self.assertEqual(json.loads(old['content'][0]['text']),receipt)
  self.assertEqual(list(self.f.store.db.iterdump()),before);validate('verification_resume',receipt,arguments=args)
  self.assertEqual(receipt['job_id'],self.h.key);self.assertTrue(receipt['attempts_preserved']);self.assertFalse(receipt['knowledge_changed'])
 def test_catalog_describes_explicit_bounded_write_and_permission_filter(self):
  credential=self.f.service.authenticate('Bearer '+self.f.token)
  rows={r['name']:r for r in self.f.service.native_descriptors(credential,scope_id=self.f.scope)};d=rows['verification_resume']
  self.assertEqual(d['inputSchema']['properties']['additional_attempts'],{'type':'integer','minimum':1,'maximum':10})
  self.assertEqual(d['inputSchema']['properties']['confirm_resume']['type'],'boolean');self.assertFalse(d['annotations']['readOnlyHint'])
  self.assertIn('verification_resume',TRANSACTIONAL_WRITES);self.assertIn('outputSchema',metadata('verification_resume'))
  self.f.store.set_grants(self.f.owner,self.f.agent.principal_id,self.f.scope,['read','write','work'])
  self.assertNotIn('verification_resume',{r['name'] for r in self.f.service.native_descriptors(credential,scope_id=self.f.scope)})
 def test_invalid_or_unconfirmed_requests_cannot_modify_task(self):
  for change in (dict(confirm_resume=False),dict(additional_attempts=True),dict(additional_attempts=11),dict(expected_input_digest='0'*64)):
   args=self.h.args();args.update(change);before=list(self.f.store.db.iterdump());result=self.raw(args)
   self.assertTrue(result['isError']);self.assertEqual(list(self.f.store.db.iterdump()),before)
 def test_closed_result_checks_exact_generation_and_budget(self):
  args=self.h.args();value=self.raw(args)['structuredContent']
  for change in (dict(job_id='foreign'),dict(input_digest='0'*64),dict(attempts=100),dict(max_attempts=value['max_attempts']+1),dict(fencing_token=value['fencing_token']+1),dict(knowledge_changed=True),dict(unexpected=True)):
   bad=copy.deepcopy(value);bad.update(change)
   with self.assertRaises(PlatformError) as caught:validate('verification_resume',bad,arguments=args)
   self.assertEqual(caught.exception.code,'OUTPUT_CONTRACT_INVALID')
