"""Real local-account session and CSRF path, never production accounts."""
import json,unittest
import test_web_server as fixtures

class LexicalWebTests(unittest.TestCase):
    def setUp(self):
        self.h=fixtures.WebsiteTests();self.h.setUp();self.addCleanup(self.h.tearDown)
    def test_existing_partial_account_does_not_gain_global_maintenance(self):
        h=self.h;token,csrf=h.login();before=h.store.db.total_changes
        status,body,_=h.request('/api/call',{'name':'lexical_policy_get','arguments':{'scope_id':h.scope}},token=token,csrf=csrf)
        self.assertEqual(status,400);self.assertEqual(json.loads(body)['error'],'NOT_FOUND')
        self.assertEqual(h.store.db.total_changes,before)
        status,body,_=h.request('/lexical-maintenance-ui.mjs')
        self.assertEqual(status,200);self.assertIn(b'renderLexicalMaintenance',body)
    def test_full_scope_synthetic_owner_session_requires_csrf_and_preserves_logout(self):
        h=self.h
        h.accounts.create('maintenance',h.password,principal_id=h.owner.principal_id,scope_ids=[h.scope,h.other])
        status,_,headers=h.request('/auth/login',{'username':'maintenance','password':h.password})
        self.assertEqual(status,200);token=headers['Set-Cookie'].split(';')[0].split('=',1)[1]
        csrf=json.loads(h.request('/api/session',token=token)[1])['csrf']
        payload={'name':'lexical_maintenance_enqueue','arguments':{'scope_id':h.scope,'mode':'rebuild','operation_id':'web-enqueue'}}
        self.assertEqual(h.request('/api/call',payload,token=token)[0],403)
        status,body,_=h.request('/api/call',payload,token=token,csrf=csrf)
        self.assertEqual(status,200);self.assertEqual(json.loads(body)['result']['state'],'queued')
        settings={'name':'lexical_policy_configure','arguments':{'scope_id':h.scope,'values':{'enabled':True,'min_interval_seconds':600},
            'expected_revision':0,'reason':'Synthetic session setting','operation_id':'web-policy'}}
        status,body,_=h.request('/api/call',settings,token=token,csrf=csrf)
        self.assertEqual(status,200);self.assertFalse(json.loads(body)['result']['worker_started'])
        query={'name':'lexical_policy_get','arguments':{'scope_id':h.scope}}
        status,body,_=h.request('/api/call',query,token=token,csrf=csrf)
        self.assertEqual(status,200);self.assertEqual(json.loads(body)['result']['values']['min_interval_seconds'],600)
        self.assertEqual(h.request('/auth/logout',{},token=token,csrf=csrf)[0],200)
        self.assertEqual(h.request('/api/call',query,token=token,csrf=csrf)[0],401)
