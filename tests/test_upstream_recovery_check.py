"""Local original-guard observations never become resume permissions."""
import hashlib,json,sqlite3,time,unittest
from unittest.mock import patch
import test_upstream_activation as fixtures
from seraph_platform.core import PlatformError
from seraph_platform.frozen_export import inventory
from seraph_platform.service import ToolService,Credential

class RecoveryCheckTests(unittest.TestCase):
    def setUp(self):
        self.f=fixtures.ActivationTests();self.f.setUp();self.addCleanup(self.f.doCleanups)
        self.store=self.f.store;self.owner=self.f.owner;self.scope=self.f.scope;self.f.activate()
    def check(self):return self.f.api.recovery_check(self.owner,self.scope,'existing')
    def error(self,code,fn):
        with self.assertRaises(PlatformError) as caught:fn()
        self.assertEqual(caught.exception.code,code)
    def test_exact_original_guard_and_shared_binding_metadata_without_tokens_or_writes(self):
        before=inventory(self.store.db);private_before=inventory(self.f.v.db);requests=len(self.f.f.f.f.requests)
        def authorizer(action,table,column,*_):
            if action==sqlite3.SQLITE_READ and column in ('access_value','refresh_value','verifier','state_value'):return sqlite3.SQLITE_DENY
            return sqlite3.SQLITE_OK
        self.f.v.db.set_authorizer(authorizer)
        try:result=self.check()
        finally:self.f.v.db.set_authorizer(None)
        self.assertTrue(result['authorization']['original_guard_verified_at_check']);self.assertTrue(result['all_current_binding_identities_match'])
        self.assertFalse(result['ready_for_service_resume']);self.assertFalse(result['network_request_made']);self.assertFalse(result['authorization']['token_columns_read'])
        self.assertEqual(inventory(self.store.db),before);self.assertEqual(inventory(self.f.v.db),private_before)
        self.assertEqual(len(self.f.f.f.f.requests),requests);self.assertEqual(result['unresolved_calls'],0)
    def test_frozen_scope_can_be_checked_without_resuming_or_mutating_it(self):
        from seraph_platform.maintenance import ScopeMaintenance
        m=ScopeMaintenance(self.store);m.configure(self.owner,self.scope,frozen=True,expected_revision=0,reason='Recovery fixture',operation_id='freeze-check')
        before=inventory(self.store.db);result=self.check()
        self.assertTrue(result['references'][0]['scope_frozen']);self.assertEqual(result['references'][0]['maintenance_revision'],1)
        self.assertFalse(result['ready_for_service_resume']);self.assertEqual(inventory(self.store.db),before)

    def test_busy_guard_is_refused_without_waiting_or_recovery(self):
        with self.f.v._lease(self.f.f.f.reference,time.monotonic()+1):
            self.error('GATEWAY_EXECUTOR_ACTIVE',self.check)
    def test_missing_guard_is_never_recreated(self):
        row=self.f.v.db.execute('SELECT guard_id FROM upstream_credentials').fetchone();path=self.f.v.guards.root/row[0];path.unlink()
        self.error('GATEWAY_EXECUTOR_IDENTITY',self.check);self.assertFalse(path.exists())
    def test_suspension_is_not_implicitly_resumed_by_successful_check(self):
        plan=self.f.api.suspension_preview(self.owner,self.scope,'existing')
        self.f.api.suspension_apply(self.owner,self.scope,'existing',plan_digest=plan['plan_digest'],reason='Synthetic stop',operation_id='check-stop')
        result=self.check();self.assertTrue(result['all_current_binding_identities_match'])
        self.assertEqual(result['references'][0]['binding_state'],'suspended');self.assertFalse(result['activation_performed'])
        self.assertEqual(self.f.gateway.get(self.owner,self.scope,upstream_id='existing')['oauth_binding_state'],'suspended')
    def test_new_grant_is_reported_as_mismatch_without_activation(self):
        status=self.f.v.status(self.owner,self.f.f.f.reference)
        self.f.v.install(self.owner,self.f.f.f.reference,self.f.client,self.f.f.f.tokens,expected_revision=status['revision'])
        result=self.check();self.assertFalse(result['all_current_binding_identities_match'])
        self.assertFalse(result['references'][0]['authorization_identity_matches']);self.assertEqual(result['references'][0]['upstream_revision'],2)
    def test_expired_and_pending_authorization_are_observed_without_refresh(self):
        self.f.f.f.f.now+=121;requests=len(self.f.f.f.f.requests)
        result=self.check();self.assertTrue(result['authorization']['access_expired'])
        self.assertEqual(len(self.f.f.f.f.requests),requests)
        # A pending code is metadata only and never consumed by a local check.
        with self.f.v.transaction():
            self.f.v.db.execute("INSERT INTO upstream_authorizations VALUES (?,?,?,?,?,?,?,?,?,?,'pending',NULL)",('fictional-pending',self.f.f.f.reference,1,json.dumps(self.f.client.binding()),'metadata','https://fictional.invalid/callback','[]','never-read-verifier','never-read-state',self.f.f.f.f.now+300))
        self.assertEqual(self.check()['authorization']['pending_authorizations'],1)
        self.assertEqual(self.f.v.db.execute('SELECT state FROM upstream_authorizations WHERE id=?',('fictional-pending',)).fetchone()[0],'pending')
    def test_shared_scope_ceiling_applies_to_owner_agent_and_read_only_permissions(self):
        other=self.f.add_shared();self.f.activate('check-shared')
        service=ToolService(self.store,[]);service.configure_upstream_host(self.f.v,{(self.scope,'existing'):(self.f.client,('read',))})
        def credential(scopes,permissions=None):return Credential(hashlib.sha256(b'fictional-check').hexdigest(),self.owner.principal_id,frozenset(scopes),self.f.f.f.f.now+1000,permissions=permissions)
        args={'scope_id':self.scope,'upstream_id':'existing'}
        self.error('FORBIDDEN',lambda:service.call(credential([self.scope]),'gateway_oauth_recovery_check',args))
        self.error('INSUFFICIENT_SCOPE',lambda:service.call(credential([self.scope,other],frozenset({'read'})),'gateway_oauth_recovery_check',args))
        result=service.call(credential([self.scope,other]),'gateway_oauth_recovery_check',args)
        self.assertEqual(len(result['references']),2);self.assertTrue(result['all_current_binding_identities_match'])
        descriptor=next(t for t in service.descriptors() if t['name']=='gateway_oauth_recovery_check')
        self.assertFalse(descriptor['inputSchema']['additionalProperties']);self.assertIn('no tokens read',descriptor['description'])
    def test_original_file_lease_covers_core_observation_without_holding_private_sql(self):
        original=self.f.api._plan;observed=[]
        def plan(*args,**kwargs):
            self.assertFalse(self.f.v.db.in_transaction)
            with self.assertRaises(PlatformError) as caught:
                with self.f.v._lease(self.f.f.f.reference,time.monotonic(),wait=False):pass
            self.assertEqual(caught.exception.code,'GATEWAY_EXECUTOR_ACTIVE');observed.append(True)
            return original(*args,**kwargs)
        with patch.object(self.f.api,'_plan',plan):self.check()
        self.assertEqual(observed,[True])

    def test_grant_changed_before_lock_admission_requires_another_check(self):
        original=self.f.v.guards.lease;changed=False
        def lease(*args,**kwargs):
            nonlocal changed
            if not changed:
                changed=True
                with self.f.v.transaction():self.f.v.db.execute('UPDATE upstream_credentials SET revision=revision+1')
            return original(*args,**kwargs)
        with patch.object(self.f.v.guards,'lease',lease):self.error('REVISION_CONFLICT',self.check)
