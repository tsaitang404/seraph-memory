"""Grant identities survive refresh, invalidate reauthorization and pin wire guards."""
import json,os,sqlite3,time,unittest
from unittest.mock import patch
import seraph_platform.gateway_transport as transport
import test_upstream_vault as fixtures
from seraph_platform.core import PlatformError
from seraph_platform.gateway_transport import MCPUpstreamClient

class GrantTests(unittest.TestCase):
    def setUp(self):
        self.f=fixtures.VaultTests();self.f.setUp();self.addCleanup(self.f.doCleanups)
        self.v=self.f.vault;self.owner=self.f.owner;self.ref=self.f.reference;self.client=self.f.f.client
    def status(self):return self.v.status(self.owner,self.ref)
    def pinned(self):return self.v.resolver(self.client,self.ref,expected_grant=self.status()['grant_id'])
    def resolve(self,resolver):return resolver.resolve_for_gateway(self.ref,self.client.resource,deadline=time.monotonic()+5,allow_refresh=True,before_send=lambda:None)
    def error(self,code,fn):
        with self.assertRaises(PlatformError) as caught:fn()
        self.assertEqual(caught.exception.code,code)
    def test_refresh_and_reopen_keep_grant_identity(self):
        old=self.status();resolver=self.pinned();self.f.f.now+=121
        self.assertEqual(self.resolve(resolver),'b'*32)
        self.assertEqual(self.status()['grant_id'],old['grant_id']);self.assertGreater(self.status()['revision'],old['revision'])
        self.v.close();self.f.vault=self.f.open();self.v=self.f.vault
        self.assertEqual(self.status()['grant_id'],old['grant_id'])
    def test_reauthorization_invalidates_pinned_resolver_even_with_same_token(self):
        old=self.status();resolver=self.pinned();self.v.install(self.owner,self.ref,self.client,self.f.tokens,expected_revision=old['revision'])
        self.assertNotEqual(self.status()['grant_id'],old['grant_id'])
        self.error('GATEWAY_OAUTH_GRANT_CHANGED',lambda:self.resolve(resolver))
        resolver.reject_for_gateway(self.ref,self.client.resource,self.f.tokens.access_token)
        self.assertEqual(self.status()['state'],'ready')
        self.assertEqual(self.v.db.execute('SELECT count(*) FROM upstream_grant_revisions').fetchone()[0],2)
    def test_new_code_exchange_changes_grant_and_cancel_does_not(self):
        old=self.status()['grant_id'];pending=self.v.begin_authorization(self.owner,self.ref,self.client,callback='https://callback.invalid/return',requested_scopes=['read'],expected_revision=self.status()['revision'])
        self.v.cancel_authorization(self.owner,pending['pending_id']);self.assertEqual(self.status()['grant_id'],old)
        pending=self.v.begin_authorization(self.owner,self.ref,self.client,callback='https://callback.invalid/return',requested_scopes=['read'],expected_revision=self.status()['revision'])
        row=self.v.db.execute('SELECT state_value FROM upstream_authorizations WHERE id=?',(pending['pending_id'],)).fetchone()
        self.v.complete_authorization(self.owner,pending['pending_id'],self.client,{'state':row['state_value'],'iss':self.client.issuer,'code':'fictional-code'},deadline=time.monotonic()+5)
        self.assertNotEqual(self.status()['grant_id'],old)
    def test_legacy_extension_does_not_adopt_without_owner_review(self):
        # Simulate a pre-extension vault in place; keep original credentials/locks.
        identity=self.v.path.stat().st_ino;row=dict(self.v.db.execute('SELECT * FROM upstream_credentials').fetchone())
        self.v.db.execute('DROP TABLE upstream_grant_heads');self.v.db.execute('DROP TABLE upstream_grant_revisions');self.v.db.execute('DROP TABLE upstream_grants_metadata')
        for kind in ('insert','update','delete'):self.v.db.execute('DROP TRIGGER upstream_credentials_grant_writer_'+kind)
        self.v.db.execute('PRAGMA user_version=1')
        old=sqlite3.connect(self.v.path,isolation_level=None);self.addCleanup(old.close)
        old.execute('UPDATE upstream_credentials SET state=state')
        self.v.close();self.f.vault=self.f.open();self.v=self.f.vault
        with self.assertRaises(sqlite3.OperationalError):old.execute('UPDATE upstream_credentials SET state=state')
        self.assertIsNone(self.status()['grant_id']);self.assertEqual(self.v.path.stat().st_ino,identity)
        self.assertEqual(dict(self.v.db.execute('SELECT * FROM upstream_credentials').fetchone()),row)
        plan=self.v.grant_adoption_preview(self.owner,self.ref)
        self.error('REVISION_CONFLICT',lambda:self.v.grant_adoption_apply(self.owner,self.ref,plan_digest='stale'))
        result=self.v.grant_adoption_apply(self.owner,self.ref,plan_digest=plan['plan_digest'])
        self.assertIsNotNone(result['grant_id']);self.assertEqual(result['revision'],row['revision'])
        self.error('GATEWAY_OAUTH_GRANT_ADOPTION',lambda:self.v.grant_adoption_preview(self.owner,self.ref))
    def test_wire_guard_refuses_old_identity_and_holds_original_lock(self):
        resolver=self.pinned();token=self.resolve(resolver)
        with resolver.request_guard(self.ref,self.client.resource,token,deadline=time.monotonic()+1) as lease:
            lease.check()
            self.error('GATEWAY_EXECUTOR_ACTIVE',lambda:self.v.recovery_preview(self.owner,self.ref))
        old=self.status();self.v.install(self.owner,self.ref,self.client,self.f.tokens,expected_revision=old['revision'])
        with self.assertRaises(PlatformError) as caught:
            with resolver.request_guard(self.ref,self.client.resource,token,deadline=time.monotonic()+1):self.fail('Old identity was admitted')
        self.assertEqual(caught.exception.code,'GATEWAY_OAUTH_GRANT_CHANGED')
    def test_native_mcp_uses_pinned_grant_and_private_guard(self):
        config={'name':'Synthetic existing','endpoint':self.client.resource,'transport':'streamable-http','auth':'bearer','credential_ref':self.ref,'verification_tool':'read'}
        client=MCPUpstreamClient(config,resolve_secret=self.pinned(),ca_file=self.f.f.cert,timeout=5)
        original=transport.exchange;observed=[]
        def guarded(payload,**kwargs):
            descriptors=kwargs['execution_fd'];self.assertIsInstance(descriptors,tuple)
            with self.assertRaises(PlatformError) as caught:
                with self.v._lease(self.ref,time.monotonic(),wait=False):self.fail('Private guard was not held')
            self.assertEqual(caught.exception.code,'GATEWAY_EXECUTOR_ACTIVE')
            self.assertTrue(all(os.fstat(fd).st_ino>0 for fd in descriptors));observed.append(True)
            return original(payload,**kwargs)
        with patch.object(transport,'exchange',side_effect=guarded):
            try:
                client.discover();self.assertEqual(client.call('read',{})['content'][0]['text'],'Fictional result')
            finally:self.assertEqual(client.close()['outcome'],'closed')
        self.assertGreaterEqual(len(observed),4)
    def test_grant_history_is_immutable_and_secret_free(self):
        values=json.dumps([dict(r) for r in self.v.db.execute('SELECT * FROM upstream_grant_revisions')])
        self.assertNotIn(self.f.tokens.access_token,values);self.assertNotIn(self.f.tokens.refresh_token,values)
        with self.assertRaises(sqlite3.IntegrityError):self.v.db.execute('UPDATE upstream_grant_revisions SET created_at=0')
    def test_older_open_connection_cannot_mutate_upgraded_credentials(self):
        old=sqlite3.connect(self.v.path,isolation_level=None)
        try:
            with self.assertRaises(sqlite3.OperationalError):old.execute("UPDATE upstream_credentials SET state='ready'")
            self.assertEqual(old.execute('PRAGMA user_version').fetchone()[0],2)
        finally:old.close()
    def test_missing_extension_on_version_two_is_not_recreated(self):
        self.v.db.execute('DROP TABLE upstream_grants_metadata')
        with self.assertRaises(ValueError):self.f.open()
    def test_install_rolls_back_tokens_and_identity_together(self):
        old=self.status();before=dict(self.v.db.execute('SELECT * FROM upstream_credentials').fetchone())
        with patch.object(self.v,'_new_grant',side_effect=RuntimeError('Synthetic identity commit failure')):
            with self.assertRaises(RuntimeError):self.v.install(self.owner,self.ref,self.client,self.f.tokens,expected_revision=old['revision'])
        self.assertEqual(dict(self.v.db.execute('SELECT * FROM upstream_credentials').fetchone()),before)
        self.assertEqual(self.status()['grant_id'],old['grant_id'])
    def test_code_exchange_identity_commit_failure_is_uncertain_without_replacing_old_grant(self):
        old=self.status();pending=self.v.begin_authorization(self.owner,self.ref,self.client,callback='https://callback.invalid/return',requested_scopes=['read'],expected_revision=old['revision'])
        row=self.v.db.execute('SELECT state_value FROM upstream_authorizations WHERE id=?',(pending['pending_id'],)).fetchone();self.f.f.current='c'*32
        with patch.object(self.v,'_new_grant',side_effect=RuntimeError('Synthetic identity commit failure')):
            with self.assertRaises(RuntimeError):self.v.complete_authorization(self.owner,pending['pending_id'],self.client,{'state':row['state_value'],'iss':self.client.issuer,'code':'fictional-code'},deadline=time.monotonic()+5)
        status=self.status();self.assertEqual(status['state'],'uncertain');self.assertEqual(status['grant_id'],old['grant_id'])
        self.assertEqual(self.v.db.execute('SELECT access_value FROM upstream_credentials').fetchone()[0],self.f.tokens.access_token)
        self.assertEqual(self.v.db.execute('SELECT state FROM upstream_authorizations').fetchone()[0],'uncertain')
    def test_duplicate_open_file_description_keeps_guard_after_parent_context(self):
        resolver=self.pinned();token=self.resolve(resolver);duplicate=None
        try:
            with resolver.request_guard(self.ref,self.client.resource,token,deadline=time.monotonic()+1) as lease:duplicate=os.dup(lease.fd)
            self.error('GATEWAY_EXECUTOR_ACTIVE',lambda:self.v.recovery_preview(self.owner,self.ref))
        finally:
            if duplicate is not None:os.close(duplicate)
        with self.v._lease(self.ref,time.monotonic()+1) as lease:lease.check()
