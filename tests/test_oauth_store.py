"""Fictional account-bound consent; no providers, external requests or real tokens."""
import tempfile
import unittest
from pathlib import Path
from urllib.parse import parse_qs,urlsplit
from seraph_platform import PlatformStore,Session
from seraph_platform.core import TokenScopeError,request_authority,PlatformError
from seraph_platform.web_auth import WebAccounts
from seraph_platform.oauth_store import OAuthStore,OAuthError,hashed,pkce
from seraph_platform.service import ToolService,Credential


class OAuthFixture(unittest.TestCase):
    def setUp(self):
        scratch=Path(__file__).resolve().parents[1]/'artifacts/oauth-tests';scratch.mkdir(parents=True,exist_ok=True)
        self.tmp=tempfile.TemporaryDirectory(dir=scratch);self.addCleanup(self.tmp.cleanup)
        self.now=1800000000
        self.store=PlatformStore(Path(self.tmp.name)/'knowledge.db',clock=lambda:self.now);self.addCleanup(self.store.close)
        self.owner=Session(self.store.bootstrap('Fictional','Owner')['principal_id'])
        self.scope=self.store.create_scope(self.owner,'Selected');self.other=self.store.create_scope(self.owner,'Excluded')
        self.a=WebAccounts(Path(self.tmp.name)/'accounts.db',clock=lambda:self.now);self.addCleanup(lambda:self.a.close())
        self.a.create('admin','fictional-password-123',principal_id=self.owner.principal_id,scope_ids=[self.scope,self.other])
        self.cookie=self.a.login('admin','fictional-password-123');self.identity=self.a.session(self.cookie)
        self.oauth=self.open();self.addCleanup(lambda:self.oauth.close())
        self.client=self.oauth.register({'client_name':'Fictional client','redirect_uris':['http://127.0.0.1:4000/callback']})['client_id']
        self.verifier='v'*43
    def open(self,**kwargs):
        return OAuthStore(self.store,self.a,issuer='https://fictional.invalid',owner_principal_id=self.owner.principal_id,allow_registration=True,**kwargs)
    def begin(self,**kwargs):
        return self.oauth.begin({'response_type':'code','client_id':self.client,'redirect_uri':'http://127.0.0.1:4001/callback','code_challenge':pkce(self.verifier),'code_challenge_method':'S256','state':'fictional state','resource':self.oauth.resource,**kwargs})
    def code(self,scope='mcp:read'):
        nonce=self.begin(scope=scope);plan=self.oauth.consent(self.identity,nonce)
        uri=self.oauth.approve(self.identity,nonce,scope_ids=[self.scope],approved_scopes=[scope],plan_digest=plan['plan_digest'],allow=True)
        query=parse_qs(urlsplit(uri).query);self.assertEqual(query['state'],['fictional state']);return query['code'][0]
    def exchange(self,code=None,**kwargs):
        return self.oauth.token({'grant_type':'authorization_code','client_id':self.client,'redirect_uri':'http://127.0.0.1:4001/callback','code_verifier':self.verifier,'code':code or self.code(),'resource':self.oauth.resource,**kwargs})
    def refresh(self,token,**kwargs):
        return self.oauth.token({'grant_type':'refresh_token','client_id':self.client,'refresh_token':token,'resource':self.oauth.resource,**kwargs})
    def assert_error(self,expected,fn):
        with self.assertRaises(OAuthError) as caught:fn()
        self.assertEqual(caught.exception.error,expected)


class OAuthTests(OAuthFixture):
    def test_complete_flow_hash_only_and_account_reopen(self):
        code=self.code();tokens=self.exchange(code);credential=self.oauth.credential(hashed(tokens['access_token']))
        self.assertEqual(credential.permissions,frozenset({'read'}));self.assertEqual(credential.scope_ids,frozenset({self.scope}))
        for value in (code,tokens['access_token'],tokens['refresh_token'],self.verifier):self.assertNotIn(value.encode(),self.a.path.read_bytes())
        self.oauth.close();self.a.close();self.a=WebAccounts(self.a.path,clock=lambda:self.now);self.oauth=self.open()
        self.assertEqual(self.a.db.execute('PRAGMA user_version').fetchone()[0],2)
        self.assertEqual(self.a.session(self.cookie)['username'],'admin');self.assertIsNotNone(self.oauth.credential(credential.digest))
    def test_wrong_proof_resource_redirect_do_not_consume_code(self):
        code=self.code()
        for kwargs,error in [({'code_verifier':'x'*43},'invalid_grant'),({'resource':'https://wrong.invalid/mcp'},'invalid_target'),({'redirect_uri':'http://127.0.0.1:9999/callback'},'invalid_grant')]:self.assert_error(error,lambda:self.exchange(code,**kwargs))
        self.exchange(code)
    def test_code_reuse_revokes_issued_family(self):
        code=self.code();tokens=self.exchange(code);self.assert_error('invalid_grant',lambda:self.exchange(code))
        self.assertIsNone(self.oauth.credential(hashed(tokens['access_token'])))
        self.assert_error('invalid_grant',lambda:self.refresh(tokens['refresh_token']))
    def test_refresh_rotation_reuse_revokes_new_access(self):
        first=self.exchange();second=self.refresh(first['refresh_token']);self.assertNotEqual(first['refresh_token'],second['refresh_token'])
        self.assertIsNotNone(self.oauth.credential(hashed(second['access_token'])))
        self.assert_error('invalid_grant',lambda:self.refresh(first['refresh_token']))
        self.assertIsNone(self.oauth.credential(hashed(second['access_token'])))
    def test_absolute_ninety_day_expiry_never_slides(self):
        first=self.exchange();expiry=self.oauth.db.execute('SELECT expires_at FROM oauth_families').fetchone()[0]
        self.now+=89*86400;second=self.refresh(first['refresh_token'])
        self.assertEqual(self.oauth.db.execute('SELECT max(expires_at) FROM oauth_refresh').fetchone()[0],expiry)
        self.now=expiry;self.assert_error('invalid_grant',lambda:self.refresh(second['refresh_token']))
    def test_access_expires_without_invalidating_refresh(self):
        tokens=self.exchange();self.now+=900;self.assertIsNone(self.oauth.credential(hashed(tokens['access_token'])));self.refresh(tokens['refresh_token'])
    def test_read_ceiling_admin_owner_cannot_write_and_context_restored(self):
        tokens=self.exchange();service=ToolService(self.store,[],credential_lookup=self.oauth.credential)
        credential=service.authenticate('Bearer '+tokens['access_token'])
        with request_authority(credential.scope_ids,credential.permissions):
            with self.assertRaises(TokenScopeError):self.store._authorize(self.owner,self.scope,'write')
            with self.assertRaises(TokenScopeError):self.store._admin(self.owner)
            with self.assertRaises(PlatformError):self.store._authorize(self.owner,self.other,'read')
            with request_authority([self.scope,self.other],{'read','write','admin'}):
                with self.assertRaises(TokenScopeError):self.store._admin(self.owner)
        self.store._admin(self.owner);self.store._authorize(self.owner,self.other,'write')
    def test_reset_password_and_client_revision_invalidate_tokens(self):
        first=self.exchange();self.a.reset_password('admin','different-fictional-password');self.assertIsNone(self.oauth.credential(hashed(first['access_token'])))
        self.identity=self.a.session(self.a.login('admin','different-fictional-password'));second=self.exchange()
        self.oauth.client_enabled(self.owner,self.client,enabled=False,expected_revision=1)
        self.oauth.client_enabled(self.owner,self.client,enabled=True,expected_revision=2)
        self.assertIsNone(self.oauth.credential(hashed(second['access_token'])))
    def test_consent_requires_current_session_digest_and_plan(self):
        nonce=self.begin();plan=self.oauth.consent(self.identity,nonce)
        second=self.a.session(self.a.login('admin','fictional-password-123'))
        self.assert_error('consent_changed',lambda:self.oauth.approve(second,nonce,scope_ids=[self.scope],approved_scopes=['mcp:read'],plan_digest=plan['plan_digest'],allow=True))
        self.assertEqual(self.oauth.db.execute('SELECT count(*) FROM oauth_codes').fetchone()[0],0)
    def test_deny_once_no_code_no_expansion(self):
        nonce=self.begin();plan=self.oauth.consent(self.identity,nonce)
        self.assert_error('invalid_scope',lambda:self.oauth.approve(self.identity,nonce,scope_ids=[self.scope],approved_scopes=['mcp:admin'],plan_digest=plan['plan_digest'],allow=True))
        uri=self.oauth.approve(self.identity,nonce,scope_ids=[],approved_scopes=[],plan_digest=plan['plan_digest'],allow=False)
        self.assertEqual(parse_qs(urlsplit(uri).query)['error'],['access_denied'])
        self.assert_error('invalid_request',lambda:self.oauth.consent(self.identity,nonce))
    def test_exact_redirect_and_mandatory_pkce_resource(self):
        for kwargs,error in [({'redirect_uri':'https://attacker.invalid/callback'},'invalid_redirect_uri'),({'redirect_uri':'http://localhost:4000/callback'},'invalid_redirect_uri'),({'code_challenge_method':'plain'},'invalid_request'),({'resource':None},'invalid_target')]:self.assert_error(error,lambda:self.begin(**kwargs))
    def test_deduplicate_no_secret_redisclosure_and_bad_metadata(self):
        original=self.oauth.register({'client_name':'Different name','redirect_uris':['http://127.0.0.1:4000/callback']})
        self.assertEqual(original['client_id'],self.client);self.assertEqual(original['client_name'],'Fictional client')
        secret=self.oauth.register({'redirect_uris':['https://client.invalid/callback'],'token_endpoint_auth_method':'client_secret_basic'})['client_secret']
        self.assertNotIn(secret.encode(),self.a.path.read_bytes())
        self.assert_error('client_already_registered',lambda:self.oauth.register({'redirect_uris':['https://client.invalid/callback'],'token_endpoint_auth_method':'client_secret_basic'}))
        self.assert_error('invalid_client_metadata',lambda:self.oauth.register({'redirect_uris':[[]]}))
    def test_revocation_idempotent_and_owner_binding(self):
        tokens=self.exchange();params={'client_id':self.client,'token':tokens['access_token']};self.oauth.revoke(params);self.oauth.revoke(params)
        self.assertIsNone(self.oauth.credential(hashed(tokens['access_token'])))
        with self.assertRaises(ValueError):OAuthStore(self.store,self.a,issuer='https://different.invalid',owner_principal_id=self.owner.principal_id)
    def test_scope_removed_invalidates_existing_credential(self):
        tokens=self.exchange();self.a.db.execute('UPDATE accounts SET scopes_json=?',('["'+self.other+'"]',))
        self.assertIsNone(self.oauth.credential(hashed(tokens['access_token'])))

    def test_registration_is_opt_in_and_confidential_client_requires_secret(self):
        self.oauth.close();self.oauth=OAuthStore(self.store,self.a,issuer='https://fictional.invalid',owner_principal_id=self.owner.principal_id)
        self.assert_error('registration_not_supported',lambda:self.oauth.register({'redirect_uris':['https://blocked.invalid/cb']}))
        metadata={'redirect_uris':['https://confidential.invalid/cb'],'token_endpoint_auth_method':'client_secret_post'}
        registered=self.oauth.register(metadata,session=self.owner,client_id='existing-confidential')
        nonce=self.oauth.begin({'response_type':'code','client_id':registered['client_id'],'redirect_uri':'https://confidential.invalid/cb','code_challenge':pkce(self.verifier),'code_challenge_method':'S256','resource':self.oauth.resource})
        plan=self.oauth.consent(self.identity,nonce)
        uri=self.oauth.approve(self.identity,nonce,scope_ids=[self.scope],approved_scopes=['mcp:read'],plan_digest=plan['plan_digest'],allow=True)
        params={'grant_type':'authorization_code','client_id':registered['client_id'],'redirect_uri':'https://confidential.invalid/cb','code':parse_qs(urlsplit(uri).query)['code'][0],'code_verifier':self.verifier,'resource':self.oauth.resource}
        self.assert_error('invalid_client',lambda:self.oauth.token(params))
        self.assert_error('invalid_client',lambda:self.oauth.token(params,auth_method='client_secret_post',client_secret='incorrect'))
        tokens=self.oauth.token(params,auth_method='client_secret_post',client_secret=registered['client_secret']);self.assertIsNotNone(self.oauth.credential(hashed(tokens['access_token'])))
    def test_refresh_scope_cannot_expand_and_grant_pages_are_complete(self):
        tokens=self.exchange();self.assert_error('invalid_scope',lambda:self.refresh(tokens['refresh_token'],scope='mcp:admin'))
        self.refresh(tokens['refresh_token']);self.exchange()
        first=self.oauth.grants(self.identity,limit=1);second=self.oauth.grants(self.identity,limit=1,after=first['next_after'])
        self.assertEqual(len(first['items']),1);self.assertEqual(len(second['items']),1);self.assertNotEqual(first['items'][0]['grant_id'],second['items'][0]['grant_id']);self.assertIsNone(second['next_after'])
    def test_pending_expiry_pruning_and_immutable_audit(self):
        import sqlite3
        nonce=self.begin();self.now+=301;self.assert_error('invalid_request',lambda:self.oauth.consent(self.identity,nonce));self.begin()
        self.assertEqual(self.oauth.db.execute('SELECT count(*) FROM oauth_requests').fetchone()[0],1)
        with self.assertRaises(sqlite3.IntegrityError):self.oauth.db.execute('DELETE FROM oauth_audit')

    def test_concurrent_refresh_detects_reuse_and_commits_revocation(self):
        from concurrent.futures import ThreadPoolExecutor
        import threading
        tokens=self.exchange();barrier=threading.Barrier(2)
        def refresh():
            barrier.wait(3)
            try:return self.refresh(tokens['refresh_token'])
            except OAuthError as error:return error.error
        with ThreadPoolExecutor(max_workers=2) as pool:results=list(pool.map(lambda _:refresh(),range(2)))
        self.assertEqual(sum(isinstance(v,dict) for v in results),1);self.assertIn('invalid_grant',results)
        issued=next(v for v in results if isinstance(v,dict));self.assertIsNone(self.oauth.credential(hashed(issued['access_token'])))

    def test_client_management_preview_is_readonly_and_invalidates_existing_tokens(self):
        tokens=self.exchange();before=self.oauth.db.total_changes
        plan=self.oauth.client_plan(self.identity,self.client,enabled=False,expected_revision=1)
        self.assertEqual(self.oauth.db.total_changes,before);self.assertEqual(plan['grants_active'],1)
        self.assertNotIn('secret_hash',str(plan));self.assertNotIn(tokens['access_token'],str(plan))
        self.oauth.client_apply(self.identity,self.client,enabled=False,expected_revision=1,plan_digest=plan['plan_digest'])
        self.assertIsNone(self.oauth.credential(hashed(tokens['access_token'])))
        plan=self.oauth.client_plan(self.identity,self.client,enabled=True,expected_revision=2)
        self.oauth.client_apply(self.identity,self.client,enabled=True,expected_revision=2,plan_digest=plan['plan_digest'])
        self.assertIsNone(self.oauth.credential(hashed(tokens['access_token'])))
    def test_client_management_rejects_changed_activity_or_other_cookie(self):
        tokens=self.exchange();plan=self.oauth.client_plan(self.identity,self.client,enabled=False,expected_revision=1)
        self.now+=1;self.refresh(tokens['refresh_token'])
        self.assert_error('consent_changed',lambda:self.oauth.client_apply(self.identity,self.client,enabled=False,expected_revision=1,plan_digest=plan['plan_digest']))
        plan=self.oauth.client_plan(self.identity,self.client,enabled=False,expected_revision=1)
        other=self.a.session(self.a.login('admin','fictional-password-123'))
        self.assert_error('consent_changed',lambda:self.oauth.client_apply(other,self.client,enabled=False,expected_revision=1,plan_digest=plan['plan_digest']))
    def test_ordinary_user_can_only_manage_own_grants_not_clients(self):
        agent=Session(self.store.provision_principal(self.owner,'Fictional reader'));self.store.set_grants(self.owner,agent.principal_id,self.scope,['read'])
        self.a.create('reader','fictional-password-123',principal_id=agent.principal_id,scope_ids=[self.scope]);identity=self.a.session(self.a.login('reader','fictional-password-123'))
        self.assertFalse(self.oauth.management(identity)['is_owner']);self.assertEqual(self.oauth.grants(identity)['items'],[])
        with self.assertRaises(PlatformError):self.oauth.client_plan(identity,self.client,enabled=False,expected_revision=1)
        self.exchange();grant=self.oauth.grants(self.identity)['items'][0]['grant_id']
        self.assert_error('invalid_request',lambda:self.oauth.revoke_grant(identity,grant))

if __name__=='__main__':unittest.main()
