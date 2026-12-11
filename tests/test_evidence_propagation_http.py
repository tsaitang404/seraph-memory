"""Actual loopback HTTP authority, schema, withdrawal and replay boundaries."""
import hashlib,secrets,threading,unittest
from seraph_platform.service import Credential,ToolService,local_server
import test_evidence_propagation as fixtures
import test_platform_service as http_fixtures

class PropagationHTTPTests(unittest.TestCase):
 def setUp(self):
  self.t=fixtures.EvidencePropagationTests();self.t.setUp();self.addCleanup(self.t.doCleanups)
  f=self.t.f;h=self.h=http_fixtures.ServiceTests();h.scope=f.scope;h.token=secrets.token_urlsafe(32)
  self.credential=Credential(hashlib.sha256(h.token.encode()).hexdigest(),f.admin.principal_id,frozenset({f.scope}),1800001000,frozenset({'read','write','accept','admin'}))
  h.service=ToolService(f.store,[self.credential]);h.server=local_server(h.service)
  h.thread=threading.Thread(target=h.server.serve_forever,kwargs={'poll_interval':.01},daemon=True);h.thread.start();self.addCleanup(h.stop)
 def test_real_http_plan_apply_replay_and_delegation_ceiling(self):
  t=self.t;h=self.h;t.assess(2);t.accept(2)
  schemas={s['name']:s for s in h.service.descriptors()};schema=schemas['evidence_propagation_apply']['inputSchema']
  self.assertEqual(schema['properties']['confirm_withdraw']['type'],'boolean');self.assertFalse(schema['additionalProperties'])
  self.assertIn('Administrator',schemas['evidence_propagation_apply']['description'])
  status,data=h.call('evidence_propagation_preview',contribution_id=t.fixture.root);self.assertEqual(status,200);plan=data['result']
  self.assertTrue(plan['executable']);self.assertTrue(plan['public_tool_registered'])
  args=dict(contribution_id=t.fixture.root,preview_digest=plan['preview_digest'],reason='Synthetic HTTP root correction',operation_id='http-propagation',confirm_withdraw=True)
  self.assertEqual(h.call('evidence_propagation_apply',**{**args,'confirm_withdraw':False})[0],400)
  status,receipt=h.call('evidence_propagation_apply',**args);self.assertEqual(status,200);self.assertTrue(receipt['result']['withdrawn'])
  self.assertEqual(h.call('evidence_propagation_apply',**args),(status,receipt))
  c=self.credential;h.service.credentials=(Credential(c.digest,c.principal_id,c.scope_ids,c.expires_at,frozenset({'read','write','accept'})),)
  self.assertEqual(h.call('evidence_propagation_apply',**args),(400,{'error':'INSUFFICIENT_SCOPE'}))
  self.assertEqual(h.call('evidence_propagation_preview',contribution_id=t.fixture.root),(400,{'error':'INSUFFICIENT_SCOPE'}))
 def test_scope_spoof_and_nonadministrator_are_denied_without_mutation(self):
  h=self.h;t=self.t;f=t.f;before=t.snapshot()
  self.assertEqual(h.call('evidence_propagation_preview',scope_id='foreign',contribution_id=t.fixture.root)[0],404)
  self.assertEqual(h.call('evidence_propagation_preview',principal_id=f.admin.principal_id,contribution_id=t.fixture.root)[0],400)
  c=self.credential;h.service.credentials=(Credential(c.digest,f.agent.principal_id,c.scope_ids,c.expires_at,c.permissions),)
  self.assertEqual(h.call('evidence_propagation_preview',contribution_id=t.fixture.root)[0],403)
  self.assertEqual(t.snapshot(),before)
 def test_read_only_agent_can_inspect_inheritance_without_gaining_write_authority(self):
  h=self.h;t=self.t;f=t.f;c=self.credential
  h.service.credentials=(Credential(c.digest,f.agent.principal_id,c.scope_ids,c.expires_at,frozenset({'read'})),)
  before=f.store.db.total_changes
  status,data=h.call('evidence_contributions_get',assertion_id=t.fixture.key,assertion_revision=2)
  self.assertEqual(status,200);item=data['result']['items'][0]
  self.assertTrue(item['attribution_known']);self.assertEqual(item['inheritance']['status'],'verified')
  self.assertEqual(item['inheritance']['original_assertion_revisions'],[1]);self.assertFalse(item['inheritance']['independent_support_proven'])
  self.assertEqual(f.store.db.total_changes,before)
  self.assertNotEqual(h.call('evidence_propagation_preview',contribution_id=t.fixture.root)[0],200)
