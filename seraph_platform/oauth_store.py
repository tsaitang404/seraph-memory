"""Local account-bound OAuth codes, explicit consent and rotating hashed tokens.

This is inbound authorization only. It creates no external providers and never
forwards client tokens to upstream MCP servers. Existing account/grant rows stay unchanged.
"""
import base64,hashlib,hmac,json,re,secrets,sqlite3,threading
from contextlib import contextmanager
from pathlib import Path
from urllib.parse import urlsplit,urlencode,parse_qsl
from .core import Session,PlatformError,identifier,encode,digest

SCOPES={'mcp:read':frozenset({'read'}),'mcp:write':frozenset({'read','write','accept','work'}),'mcp:admin':frozenset({'read','write','accept','work','maintenance','admin'})}
class OAuthError(Exception):
    def __init__(self,error,status=400):super().__init__(error);self.error=error;self.status=status

def hashed(value):return hashlib.sha256(value.encode()).hexdigest()
def opaque(value):return isinstance(value,str) and bool(re.fullmatch(r'[A-Za-z0-9_-]{40,160}',value))
def pkce(value):return base64.urlsafe_b64encode(hashlib.sha256(value.encode()).digest()).decode().rstrip('=')
def scope_set(value,default=False):
    if value is None and default:return ['mcp:read']
    if not isinstance(value,str) or len(value)>200 or not value.split() or any(v not in SCOPES for v in value.split()) or len(set(value.split()))!=len(value.split()):raise OAuthError('invalid_scope')
    return sorted(value.split())
def redirect_uri(value):
    if not isinstance(value,str) or not 1<=len(value)<=2048 or any(not 33<=ord(c)<=126 for c in value):raise OAuthError('invalid_redirect_uri')
    try:u=urlsplit(value);port=u.port
    except ValueError:raise OAuthError('invalid_redirect_uri') from None
    if (not u.hostname or u.username is not None or u.password is not None or u.fragment or u.scheme not in ('https','http') or u.scheme=='http' and u.hostname not in ('127.0.0.1','::1') or any(k in ('code','state','error','error_description','iss') for k,v in parse_qsl(u.query,keep_blank_values=True))):raise OAuthError('invalid_redirect_uri')
    return value

def redirect_matches(value,registered):
    if value in registered:return True
    u=urlsplit(value)
    if u.scheme!='http' or u.hostname not in ('127.0.0.1','::1'):return False
    return any((lambda v:(v.scheme,v.hostname,v.path,v.query)==(u.scheme,u.hostname,u.path,u.query))(urlsplit(r)) for r in registered)


class OAuthStore:
    def __init__(self,store,accounts,*,issuer,owner_principal_id,resource_uri=None,allow_registration=False,access_seconds=900,refresh_days=90):
        if not isinstance(issuer,str):raise ValueError('Use an exact HTTPS issuer origin')
        u=urlsplit(issuer)
        try:u.port
        except ValueError:raise ValueError('Use an exact HTTPS issuer origin') from None
        if (u.scheme!='https' or not u.hostname or u.username or u.password or u.path or u.query or u.fragment or issuer!=f'https://{u.netloc}' or any(ord(c)<=32 for c in issuer)):raise ValueError('Use an exact HTTPS issuer origin')
        if type(allow_registration) is not bool or type(access_seconds) is not int or not 60<=access_seconds<=3600 or type(refresh_days) is not int or not 1<=refresh_days<=90:raise ValueError('Use explicit bounded OAuth lifetimes and registration flag')
        self.store=store;self.accounts=accounts;self.issuer=issuer;self.resource=resource_uri or issuer+'/mcp';redirect_uri(self.resource)
        if urlsplit(self.resource).scheme!='https' or urlsplit(self.resource).query:raise ValueError('Use an exact HTTPS protected resource URI')
        self.owner=owner_principal_id;self.workspace=store._admin(Session(self.owner))['workspace_id'];self.clock=accounts.clock;self.allow_registration=allow_registration;self.access_seconds=access_seconds;self.refresh_seconds=refresh_days*86400;self._lock=threading.RLock()
        self.db=sqlite3.connect(accounts.path,isolation_level=None,check_same_thread=False,timeout=5);self.db.row_factory=sqlite3.Row;self.db.execute('PRAGMA foreign_keys=ON');self.db.execute('PRAGMA busy_timeout=5000');self.db.execute('PRAGMA synchronous=FULL')
        definition=Path(__file__).with_name('oauth_schema.sql').read_text();schema_hash=hashlib.sha256(definition.encode()).hexdigest()
        try:
            with self.transaction():
                version=self.db.execute('PRAGMA user_version').fetchone()[0]
                if version==1:
                    statement=''
                    for line in definition.splitlines(True):
                        statement+=line
                        if sqlite3.complete_statement(statement):self.db.execute(statement);statement=''
                    if statement.strip():raise ValueError('Incomplete OAuth schema')
                    self.db.executemany('INSERT INTO oauth_metadata VALUES (?,?)',[('schema',schema_hash),('issuer',issuer),('resource',self.resource),('owner',self.owner),('workspace',self.workspace)]);self.db.execute('PRAGMA user_version=2')
                elif version!=2:raise ValueError('Existing platform accounts are required')
                metadata={r[0]:r[1] for r in self.db.execute('SELECT key,value FROM oauth_metadata')}
                if metadata!={'schema':schema_hash,'issuer':issuer,'resource':self.resource,'owner':self.owner,'workspace':self.workspace}:raise ValueError('Existing OAuth issuer binding or schema differs; reuse the original configuration')
        except BaseException:self.db.close();raise
    def close(self):
        with self._lock:self.db.close()
    @contextmanager
    def transaction(self):
        # Same order as resource authorization: platform lock, then auth store.
        with self.store._lock,self._lock:
            self.db.execute('BEGIN IMMEDIATE')
            try:yield;self.db.commit()
            except BaseException:self.db.rollback();raise
    def _audit(self,kind,client=None,username=None,family=None):self.db.execute('INSERT INTO oauth_audit VALUES (?,?,?,?,?,?)',(identifier(),kind,client,username,family,self.clock()))
    def _owner(self,session):
        self.store._admin(session)
        if session.principal_id!=self.owner:raise OAuthError('access_denied',403)
    def metadata(self):
        return {'issuer':self.issuer,'authorization_endpoint':self.issuer+'/authorize','token_endpoint':self.issuer+'/token','revocation_endpoint':self.issuer+'/revoke','response_types_supported':['code'],'grant_types_supported':['authorization_code','refresh_token'],'code_challenge_methods_supported':['S256'],'token_endpoint_auth_methods_supported':['none','client_secret_post','client_secret_basic'],'scopes_supported':list(SCOPES),'authorization_response_iss_parameter_supported':True,**({'registration_endpoint':self.issuer+'/register'} if self.allow_registration else {})}
    def resource_metadata(self):return {'resource':self.resource,'authorization_servers':[self.issuer],'scopes_supported':list(SCOPES),'bearer_methods_supported':['header']}
    def _client(self,key):
        if not isinstance(key,str) or not re.fullmatch('[A-Za-z0-9_-]{1,160}',key):raise OAuthError('invalid_client',401)
        row=self.db.execute('SELECT * FROM oauth_clients WHERE id=? AND enabled=1',(key,)).fetchone()
        if row is None:raise OAuthError('invalid_client',401)
        return row
    def register(self,metadata,*,session=None,client_id=None):
        if not isinstance(metadata,dict) or set(metadata)-{'client_name','redirect_uris','token_endpoint_auth_method','grant_types','response_types'}:raise OAuthError('invalid_client_metadata')
        name=metadata.get('client_name','MCP client');uris=metadata.get('redirect_uris');method=metadata.get('token_endpoint_auth_method','none')
        if (not isinstance(name,str) or not 1<=len(name)<=100 or any(ord(c)<32 for c in name) or not isinstance(uris,list) or not 1<=len(uris)<=10 or any(not isinstance(v,str) for v in uris) or len(set(uris))!=len(uris) or method not in ('none','client_secret_post','client_secret_basic') or metadata.get('grant_types',['authorization_code','refresh_token'])!=['authorization_code','refresh_token'] or metadata.get('response_types',['code'])!=['code']):raise OAuthError('invalid_client_metadata')
        uris=sorted(redirect_uri(uri) for uri in uris);fingerprint=digest(uris)
        if client_id is not None and (not isinstance(client_id,str) or not re.fullmatch('[A-Za-z0-9_-]{1,160}',client_id)):raise OAuthError('invalid_client_metadata')
        with self.transaction():
            if session is None:
                if not self.allow_registration:raise OAuthError('registration_not_supported',403)
            else:self._owner(session)
            existing=self.db.execute('SELECT * FROM oauth_clients WHERE redirect_digest=?',(fingerprint,)).fetchone()
            if existing:
                if not existing['enabled'] or existing['auth_method']!=method or client_id is not None and client_id!=existing['id']:raise OAuthError('invalid_client_metadata')
                if method!='none':raise OAuthError('client_already_registered')
                return self._client_result(existing)
            if self.db.execute('SELECT count(*) FROM oauth_clients').fetchone()[0]>=100:raise OAuthError('registration_limit',429)
            if client_id is not None and self.db.execute('SELECT 1 FROM oauth_clients WHERE id=?',(client_id,)).fetchone():raise OAuthError('invalid_client_metadata')
            key=client_id or 'seraph_'+secrets.token_urlsafe(18);secret=None if method=='none' else secrets.token_urlsafe(32)
            self.db.execute('INSERT INTO oauth_clients VALUES (?,?,?,?,?,?,1,1,?)',(key,name,encode(uris),fingerprint,method,None if secret is None else hashed(secret),self.clock()));self._audit('client_registered',key)
            result=self._client_result(self._client(key))
            if secret is not None:result['client_secret']=secret;result['client_secret_expires_at']=0
            return result
    def _client_result(self,row):return {'client_id':row['id'],'client_name':row['name'],'redirect_uris':json.loads(row['redirects_json']),'token_endpoint_auth_method':row['auth_method'],'grant_types':['authorization_code','refresh_token'],'response_types':['code']}
    def clients(self,session,*,after='',limit=25):
        if not isinstance(after,str) or type(limit) is not int or not 1<=limit<=100:raise OAuthError('invalid_request')
        with self.transaction():
            self._owner(session);rows=self.db.execute('SELECT * FROM oauth_clients WHERE id>? ORDER BY id LIMIT ?',(after,limit+1)).fetchall()
            return {'items':[{**self._client_result(r),'revision':r['revision'],'enabled':bool(r['enabled'])} for r in rows[:limit]],'next_after':rows[limit-1]['id'] if len(rows)>limit else None}
    def client_enabled(self,session,client_id,*,enabled,expected_revision):
        if type(enabled) is not bool or type(expected_revision) is not int:raise OAuthError('invalid_request')
        with self.transaction():
            self._owner(session);row=self.db.execute('SELECT * FROM oauth_clients WHERE id=?',(client_id,)).fetchone()
            if row is None or row['revision']!=expected_revision:raise OAuthError('revision_conflict',409)
            self.db.execute('UPDATE oauth_clients SET enabled=?,revision=revision+1 WHERE id=?',(int(enabled),client_id));self._audit('client_enabled' if enabled else 'client_disabled',client_id)
    def management(self,identity):
        with self.transaction():
            account=self._identity(identity)
            return {'enabled':True,'resource':self.resource,'access_seconds':self.access_seconds,'refresh_days':self.refresh_seconds//86400,'registration_enabled':self.allow_registration,'is_owner':account['principal_id']==self.owner and bool(self.store._principal(Session(account['principal_id']))['admin'])}
    def _client_plan(self,identity,client_id,enabled,expected_revision):
        account=self._identity(identity);self._owner(Session(account['principal_id']))
        if type(enabled) is not bool or type(expected_revision) is not int or not isinstance(client_id,str):raise OAuthError('invalid_request')
        row=self.db.execute('SELECT * FROM oauth_clients WHERE id=?',(client_id,)).fetchone()
        if row is None or row['revision']!=expected_revision:raise OAuthError('revision_conflict',409)
        families=self.db.execute('SELECT * FROM oauth_families WHERE client_id=? ORDER BY id',(client_id,)).fetchall()
        active=sum(not f['revoked'] and f['expires_at']>self.clock() and self._live(f) for f in families)
        latest=self.db.execute('SELECT max(created_at) FROM oauth_audit WHERE client_id=?',(client_id,)).fetchone()[0]
        plan={'client':{**self._client_result(row),'enabled':bool(row['enabled']),'revision':row['revision']},'enabled':enabled,'expected_revision':expected_revision,'grants_total':len(families),'grants_active':active,'authorizations':[{'grant_id':f['id'],'username':f['username'],'scope_ids':json.loads(f['spaces_json']),'scopes':json.loads(f['scopes_json']),'expires_at':f['expires_at'],'active':not f['revoked'] and f['expires_at']>self.clock() and self._live(f)} for f in families],'last_authorization_activity':latest,'existing_grants_will_be_invalidated':True}
        binding=digest({'plan':plan,'families':[dict(f) for f in families],'session':identity['digest'],'account_revision':account['revision']})
        return {**plan,'plan_digest':binding}
    def client_plan(self,identity,client_id,*,enabled,expected_revision):
        with self.transaction():return self._client_plan(identity,client_id,enabled,expected_revision)
    def client_apply(self,identity,client_id,*,enabled,expected_revision,plan_digest):
        with self.transaction():
            plan=self._client_plan(identity,client_id,enabled,expected_revision)
            if not isinstance(plan_digest,str) or not hmac.compare_digest(plan['plan_digest'],plan_digest):raise OAuthError('consent_changed',409)
            self.db.execute('UPDATE oauth_clients SET enabled=?,revision=revision+1 WHERE id=?',(int(enabled),client_id));self._audit('client_enabled' if enabled else 'client_disabled',client_id,identity['username'])
            return {'client_id':client_id,'enabled':enabled,'revision':expected_revision+1}
    def begin(self,params):
        if not isinstance(params,dict) or set(params)-{'response_type','client_id','redirect_uri','code_challenge','code_challenge_method','state','scope','resource'}:raise OAuthError('invalid_request')
        if params.get('response_type')!='code':raise OAuthError('unsupported_response_type')
        challenge=params.get('code_challenge');state=params.get('state','')
        if params.get('code_challenge_method')!='S256' or not isinstance(challenge,str) or not re.fullmatch('[A-Za-z0-9_-]{43}',challenge) or not isinstance(state,str) or len(state)>2048 or any(not 32<=ord(c)<=126 for c in state):raise OAuthError('invalid_request')
        if params.get('resource')!=self.resource:raise OAuthError('invalid_target')
        uri=redirect_uri(params.get('redirect_uri'));scopes=scope_set(params.get('scope'),default=True)
        with self.transaction():
            client=self._client(params.get('client_id'))
            if not redirect_matches(uri,json.loads(client['redirects_json'])):raise OAuthError('invalid_redirect_uri')
            self.db.execute("UPDATE oauth_requests SET state='' WHERE expires_at<=?",(self.clock(),))
            self.db.execute('DELETE FROM oauth_requests WHERE expires_at<=? AND NOT EXISTS (SELECT 1 FROM oauth_codes c WHERE c.request_digest=oauth_requests.digest)',(self.clock(),))
            pending=self.db.execute('SELECT count(*) FROM oauth_requests WHERE expires_at>? AND completed=0',(self.clock(),)).fetchone()[0]
            if pending>=200:raise OAuthError('request_limit',429)
            nonce=secrets.token_urlsafe(32);now=self.clock();self.db.execute('INSERT INTO oauth_requests VALUES (?,?,?,?,?,?,?,?,?,?,0)',(hashed(nonce),client['id'],client['revision'],uri,challenge,state,self.resource,encode(scopes),now,now+300));return nonce
    def _pending(self,nonce):
        if not opaque(nonce):raise OAuthError('invalid_request')
        row=self.db.execute('SELECT * FROM oauth_requests WHERE digest=? AND expires_at>? AND completed=0',(hashed(nonce),self.clock())).fetchone()
        if row is None:raise OAuthError('invalid_request')
        client=self._client(row['client_id'])
        if client['revision']!=row['client_revision']:raise OAuthError('invalid_request')
        return row,client
    def _identity(self,identity):
        if not isinstance(identity,dict) or not isinstance(identity.get('digest'),str):raise OAuthError('login_required',401)
        row=self.db.execute('SELECT a.* FROM accounts a JOIN web_sessions s ON s.username=a.username WHERE s.digest=? AND s.expires_at>? AND a.enabled=1 AND a.revision=s.account_revision',(identity['digest'],self.clock())).fetchone()
        if row is None or row['username']!=identity.get('username'):raise OAuthError('login_required',401)
        p=self.store._principal(Session(row['principal_id']))
        if p['workspace_id']!=self.workspace:raise OAuthError('access_denied',403)
        return row
    def _consent(self,identity,nonce):
        request,client=self._pending(nonce);account=self._identity(identity);scopes=json.loads(request['scopes_json']);principal=Session(account['principal_id']);spaces=[]
        if 'mcp:admin' in scopes and not self.store._principal(principal)['admin']:raise OAuthError('invalid_scope')
        for key in json.loads(account['scopes_json']):
            try:self.store._authorize(principal,key,'read')
            except PlatformError:continue
            name=self.store.db.execute('SELECT name FROM scopes WHERE id=?',(key,)).fetchone()[0];spaces.append({'scope_id':key,'name':name})
        plan={'request_id':nonce,'client_id':client['id'],'client_name':client['name'],'redirect_uri':request['redirect_uri'],'resource':self.resource,'requested_scopes':scopes,'spaces':spaces,'username':account['username'],'account_revision':account['revision'],'expires_at':request['expires_at']}
        binding=digest({'plan':plan,'session_digest':identity['digest']});return plan,binding,request,account
    def consent(self,identity,nonce):
        with self.transaction():
            plan,binding,_,_=self._consent(identity,nonce);return {**plan,'plan_digest':binding}
    def approve(self,identity,nonce,*,scope_ids,approved_scopes,plan_digest,allow):
        if type(allow) is not bool or not isinstance(scope_ids,list) or any(not isinstance(v,str) for v in scope_ids) or len(set(scope_ids))!=len(scope_ids) or not isinstance(approved_scopes,list) or any(not isinstance(v,str) or v not in SCOPES for v in approved_scopes) or len(set(approved_scopes))!=len(approved_scopes):raise OAuthError('invalid_request')
        with self.transaction():
            plan,binding,request,account=self._consent(identity,nonce)
            if binding!=plan_digest:raise OAuthError('consent_changed',409)
            if not set(scope_ids)<={v['scope_id'] for v in plan['spaces']} or not set(approved_scopes)<=set(plan['requested_scopes']):raise OAuthError('invalid_scope')
            if allow and (not scope_ids or not approved_scopes):raise OAuthError('invalid_scope')
            self.db.execute("UPDATE oauth_requests SET completed=1,state='' WHERE digest=?",(request['digest'],));state=request['state']
            result={'error':'access_denied','state':state,'iss':self.issuer}
            if allow:
                code=secrets.token_urlsafe(32);now=self.clock();self.db.execute('INSERT INTO oauth_codes VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,0)',(hashed(code),request['digest'],client_id:=request['client_id'],request['client_revision'],request['redirect_uri'],request['challenge'],self.resource,account['username'],account['revision'],account['principal_id'],encode(sorted(approved_scopes)),encode(sorted(scope_ids)),now,now+60));self._audit('consent_granted',client_id,account['username']);result={'code':code,'state':state,'iss':self.issuer}
            else:self._audit('consent_denied',request['client_id'],account['username'])
            return request['redirect_uri']+('&' if urlsplit(request['redirect_uri']).query else '?')+urlencode(result)
    def _authenticate_client(self,key,method,secret):
        client=self._client(key)
        if method!=client['auth_method'] or method=='none' and secret is not None or method!='none' and (not isinstance(secret,str) or len(secret)>512 or not hmac.compare_digest(hashed(secret),client['secret_hash'] or '')):raise OAuthError('invalid_client',401)
        return client
    def _live(self,row):
        account=self.db.execute('SELECT * FROM accounts WHERE username=?',(row['username'],)).fetchone();client=self.db.execute('SELECT * FROM oauth_clients WHERE id=?',(row['client_id'],)).fetchone()
        if account is None or not account['enabled'] or account['revision']!=row['account_revision'] or account['principal_id']!=row['principal_id'] or client is None or not client['enabled'] or client['revision']!=row['client_revision'] or row['resource']!=self.resource or not set(json.loads(row['spaces_json']))<=set(json.loads(account['scopes_json'])):return False
        try:
            p=self.store._principal(Session(row['principal_id']))
            if p['workspace_id']!=self.workspace:return False
            for scope in json.loads(row['spaces_json']):self.store._authorize(Session(row['principal_id']),scope,'read')
        except PlatformError:return False
        return True
    def _tokens(self,family,scopes):
        now=self.clock();access='sma_'+secrets.token_urlsafe(32);refresh='smr_'+secrets.token_urlsafe(32);expiry=min(now+self.access_seconds,family['expires_at'])
        self.db.execute('INSERT INTO oauth_access VALUES (?,?,?,?,?)',(hashed(access),family['id'],encode(scopes),now,expiry));self.db.execute('INSERT INTO oauth_refresh VALUES (?,?,?,?,?,0)',(hashed(refresh),family['id'],encode(scopes),now,family['expires_at']))
        return {'access_token':access,'token_type':'Bearer','expires_in':int(expiry-now),'refresh_token':refresh,'scope':' '.join(scopes)}
    def token(self,params,*,auth_method='none',client_secret=None):
        if not isinstance(params,dict) or set(params)-{'grant_type','client_id','code','code_verifier','redirect_uri','refresh_token','resource','scope'}:raise OAuthError('invalid_request')
        error=None;result=None
        with self.transaction():
            client=self._authenticate_client(params.get('client_id'),auth_method,client_secret)
            if params.get('resource')!=self.resource:raise OAuthError('invalid_target')
            if params.get('grant_type')=='authorization_code':
                code=params.get('code');verifier=params.get('code_verifier')
                if not opaque(code) or not isinstance(verifier,str) or not re.fullmatch(r'[A-Za-z0-9._~-]{43,128}',verifier):raise OAuthError('invalid_grant')
                row=self.db.execute('SELECT * FROM oauth_codes WHERE digest=?',(hashed(code),)).fetchone()
                if row is None or row['client_id']!=client['id'] or row['expires_at']<=self.clock() or params.get('redirect_uri')!=row['redirect_uri'] or not hmac.compare_digest(pkce(verifier),row['challenge']) or not self._live(row):raise OAuthError('invalid_grant')
                if row['consumed']:
                    self.db.execute('UPDATE oauth_families SET revoked=1 WHERE code_digest=?',(row['digest'],));self._audit('code_reuse',client['id'],row['username']);error='invalid_grant'
                else:
                    self.db.execute('UPDATE oauth_codes SET consumed=1 WHERE digest=?',(row['digest'],));now=self.clock();key=identifier();self.db.execute('INSERT INTO oauth_families VALUES (?,?,?,?,?,?,?,?,?,?,?,?,0)',(key,row['digest'],client['id'],client['revision'],row['username'],row['account_revision'],row['principal_id'],self.resource,row['scopes_json'],row['spaces_json'],now,now+self.refresh_seconds));family=self.db.execute('SELECT * FROM oauth_families WHERE id=?',(key,)).fetchone();result=self._tokens(family,json.loads(row['scopes_json']));self._audit('code_exchanged',client['id'],row['username'],key)
            elif params.get('grant_type')=='refresh_token':
                token=params.get('refresh_token')
                if not opaque(token):raise OAuthError('invalid_grant')
                old=self.db.execute('SELECT * FROM oauth_refresh WHERE digest=?',(hashed(token),)).fetchone();family=None if old is None else self.db.execute('SELECT * FROM oauth_families WHERE id=?',(old['family_id'],)).fetchone()
                if old is None or family is None or family['client_id']!=client['id'] or family['revoked'] or family['expires_at']<=self.clock() or not self._live(family):raise OAuthError('invalid_grant')
                scopes=json.loads(old['scopes_json']) if params.get('scope') is None else scope_set(params['scope'])
                if not set(scopes)<=set(json.loads(old['scopes_json'])):raise OAuthError('invalid_scope')
                if old['consumed']:
                    self.db.execute('UPDATE oauth_families SET revoked=1 WHERE id=?',(family['id'],));self._audit('refresh_reuse',client['id'],family['username'],family['id']);error='invalid_grant'
                else:self.db.execute('UPDATE oauth_refresh SET consumed=1 WHERE digest=?',(old['digest'],));result=self._tokens(family,scopes);self._audit('token_refreshed',client['id'],family['username'],family['id'])
            else:raise OAuthError('unsupported_grant_type')
        if error:raise OAuthError(error)
        return result
    def credential(self,token_digest):
        from .service import Credential
        if not isinstance(token_digest,str) or not re.fullmatch('[0-9a-f]{64}',token_digest):return None
        with self.transaction():
            row=self.db.execute('SELECT a.*,f.revoked,f.expires_at family_expires,f.client_id,f.client_revision,f.username,f.account_revision,f.principal_id,f.resource,f.spaces_json FROM oauth_access a JOIN oauth_families f ON f.id=a.family_id WHERE a.digest=?',(token_digest,)).fetchone()
            if row is None or row['revoked'] or min(row['expires_at'],row['family_expires'])<=self.clock() or not self._live(row):return None
            scopes=json.loads(row['scopes_json']);permissions=frozenset().union(*(SCOPES[v] for v in scopes));return Credential(token_digest,row['principal_id'],frozenset(json.loads(row['spaces_json'])),row['expires_at'],permissions)
    def grants(self,identity,*,after='',limit=25):
        if not isinstance(after,str) or type(limit) is not int or not 1<=limit<=100:raise OAuthError('invalid_request')
        with self.transaction():
            account=self._identity(identity);rows=self.db.execute('SELECT f.*,c.name FROM oauth_families f JOIN oauth_clients c ON c.id=f.client_id WHERE f.username=? AND f.id>? ORDER BY f.id LIMIT ?',(account['username'],after,limit+1)).fetchall()
            return {'items':[{'grant_id':r['id'],'client_id':r['client_id'],'client_name':r['name'],'scope_ids':json.loads(r['spaces_json']),'scopes':json.loads(r['scopes_json']),'created_at':r['created_at'],'expires_at':r['expires_at'],'active':not r['revoked'] and r['expires_at']>self.clock() and self._live(r)} for r in rows[:limit]],'next_after':rows[limit-1]['id'] if len(rows)>limit else None}
    def revoke_grant(self,identity,grant_id):
        with self.transaction():
            account=self._identity(identity);row=self.db.execute('SELECT * FROM oauth_families WHERE id=? AND username=?',(grant_id,account['username'])).fetchone()
            if row is None:raise OAuthError('invalid_request')
            self.db.execute('UPDATE oauth_families SET revoked=1 WHERE id=?',(grant_id,));self._audit('grant_revoked',row['client_id'],account['username'],grant_id)
    def revoke(self,params,*,auth_method='none',client_secret=None):
        if not isinstance(params,dict) or set(params)-{'client_id','token','token_type_hint'}:raise OAuthError('invalid_request')
        value=params.get('token')
        if not isinstance(value,str) or len(value)>512:raise OAuthError('invalid_request')
        with self.transaction():
            client=self._authenticate_client(params.get('client_id'),auth_method,client_secret);key=hashed(value);rows=self.db.execute('SELECT family_id FROM oauth_access WHERE digest=? UNION SELECT family_id FROM oauth_refresh WHERE digest=?',(key,key)).fetchall()
            for row in rows:
                family=self.db.execute('SELECT * FROM oauth_families WHERE id=? AND client_id=?',(row['family_id'],client['id'])).fetchone()
                if family:self.db.execute('UPDATE oauth_families SET revoked=1 WHERE id=?',(family['id'],));self._audit('token_revoked',client['id'],family['username'],family['id'])
