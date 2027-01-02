"""Loopback website with account sessions; existing Agent API remains separate."""
import argparse
import getpass
import hmac
from http.cookies import SimpleCookie
from http.server import BaseHTTPRequestHandler,HTTPServer
import json
from pathlib import Path
import sys
from urllib.parse import urlsplit,parse_qs

from .core import PlatformStore,Session,PlatformError
from .service import ToolService,Credential,unique_object,_serve_until_signal
from .web_auth import WebAccounts,LoginError

COOKIE='__Host-seraph_session'
ASSETS=Path(__file__).with_name('web_assets')


def website(service,accounts,*,origin,port=0,oauth=None,upstream_authorization=None):
    parsed=urlsplit(origin)
    if parsed.scheme!='https' or not parsed.hostname or parsed.path or parsed.query or parsed.fragment or parsed.username or parsed.password:
        raise ValueError('An exact HTTPS public origin is required')
    authority=parsed.netloc
    from .oauth_http import OAuthHTTP
    oauth_http=None if oauth is None else OAuthHTTP(oauth,service,origin)
    from .upstream_web import UpstreamWebHTTP
    upstream_http=None if upstream_authorization is None else UpstreamWebHTTP(upstream_authorization)
    if upstream_authorization is not None and (upstream_authorization.service is not service or upstream_authorization.accounts is not accounts or upstream_authorization.origin!=origin):raise ValueError('Use the same authenticated host and origin')
    class Handler(BaseHTTPRequestHandler):
        server_version='Seraph';sys_version=''
        def log_message(self,*args):pass
        def handle_one_request(self):
            self.connection.settimeout(15)
            return super().handle_one_request()
        def check_host(self,public=False):
            if self.headers.get_all('Host')!=[authority]:raise LoginError('Invalid host')
            if not public and self.headers.get('Sec-Fetch-Site')=='cross-site':raise LoginError('Invalid origin')
        def reply(self,status,body,kind='application/json; charset=utf-8',cookie=None,extra=None):
            blob=b'' if body is None and status in (202,204) else json.dumps(body,ensure_ascii=False).encode() if kind.startswith('application/json') else body
            self.send_response(status);self.send_header('Content-Type',kind);self.send_header('Content-Length',str(len(blob)))
            self.send_header('Cache-Control','no-store');self.send_header('X-Content-Type-Options','nosniff')
            self.send_header('Referrer-Policy','no-referrer');self.send_header('X-Frame-Options','DENY')
            self.send_header('Content-Security-Policy',"default-src 'self'; script-src 'self'; style-src 'self'; img-src 'self' data:; connect-src 'self'; frame-ancestors 'none'; base-uri 'none'; form-action 'self'")
            if cookie is not None:self.send_header('Set-Cookie',cookie)
            for key,value in (extra or {}).items():self.send_header(key,value)
            self.end_headers();self.wfile.write(blob)
        def cookie(self):
            headers=self.headers.get_all('Cookie',[])
            if len(headers)!=1:return None
            raw=headers[0]
            if raw.count(COOKIE+'=')!=1:return None
            try:
                jar=SimpleCookie();jar.load(raw);return jar[COOKIE].value if COOKIE in jar else None
            except Exception:return None
        def identity(self):
            self.check_host();identity=accounts.session(self.cookie())
            with service.store._lock:service.store._principal(Session(identity['principal_id']))
            return identity
        def body(self):
            if self.headers.get_all('Origin')!=[origin]:raise LoginError('Invalid origin')
            if self.headers.get_content_type()!='application/json' or self.headers.get('Transfer-Encoding') is not None:
                raise ValueError('JSON required')
            lengths=self.headers.get_all('Content-Length',[])
            if len(lengths)!=1:raise ValueError('Length required')
            length=int(lengths[0])
            if not 0<length<=262144:raise ValueError('Body too large')
            raw=self.rfile.read(length)
            if len(raw)!=length:raise ValueError('Incomplete body')
            value=json.loads(raw,object_pairs_hook=unique_object)
            if not isinstance(value,dict):raise ValueError('Object required')
            return value
        def do_GET(self):
            if upstream_http is not None:
                try:
                    if upstream_http.handle(self,'GET'):return
                except (TimeoutError,ConnectionError):self.close_connection=True;return
                except Exception:self.reply(500,{'error':'INTERNAL_ERROR'});return
            if oauth_http is not None:
                try:
                    if oauth_http.handle(self,'GET'):return
                except (TimeoutError,ConnectionError):self.close_connection=True;return
                except Exception:self.reply(500,{'error':'INTERNAL_ERROR'});return
            with service.store._lock:return self.website_GET()
        def website_GET(self):
            try:
                self.check_host();path=urlsplit(self.path).path
                assets={'/':'index.html','/login':'index.html','/app.js':'app.js','/style.css':'style.css'}
                assets.update({ '/'+name:name for name in ('evidence-ui.mjs','evidence-propagation-ui.mjs','lexical-maintenance-ui.mjs','hybrid-search-ui.mjs','link-correction-ui.mjs','resident-policy-ui.mjs','resident-ui.mjs','pins-ui.mjs','context-ui.mjs','extraction-ui.mjs','historical-review-ui.mjs','verification-ui.mjs','predicate-settings.mjs','recovery-ui.mjs','scope-session.mjs','gateway-ui.mjs','git-publications-ui.mjs','plugins-ui.mjs','plugin-contributions.mjs','trilium-sync-ui.mjs','trilium-onboarding-ui.mjs','profiles-ui.mjs','settings-ui.mjs','processing-ui.mjs','knowledge-ui.mjs','knowledge-admission-ui.mjs','entity-merge-ui.mjs','endpoint-review-selection-ui.mjs','split-endpoint-review-ui.mjs','entity-split-ui.mjs','entity-alias-split-ui.mjs','quarantine-ui.mjs','knowledge-withdrawal.mjs','graph-view.mjs','graph-scope.mjs','tag-regions.mjs','layout-storage.mjs','oauth-management.mjs','upstream-authorization.mjs')})
                assets['/vector-status-ui.mjs']='vector-status-ui.mjs'
                assets['/observability-graph-ui.mjs']='observability-graph-ui.mjs'
                assets['/observability-lineage-ui.mjs']='observability-lineage-ui.mjs'
                assets['/observability-operations-ui.mjs']='observability-operations-ui.mjs'
                assets['/recall-observations-ui.mjs']='recall-observations-ui.mjs'
                assets['/promotion-evidence-ui.mjs']='promotion-evidence-ui.mjs'
                assets['/entity-name-aliases.mjs']='entity-name-aliases.mjs'
                assets['/adjustment-settings.mjs']='adjustment-settings.mjs'
                assets['/evidence-review-ui.mjs']='evidence-review-ui.mjs'
                assets['/source-decision-lifecycle.mjs']='source-decision-lifecycle.mjs'
                assets['/source-compensation-ui.mjs']='source-compensation-ui.mjs'
                assets['/knowledge-lock-session.mjs']='knowledge-lock-session.mjs'
                assets['/adjustment-tasks-ui.mjs']='adjustment-tasks-ui.mjs'
                assets['/adjustment-scans-ui.mjs']='adjustment-scans-ui.mjs'
                assets['/adjustment-stages-ui.mjs']='adjustment-stages-ui.mjs'
                assets['/entity-change-history-ui.mjs']='entity-change-history-ui.mjs'
                assets['/composite-history-ui.mjs']='composite-history-ui.mjs'
                assets['/knowledge-history-ui.mjs']='knowledge-history-ui.mjs'
                assets['/instance-credentials-ui.mjs']='instance-credentials-ui.mjs'
                if path in assets:
                    asset=assets[path]
                    kind='text/javascript; charset=utf-8' if asset.endswith(('.js','.mjs')) else 'text/css; charset=utf-8' if asset.endswith('.css') else 'text/html; charset=utf-8'
                    return self.reply(200,(ASSETS/asset).read_bytes(),kind)
                identity=self.identity()
                if path=='/api/upstream-oauth/status':return self.reply(200,{'enabled':False})
                if path=='/api/oauth/status':return self.reply(200,{'enabled':False})
                if path=='/api/session':return self.reply(200,{k:identity[k] for k in ('username','scope_ids','expires_at','csrf')})
                if path=='/api/scopes':
                    items=[]
                    for scope in identity['scope_ids']:
                        try:service.store._authorize(Session(identity['principal_id']),scope,'read',recovery_metadata=True)
                        except PlatformError:continue
                        row=service.store.db.execute('SELECT id,name FROM scopes WHERE id=?',(scope,)).fetchone()
                        if row is not None:
                            item=dict(row)
                            if service.store.db.execute("SELECT 1 FROM forgetting_recovery_heads h JOIN forgetting_recovery_revisions r ON r.scope_id=h.scope_id AND r.revision=h.revision WHERE h.scope_id=? AND r.state='armed'",(scope,)).fetchone():item['recovery_required']=True
                            items.append(item)
                    items.sort(key=lambda item:(item['name'].casefold(),item['id']))
                    return self.reply(200,{'username':identity['username'],'items':items})
                if path=='/api/instance-credentials':
                    from .instance_credentials import InstanceCredentials
                    params=parse_qs(urlsplit(self.path).query,keep_blank_values=True)
                    if set(params)-{'scope','instance'} or any(len(v)!=1 for v in params.values()):raise ValueError('Invalid fields')
                    scope=params.get('scope',[''])[0]
                    if scope not in identity['scope_ids']:raise LoginError('Scope unavailable')
                    session=Session(identity['principal_id'])
                    manager=InstanceCredentials(service.store)
                    if 'instance' in params:
                        return self.reply(200,manager.list(session,scope,instance_id=params['instance'][0]))
                    with service.store.transaction(read_only=True):
                        actor=service.store._admin(session)
                        service.store._authorize(session,scope,'admin')
                        rows=service.store.db.execute('''SELECT i.id,i.profile_id,i.status FROM hermes_instances i
                            JOIN scopes s ON s.id=i.scope_id AND s.workspace_id=?
                            WHERE i.scope_id=? ORDER BY i.id LIMIT 101''',(actor['workspace_id'],scope)).fetchall()
                        return self.reply(200,{'instances':[dict(r) for r in rows[:100]],'truncated':len(rows)>100})
                if path=='/api/tools':return self.reply(200,{'tools':service.descriptors()})
                if path=='/api/observability':
                    from .observability import snapshot
                    params=parse_qs(urlsplit(self.path).query)
                    scope=params.get('scope',[''])[0]
                    if scope not in identity['scope_ids']:raise LoginError('Scope unavailable')
                    def boundary(key):
                        value=params.get(key,[None])[0]
                        return None if value is None else float(value)
                    return self.reply(200,snapshot(service.store,Session(identity['principal_id']),scope,
                        instance_id=params.get('instance',[None])[0],start=boundary('start'),end=boundary('end')))
                if path=='/api/overview':
                    scopes=[]
                    for scope in identity['scope_ids']:
                        try:service.store._authorize(Session(identity['principal_id']),scope,'read')
                        except PlatformError:continue
                        counts={table:service.store.db.execute('SELECT count(*) FROM '+table+' WHERE scope_id=?',(scope,)).fetchone()[0] for table in ('entities','assertions','memory_caches','plugin_documents','migration_review_holds')}
                        jobs=[dict(r) for r in service.store.db.execute('SELECT kind,state,count(*) count FROM jobs WHERE scope_id=? GROUP BY kind,state',(scope,))]
                        scopes.append({'id':scope,'counts':counts,'jobs':jobs})
                    return self.reply(200,{'scopes':scopes})
                if path=='/api/entities':
                    params=parse_qs(urlsplit(self.path).query);scope=params.get('scope',[''])[0]
                    if scope not in identity['scope_ids']:raise LoginError('Scope unavailable')
                    service.store._authorize(Session(identity['principal_id']),scope,'read');after=params.get('after',[''])[0]
                    rows=service.store.db.execute('''SELECT e.id,e.type_key,e.current_revision,r.name,r.description
                      FROM entities e JOIN entity_revisions r ON r.entity_id=e.id AND r.revision=e.current_revision
                      WHERE e.scope_id=? AND e.id>? ORDER BY e.id LIMIT 51''',(scope,after)).fetchall()
                    return self.reply(200,{'items':[dict(r) for r in rows[:50]],'next_after':rows[49]['id'] if len(rows)>50 else None})
                self.reply(404,{'error':'NOT_FOUND'})
            except LoginError:self.reply(401,{'error':'LOGIN_REQUIRED'})
            except PlatformError:self.reply(403,{'error':'ACCESS_DENIED'})
            except (ValueError,TypeError):self.reply(400,{'error':'INVALID_REQUEST'})
            except (TimeoutError,ConnectionError):self.close_connection=True
            except Exception:self.reply(500,{'error':'INTERNAL_ERROR'})
        def do_POST(self):
            if upstream_http is not None:
                try:
                    if upstream_http.handle(self,'POST'):return
                except (TimeoutError,ConnectionError):self.close_connection=True;return
                except Exception:self.reply(500,{'error':'INTERNAL_ERROR'});return
            if oauth_http is not None:
                try:
                    if oauth_http.handle(self,'POST'):return
                except (TimeoutError,ConnectionError):self.close_connection=True;return
                except Exception:self.reply(500,{'error':'INTERNAL_ERROR'});return
            return self.website_POST()
        def website_POST(self):
            try:
                self.check_host();body=self.body();path=urlsplit(self.path).path
                if path=='/auth/login':
                    if set(body)!={'username','password'}:raise ValueError('Invalid fields')
                    token=accounts.login(body['username'],body['password'])
                    # Verify the live platform identity before issuing its session cookie.
                    try:
                        with service.store._lock:service.store._principal(Session(accounts.session(token)['principal_id']))
                    except BaseException:accounts.logout(token);raise
                    return self.reply(200,{'ok':True},cookie=COOKIE+'='+token+'; Secure; HttpOnly; SameSite=Strict; Path=/; Max-Age='+str(accounts.lifetime))
                identity=self.identity();csrf=self.headers.get_all('X-CSRF-Token',[])
                if len(csrf)!=1 or not hmac.compare_digest(csrf[0],identity['csrf']):return self.reply(403,{'error':'CSRF_REQUIRED'})
                if path=='/auth/logout':
                    accounts.logout(self.cookie());return self.reply(200,{'ok':True},cookie=COOKIE+'=; Secure; HttpOnly; SameSite=Strict; Path=/; Max-Age=0')
                if path=='/auth/password':
                    if set(body)!={'old_password','new_password'}:raise ValueError('Invalid fields')
                    accounts.change_password(identity['username'],body['old_password'],body['new_password'])
                    return self.reply(200,{'ok':True},cookie=COOKIE+'=; Secure; HttpOnly; SameSite=Strict; Path=/; Max-Age=0')
                if path in ('/api/observability/record','/api/observability/feedback'):
                    scope=body.get('scope_id')
                    if scope not in identity['scope_ids']:raise LoginError('Scope unavailable')
                    from .recall_observations import record,feedback
                    args={key:value for key,value in body.items() if key!='scope_id'}
                    allowed=({'kind','samples','operation_id','instance_id','dataset_version','k','layer'}
                             if path.endswith('/record') else {'run_id','useful','operation_id'})
                    if set(args)-allowed:raise ValueError('Invalid fields')
                    function=record if path.endswith('/record') else feedback
                    return self.reply(200,function(service.store,Session(identity['principal_id']),scope,**args))
                if path.startswith('/api/instance-credentials/'):
                    from .instance_credentials import InstanceCredentials
                    action=path.removeprefix('/api/instance-credentials/')
                    expected={'issue':{'scope_id','instance_id','channel','lifetime_seconds','operation_id'},
                              'rotate':{'scope_id','instance_id','credential_id','lifetime_seconds','operation_id'},
                              'revoke':{'scope_id','instance_id','credential_id','operation_id'},
                              'template':{'scope_id','instance_id','credential_id'}}
                    if action not in expected or set(body)!=expected[action]:raise ValueError('Invalid fields')
                    scope=body['scope_id']
                    if scope not in identity['scope_ids']:raise LoginError('Scope unavailable')
                    manager=InstanceCredentials(service.store)
                    return self.reply(200,getattr(manager,action)(Session(identity['principal_id']),scope,
                        **{k:v for k,v in body.items() if k!='scope_id'}))
                if path=='/api/call':
                    if set(body)!={'name','arguments'}:raise ValueError('Invalid fields')
                    def resolve_account():
                        current=self.identity()
                        return Credential(current['digest'],current['principal_id'],frozenset(current['scope_ids']),current['expires_at'])
                    return self.reply(200,{'result':service.call_account_session(resolve_account,body['name'],body['arguments'])})
                self.reply(404,{'error':'NOT_FOUND'})
            except LoginError:self.reply(401,{'error':'INVALID_LOGIN'})
            except PlatformError as e:self.reply(503 if e.code=='SERVER_BUSY' else 403 if e.code=='FORBIDDEN' else 400,{'error':e.code})
            except (ValueError,TypeError):self.reply(400,{'error':'INVALID_REQUEST'})
            except (TimeoutError,ConnectionError):self.close_connection=True
            except Exception:self.reply(500,{'error':'INTERNAL_ERROR'})
        def do_OPTIONS(self):
            try:
                if oauth_http is not None and oauth_http.handle(self,'OPTIONS'):return
                self.check_host();self.reply(405,{'error':'METHOD_NOT_ALLOWED'})
            except LoginError:self.reply(401,{'error':'INVALID_HOST'})
    from .service import GatewayHTTPServer
    server=(GatewayHTTPServer if oauth is not None or upstream_authorization is not None or service.read_pool is not None else HTTPServer)(('127.0.0.1',port),Handler)
    server.read_pool=service.read_pool
    return server


def main(argv=None):
    parser=argparse.ArgumentParser(description='Seraph website and local account administration')
    parser.add_argument('action',choices=('serve','user-add','password-reset'))
    parser.add_argument('--database',type=Path,default=Path.home()/'.local/share/seraph-memory/platform.db')
    parser.add_argument('--accounts',type=Path,default=Path.home()/'.local/state/seraph-memory/web-accounts.db')
    parser.add_argument('--username');parser.add_argument('--principal');parser.add_argument('--scope',action='append')
    parser.add_argument('--identity-file',type=Path,help='Explicit existing local identity metadata; only for user-add')
    parser.add_argument('--origin');parser.add_argument('--port',type=int,default=8788)
    parser.add_argument('--session-days',type=int,default=90)
    parser.add_argument('--enable-gateway-routing',action='store_true')
    parser.add_argument('--enable-trilium-read',action='store_true',help='Explicit existing-note observations for authenticated administrators; no remote writes')
    parser.add_argument('--enable-trilium-write',action='store_true',help='Explicit existing-note CAS delivery; requires the read gate and a writable connection')
    parser.add_argument('--trilium-secrets',type=Path,help='Existing private Trilium credential-reference map; no implicit gateway/model credential fallback')
    parser.add_argument('--enable-lexical-index',action='store_true',help='Explicit lexical candidate reads with canonical fallback; never starts maintenance')
    parser.add_argument('--read-execution-slots',type=int,default=0,help='Optional bounded read execution slots; 0 preserves existing concurrency.')
    parser.add_argument('--read-connections',type=int,default=0,help='Explicit 1..10 read-only connections; 0 preserves serial mode')
    parser.add_argument('--gateway-secrets',type=Path,help='Existing outbound credential reference map; never inbound OAuth tokens')
    parser.add_argument('--gateway-timeout',type=float,default=60)
    parser.add_argument('--gateway-cleanup-timeout',type=float,default=2)
    parser.add_argument('--upstream-oauth-config',type=Path,help='Explicit private existing-client web authorization configuration; no routing activation')
    parser.add_argument('--upstream-oauth-vault',type=Path,help='Explicit private local upstream authorization database')
    parser.add_argument('--upstream-oauth-owner',help='Existing workspace administrator who owns the upstream vault')
    parser.add_argument('--enable-oauth',action='store_true',help='Opt in to local-account OAuth on /mcp')
    parser.add_argument('--oauth-owner',help='Existing workspace administrator principal ID')
    parser.add_argument('--oauth-registration',action='store_true',help='Explicitly enable bounded dynamic client registration')
    parser.add_argument('--oauth-access-seconds',type=int,default=900)
    parser.add_argument('--oauth-refresh-days',type=int,default=90)
    from .read_host_options import add_arguments,options
    add_arguments(parser)
    args=parser.parse_args(argv)
    if (args.enable_trilium_read or args.enable_trilium_write or args.trilium_secrets is not None) and args.action!='serve':
        parser.error('Trilium host settings apply only to serve.')
    if args.enable_trilium_write and not args.enable_trilium_read:parser.error('Trilium writes require explicit reads.')
    if args.enable_trilium_read and args.trilium_secrets is None:parser.error('Trilium reads require an explicit private credential map.')
    if not 0<=args.read_execution_slots<=args.read_connections<=10:parser.error('Use 0..10 read connections and 0..read-connections execution slots.')
    derived_reads=options(parser,args)
    store=accounts=server=oauth=upstream_vault=None
    try:
        if not args.database.is_file() or args.database.is_symlink():raise ValueError('Explicit existing knowledge database required')
        store=PlatformStore(args.database);accounts=WebAccounts(args.accounts,session_days=args.session_days)
        upstream_options=(args.upstream_oauth_config,args.upstream_oauth_vault,args.upstream_oauth_owner)
        if any(upstream_options) and (not all(upstream_options) or args.action!='serve'):raise ValueError('Use all explicit upstream web settings only with serve')
        if args.action!='serve':
            if not args.username:raise ValueError('Username required')
            if not sys.stdin.isatty():raise ValueError('Use an interactive terminal for passwords')
            if args.action=='user-add':
                if args.identity_file:
                    if args.principal or args.scope:raise ValueError('Choose explicit identity metadata or explicit IDs')
                    identity=json.loads(args.identity_file.read_text());args.principal=identity['principal_id'];args.scope=[identity['scope_id']]
                if not args.principal or not args.scope:raise ValueError('Explicit existing identity and scopes required')
                store._principal(Session(args.principal))
                for scope in args.scope:store._authorize(Session(args.principal),scope,'read')
            password=getpass.getpass('新密码（至少12个字符）: ')
            if not hmac.compare_digest(password.encode(),getpass.getpass('再次输入密码: ').encode()):raise ValueError('Passwords do not match')
            if args.action=='user-add':accounts.create(args.username,password,principal_id=args.principal,scope_ids=args.scope)
            else:accounts.reset_password(args.username,password)
            print('账号已保存；现有会话已按操作要求失效。');return 0
        if args.enable_oauth:
            if not args.oauth_owner:raise ValueError('Explicit existing OAuth owner required')
            from .oauth_store import OAuthStore
            oauth=OAuthStore(store,accounts,issuer=args.origin,owner_principal_id=args.oauth_owner,allow_registration=args.oauth_registration,access_seconds=args.oauth_access_seconds,refresh_days=args.oauth_refresh_days)
        elif args.oauth_owner or args.oauth_registration:raise ValueError('OAuth is not enabled')
        from .service import load_secret_map
        resolver=(lambda ref:load_secret_map(args.gateway_secrets).get(ref)) if args.gateway_secrets else None
        trilium_secrets=None if args.trilium_secrets is None else load_secret_map(args.trilium_secrets)
        service=ToolService(store,[],lexical_index_enabled=args.enable_lexical_index,read_connections=args.read_connections,read_execution_slots=args.read_execution_slots,**derived_reads,
            trilium_resolver=None if trilium_secrets is None else lambda ref:trilium_secrets.get(ref),
            trilium_read_enabled=args.enable_trilium_read,trilium_write_enabled=args.enable_trilium_write,
            gateway_routing_enabled=args.enable_gateway_routing,gateway_resolver=resolver,gateway_timeout=args.gateway_timeout,gateway_cleanup_timeout=args.gateway_cleanup_timeout)
        upstream_authorization=None
        if args.upstream_oauth_config:
            from .upstream_oauth import endpoint
            if not isinstance(args.origin,str) or endpoint(args.origin)!=args.origin or args.origin.count('/')!=2:raise ValueError('Use an exact HTTPS upstream callback origin')
            from .upstream_runtime import prepare_providers
            from .upstream_vault import UpstreamVault
            from .upstream_web import UpstreamWeb
            providers=prepare_providers(service,args.upstream_oauth_config,owner_principal_id=args.upstream_oauth_owner,resolve_secret=resolver)
            upstream_vault=UpstreamVault(args.upstream_oauth_vault,store,owner_principal_id=args.upstream_oauth_owner)
            upstream_authorization=UpstreamWeb(service,accounts,upstream_vault,origin=args.origin,providers=providers)
            service.configure_upstream_host(upstream_vault,providers)
        server=website(service,accounts,origin=args.origin,port=args.port,oauth=oauth,upstream_authorization=upstream_authorization)
        _serve_until_signal(server);return 0
    except (ValueError,LoginError,PlatformError,OSError):
        print('无法完成操作，请检查配置、账号及已有身份权限。');return 1
    finally:
        if server is not None:server.server_close()
        if upstream_vault is not None:upstream_vault.close()
        if oauth is not None:oauth.close()
        if accounts is not None:accounts.close()
        if store is not None:store.close()


if __name__=='__main__':raise SystemExit(main())
