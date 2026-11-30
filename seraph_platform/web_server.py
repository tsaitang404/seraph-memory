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


def website(service,accounts,*,origin,port=0):
    parsed=urlsplit(origin)
    if parsed.scheme!='https' or not parsed.hostname or parsed.path or parsed.query or parsed.fragment or parsed.username or parsed.password:
        raise ValueError('An exact HTTPS public origin is required')
    authority=parsed.netloc
    class Handler(BaseHTTPRequestHandler):
        server_version='Seraph';sys_version=''
        def log_message(self,*args):pass
        def handle_one_request(self):
            self.connection.settimeout(15)
            return super().handle_one_request()
        def check_host(self):
            if self.headers.get_all('Host')!=[authority]:raise LoginError('Invalid host')
            if self.headers.get('Sec-Fetch-Site')=='cross-site':raise LoginError('Invalid origin')
        def reply(self,status,body,kind='application/json; charset=utf-8',cookie=None):
            blob=json.dumps(body,ensure_ascii=False).encode() if kind.startswith('application/json') else body
            self.send_response(status);self.send_header('Content-Type',kind);self.send_header('Content-Length',str(len(blob)))
            self.send_header('Cache-Control','no-store');self.send_header('X-Content-Type-Options','nosniff')
            self.send_header('Referrer-Policy','no-referrer');self.send_header('X-Frame-Options','DENY')
            self.send_header('Content-Security-Policy',"default-src 'self'; script-src 'self'; style-src 'self'; img-src 'self' data:; connect-src 'self'; frame-ancestors 'none'; base-uri 'none'; form-action 'self'")
            if cookie is not None:self.send_header('Set-Cookie',cookie)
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
            service.store._principal(Session(identity['principal_id']))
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
            try:
                self.check_host();path=urlsplit(self.path).path
                assets={'/':'index.html','/login':'index.html','/app.js':'app.js','/style.css':'style.css'}
                assets.update({ '/'+name:name for name in ('gateway-ui.mjs','git-publications-ui.mjs','plugins-ui.mjs','profiles-ui.mjs','settings-ui.mjs','processing-ui.mjs','knowledge-ui.mjs','graph-view.mjs','graph-scope.mjs','tag-regions.mjs','layout-storage.mjs')})
                if path in assets:
                    asset=assets[path]
                    kind='text/javascript; charset=utf-8' if asset.endswith(('.js','.mjs')) else 'text/css; charset=utf-8' if asset.endswith('.css') else 'text/html; charset=utf-8'
                    return self.reply(200,(ASSETS/asset).read_bytes(),kind)
                identity=self.identity()
                if path=='/api/session':return self.reply(200,{k:identity[k] for k in ('username','scope_ids','expires_at','csrf')})
                if path=='/api/tools':return self.reply(200,{'tools':service.descriptors()})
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
            try:
                self.check_host();body=self.body();path=urlsplit(self.path).path
                if path=='/auth/login':
                    if set(body)!={'username','password'}:raise ValueError('Invalid fields')
                    token=accounts.login(body['username'],body['password'])
                    # Verify the live platform identity before issuing its session cookie.
                    try:service.store._principal(Session(accounts.session(token)['principal_id']))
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
                if path=='/api/call':
                    if set(body)!={'name','arguments'}:raise ValueError('Invalid fields')
                    credential=Credential(identity['digest'],identity['principal_id'],frozenset(identity['scope_ids']),identity['expires_at'])
                    return self.reply(200,{'result':service.call(credential,body['name'],body['arguments'])})
                self.reply(404,{'error':'NOT_FOUND'})
            except LoginError:self.reply(401,{'error':'INVALID_LOGIN'})
            except PlatformError as e:self.reply(403 if e.code=='FORBIDDEN' else 400,{'error':e.code})
            except (ValueError,TypeError):self.reply(400,{'error':'INVALID_REQUEST'})
            except (TimeoutError,ConnectionError):self.close_connection=True
            except Exception:self.reply(500,{'error':'INTERNAL_ERROR'})
    return HTTPServer(('127.0.0.1',port),Handler)


def main(argv=None):
    parser=argparse.ArgumentParser(description='Seraph website and local account administration')
    parser.add_argument('action',choices=('serve','user-add','password-reset'))
    parser.add_argument('--database',type=Path,default=Path.home()/'.local/share/seraph-memory/platform.db')
    parser.add_argument('--accounts',type=Path,default=Path.home()/'.local/state/seraph-memory/web-accounts.db')
    parser.add_argument('--username');parser.add_argument('--principal');parser.add_argument('--scope',action='append')
    parser.add_argument('--identity-file',type=Path,help='Explicit existing local identity metadata; only for user-add')
    parser.add_argument('--origin');parser.add_argument('--port',type=int,default=8788)
    parser.add_argument('--session-days',type=int,default=90)
    args=parser.parse_args(argv);store=accounts=server=None
    try:
        if not args.database.is_file() or args.database.is_symlink():raise ValueError('Explicit existing knowledge database required')
        store=PlatformStore(args.database);accounts=WebAccounts(args.accounts,session_days=args.session_days)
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
        service=ToolService(store,[]);server=website(service,accounts,origin=args.origin,port=args.port)
        _serve_until_signal(server);return 0
    except (ValueError,LoginError,PlatformError):
        print('无法完成操作，请检查配置、账号及已有身份权限。');return 1
    finally:
        if server is not None:server.server_close()
        if accounts is not None:accounts.close()
        if store is not None:store.close()


if __name__=='__main__':raise SystemExit(main())
