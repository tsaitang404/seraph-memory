"""Opt-in owner web broker for existing MCP upstream login and reviewed binding.

Only Cookie sessions can operate it. Token values never leave the native vault;
OAuth state/code stay in private flows, never in knowledge or business logs.
"""
import hashlib,hmac,json,time,sqlite3
from contextlib import contextmanager
from pathlib import Path
from urllib.parse import urlsplit
from .core import Session,PlatformError,fail,digest,encode
from .gateway import Gateway
from .upstream_oauth import UpstreamOAuthClient,endpoint,scopes
from .web_auth import LoginError

class UpstreamWeb:
    def __init__(self,service,accounts,vault,*,origin,providers):
        if endpoint(origin)!=origin or origin.rstrip('/')!=origin or origin.count('/')!=2 or service.store is not vault.platform or type(providers) is not dict:raise ValueError('Use the existing origin, store and explicit prepared provider mapping')
        self.service=service;self.accounts=accounts;self.vault=vault;self.origin=origin;self.gateway=Gateway(service.store);self.providers={}
        for key,value in providers.items():
            if not isinstance(key,tuple) or len(key)!=2 or not all(isinstance(v,str) for v in key) or not isinstance(value,tuple) or len(value)!=2 or type(value[0]) is not UpstreamOAuthClient:raise ValueError('Use exact existing scope/upstream IDs and prepared clients')
            client=value[0].prepared_clone(before_request=lambda:None);self.providers[key]=(client,scopes(value[1]))
        definition=Path(__file__).with_name('upstream_web.sql').read_text();expected={'format':'upstream-web/1','schema':hashlib.sha256(definition.encode()).hexdigest()}
        with vault.transaction():
            exists=vault.db.execute("SELECT 1 FROM sqlite_master WHERE name='upstream_web_metadata'").fetchone()
            if not exists:
                statement=''
                for line in definition.splitlines(True):
                    statement+=line
                    if sqlite3.complete_statement(statement):vault.db.execute(statement);statement=''
                if statement.strip():raise ValueError('Incomplete web flow schema')
                vault.db.executemany('INSERT INTO upstream_web_metadata VALUES (?,?)',expected.items())
            if dict(vault.db.execute('SELECT key,value FROM upstream_web_metadata'))!=expected:raise ValueError('Existing web flow schema differs')
    def _identity(self,identity,*,owner=True):
        if not isinstance(identity,dict) or not isinstance(identity.get('digest'),str):raise LoginError('Login required')
        with self.accounts._lock:
            row=self.accounts.db.execute('SELECT a.*,s.expires_at FROM accounts a JOIN web_sessions s ON s.username=a.username WHERE s.digest=? AND s.expires_at>? AND a.enabled=1 AND a.revision=s.account_revision',(identity['digest'],self.accounts.clock())).fetchone()
            if row is None or row['username']!=identity.get('username') or row['principal_id']!=identity.get('principal_id'):raise LoginError('Login required')
            account=dict(row)
        session=Session(account['principal_id'])
        with self.service.store._lock:
            p=self.service.store._principal(session)
            if p['workspace_id']!=self.vault.workspace:fail('FORBIDDEN','This account belongs to another workspace')
            is_owner=p['id']==self.vault.owner and bool(p['admin'])
            if owner and not is_owner:fail('FORBIDDEN','Only the existing vault owner may authorize upstreams')
        return account,session,is_owner
    def status(self,identity):
        account,session,owner=self._identity(identity,owner=False)
        return {'enabled':True,'is_owner':owner,'activation_available':self._activation_enabled(),'callback':self.origin+'/oauth/upstream/callback'}
    def _snapshot(self,identity,scope,upstream,*,permission="write"):
        account,session,_=self._identity(identity)
        if scope not in json.loads(account['scopes_json']) or (scope,upstream) not in self.providers:fail('NOT_FOUND','No prepared upstream exists in this authorized space')
        with self.service.store.transaction():
            self.service.store._authorize(session,scope,permission);plugin=self.gateway.plugins.require(session,scope,'gateway','upstreams.configure')
            current=self.gateway.get(session,scope,upstream_id=upstream);config=current['config'];template,rights=self.providers[(scope,upstream)]
            if config['auth']!='bearer' or template.resource!=config['endpoint']:fail('GATEWAY_OAUTH_BINDING','Reuse the existing exact endpoint and credential reference')
            refs=[]
            for row in self.service.store.db.execute('SELECT h.scope_id,h.upstream_id,r.config_json FROM gateway_upstream_heads h JOIN gateway_upstream_revisions r USING(scope_id,upstream_id,revision) JOIN scopes s ON s.id=h.scope_id WHERE s.workspace_id=? ORDER BY h.scope_id,h.upstream_id',(self.vault.workspace,)):
                value=json.loads(row['config_json'])
                if value['credential_ref']==config['credential_ref']:
                    if row['scope_id'] not in json.loads(account['scopes_json']):fail('FORBIDDEN','This shared reference has uses outside this account scope')
                    refs.append({'scope_id':row['scope_id'],'upstream_id':row['upstream_id'],'name':value['name']})
        snapshot={'scope_id':scope,'upstream_id':upstream,'upstream_revision':current['revision'],'plugin_revision':plugin['revision'],'reference':config['credential_ref'],'name':config['name'],'binding':template.binding(),'metadata_digest':digest(template.metadata),'requested_scopes':rights,'references':refs,'callback':self.origin+'/oauth/upstream/callback'}
        return snapshot,account,session
    def _activation_enabled(self):
        host=getattr(self.service,'upstream_authorization',None)
        return host is not None and host.vault is self.vault
    def _activation(self,scope,upstream):
        if not self._activation_enabled():fail('GATEWAY_OAUTH_HOST_REQUIRED','Prepare the same original native host first')
        from .upstream_activation import GatewayActivation
        own=self.providers.get((scope,upstream));entry=self.service.upstream_authorization.providers.get((scope,upstream))
        if own is None or entry is None or own[0].binding()!=entry[0].binding() or own[0].metadata!=entry[0].metadata:fail('GATEWAY_OAUTH_HOST_REQUIRED','Use the same prepared existing client')
        return GatewayActivation(self.vault,entry[0])
    def connection_state(self,identity,scope,upstream):
        from .upstream_activation import authorization_binding
        from .maintenance import ScopeMaintenance
        snapshot,account,session=self._snapshot(identity,scope,upstream,permission="maintenance")
        try:private=self.vault.summary(session,snapshot['reference'])
        except PlatformError as error:
            if error.code=='GATEWAY_OAUTH_REAUTH_REQUIRED':private={'state':'not_authorized','grant_id':None}
            elif error.code=='GATEWAY_OAUTH_VAULT_IDENTITY':private={'state':'unavailable','grant_id':None}
            else:raise
        except (ValueError,OSError,sqlite3.Error):private={'state':'unavailable','grant_id':None}
        with self.service.store.transaction():
            current=self.gateway.get(session,scope,upstream_id=upstream)
            maintenance=ScopeMaintenance(self.service.store).get(session,scope)
            try:bound=authorization_binding(self.service.store,scope,upstream,allow_suspended=True)
            except PlatformError as error:
                if error.code!='GATEWAY_OAUTH_ACTIVATION_REQUIRED':raise
                bound=None
                changed=True
            else:changed=False
            state='suspended' if bound is not None and bound['state']=='suspended' else 'authorization_unavailable' if private['state']=='unavailable' else 'configuration_changed' if changed else 'not_activated' if bound is None else 'bound' if bound['grant_id']==private.get('grant_id') else 'authorization_unavailable' if private.get('grant_id') is None else 'identity_changed'
        return {'scope_frozen':maintenance['frozen'],'maintenance_revision':maintenance['revision'],'authorization_state':private['state'],'grant_id':private.get('grant_id'),'activation_state':state,'upstream_revision':current['revision'],'tools_state':current['state'],'binding_metadata_only':True,'business_readiness_verified':False}
    def recovery_check(self,identity,scope,upstream):
        snapshot,account,session=self._snapshot(identity,scope,upstream,permission="maintenance")
        result=self._activation(scope,upstream).recovery_check(session,scope,upstream,allowed_scopes=sorted(json.loads(account['scopes_json'])))
        # An observation is not a commit guard. Revalidate this same account
        # before returning; no report can authorize later activation.
        current,_,_=self._identity(identity)
        if current['revision']!=account['revision']:fail('REVISION_CONFLICT','The account changed during this check')
        return result
    def _review_signature(self,identity,account,scope,upstream,core_digest,expires_at,transition="activate"):
        value={'transition':transition,'scope_id':scope,'upstream_id':upstream,'core_plan_digest':core_digest,'expires_at':expires_at,'account_revision':account['revision']}
        return hmac.new(identity['digest'].encode(),encode(value).encode(),hashlib.sha256).hexdigest()
    def activation_preview(self,identity,scope,upstream,*,transition="activate"):
        snapshot,account,session=self._snapshot(identity,scope,upstream)
        api=self._activation(scope,upstream);preview=api.suspension_preview if transition=='suspend' else api.preview
        plan=preview(session,scope,upstream,allowed_scopes=sorted(json.loads(account['scopes_json'])))
        expires_at=int(self.accounts.clock())+300;core_digest=plan['plan_digest']
        return {**plan,'core_plan_digest':core_digest,'expires_at':expires_at,'plan_digest':self._review_signature(identity,account,scope,upstream,core_digest,expires_at,transition)}
    def activation_apply(self,identity,scope,upstream,*,plan_digest,core_plan_digest,expires_at,reason,operation_id,transition="activate"):
        snapshot,account,session=self._snapshot(identity,scope,upstream)
        if not isinstance(core_plan_digest,str) or len(core_plan_digest)!=64 or not isinstance(plan_digest,str) or type(expires_at) is not int or not self.accounts.clock()<expires_at<=self.accounts.clock()+300:fail('REVISION_CONFLICT','Review this activation again')
        expected=self._review_signature(identity,account,scope,upstream,core_plan_digest,expires_at,transition)
        if not hmac.compare_digest(expected,plan_digest):fail('GATEWAY_OAUTH_WEB_SESSION','Use the original current browser review')
        @contextmanager
        def authorized():
            # Core SQL is already held; account SQL excludes other processes
            # as well as threads until the Core commit/rollback completes.
            with self.accounts._lock:
                if self.accounts.db.in_transaction:fail('GATEWAY_TRANSACTION','Use an independent account review transaction')
                self.accounts.db.execute('BEGIN IMMEDIATE')
                try:
                    live,_,_=self._identity(identity)
                    if live['revision']!=account['revision'] or self.accounts.clock()>=expires_at:fail('REVISION_CONFLICT','The account revision or review validity changed')
                    yield
                finally:self.accounts.db.rollback()
        api=self._activation(scope,upstream);apply=api.suspension_apply if transition=='suspend' else api.apply
        receipt=apply(session,scope,upstream,plan_digest=core_plan_digest,reason=reason,operation_id=operation_id,allowed_scopes=sorted(json.loads(account['scopes_json'])),authorization_guard=authorized)
        return {'receipt':receipt,'connection_state':self.connection_state(identity,scope,upstream),'network_request_made':False}
    def connections(self,identity):
        account,session,_=self._identity(identity);items=[]
        for scope,upstream in sorted(self.providers):
            if scope not in json.loads(account['scopes_json']):continue
            snapshot,_,_=self._snapshot(identity,scope,upstream,permission='maintenance');items.append({'scope_id':scope,'upstream_id':upstream,'name':snapshot['name'],'resource':snapshot['binding'][0],'connection_state':self.connection_state(identity,scope,upstream)})
        return {'items':items,'activation_available':self._activation_enabled()}
    def preview(self,identity,scope,upstream):
        snapshot,account,session=self._snapshot(identity,scope,upstream)
        try:status=self.vault.status(session,snapshot['reference'])
        except PlatformError as error:
            if error.code!='GATEWAY_OAUTH_REAUTH_REQUIRED':raise
            status={'revision':0,'state':'not_authorized','authorizations':[]}
        if status.get('binding') is not None and encode(status['binding'])!=encode(snapshot['binding']):fail('GATEWAY_OAUTH_BINDING','Existing private authorization belongs to another client/resource')
        plan={**snapshot,'credential_revision':status['revision'],'credential_grant_id':status.get('grant_id'),'credential_state':status['state'],'authorizations':status['authorizations'],'activation_available':False,'gateway_config_changed':False,'reference_coverage':'current_platform_registry'}
        binding=digest({'plan':plan,'session_digest':identity['digest'],'account_revision':account['revision']})
        return {**plan,'plan_digest':binding}
    def begin(self,identity,scope,upstream,plan_digest):
        plan=self.preview(identity,scope,upstream)
        if not isinstance(plan_digest,str) or not hmac.compare_digest(plan['plan_digest'],plan_digest):fail('REVISION_CONFLICT','Authorization review changed')
        snapshot,account,session=self._snapshot(identity,scope,upstream);template,rights=self.providers[(scope,upstream)]
        self.vault.reserve(session,snapshot['reference'],template,expected_revision=plan['credential_revision'])
        result=self.vault.begin_authorization(session,snapshot['reference'],template,callback=snapshot['callback'],requested_scopes=rights,expected_revision=plan['credential_revision'] or 1)
        with self.vault.transaction():
            old=self.vault.db.execute('SELECT * FROM upstream_web_flows WHERE pending_id=?',(result['pending_id'],)).fetchone()
            values=(identity['digest'],account['username'],account['revision'],scope,upstream,encode(snapshot))
            if old:
                if tuple(old[k] for k in ('session_digest','username','account_revision','scope_id','upstream_id','snapshot_json'))!=values:fail('GATEWAY_OAUTH_WEB_SESSION','Continue this flow from its original browser session')
            else:self.vault.db.execute('INSERT INTO upstream_web_flows VALUES (?,?,?,?,?,?,?)',(result['pending_id'],*values))
        return {**result,'activation_available':False,'gateway_config_changed':False}
    def _flow(self,identity,pending_id):
        account,session,_=self._identity(identity)
        with self.vault.transaction():row=self.vault.db.execute('SELECT * FROM upstream_web_flows WHERE pending_id=?',(pending_id,)).fetchone();row=None if row is None else dict(row)
        if row is None or row['session_digest']!=identity['digest'] or row['username']!=account['username'] or row['account_revision']!=account['revision']:fail('GATEWAY_OAUTH_WEB_SESSION','Use the original live browser session')
        snapshot,_,_=self._snapshot(identity,row['scope_id'],row['upstream_id'])
        if encode(snapshot)!=row['snapshot_json']:fail('REVISION_CONFLICT','Existing gateway/provider configuration changed')
        return row,snapshot,session
    def cancel(self,identity,pending_id):
        account,session,_=self._identity(identity)
        with self.vault.transaction():row=self.vault.db.execute('SELECT scope_id FROM upstream_web_flows WHERE pending_id=?',(pending_id,)).fetchone()
        if row is None or row['scope_id'] not in json.loads(account['scopes_json']):fail('NOT_FOUND','No authorization exists in this account scope')
        with self.service.store._lock:self.service.store._authorize(session,row['scope_id'],'write')
        return self.vault.cancel_authorization(session,pending_id)
    def complete(self,identity,reply):
        self._identity(identity)
        if not isinstance(reply,dict) or set(reply)-{'state','code','iss','error'} or not isinstance(reply.get('state'),str) or len(reply['state'])>200:fail('GATEWAY_OAUTH_STATE','Use a bounded OAuth callback')
        with self.vault.transaction():rows=self.vault.db.execute("SELECT id FROM upstream_authorizations WHERE state_value=? AND state='pending'",(reply['state'],)).fetchall()
        if len(rows)!=1:fail('GATEWAY_OAUTH_STATE','No unique pending authorization exists')
        pending_id=rows[0]['id'];row,snapshot,session=self._flow(identity,pending_id)
        def guard():self._flow(identity,pending_id)
        template,rights=self.providers[(row['scope_id'],row['upstream_id'])];client=template.prepared_clone(before_request=guard)
        result=self.vault.complete_authorization(session,pending_id,client,reply,deadline=time.monotonic()+15)
        return {'state':result['state'],'credential_revision':result['revision'],'pending_id':pending_id,'activation_available':False,'gateway_config_changed':False,'message':'授权已保存，尚未切换已有网关连接。'}

class UpstreamWebHTTP:
    def __init__(self,broker):self.broker=broker
    def handle(self,h,method):
        path=urlsplit(h.path).path
        if path not in ('/oauth/upstream/callback','/upstream-callback.mjs') and not path.startswith('/api/upstream-oauth/'):return False
        try:
            h.check_host(public=True)
            if method=='GET' and path in ('/oauth/upstream/callback','/upstream-callback.mjs'):
                from .web_server import ASSETS
                asset='upstream-callback.mjs' if path.endswith('.mjs') else 'upstream-callback.html'
                h.reply(200,(ASSETS/asset).read_bytes(),kind='text/javascript; charset=utf-8' if asset.endswith('.mjs') else 'text/html; charset=utf-8');return True
            identity=h.identity()
            if method=='GET':
                if path=='/api/upstream-oauth/status':result=self.broker.status(identity)
                elif path=='/api/upstream-oauth/connections':result=self.broker.connections(identity)
                else:h.reply(404,{'error':'NOT_FOUND'});return True
                h.reply(200,result)
            elif method=='POST':
                body=h.body();csrf=h.headers.get_all('X-CSRF-Token',[])
                if len(csrf)!=1 or not hmac.compare_digest(csrf[0],identity['csrf']):h.reply(403,{'error':'CSRF_REQUIRED'});return True
                if path in ('/api/upstream-oauth/preview','/api/upstream-oauth/begin'):
                    required={'scope_id','upstream_id'}|({'plan_digest'} if path.endswith('/begin') else set())
                    if set(body)!=required:raise ValueError('Fields')
                    result=self.broker.begin(identity,body['scope_id'],body['upstream_id'],body['plan_digest']) if path.endswith('/begin') else self.broker.preview(identity,body['scope_id'],body['upstream_id'])
                elif path=='/api/upstream-oauth/recovery-check':
                    if set(body)!={'scope_id','upstream_id'}:raise ValueError('Fields')
                    result=self.broker.recovery_check(identity,body['scope_id'],body['upstream_id'])
                elif path in ('/api/upstream-oauth/activation-preview','/api/upstream-oauth/activation-apply','/api/upstream-oauth/suspension-preview','/api/upstream-oauth/suspension-apply'):
                    required={'scope_id','upstream_id'}|({'plan_digest','core_plan_digest','expires_at','reason','operation_id'} if path.endswith('-apply') else set())
                    if set(body)!=required:raise ValueError('Fields')
                    values=dict(body);scope=values.pop('scope_id');upstream=values.pop('upstream_id')
                    transition='suspend' if '/suspension-' in path else 'activate'
                    result=self.broker.activation_apply(identity,scope,upstream,transition=transition,**values) if path.endswith('-apply') else self.broker.activation_preview(identity,scope,upstream,transition=transition)
                elif path=='/api/upstream-oauth/complete':result=self.broker.complete(identity,body)
                elif path=='/api/upstream-oauth/cancel':
                    if set(body)!={'pending_id'}:raise ValueError('Fields')
                    self.broker.cancel(identity,body['pending_id']);result={'ok':True}
                else:h.reply(404,{'error':'NOT_FOUND'});return True
                h.reply(200,result)
            else:h.reply(405,{'error':'METHOD_NOT_ALLOWED'})
        except LoginError:h.reply(401,{'error':'LOGIN_REQUIRED'})
        except PlatformError as error:h.reply(403 if error.code in ('FORBIDDEN','NOT_FOUND','GATEWAY_OAUTH_WEB_SESSION') else 409 if error.code=='REVISION_CONFLICT' else 400,{'error':error.code})
        except (ValueError,TypeError):h.reply(400,{'error':'INVALID_REQUEST'})
        return True
