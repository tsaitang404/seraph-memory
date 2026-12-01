"""Explicit Streamable HTTP MCP client; fixed endpoint, no retries or ambient auth.

Protocol: https://modelcontextprotocol.io/specification/2025-11-25/basic/transports
JSON and bounded POST SSE plus an explicitly bound native OAuth resolver are supported.
No reconnect, server requests, automatic client registration or OAuth bootstrap.
"""
import ipaddress,math,re,time
from contextlib import contextmanager
from urllib.parse import urlsplit,urlunsplit
from .core import PlatformError,fail,encode,identifier
from .gateway_wire import exchange,GatewayExecutorStillRunning
from .mcp import VERSIONS


def configuration(value):
    fields={'name','endpoint','transport','auth','credential_ref','verification_tool'}
    if not isinstance(value,dict) or set(value)!=fields or any(not isinstance(v,str) for v in value.values()):fail('GATEWAY_CONFIGURATION','Supply exact non-secret upstream metadata.')
    if not 1<=len(value['name'])<=100 or any(ord(c)<32 for c in value['name']):fail('GATEWAY_CONFIGURATION','Use a bounded display name.')
    try:
        u=urlsplit(value['endpoint']);port=u.port;host=u.hostname
        local=host=='localhost' or ipaddress.ip_address(host).is_loopback
    except (ValueError,TypeError):
        local=False
        try:u=urlsplit(value['endpoint']);port=u.port;host=u.hostname
        except (ValueError,TypeError):fail('GATEWAY_CONFIGURATION','Invalid MCP endpoint.')
    if (u.scheme not in ('http','https') or not host or (u.scheme=='http' and not local) or u.username is not None or u.password is not None or u.query or u.fragment
        or not re.fullmatch(r'/[A-Za-z0-9_./-]*',u.path or '/') or any(p in ('.','..') for p in u.path.split('/')) or any(ord(c)<=32 or ord(c)==127 for c in value['endpoint']) or '\\' in value['endpoint']):fail('GATEWAY_CONFIGURATION','Use HTTPS or explicit loopback HTTP without credentials, query or traversal.')
    if value['transport']!='streamable-http' or value['auth'] not in ('none','bearer'):fail('GATEWAY_CONFIGURATION','Use Streamable HTTP with explicit none/bearer authentication.')
    if value['auth']=='none' and value['credential_ref'] or value['auth']=='bearer' and not re.fullmatch(r'secret://[A-Za-z0-9][A-Za-z0-9/_-]{0,120}',value['credential_ref']):fail('GATEWAY_CONFIGURATION','Use an existing outbound secret reference, never a credential value.')
    if value['verification_tool'] and not re.fullmatch(r'[A-Za-z0-9_.-]{1,128}',value['verification_tool']):fail('GATEWAY_CONFIGURATION','Select an exact reviewed read-only verification tool.')
    netloc='['+host.lower()+']' if ':' in host else host.lower()
    if port is not None and port!=(443 if u.scheme=='https' else 80):netloc+=':'+str(port)
    return {**value,'endpoint':urlunsplit((u.scheme,netloc,u.path or '/','',''))}


def validate_budgets(timeout,cleanup_timeout):
    if type(timeout) not in (int,float) or not math.isfinite(timeout) or not .05<=timeout<=120:raise ValueError('Use a finite MCP transport budget between .05 and 120 seconds')
    if type(cleanup_timeout) not in (int,float) or not math.isfinite(cleanup_timeout) or not .05<=cleanup_timeout<=5:raise ValueError('Use a separate bounded cleanup budget')


class MCPUpstreamClient:
    def __init__(self,config,*,resolve_secret=None,ca_file=None,before_request=lambda:None,timeout=60,cleanup_timeout=2,execution_fd=None,authorization_binding=None):
        validate_budgets(timeout,cleanup_timeout)
        if authorization_binding is not None:
            binder=getattr(resolve_secret,'bind_for_gateway',None)
            if not callable(binder):fail('GATEWAY_OAUTH_HOST_REQUIRED','The native host must support the reviewed authorization binding')
            resolve_secret=binder(authorization_binding)
        self.config=configuration(config);self._resolver=resolve_secret;self._guard=before_request;self._ca_file=str(ca_file) if ca_file is not None else None
        self._timeout=timeout;self._cleanup_timeout=cleanup_timeout;self._deadline=None;self._execution_fd=execution_fd;self._closed=False
        self._session=None;self._version=None;self._session_expired=False;self._counter=0;self.cleanup=None
    def _token(self,*,deadline,allow_refresh):
        if self.config['auth']!='bearer':return None
        aware=getattr(self._resolver,'resolve_for_gateway',None)
        try:
            token=aware(self.config['credential_ref'],self.config['endpoint'],deadline=deadline,allow_refresh=allow_refresh,before_send=self._guard,execution_fd=self._execution_fd) if callable(aware) else self._resolver(self.config['credential_ref']) if self._resolver else None
            if not isinstance(token,str) or len(token)>4096 or not re.fullmatch(r'[A-Za-z0-9._~+/-]{16,4096}=*',token):raise ValueError()
            return token
        except PlatformError:
            if callable(aware):raise
            fail('GATEWAY_CREDENTIAL_UNAVAILABLE','Existing outbound credential is unavailable.')
        except Exception:fail('GATEWAY_CREDENTIAL_UNAVAILABLE','Existing outbound credential is unavailable.')
    @contextmanager
    def _credential_guard(self,token,deadline):
        guard=getattr(self._resolver,'request_guard',None)
        if self.config['auth']!='bearer' or not callable(guard):
            yield self._execution_fd;return
        with guard(self.config['credential_ref'],self.config['endpoint'],token,deadline=deadline) as lease:
            existing=self._execution_fd if isinstance(self._execution_fd,tuple) else () if self._execution_fd is None else (self._execution_fd,)
            yield tuple(dict.fromkeys((*existing,lease.fd)))
    def _headers(self,token):
        headers={'Content-Type':'application/json','Accept':'application/json, text/event-stream'}
        if token:headers['Authorization']='Bearer '+token
        if self._session:headers['MCP-Session-Id']=self._session
        if self._version:headers['MCP-Protocol-Version']=self._version
        return headers
    def _post(self,message,*,before_send=None):
        if self._closed:fail('GATEWAY_SESSION_CLOSED','This client is closed; never replay its request.')
        if self._deadline is None:self._deadline=time.monotonic()+self._timeout
        self._guard();token=self._token(deadline=self._deadline,allow_refresh=True);self._guard()
        def admitted():
            self._guard()
            if before_send is not None:before_send()
        def session(value):self._session=value
        payload={'endpoint':self.config['endpoint'],'method':'POST','data':encode(message),'headers':self._headers(token),'ca_file':self._ca_file,'token':token,'notification':'id' not in message,'initialize':message['method']=='initialize'}
        try:
            with self._credential_guard(token,self._deadline) as execution_fd:result=exchange(payload,deadline=self._deadline,before_send=admitted,on_session=session,execution_fd=execution_fd)
        except PlatformError as error:
            if error.code=='GATEWAY_AUTHENTICATION':
                rejected=getattr(self._resolver,'reject_for_gateway',None)
                if callable(rejected):rejected(self.config['credential_ref'],self.config['endpoint'],token)
            if error.code=='GATEWAY_SESSION_EXPIRED':self._session=None;self._version=None;self._session_expired=True
            raise
        self._guard();return result['message']
    def close(self):
        if self._closed:return self.cleanup
        self._closed=True;attempted=False
        try:
            if self._session is None:self.cleanup={'outcome':'expired' if self._session_expired else 'not_required','attempted':False};return self.cleanup
            deadline=time.monotonic()+self._cleanup_timeout
            self._guard();token=self._token(deadline=deadline,allow_refresh=False);self._guard()
            payload={'endpoint':self.config['endpoint'],'method':'DELETE','data':'','headers':self._headers(token),'ca_file':self._ca_file,'token':token,'notification':False,'initialize':False}
            def admitted():
                nonlocal attempted
                self._guard();attempted=True
            with self._credential_guard(token,deadline) as execution_fd:result=exchange(payload,deadline=deadline,before_send=admitted,on_session=lambda value:None,execution_fd=execution_fd)
            self.cleanup={'outcome':result['cleanup'],'attempted':attempted}
        except PlatformError as error:self.cleanup={'outcome':'deadline' if error.code=='GATEWAY_DEADLINE' else 'failed' if attempted else 'blocked','attempted':attempted}
        finally:self._session=None;self._version=None
        return self.cleanup
    def rpc(self,method,params,*,before_send=None):
        self._counter+=1;request_id='seraph-'+str(self._counter)
        result=self._post({'jsonrpc':'2.0','id':request_id,'method':method,'params':params},before_send=before_send)
        if (result.get('jsonrpc')!='2.0' or 'method' in result or result.get('id')!=request_id or ('result' in result)==('error' in result)):fail('GATEWAY_PROTOCOL','Response does not match this request.')
        if 'error' in result:fail('GATEWAY_RPC_ERROR','Upstream returned a protocol error; diagnostic text withheld.')
        if not isinstance(result['result'],dict):fail('GATEWAY_PROTOCOL','Expected an object result.')
        return result['result']
    def initialize(self):
        if self._session is not None or self._version is not None:
            self.close();self._closed=False;self._deadline=None;self.cleanup=None
        self._session_expired=False;self._session=None;self._version=None
        result=self.rpc('initialize',{'protocolVersion':VERSIONS[0],'capabilities':{},'clientInfo':{'name':'seraph-gateway','version':'0.3.0'}})
        if result.get('protocolVersion') not in VERSIONS or not isinstance(result.get('capabilities'),dict) or not isinstance(result['capabilities'].get('tools'),dict):fail('GATEWAY_CAPABILITIES','Upstream must negotiate a supported version and tools capability.')
        info=result.get('serverInfo')
        if not isinstance(info,dict) or any(not isinstance(info.get(k),str) or not 1<=len(info[k])<=200 for k in ('name','version')):fail('GATEWAY_PROTOCOL','Invalid server metadata.')
        self._version=result['protocolVersion'];self._post({'jsonrpc':'2.0','method':'notifications/initialized'})
        return {'protocol_version':self._version,'server_info':{k:info[k] for k in ('name','version')},'credential_used':self.config['auth']=='bearer'}
    def discover(self):
        info=self.initialize();tools=[];names=set();cursors=set();cursor=None
        for _ in range(50):
            result=self.rpc('tools/list',{} if cursor is None else {'cursor':cursor})
            if not isinstance(result.get('tools'),list):fail('GATEWAY_TOOL_SCHEMA','Invalid tool catalog.')
            for tool in result['tools']:
                if not isinstance(tool,dict) or not isinstance(tool.get('name'),str) or not re.fullmatch(r'[A-Za-z0-9_.-]{1,128}',tool['name']) or tool['name'] in names or not isinstance(tool.get('inputSchema'),dict):fail('GATEWAY_TOOL_SCHEMA','Reject invalid or duplicate tool definitions.')
                names.add(tool['name']);tools.append(tool)
                if len(tools)>1000 or len(encode(tools).encode())>1000000:fail('GATEWAY_CATALOG_SIZE','Catalog exceeds the bounded gateway observation size.')
            cursor=result.get('nextCursor')
            if cursor is None:return {**info,'tools':tools}
            if not isinstance(cursor,str) or not 1<=len(cursor)<=1024 or cursor in cursors:fail('GATEWAY_PAGINATION','Invalid or repeated upstream cursor; partial catalog discarded.')
            cursors.add(cursor)
        fail('GATEWAY_PAGINATION','Pagination limit reached; partial catalog discarded.')
    def call(self,name,arguments,*,before_send=None):
        if self._version is None:fail('GATEWAY_SESSION_REQUIRED','Initialize before calling a tool.')
        result=self.rpc('tools/call',{'name':name,'arguments':arguments},before_send=before_send)
        if not isinstance(result.get('content'),list) or 'isError' in result and type(result['isError']) is not bool:fail('GATEWAY_TOOL_RESULT','Invalid tool result.')
        return result


@contextmanager
def client_lifecycle(client,receipts):
    try:yield client
    finally:receipts.append(client.close())


def record_cleanup(store,scope,principal,cleanup,*,call_id=None,job_id=None):
    if cleanup is None:return
    if (set(cleanup)!={'outcome','attempted'} or cleanup['outcome'] not in ('closed','expired','not_supported','not_required','deadline','failed','blocked') or type(cleanup['attempted']) is not bool or (call_id is None)==(job_id is None)):fail('GATEWAY_CLEANUP_RECEIPT','Use a native bounded cleanup receipt.')
    store.db.execute('INSERT INTO gateway_session_cleanups VALUES (?,?,?,?,?,?,?,?)',(identifier(),scope,call_id,job_id,cleanup['outcome'],int(cleanup['attempted']),store.clock(),principal))
