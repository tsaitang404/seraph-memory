"""Read-only signed browser review, exact-session submission and current metadata."""
import unittest
import test_upstream_web as fixtures
from seraph_platform.core import PlatformError
from seraph_platform.web_auth import LoginError

class BrowserActivationTests(unittest.TestCase):
    def setUp(self):
        self.f=fixtures.UpstreamWebTests();self.f.setUp();self.addCleanup(self.f.doCleanups)
        self.f.service.configure_upstream_host(self.f.f.vault,{(self.f.scope,'existing'):(self.f.f.f.client,('read',))})
        self.b=self.f.broker;self.identity=self.f.identity
    def preview(self):return self.b.activation_preview(self.identity,self.f.scope,'existing')
    def apply(self,plan=None,identity=None):
        plan=plan or self.preview()
        return self.b.activation_apply(identity or self.identity,self.f.scope,'existing',**{k:plan[k] for k in ('plan_digest','core_plan_digest','expires_at')},reason='Reviewed fictional browser activation',operation_id='browser-activate')
    def error(self,code,fn):
        with self.assertRaises(PlatformError) as caught:fn()
        self.assertEqual(caught.exception.code,code)
    def test_view_and_preview_do_not_write_and_confirm_replays_original_receipt(self):
        count=self.f.store.db.execute('SELECT count(*) FROM operations').fetchone()[0]
        self.assertTrue(self.b.status(self.identity)['activation_available'])
        items=self.b.connections(self.identity)['items'];self.assertEqual(items[0]['connection_state']['activation_state'],'not_activated')
        plan=self.preview();self.assertNotEqual(plan['plan_digest'],plan['core_plan_digest'])
        self.assertEqual(self.f.store.db.execute('SELECT count(*) FROM operations').fetchone()[0],count)
        result=self.apply(plan);self.assertEqual(result['connection_state']['activation_state'],'bound');self.assertFalse(result['connection_state']['business_readiness_verified'])
        self.assertEqual(self.apply(plan)['receipt'],result['receipt'])
        self.assertEqual(self.f.gateway.get(self.f.owner,self.f.scope,upstream_id='existing')['revision'],2)
    def test_review_is_bound_to_original_cookie_and_cannot_be_forged_from_core_digest(self):
        plan=self.preview();other=self.f.login()
        self.error('GATEWAY_OAUTH_WEB_SESSION',lambda:self.apply(plan,other))
        self.error('GATEWAY_OAUTH_WEB_SESSION',lambda:self.apply({**plan,'plan_digest':plan['core_plan_digest']}))
        self.assertEqual(self.f.gateway.get(self.f.owner,self.f.scope,upstream_id='existing')['revision'],1)
    def test_expired_review_and_reset_account_cannot_activate(self):
        plan=self.preview();self.f.f.f.now+=301
        self.error('REVISION_CONFLICT',lambda:self.apply(plan))
        self.f.accounts.reset_password('admin','fictional-password-new-123')
        with self.assertRaises(LoginError):self.apply(plan)
    def test_configuration_change_after_preview_rejects_without_switching(self):
        plan=self.preview();self.f.gateway.configure(self.f.owner,self.f.scope,upstream_id='existing',values={**self.f.config,'name':'Changed fixture'},expected_revision=1,reason='Changed fixture',operation_id='changed-browser-config')
        self.error('REVISION_CONFLICT',lambda:self.apply(plan))
        self.assertEqual(self.f.store.db.execute('SELECT count(*) FROM gateway_authorization_bindings').fetchone()[0],0)
    def test_http_activation_requires_csrf_and_uses_exact_signed_fields(self):
        import http.client,json,threading
        from seraph_platform.web_server import website,COOKIE
        server=website(self.f.service,self.f.accounts,origin=self.b.origin,upstream_authorization=self.b);thread=threading.Thread(target=server.serve_forever,kwargs={'poll_interval':.01},daemon=True);thread.start()
        cookie=self.f.accounts.login('admin','fictional-password-123');identity=self.f.accounts.session(cookie)
        def post(path,body,csrf=True):
            connection=http.client.HTTPConnection('127.0.0.1',server.server_port,timeout=10);headers={'Host':'fictional.invalid','Origin':self.b.origin,'Content-Type':'application/json','Cookie':COOKIE+'='+cookie}
            if csrf:headers['X-CSRF-Token']=identity['csrf']
            connection.request('POST','/api/upstream-oauth/'+path,json.dumps(body),headers);response=connection.getresponse();result=response.status,json.loads(response.read());connection.close();return result
        try:
            scope={'scope_id':self.f.scope,'upstream_id':'existing'}
            self.assertEqual(post('activation-preview',scope,False)[0],403)
            status,plan=post('activation-preview',scope);self.assertEqual(status,200)
            body={**scope,**{k:plan[k] for k in ('plan_digest','core_plan_digest','expires_at')},'reason':'Reviewed fictional browser','operation_id':'http-activation'}
            self.assertEqual(post('activation-apply',body,False)[0],403)
            self.assertEqual(post('activation-apply',{**body,'grant_id':'forged'})[0],400)
            status,result=post('activation-apply',body);self.assertEqual(status,200);self.assertEqual(result['connection_state']['activation_state'],'bound')
            self.assertEqual(post('recovery-check',scope,False)[0],403)
            self.assertEqual(post('recovery-check',{**scope,'operation_id':'not-accepted'})[0],400)
            status,check=post('recovery-check',scope);self.assertEqual(status,200);self.assertTrue(check['all_current_binding_identities_match']);self.assertFalse(check['ready_for_service_resume'])
            self.assertEqual(post('suspension-preview',scope,False)[0],403)
            status,stop_plan=post('suspension-preview',scope);self.assertEqual(status,200)
            stop_body={**scope,**{k:stop_plan[k] for k in ('plan_digest','core_plan_digest','expires_at')},'reason':'Reviewed local stop','operation_id':'http-suspension'}
            self.assertEqual(post('suspension-apply',stop_body,False)[0],403)
            self.assertEqual(post('activation-apply',stop_body)[0],403)
            status,result=post('suspension-apply',stop_body);self.assertEqual(status,200);self.assertEqual(result['connection_state']['activation_state'],'suspended')
            from seraph_platform.maintenance import ScopeMaintenance
            ScopeMaintenance(self.f.store).configure(self.f.owner,self.f.scope,frozen=True,expected_revision=0,reason='HTTP frozen view',operation_id='http-frozen-view')
            connection=http.client.HTTPConnection('127.0.0.1',server.server_port,timeout=10)
            connection.request('GET','/api/upstream-oauth/connections',headers={'Host':'fictional.invalid','Cookie':COOKIE+'='+cookie})
            response=connection.getresponse();listed=json.loads(response.read());self.assertEqual(response.status,200);connection.close()
            self.assertTrue(listed['items'][0]['connection_state']['scope_frozen'])
            status,check=post('recovery-check',scope);self.assertEqual(status,200);self.assertTrue(check['references'][0]['scope_frozen'])
            self.assertNotEqual(post('activation-preview',scope)[0],200)
        finally:server.shutdown();thread.join(5);server.server_close()
    def test_account_revoked_after_grant_read_is_rechecked_before_commit(self):
        from unittest.mock import patch
        from seraph_platform.upstream_activation import GatewayActivation
        plan=self.preview();original=GatewayActivation._grant
        def revoke(api,*args):
            result=original(api,*args);self.f.accounts.reset_password('admin','fictional-revoked-password-123');return result
        with patch.object(GatewayActivation,'_grant',revoke):
            with self.assertRaises(LoginError):self.apply(plan)
        self.assertEqual(self.f.gateway.get(self.f.owner,self.f.scope,upstream_id='existing')['revision'],1)
        self.assertEqual(self.f.store.db.execute('SELECT count(*) FROM gateway_authorization_bindings').fetchone()[0],0)
    def test_current_state_reports_new_identity_instead_of_reusing_old_receipt(self):
        plan=self.preview();result=self.apply(plan)
        v=self.f.f.vault;status=v.status(self.f.owner,self.f.f.reference)
        v.install(self.f.owner,self.f.f.reference,self.f.f.f.client,self.f.f.tokens,expected_revision=status['revision'])
        replay=self.apply(plan)
        self.assertEqual(replay['receipt'],result['receipt'])
        self.assertEqual(replay['connection_state']['activation_state'],'identity_changed')
        self.assertNotEqual(replay['connection_state']['grant_id'],replay['receipt']['grant_id'])
    def test_recovery_check_revalidates_original_browser_after_observation(self):
        from unittest.mock import patch
        from seraph_platform.upstream_activation import GatewayActivation
        original=GatewayActivation.recovery_check
        def reset(api,*args,**kwargs):
            result=original(api,*args,**kwargs);self.f.accounts.reset_password('admin','fictional-observation-reset-123');return result
        with patch.object(GatewayActivation,'recovery_check',reset):
            with self.assertRaises(LoginError):self.b.recovery_check(self.identity,self.f.scope,'existing')
    def test_browser_can_check_a_frozen_scope_without_resuming_it(self):
        from seraph_platform.maintenance import ScopeMaintenance
        self.apply();m=ScopeMaintenance(self.f.store)
        m.configure(self.f.owner,self.f.scope,frozen=True,expected_revision=0,reason='Browser recovery fixture',operation_id='browser-frozen-check')
        items=self.b.connections(self.identity)['items'];self.assertEqual(len(items),1);self.assertTrue(items[0]['connection_state']['scope_frozen'])
        self.assertEqual(items[0]['connection_state']['maintenance_revision'],1)
        result=self.b.recovery_check(self.identity,self.f.scope,'existing')
        self.assertTrue(result['references'][0]['scope_frozen']);self.assertTrue(m.get(self.f.owner,self.f.scope)['frozen'])
        self.assertFalse(result['ready_for_service_resume'])
    def test_other_account_connection_is_blocked_until_core_commit(self):
        import sqlite3
        plan=self.preview();events=[];observed=[]
        other=sqlite3.connect(self.f.accounts.path,timeout=0,isolation_level=None)
        def trace(label):
            return lambda sql:events.append((label,sql)) if sql in ('BEGIN IMMEDIATE','COMMIT','ROLLBACK') else None
        self.f.store.db.set_trace_callback(trace('core'));self.f.accounts.db.set_trace_callback(trace('account'))
        def inspect():
            self.assertTrue(self.f.accounts.db.in_transaction)
            with self.assertRaises(sqlite3.OperationalError):other.execute("UPDATE accounts SET revision=revision+1 WHERE username='admin'")
            observed.append(True);return 1
        self.f.store.db.create_function('inspect_account_guard',0,inspect)
        self.f.store.db.execute('CREATE TRIGGER inspect_web_account_guard BEFORE INSERT ON gateway_authorization_bindings BEGIN SELECT inspect_account_guard(); END')
        try:
            self.assertEqual(self.apply(plan)['connection_state']['activation_state'],'bound')
            self.assertEqual(observed,[True])
            account_begin=events.index(('account','BEGIN IMMEDIATE'))
            core_commit=events.index(('core','COMMIT'),account_begin)
            account_release=events.index(('account','ROLLBACK'),account_begin)
            self.assertLess(core_commit,account_release)
            other.execute("UPDATE accounts SET revision=revision+1 WHERE username='admin'")
            self.assertFalse(self.f.accounts.db.in_transaction);self.assertFalse(self.f.store.db.in_transaction)
        finally:
            self.f.store.db.set_trace_callback(None);self.f.accounts.db.set_trace_callback(None);other.close()
    def test_review_expiring_while_waiting_is_rechecked_before_mutation(self):
        from unittest.mock import patch
        from seraph_platform.upstream_activation import GatewayActivation
        plan=self.preview();original=GatewayActivation._grant
        def delay(api,*args):
            result=original(api,*args);self.f.f.f.now+=301;return result
        with patch.object(GatewayActivation,'_grant',delay):self.error('REVISION_CONFLICT',lambda:self.apply(plan))
        self.assertEqual(self.f.gateway.get(self.f.owner,self.f.scope,upstream_id='existing')['revision'],1)
        self.assertFalse(self.f.accounts.db.in_transaction)
    def test_connection_cards_do_not_load_token_columns_or_audit_history(self):
        from unittest.mock import patch
        queries=[]
        self.f.f.vault.db.set_trace_callback(queries.append)
        try:
            with patch.object(self.f.f.vault,'status',side_effect=AssertionError('No full audit on connection cards')):
                items=self.b.connections(self.identity)['items']
            self.assertEqual(items[0]['connection_state']['authorization_state'],'ready')
            selects=[q.lower() for q in queries if q.lstrip().lower().startswith('select')]
            self.assertFalse(any('upstream_refresh_attempts' in q or 'upstream_authorizations' in q or 'access_value' in q or 'refresh_value' in q for q in selects))
        finally:self.f.f.vault.db.set_trace_callback(None)
