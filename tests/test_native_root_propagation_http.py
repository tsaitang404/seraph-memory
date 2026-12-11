"""Native original root withdrawal through the authenticated tool boundary."""
import hashlib,secrets,threading,unittest
from seraph_platform.service import Credential,ToolService,local_server
import test_native_root_propagation as fixtures
import test_platform_service as http_fixtures


class NativePropagationHTTPTests(unittest.TestCase):
    def setUp(self):
        self.t=fixtures.NativeRootPropagationTests();self.addCleanup(self.t.doCleanups);self.t.setUp()
        f=self.t.f;h=self.h=http_fixtures.ServiceTests();h.scope=f.scope;h.token=secrets.token_urlsafe(32)
        self.credential=Credential(hashlib.sha256(h.token.encode()).hexdigest(),f.admin.principal_id,frozenset({f.scope}),
            1800001000,frozenset({'read','write','accept','admin'}))
        h.service=ToolService(f.store,[self.credential]);h.server=local_server(h.service)
        h.thread=threading.Thread(target=h.server.serve_forever,kwargs={'poll_interval':.01},daemon=True);h.thread.start();self.addCleanup(h.stop)

    def test_native_authority_preview_confirmation_apply_and_exact_replay(self):
        t=self.t;h=self.h
        status,response=h.call('evidence_propagation_preview',contribution_id=t.root)
        self.assertEqual(status,200);plan=response['result'];self.assertTrue(plan['executable'])
        self.assertEqual(plan['root_authority']['kind'],'native_original')
        args=dict(contribution_id=t.root,preview_digest=plan['preview_digest'],reason='Synthetic authenticated native root correction',
            operation_id='http-native-propagation',confirm_withdraw=True)
        before=t.snapshot();self.assertEqual(h.call('evidence_propagation_apply',**{**args,'confirm_withdraw':False})[0],400)
        self.assertEqual(before,t.snapshot())
        result=h.call('evidence_propagation_apply',**args);self.assertEqual(result[0],200);self.assertTrue(result[1]['result']['withdrawn'])
        after=t.snapshot();self.assertEqual(h.call('evidence_propagation_apply',**args),result);self.assertEqual(after,t.snapshot())
        self.assertEqual(len(t.store.get_assertion(t.f.admin,t.f.scope,t.aid)['evidence']),1)

    def test_delegated_credential_without_admin_cannot_withdraw_native_root(self):
        h=self.h;t=self.t;c=self.credential;before=t.snapshot()
        h.service.credentials=(Credential(c.digest,c.principal_id,c.scope_ids,c.expires_at,frozenset({'read','write','accept'})),)
        self.assertEqual(h.call('evidence_propagation_preview',contribution_id=t.root),(400,{'error':'INSUFFICIENT_SCOPE'}))
        self.assertEqual(before,t.snapshot())


if __name__=='__main__':unittest.main()
