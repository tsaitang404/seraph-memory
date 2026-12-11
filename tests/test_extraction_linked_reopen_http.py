"""Existing transport permissions and typed explicit linked reopening."""
import hashlib,secrets,threading,unittest
from seraph_platform.service import Credential,ToolService,local_server
import test_extraction_linked_reopen as fixtures
import test_platform_service as http_fixtures

class LinkedReopenHTTPTests(unittest.TestCase):
 def setUp(self):
  self.t=fixtures.LinkedReopenTests();self.t.setUp();self.addCleanup(self.t.doCleanups);self.t.withdraw(True)
  f=self.t.f;h=self.h=http_fixtures.ServiceTests();h.scope=f.scope;h.token=secrets.token_urlsafe(32)
  self.credential=Credential(hashlib.sha256(h.token.encode()).hexdigest(),f.admin.principal_id,frozenset({f.scope}),1800001000,frozenset({'read','write','accept'}))
  h.service=ToolService(f.store,[self.credential]);h.server=local_server(h.service);h.thread=threading.Thread(target=h.server.serve_forever,kwargs={'poll_interval':.01},daemon=True);h.thread.start();self.addCleanup(h.stop)
 def test_boolean_schema_actual_preview_reopen_replay_and_permission_ceiling(self):
  h=self.h;t=self.t
  schema={s['name']:s['inputSchema'] for s in h.service.descriptors()}['extraction_review_reopen']
  self.assertEqual(schema['properties']['confirm_reopen']['type'],'boolean');self.assertFalse(schema['additionalProperties'])
  status,data=h.call('extraction_review_reopen_preview',job_id=t.h.job['id'],ordinal=0);self.assertEqual(status,200);plan=data['result'];self.assertEqual(plan['linked_withdrawal']['status'],'verified')
  args=dict(job_id=t.h.job['id'],ordinal=0,preview_digest=plan['preview_digest'],reason='Synthetic explicit HTTP reopen',operation_id='http-linked-reopen',confirm_reopen=True)
  self.assertEqual(h.call('extraction_review_reopen',**{**args,'confirm_reopen':'true'})[0],400)
  status,result=h.call('extraction_review_reopen',**args);self.assertEqual(status,200);self.assertTrue(result['result']['resolution_reopened'])
  self.assertEqual(h.call('extraction_review_reopen',**args),(status,result))
  c=self.credential;h.service.credentials=(Credential(c.digest,c.principal_id,c.scope_ids,c.expires_at,frozenset({'read'})),)
  self.assertEqual(h.call('extraction_review_reopen',**args),(400,{'error':'INSUFFICIENT_SCOPE'}))
  self.assertEqual(h.call('extraction_review_reopen_preview',scope_id='foreign',job_id=t.h.job['id'],ordinal=0)[0],404)
