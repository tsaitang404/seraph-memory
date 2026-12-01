"""Browser suspension and resumption retain signed-session and account guards."""
import unittest
import test_upstream_web_activation as fixtures
from seraph_platform.core import PlatformError

class BrowserSuspensionTests(unittest.TestCase):
    def setUp(self):
        self.f=fixtures.BrowserActivationTests();self.f.setUp();self.addCleanup(self.f.doCleanups)
        self.b=self.f.b;self.identity=self.f.identity;self.scope=self.f.f.scope;self.f.apply()
    def preview(self,transition):return self.b.activation_preview(self.identity,self.scope,'existing',transition=transition)
    def apply(self,plan,transition,operation):return self.b.activation_apply(self.identity,self.scope,'existing',**{k:plan[k] for k in ('plan_digest','core_plan_digest','expires_at')},reason='Reviewed browser transition',operation_id=operation,transition=transition)
    def test_pause_restore_is_explicit_and_does_not_change_private_authorization(self):
        v=self.f.f.f.vault;owner=self.f.f.owner;reference=self.f.f.f.reference;before=v.status(owner,reference)
        plan=self.preview('suspend');paused=self.apply(plan,'suspend','browser-stop')
        self.assertEqual(paused['connection_state']['activation_state'],'suspended');self.assertFalse(paused['receipt']['remote_credentials_revoked'])
        self.assertEqual(self.apply(plan,'suspend','browser-stop')['receipt'],paused['receipt'])
        resume=self.apply(self.preview('activate'),'activate','browser-resume')
        self.assertEqual(resume['connection_state']['activation_state'],'bound');self.assertEqual(resume['connection_state']['upstream_revision'],4)
        self.assertEqual(v.status(owner,reference),before)
    def test_signed_stop_review_cannot_authorize_resume(self):
        plan=self.preview('suspend')
        with self.assertRaises(PlatformError) as caught:self.apply(plan,'activate','wrong-action')
        self.assertEqual(caught.exception.code,'GATEWAY_OAUTH_WEB_SESSION')
        self.assertEqual(self.b.connection_state(self.identity,self.scope,'existing')['activation_state'],'bound')
    def test_unreadable_private_file_still_allows_local_stop_without_false_identity_claim(self):
        v=self.f.f.f.vault;v.path.chmod(0o644)
        try:
            state=self.b.connection_state(self.identity,self.scope,'existing')
            self.assertEqual(state['authorization_state'],'unavailable');self.assertEqual(state['activation_state'],'authorization_unavailable')
            paused=self.apply(self.preview('suspend'),'suspend','stop-unreadable')
            self.assertEqual(paused['connection_state']['activation_state'],'suspended')
            with self.assertRaises(ValueError):self.preview('activate')
        finally:v.path.chmod(0o600)
