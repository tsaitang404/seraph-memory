"""Opt-in inbound OAuth HTTP adapter. No ambient cookie access to MCP tools."""
import base64
import json
from urllib.parse import urlsplit,parse_qsl
from .oauth_store import OAuthError
from .core import PlatformError,TokenScopeError
from .service import unique_object
from .web_auth import LoginError


def fields(value):
    pairs=parse_qsl(value,keep_blank_values=True,strict_parsing=True,max_num_fields=30)
    if len(dict(pairs))!=len(pairs):raise OAuthError('invalid_request')
    return dict(pairs)


class OAuthHTTP:
    def __init__(self,oauth,service,origin):
        if oauth.issuer!=origin or oauth.resource!=origin+'/mcp' or service.store is not oauth.store:raise ValueError('Use the bound OAuth issuer and knowledge store')
        import copy
        from .gateway_router import GatewayRouter
        self.oauth=oauth;self.service=copy.copy(service);self.origin=origin
        self.service.credentials=();self.service.legacy_http=None;self.service.credential_lookup=oauth.credential
        self.service.gateway_router=GatewayRouter(service.store,authorize=self.service._gateway_authorize,enabled=service.gateway_router.enabled,client_factory=service.gateway_router._factory)
    def challenge(self,error=None,scope=None):
        value='Bearer resource_metadata="'+self.origin+'/.well-known/oauth-protected-resource/mcp"'
        if error:value+=', error="'+error+'"'
        if scope:value+=', scope="'+scope+'"'
        return {'WWW-Authenticate':value}
    def raw_body(self,h,kind):
        if h.headers.get_content_type()!=kind or h.headers.get_all('Transfer-Encoding'):raise OAuthError('invalid_request')
        lengths=h.headers.get_all('Content-Length',[])
        if len(lengths)!=1 or not lengths[0].isdigit() or not 0<int(lengths[0])<=262144:raise OAuthError('invalid_request')
        raw=h.rfile.read(int(lengths[0]))
        if len(raw)!=int(lengths[0]):raise OAuthError('invalid_request')
        return raw.decode('utf-8')
    def client_auth(self,h,params):
        headers=h.headers.get_all('Authorization',[])
        if len(headers)>1:raise OAuthError('invalid_client',401)
        if headers:
            if 'client_secret' in params or not headers[0].startswith('Basic '):raise OAuthError('invalid_client',401)
            try:
                from urllib.parse import unquote_plus
                key,secret=base64.b64decode(headers[0][6:],validate=True).decode('utf-8').split(':',1)
                key=unquote_plus(key);secret=unquote_plus(secret)
            except (ValueError,UnicodeError):raise OAuthError('invalid_client',401) from None
            if 'client_id' in params and params['client_id']!=key:raise OAuthError('invalid_client',401)
            params['client_id']=key;return 'client_secret_basic',secret
        if 'client_secret' in params:return 'client_secret_post',params.pop('client_secret')
        return 'none',None
    def handle(self,h,method):
        parsed=urlsplit(h.path);path=parsed.path
        public_get={'/.well-known/oauth-authorization-server','/.well-known/oauth-protected-resource','/.well-known/oauth-protected-resource/mcp','/authorize','/oauth/consent','/oauth-consent.js'}
        public_post={'/token','/revoke','/register','/mcp'}
        if path not in public_get|public_post|{'/api/oauth/consent','/api/oauth/grants','/api/oauth/revoke','/api/oauth/status','/api/oauth/clients','/api/oauth/client-preview','/api/oauth/client-apply'}:return False
        try:
            h.check_host(public=True)
            if method=='OPTIONS':
                if path not in ('/token','/register','/revoke') and not path.startswith('/.well-known/'):
                    h.reply(405,{'error':'METHOD_NOT_ALLOWED'});return True
                h.reply(204,b'',kind='text/plain',extra={'Access-Control-Allow-Origin':'*','Access-Control-Allow-Methods':'GET, POST, OPTIONS','Access-Control-Allow-Headers':'Content-Type, Authorization'})
            elif method=='GET':
                if path=='/.well-known/oauth-authorization-server':h.reply(200,self.oauth.metadata(),extra={'Access-Control-Allow-Origin':'*'})
                elif path.startswith('/.well-known/oauth-protected-resource'):h.reply(200,self.oauth.resource_metadata(),extra={'Access-Control-Allow-Origin':'*'})
                elif path=='/authorize':
                    nonce=self.oauth.begin(fields(parsed.query));h.reply(303,b'',kind='text/plain',extra={'Location':'/oauth/consent?request='+nonce})
                elif path in ('/oauth/consent','/oauth-consent.js'):
                    from .web_server import ASSETS
                    asset='oauth-consent.js' if path.endswith('.js') else 'oauth-consent.html'
                    h.reply(200,(ASSETS/asset).read_bytes(),kind='text/javascript; charset=utf-8' if asset.endswith('.js') else 'text/html; charset=utf-8')
                elif path=='/api/oauth/status':h.reply(200,self.oauth.management(h.identity()))
                elif path=='/api/oauth/clients':
                    params=fields(parsed.query)
                    if set(params)-{'after','limit'}:raise OAuthError('invalid_request')
                    from .core import Session
                    account=self.oauth.management(h.identity())
                    if not account['is_owner']:raise OAuthError('access_denied',403)
                    h.reply(200,self.oauth.clients(Session(self.oauth.owner),after=params.get('after',''),limit=int(params.get('limit','25'))))
                elif path=='/api/oauth/consent':
                    params=fields(parsed.query)
                    if set(params)!={'request'}:raise OAuthError('invalid_request')
                    h.reply(200,self.oauth.consent(h.identity(),params['request']))
                elif path=='/api/oauth/grants':
                    params=fields(parsed.query)
                    if set(params)-{'after','limit'}:raise OAuthError('invalid_request')
                    h.reply(200,self.oauth.grants(h.identity(),after=params.get('after',''),limit=int(params.get('limit','25'))))
                elif path=='/mcp':
                    credential=self.authenticate(h);h.reply(405,{'error':'METHOD_NOT_ALLOWED'},extra={'Allow':'POST'})
                else:h.reply(405,{'error':'METHOD_NOT_ALLOWED'})
            elif method=='POST':
                if path in ('/token','/revoke'):
                    params=fields(self.raw_body(h,'application/x-www-form-urlencoded'));auth,secret=self.client_auth(h,params)
                    result=self.oauth.token(params,auth_method=auth,client_secret=secret) if path=='/token' else self.oauth.revoke(params,auth_method=auth,client_secret=secret)
                    h.reply(200,result or {},extra={'Access-Control-Allow-Origin':'*'})
                elif path=='/register':
                    body=json.loads(self.raw_body(h,'application/json'),object_pairs_hook=unique_object)
                    h.reply(201,self.oauth.register(body),extra={'Access-Control-Allow-Origin':'*'})
                elif path=='/mcp':self.mcp(h)
                elif path in ('/api/oauth/consent','/api/oauth/revoke','/api/oauth/client-preview','/api/oauth/client-apply'):
                    import hmac
                    body=h.body();identity=h.identity();csrf=h.headers.get_all('X-CSRF-Token',[])
                    if len(csrf)!=1 or not hmac.compare_digest(csrf[0],identity['csrf']):raise OAuthError('csrf_required',403)
                    if path.endswith('/consent'):
                        if set(body)!={'request','scope_ids','approved_scopes','plan_digest','allow'}:raise OAuthError('invalid_request')
                        h.reply(200,{'redirect_uri':self.oauth.approve(identity,body['request'],scope_ids=body['scope_ids'],approved_scopes=body['approved_scopes'],plan_digest=body['plan_digest'],allow=body['allow'])})
                    elif path in ('/api/oauth/client-preview','/api/oauth/client-apply'):
                        required={'client_id','enabled','expected_revision'}
                        if path.endswith('apply'):required.add('plan_digest')
                        if set(body)!=required:raise OAuthError('invalid_request')
                        fn=self.oauth.client_apply if path.endswith('apply') else self.oauth.client_plan
                        h.reply(200,fn(identity,**body))
                    else:
                        if set(body)!={'grant_id'}:raise OAuthError('invalid_request')
                        self.oauth.revoke_grant(identity,body['grant_id']);h.reply(200,{'ok':True})
                else:h.reply(405,{'error':'METHOD_NOT_ALLOWED'})
            else:h.reply(405,{'error':'METHOD_NOT_ALLOWED'})
        except OAuthError as exc:h.reply(exc.status,{'error':exc.error},extra=self.challenge('invalid_token') if path=='/mcp' and exc.status==401 else {})
        except TokenScopeError as exc:h.reply(403,{'error':'insufficient_scope'},extra=self.challenge('insufficient_scope',exc.required_scope))
        except LoginError:h.reply(401,{'error':'login_required'})
        except PlatformError as exc:
            status=401 if exc.code=='UNAUTHENTICATED' else 403
            h.reply(status,{'error':'invalid_token' if status==401 else 'access_denied'},extra=self.challenge('invalid_token') if path=='/mcp' and status==401 else {})
        except (ValueError,TypeError,UnicodeError):h.reply(400,{'error':'invalid_request'})
        return True
    def authenticate(self,h):
        if len(h.headers.get_all('Authorization',[]))!=1:raise OAuthError('invalid_token',401)
        # A dedicated service accepts only this issuer's access tokens. Static
        # Agent credentials and account cookies never become public MCP tokens.
        return self.service.authenticate(h.headers['Authorization'])
    def mcp(self,h):
        from .mcp import dispatch,VERSIONS
        origins=h.headers.get_all('Origin',[])
        if origins and origins!=[self.origin]:raise OAuthError('access_denied',403)
        credential=self.authenticate(h)
        versions=h.headers.get_all('MCP-Protocol-Version',[])
        if len(versions)>1 or (versions and versions[0] not in VERSIONS):raise OAuthError('invalid_request')
        if 'application/json' not in h.headers.get('Accept','') or 'text/event-stream' not in h.headers.get('Accept',''):h.reply(406,{'error':'NOT_ACCEPTABLE'});return
        raw=self.raw_body(h,'application/json')
        try:message=json.loads(raw,object_pairs_hook=unique_object)
        except ValueError:
            from .mcp import error
            h.reply(400,error(None,-32700,'Parse error'));return
        result=dispatch(self.service,credential,message,protocol_version=versions[0] if versions else '2025-03-26');h.reply(202 if result is None else 200,result)
