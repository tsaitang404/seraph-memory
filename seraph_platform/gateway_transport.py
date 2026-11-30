"""Explicit Streamable HTTP MCP client; fixed endpoint, no retries or ambient auth.

Protocol: https://modelcontextprotocol.io/specification/2025-11-25/basic/transports
JSON and bounded POST SSE are supported; no reconnect, server requests or OAuth yet.
"""
import ipaddress,json,re,ssl,urllib.request,urllib.error
from urllib.parse import urlsplit,urlunsplit
from .core import fail,encode
from .models import strict_json
from .client import _NoRedirect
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


class MCPUpstreamClient:
    def __init__(self,config,*,resolve_secret=None,ca_file=None,before_request=lambda:None):
        self.config=configuration(config);self._resolver=resolve_secret;self._guard=before_request
        self._opener=urllib.request.build_opener(urllib.request.ProxyHandler({}),_NoRedirect(),urllib.request.HTTPSHandler(context=ssl.create_default_context(cafile=ca_file)))
        self._session=None;self._version=None;self._counter=0
    def _message(self,response,expected,token):
        kind=response.headers.get_content_type()
        def decode(raw):
            try:
                if token and token.encode() in raw:raise ValueError()
                result=strict_json(raw.decode('utf-8'))
                if token and token in json.dumps(result,ensure_ascii=False):raise ValueError()
                if not isinstance(result,dict):raise ValueError()
                return result
            except Exception:fail('GATEWAY_RESPONSE_INVALID','Invalid JSON or credential echo; no response body retained.')
        if kind=='application/json':
            raw=response.read(2097153)
            if len(raw)>2097152:fail('GATEWAY_RESPONSE_SIZE','Response exceeds the MCP exchange limit.')
            return decode(raw)
        if kind!='text/event-stream':fail('GATEWAY_RESPONSE_INVALID','Expected JSON or a POST SSE stream.')
        total=0;events=0;data=[]
        while True:
            line=response.readline(1048577);total+=len(line)
            if total>2097152 or len(line)>1048576:fail('GATEWAY_RESPONSE_SIZE','SSE stream exceeds the exchange limit.')
            if not line:fail('GATEWAY_STREAM_INCOMPLETE','Stream ended before the matching response; no automatic replay.')
            line=line.rstrip(b'\r\n')
            if line==b'':
                events+=1
                if events>256:fail('GATEWAY_RESPONSE_SIZE','Too many SSE events.')
                if not data:continue
                raw=b'\n'.join(data);data=[]
                if not raw:continue
                message=decode(raw)
                if 'id' in message:
                    if 'method' in message:fail('GATEWAY_SERVER_REQUEST_UNSUPPORTED','Server-initiated requests are not enabled.')
                    return message
                if message.get('method')=='notifications/tools/list_changed':fail('GATEWAY_TOOLS_CHANGED','Tools changed during observation; explicitly discover again.')
                if message.get('jsonrpc')!='2.0' or not isinstance(message.get('method'),str):fail('GATEWAY_RESPONSE_INVALID','Invalid SSE notification.')
            elif line.startswith(b'data:'):data.append(line[5:].removeprefix(b' '))
    def _post(self,message,*,before_send=None):
        self._guard();token=None
        if self.config['auth']=='bearer':
            try:
                token=self._resolver(self.config['credential_ref']) if self._resolver else None
                if not isinstance(token,str) or not re.fullmatch(r'[A-Za-z0-9._~+/-]{16,4096}=*',token):raise ValueError()
            except Exception:fail('GATEWAY_CREDENTIAL_UNAVAILABLE','Existing outbound credential is unavailable.')
        self._guard();headers={'Content-Type':'application/json','Accept':'application/json, text/event-stream'}
        if token:headers['Authorization']='Bearer '+token
        if self._session:headers['MCP-Session-Id']=self._session
        if self._version:headers['MCP-Protocol-Version']=self._version
        request=urllib.request.Request(self.config['endpoint'],method='POST',data=encode(message).encode(),headers=headers)
        if before_send is not None:before_send()
        try:response=self._opener.open(request,timeout=15)
        except urllib.error.HTTPError as error:
            status=error.code;error.close()
            if status==404 and self._session:self._session=None;self._version=None;fail('GATEWAY_SESSION_EXPIRED','Start a fresh session explicitly; no automatic call replay.')
            fail({401:'GATEWAY_AUTHENTICATION',403:'GATEWAY_FORBIDDEN',404:'GATEWAY_ENDPOINT_UNAVAILABLE'}.get(status,'GATEWAY_HTTP_ERROR'),'Upstream HTTP failure; no response body or headers retained.')
        except Exception:fail('GATEWAY_TRANSPORT_ERROR','Transport failed; no automatic retry.')
        try:
            with response:
                if 'id' not in message:
                    if response.status!=202 or response.read(1):fail('GATEWAY_PROTOCOL','Notifications require an empty 202 response.')
                    result=None
                else:
                    if response.status!=200:fail('GATEWAY_PROTOCOL','Expected a successful MCP response.')
                    result=self._message(response,message['id'],token)
                    if message['method']=='initialize':
                        sessions=response.headers.get_all('MCP-Session-Id',[])
                        if len(sessions)>1 or sessions and (not 1<=len(sessions[0])<=512 or any(not 33<=ord(c)<=126 for c in sessions[0])):fail('GATEWAY_PROTOCOL','Invalid session metadata.')
                        self._session=sessions[0] if sessions else None
        except (OSError,TimeoutError):fail('GATEWAY_TRANSPORT_ERROR','Response was interrupted; no automatic replay.')
        self._guard();return result
    def rpc(self,method,params,*,before_send=None):
        self._counter+=1;request_id='seraph-'+str(self._counter)
        result=self._post({'jsonrpc':'2.0','id':request_id,'method':method,'params':params},before_send=before_send)
        if (result.get('jsonrpc')!='2.0' or 'method' in result or result.get('id')!=request_id or ('result' in result)==('error' in result)):fail('GATEWAY_PROTOCOL','Response does not match this request.')
        if 'error' in result:fail('GATEWAY_RPC_ERROR','Upstream returned a protocol error; diagnostic text withheld.')
        if not isinstance(result['result'],dict):fail('GATEWAY_PROTOCOL','Expected an object result.')
        return result['result']
    def initialize(self):
        self._session=None;self._version=None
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
