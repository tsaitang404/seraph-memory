"""Explicit pre-registered upstream OAuth. No DCR, providers or files are created.

Secrets only cross the existing bounded native worker in memory. Durable token
ownership and crash recovery must be supplied by the host before deployment.
"""
import base64,hashlib,hmac,json,math,os,re,secrets,ssl,threading,time,urllib.request,urllib.error
from dataclasses import dataclass,field
from urllib.parse import urlsplit,urlunsplit,urlencode,quote
from .core import fail,PlatformError
from .gateway_wire import exchange,_secure_child,_encode,_close_guards
from .models import strict_json
from .client import _NoRedirect
from .oauth_store import redirect_uri


def endpoint(value):
    if not isinstance(value,str) or len(value)>2048 or any(ord(c)<=32 or ord(c)>=127 for c in value) or '\\' in value:fail('GATEWAY_OAUTH_METADATA','Use exact HTTPS OAuth locations.')
    try:u=urlsplit(value);u.port
    except ValueError:fail('GATEWAY_OAUTH_METADATA','Invalid OAuth location.')
    if u.scheme!='https' or not u.hostname or u.username is not None or u.password is not None or u.query or u.fragment or any(v in ('.','..') for v in u.path.split('/')) or '%' in u.path:fail('GATEWAY_OAUTH_METADATA','Use exact HTTPS locations without embedded credentials, query or traversal.')
    return value

def origin(value):
    u=urlsplit(endpoint(value));return urlunsplit((u.scheme,u.netloc,'','',''))
def scopes(value):
    if not isinstance(value,(tuple,list)) or len(value)>128 or any(not isinstance(v,str) or not re.fullmatch(r'[\x21\x23-\x5b\x5d-\x7e]{1,200}',v) for v in value) or len(set(value))!=len(value):fail('GATEWAY_OAUTH_SCOPE','Use explicit unique OAuth scopes.')
    return tuple(sorted(value))
def bearer(value):return isinstance(value,str) and len(value)<=4096 and bool(re.fullmatch(r'[A-Za-z0-9._~+/-]{16,4096}=*',value))
def opaque(value):return isinstance(value,str) and 1<=len(value)<=8192 and all(32<=ord(c)<127 for c in value)
def challenge_verifier(verifier):return base64.urlsafe_b64encode(hashlib.sha256(verifier.encode()).digest()).decode().rstrip('=')


def _oauth_worker(channel,parent_pid,guard_fd):
    try:
        _secure_child(parent_pid);channel.send_bytes(_encode({'event':'ready'}));p=strict_json(channel.recv_bytes(524288).decode())
        opener=urllib.request.build_opener(urllib.request.ProxyHandler({}),_NoRedirect(),urllib.request.HTTPSHandler(context=ssl.create_default_context(cafile=p['ca_file'])))
        request=urllib.request.Request(p['endpoint'],method=p['method'],data=None if p['method']=='GET' else p['data'].encode(),headers=p['headers'])
        try:response=opener.open(request,timeout=15)
        except urllib.error.HTTPError as error:response=error
        with response:
            status=response.code
            if p.get('probe'):
                if status not in (200,401,403,405):fail('GATEWAY_OAUTH_HTTP','Protected resource probe failed; response withheld.')
                values=response.headers.get_all('WWW-Authenticate',[])
                parse_challenge(values)
                channel.send_bytes(_encode({'event':'result','body':{'status':status,'www_authenticate':values}}));return
            if p['method']=='GET' and status in (404,405):fail('GATEWAY_OAUTH_METADATA_MISSING','Metadata unavailable; response withheld.')
            kind=response.headers.get_content_type()
            if kind!='application/json':fail('GATEWAY_OAUTH_RESPONSE','Expected bounded JSON; diagnostic bodies withheld.')
            raw=response.read(65537)
            if len(raw)>65536:fail('GATEWAY_OAUTH_RESPONSE','OAuth response exceeds its bound.')
            try:body=strict_json(raw.decode('utf-8'))
            except (ValueError,UnicodeError):fail('GATEWAY_OAUTH_RESPONSE','Invalid OAuth JSON; diagnostic body withheld.')
            if not isinstance(body,dict):fail('GATEWAY_OAUTH_RESPONSE','Invalid OAuth object.')
            if status!=200:
                # Never return descriptions, headers, token echoes or raw errors.
                allowed={'invalid_grant','invalid_client','invalid_scope','unsupported_grant_type','temporarily_unavailable','server_error'}
                error=body.get('error');code='GATEWAY_OAUTH_'+error.upper() if isinstance(error,str) and error in allowed else 'GATEWAY_OAUTH_HTTP'
                if p['method']=='GET' and status in (404,405):code='GATEWAY_OAUTH_METADATA_MISSING'
                fail(code,'OAuth request failed; diagnostic body withheld.')
            channel.send_bytes(_encode({'event':'result','body':body}))
    except PlatformError as error:
        try:channel.send_bytes(_encode({'event':'error','code':error.code}))
        except Exception:pass
    except BaseException:
        try:channel.send_bytes(_encode({'event':'error','code':'GATEWAY_OAUTH_TRANSPORT'}))
        except Exception:pass
    finally:
        _close_guards(guard_fd)
        channel.close()


class _UseOnce:
    def __init__(self):self.lock=threading.RLock();self.attempted=False

@dataclass(frozen=True,repr=False)
class UpstreamTokens:
    access_token:str
    refresh_token:str|None
    expires_at:float
    scopes:tuple
    binding:tuple
    _refresh:object=field(default_factory=_UseOnce,compare=False)
    def __repr__(self):return '<upstream OAuth tokens>'

class PendingAuthorization:
    def __init__(self,owner,callback,rights,clock):
        self.owner=owner;self.binding=owner.binding();self.callback=callback;self.scopes=rights;self.verifier=secrets.token_urlsafe(48);self.state=secrets.token_urlsafe(32);self.expires_at=clock()+300;self.used=False;self.lock=threading.RLock()
    def __repr__(self):return '<pending upstream authorization>'

class UpstreamOAuthClient:
    def __init__(self,resource,issuer,*,client_id,client_auth='none',resolve_client_secret=None,approved_origins=(),ca_file=None,clock=time.time,before_request=lambda:None):
        self.resource=endpoint(resource);self.issuer=endpoint(issuer)
        if urlsplit(issuer).path.endswith('/'):fail('GATEWAY_OAUTH_METADATA','Use a canonical issuer without a trailing slash.')
        if not opaque(client_id) or len(client_id)>2048 or client_auth not in ('none','client_secret_basic','client_secret_post') or client_auth!='none' and not callable(resolve_client_secret):fail('GATEWAY_OAUTH_CLIENT','Use explicit existing client information.')
        self.client_id=client_id;self.auth=client_auth;self._secret=resolve_client_secret;self._origins={origin(issuer),*(origin(v) for v in approved_origins)};self.ca_file=str(ca_file) if ca_file is not None else None;self.clock=clock;self.guard=before_request;self.metadata=None;self._metadata_source=None
    def _request(self,url,*,deadline,form=None,before_send=lambda:None,execution_fd=None,probe=False):
        endpoint(url)
        if origin(url) not in self._origins:fail('GATEWAY_OAUTH_DESTINATION','Review this OAuth origin before sending anything.')
        self.guard();headers={'Accept':'application/json'}
        if form is not None:
            form=dict(form);form['client_id']=self.client_id
            if self.auth!='none':
                try:secret=self._secret()
                except Exception:fail('GATEWAY_OAUTH_CLIENT','Existing client credential is unavailable.')
                if not opaque(secret) or len(secret)>4096:fail('GATEWAY_OAUTH_CLIENT','Existing client credential is unavailable.')
                if self.auth=='client_secret_basic':headers['Authorization']='Basic '+base64.b64encode((quote(self.client_id,safe='')+':'+quote(secret,safe='')).encode()).decode()
                else:form['client_secret']=secret
            headers['Content-Type']='application/x-www-form-urlencoded';data=urlencode(form)
        else:data=''
        def admitted():self.guard();before_send()
        result=exchange({'endpoint':url,'method':'GET' if form is None else 'POST','data':data,'headers':headers,'ca_file':self.ca_file,'probe':probe},deadline=deadline,before_send=admitted,on_session=lambda value:None,execution_fd=execution_fd,_worker=_oauth_worker)
        self.guard();return result['body']
    def binding(self):
        return (self.resource,self.issuer,self.client_id,self.auth,None if self.metadata is None else self.metadata['token_endpoint'])
    def discover(self,*,deadline):
        self.metadata=None;self._metadata_source=None
        u=urlsplit(self.issuer);root=urlunsplit((u.scheme,u.netloc,'','',''));path=u.path.rstrip('/')
        candidates=[root+'/.well-known/oauth-authorization-server'+path,root+'/.well-known/openid-configuration'+path]
        if path:candidates.append(self.issuer+'/.well-known/openid-configuration')
        body=None
        for url in candidates:
            try:body=self._request(url,deadline=deadline);break
            except PlatformError as error:
                if error.code!='GATEWAY_OAUTH_METADATA_MISSING':raise
        if body is None:fail('GATEWAY_OAUTH_METADATA_MISSING','No supported authorization metadata found.')
        return self.use_metadata(body)
    def use_metadata(self,body):
        self.metadata=None;self._metadata_source=None
        if not isinstance(body,dict):fail('GATEWAY_OAUTH_METADATA','Use a reviewed metadata object')
        if any(not isinstance(body.get(k,default),list) or any(not isinstance(v,str) for v in body.get(k,default)) for k,default in [('code_challenge_methods_supported',[]),('response_types_supported',[]),('token_endpoint_auth_methods_supported',['client_secret_basic'])]):fail('GATEWAY_OAUTH_METADATA','Invalid authorization metadata types.')
        if body.get('issuer')!=self.issuer or 'S256' not in body.get('code_challenge_methods_supported',[]) or 'code' not in body.get('response_types_supported',[]) or self.auth not in body.get('token_endpoint_auth_methods_supported',['client_secret_basic']):fail('GATEWAY_OAUTH_METADATA','Issuer, code flow, PKCE or client authentication does not match.')
        for key in ('authorization_endpoint','token_endpoint'):
            endpoint(body.get(key))
            if origin(body[key]) not in self._origins:fail('GATEWAY_OAUTH_DESTINATION','Review advertised OAuth destinations first.')
        if type(body.get('authorization_response_iss_parameter_supported',False)) is not bool:fail('GATEWAY_OAUTH_METADATA','Invalid issuer response metadata.')
        self.metadata={k:body[k] for k in ('issuer','authorization_endpoint','token_endpoint')};self.metadata['require_iss']=body.get('authorization_response_iss_parameter_supported',False)
        self._metadata_source={k:(list(body[k]) if isinstance(body[k],list) else body[k]) for k in ('issuer','authorization_endpoint','token_endpoint','code_challenge_methods_supported','response_types_supported')};self._metadata_source['token_endpoint_auth_methods_supported']=list(body.get('token_endpoint_auth_methods_supported',['client_secret_basic']));self._metadata_source['authorization_response_iss_parameter_supported']=self.metadata['require_iss']
        return dict(self.metadata)
    def prepared_clone(self,*,before_request):
        if self._metadata_source is None:fail('GATEWAY_OAUTH_METADATA','Prepare existing issuer metadata first')
        client=UpstreamOAuthClient(self.resource,self.issuer,client_id=self.client_id,client_auth=self.auth,resolve_client_secret=self._secret,approved_origins=tuple(self._origins),ca_file=self.ca_file,clock=self.clock,before_request=before_request)
        client.use_metadata(self._metadata_source);return client
    def begin(self,callback,requested_scopes):
        if self.metadata is None:fail('GATEWAY_OAUTH_METADATA','Discover and review the existing issuer first.')
        try:redirect_uri(callback)
        except Exception:fail('GATEWAY_OAUTH_CALLBACK','Use an exact registered HTTPS or loopback-IP callback.')
        pending=PendingAuthorization(self,callback,scopes(requested_scopes),self.clock)
        query={'response_type':'code','client_id':self.client_id,'redirect_uri':callback,'state':pending.state,'code_challenge':challenge_verifier(pending.verifier),'code_challenge_method':'S256','resource':self.resource}
        if pending.scopes:query['scope']=' '.join(pending.scopes)
        return pending,self.metadata['authorization_endpoint']+'?'+urlencode(query)
    def _tokens(self,body,rights,issued_at,old_refresh=None):
        ttl=body.get('expires_in');token=body.get('access_token');refresh=body.get('refresh_token',old_refresh)
        if not bearer(token) or not isinstance(body.get('token_type'),str) or body['token_type'].lower()!='bearer' or type(ttl) not in (int,float) or not math.isfinite(ttl) or not 1<=ttl<=31536000 or refresh is not None and not opaque(refresh):fail('GATEWAY_OAUTH_RESPONSE','Invalid OAuth token response; values withheld.')
        actual=rights if 'scope' not in body else scopes(body['scope'].split() if isinstance(body['scope'],str) else None)
        if not set(actual)<=set(rights):fail('GATEWAY_OAUTH_SCOPE','Upstream unexpectedly expanded the requested scopes.')
        return UpstreamTokens(token,refresh,issued_at+ttl,actual,self.binding())
    def complete(self,pending,reply,*,deadline,before_send=lambda:None,execution_fd=None):
        if type(pending) is not PendingAuthorization or pending.owner is not self or not isinstance(reply,dict):fail('GATEWAY_OAUTH_STATE','Use this exact pending authorization.')
        with pending.lock:
            if pending.used or pending.binding!=self.binding() or pending.expires_at<=self.clock() or not isinstance(reply.get('state'),str) or not re.fullmatch(r'[A-Za-z0-9_-]{43}',reply['state']) or not hmac.compare_digest(reply['state'],pending.state):fail('GATEWAY_OAUTH_STATE','Pending authorization is invalid or consumed.')
            if ('iss' in reply and reply['iss']!=self.issuer) or self.metadata['require_iss'] and reply.get('iss')!=self.issuer:fail('GATEWAY_OAUTH_ISSUER','Callback issuer does not match the reviewed server.')
            if 'error' in reply:pending.used=True;fail('GATEWAY_OAUTH_DENIED','Upstream authorization was denied; details withheld.')
            if not opaque(reply.get('code')):fail('GATEWAY_OAUTH_STATE','Missing authorization code.')
            def attempted():before_send();pending.used=True
            issued_at=self.clock()
            body=self._request(self.metadata['token_endpoint'],deadline=deadline,form={'grant_type':'authorization_code','code':reply['code'],'code_verifier':pending.verifier,'redirect_uri':pending.callback,'resource':self.resource},before_send=attempted,execution_fd=execution_fd)
            return self._tokens(body,pending.scopes,issued_at)
    def refresh(self,tokens,*,deadline,before_send=lambda:None,execution_fd=None):
        if type(tokens) is not UpstreamTokens or tokens.binding!=self.binding() or tokens.refresh_token is None or self.metadata is None:fail('GATEWAY_OAUTH_REAUTH_REQUIRED','A new authorization is required.')
        with tokens._refresh.lock:
            if tokens._refresh.attempted:fail('GATEWAY_OAUTH_REAUTH_REQUIRED','This refresh was attempted; do not replay it.')
            def attempted():before_send();tokens._refresh.attempted=True
            issued_at=self.clock()
            form={'grant_type':'refresh_token','refresh_token':tokens.refresh_token,'resource':self.resource}
            if tokens.scopes:form['scope']=' '.join(tokens.scopes)
            body=self._request(self.metadata['token_endpoint'],deadline=deadline,form=form,before_send=attempted,execution_fd=execution_fd)
            return self._tokens(body,tokens.scopes,issued_at,tokens.refresh_token)


def parse_challenge(headers):
    from urllib.request import parse_http_list
    if not isinstance(headers,(list,tuple)) or len(headers)>10 or any(not isinstance(v,str) or len(v)>8192 or any(ord(c)<32 for c in v) for v in headers):fail('GATEWAY_OAUTH_CHALLENGE','Invalid authentication challenge.')
    found=[]
    for header in headers:
        current=None
        for part in parse_http_list(header):
            match=re.match(r'^([A-Za-z][A-Za-z0-9_-]*)\s+(.*)$',part)
            if match:
                current={} if match[1].lower()=='bearer' else None
                if current is not None:found.append(current)
                part=match[2]
            if current is None:continue
            match=re.fullmatch(r'([A-Za-z_][A-Za-z0-9_-]*)=(?:"((?:[^"\\]|\\.)*)"|([A-Za-z0-9._~+/-]+))',part)
            if not match:fail('GATEWAY_OAUTH_CHALLENGE','Invalid Bearer challenge parameter.')
            key=match[1].lower();value=re.sub(r'\\(.)',r'\1',match[2]) if match[2] is not None else match[3]
            if key in current:fail('GATEWAY_OAUTH_CHALLENGE','Duplicate Bearer challenge parameter.')
            current[key]=value
    if len(found)>1:fail('GATEWAY_OAUTH_CHALLENGE','Select one unambiguous Bearer challenge.')
    if not found:return {}
    result={k:v for k,v in found[0].items() if k in ('resource_metadata','scope','error')}
    if 'resource_metadata' in result:endpoint(result['resource_metadata'])
    if 'scope' in result:result['scopes']=scopes(result.pop('scope').split())
    return result


def discover_resource(resource,*,deadline,challenge_headers=None,approved_metadata_origins=(),ca_file=None,before_request=lambda:None):
    endpoint(resource);base=origin(resource)
    client=UpstreamOAuthClient(resource,base,client_id='metadata-only',approved_origins=approved_metadata_origins,ca_file=ca_file,before_request=before_request)
    if challenge_headers is None:challenge_headers=client._request(resource,deadline=deadline,probe=True)['www_authenticate']
    challenge=parse_challenge(challenge_headers)
    u=urlsplit(resource);urls=[challenge['resource_metadata']] if 'resource_metadata' in challenge else [base+'/.well-known/oauth-protected-resource'+u.path,base+'/.well-known/oauth-protected-resource']
    body=None
    for url in dict.fromkeys(urls):
        try:body=client._request(url,deadline=deadline);break
        except PlatformError as error:
            if error.code!='GATEWAY_OAUTH_METADATA_MISSING':raise
    if body is None:fail('GATEWAY_OAUTH_METADATA_MISSING','Protected resource metadata unavailable.')
    issuers=body.get('authorization_servers')
    if body.get('resource')!=resource or not isinstance(issuers,list) or not 1<=len(issuers)<=10 or any(not isinstance(v,str) for v in issuers) or len(set(issuers))!=len(issuers):fail('GATEWAY_OAUTH_RESOURCE','Protected resource metadata does not identify this resource.')
    for issuer in issuers:endpoint(issuer)
    return {'resource':resource,'authorization_servers':issuers,'scopes':challenge.get('scopes',scopes(body.get('scopes_supported',[]))),'scope_from_challenge':'scopes' in challenge}


class UpstreamOAuthSession:
    """Trusted host resolver. Persistence hooks must be durable before live use.

    Never retries a refresh after admission. Cleanup never initiates a refresh.
    The resolver cannot supply this token to a different resource/reference.
    """
    def __init__(self,client,tokens,*,credential_ref,record_attempt,record_success,record_failure,skew=15):
        if type(tokens) is not UpstreamTokens or tokens.binding!=client.binding() or not isinstance(credential_ref,str) or not re.fullmatch(r'secret://[A-Za-z0-9][A-Za-z0-9/_-]{0,120}',credential_ref) or any(not callable(v) for v in (record_attempt,record_success,record_failure)) or type(skew) not in (int,float) or not math.isfinite(skew) or not 0<=skew<=60:raise ValueError('Use an exact existing reference, bound grant and explicit persistence hooks')
        self.client=client;self.tokens=tokens;self.reference=credential_ref;self.attempt=record_attempt;self.success=record_success;self.failure=record_failure;self.skew=skew;self.lock=threading.RLock();self.state='ready'
    def __repr__(self):return '<bound upstream OAuth session>'
    def resolve_for_gateway(self,reference,resource,*,deadline,allow_refresh,before_send,execution_fd=None):
        if reference!=self.reference or resource!=self.client.resource:fail('GATEWAY_OAUTH_BINDING','This grant belongs to another upstream.')
        if not self.lock.acquire(timeout=max(0,deadline-time.monotonic())):fail('GATEWAY_DEADLINE','Credential resolution exceeded its logical transport budget.')
        try:
            if self.tokens.binding!=self.client.binding():self.state='reauth_required'
            if self.state!='ready':fail('GATEWAY_OAUTH_REAUTH_REQUIRED','Refresh outcome is uncertain or authorization is no longer valid.')
            before_send()
            if self.tokens.expires_at>self.client.clock()+(self.skew if allow_refresh else 0):return self.tokens.access_token
            if not allow_refresh:fail('GATEWAY_OAUTH_REAUTH_REQUIRED','Cleanup cannot refresh an expired authorization.')
            attempted=False
            def admitted():
                nonlocal attempted
                before_send()
                try:self.attempt(self.tokens)
                except Exception:
                    self.state='uncertain';fail('GATEWAY_OAUTH_PERSISTENCE','Refresh admission could not be confirmed; do not replay.')
                attempted=True;self.state='refreshing'
            try:
                value=self.client.refresh(self.tokens,deadline=deadline,before_send=admitted,execution_fd=execution_fd)
                if value.expires_at<=self.client.clock():fail('GATEWAY_OAUTH_REAUTH_REQUIRED','New access token is already expired.')
                try:self.success(value)
                except Exception:fail('GATEWAY_OAUTH_PERSISTENCE','Refreshed credentials could not be saved; do not replay.')
                self.tokens=value;self.state='ready';return value.access_token
            except BaseException as error:
                if attempted:
                    self.state='reauth_required' if isinstance(error,PlatformError) and error.code in ('GATEWAY_OAUTH_INVALID_GRANT','GATEWAY_OAUTH_INVALID_CLIENT') else 'uncertain'
                    try:self.failure(self.state)
                    except Exception:fail('GATEWAY_OAUTH_PERSISTENCE','Refresh outcome could not be recorded; no replay.')
                raise
        finally:self.lock.release()

    def reject_for_gateway(self,reference,resource,rejected_token):
        if reference!=self.reference or resource!=self.client.resource:fail('GATEWAY_OAUTH_BINDING','This rejection belongs to another upstream.')
        with self.lock:
            if not isinstance(rejected_token,str) or not hmac.compare_digest(rejected_token,self.tokens.access_token):return
            self.state='reauth_required'
            try:self.failure(self.state)
            except Exception:fail('GATEWAY_OAUTH_PERSISTENCE','Rejected authorization could not be recorded; do not replay.')
