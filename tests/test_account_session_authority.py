"""Browser session catalogs stay revocable, request-local and separate from Bearer auth."""
import json,unittest
import test_web_server as fixtures
from seraph_platform import PlatformError
from seraph_platform.service import Credential,ToolService
from seraph_platform.web_auth import LoginError

class AccountSessionAuthorityTests(unittest.TestCase):
    def setUp(self):
        self.h=fixtures.WebsiteTests();self.h.setUp();self.addCleanup(self.h.tearDown)
        self.token,self.csrf=self.h.login()
    def resolve(self):
        identity=self.h.accounts.session(self.token)
        return Credential(identity['digest'],identity['principal_id'],frozenset(identity['scope_ids']),identity['expires_at'])
    def test_real_browser_capabilities_work_without_registering_cookie_as_bearer(self):
        h=self.h;before=h.store.db.total_changes
        status,body,_=h.request('/api/call',{'name':'memory_capabilities','arguments':{'scope_id':h.scope}},token=self.token,csrf=self.csrf)
        self.assertEqual(status,200);value=json.loads(body)['result'];self.assertTrue(value['groups_filtered_by_scope_permissions'])
        self.assertEqual(value['scope_id'],h.scope);self.assertEqual(h.store.db.total_changes,before)
        self.assertEqual(h.service.credentials,())
        with self.assertRaises(PlatformError):h.service.authenticate('Bearer '+self.token)
        with self.assertRaises(PlatformError):h.service.native_descriptors(self.resolve())
        h.accounts.logout(self.token)
        self.assertEqual(h.request('/api/call',{'name':'memory_capabilities','arguments':{'scope_id':h.scope}},token=self.token,csrf=self.csrf)[0],401)
    def test_revocation_during_catalog_recheck_fails_and_clears_request_context(self):
        h=self.h;credential=self.resolve();calls=[]
        def resolve():
            calls.append(1)
            if len(calls)==3:h.accounts.logout(self.token)
            return self.resolve()
        before=h.store.db.total_changes
        with self.assertRaises(LoginError):h.service.call_account_session(resolve,'memory_capabilities',dict(scope_id=h.scope))
        self.assertEqual(len(calls),3);self.assertEqual(h.store.db.total_changes,before)
        with self.assertRaises(PlatformError):h.service.native_descriptors(credential)
    def test_session_validator_cannot_leak_to_another_service(self):
        h=self.h;other=ToolService(h.store,[]);credential=self.resolve();original=h.service.tools['memory_cache_list']
        def check_other(*args,**kwargs):
            with self.assertRaises(PlatformError):other.native_descriptors(credential)
            return original[0](*args,**kwargs)
        h.service.tools['memory_cache_list']=(check_other,original[1])
        result=h.service.call_account_session(self.resolve,'memory_cache_list',dict(scope_id=h.scope))
        self.assertEqual(result['items'],[])
        with self.assertRaises(PlatformError):h.service.native_descriptors(credential)
    def test_browser_scope_and_csrf_boundaries_remain_required(self):
        h=self.h
        for scope,csrf in ((h.scope,'invalid'),(h.other,self.csrf)):
            status,_,_=h.request('/api/call',{'name':'memory_capabilities','arguments':{'scope_id':scope}},token=self.token,csrf=csrf)
            self.assertNotEqual(status,200)
