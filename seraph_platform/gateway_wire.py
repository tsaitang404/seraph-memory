"""Bounded native network worker. No credential values in argv, files or errors."""
import ctypes,json,multiprocessing,os,selectors,signal,ssl,struct,sys,time,urllib.request,urllib.error
try:
    import resource
except ImportError:
    resource=None
from .core import PlatformError,fail
from .models import strict_json
from .client import _NoRedirect

MAX_FRAME=2200000
class GatewayExecutorStillRunning(RuntimeError):
    """Do not fabricate a terminal receipt while a network executor may run."""


def _restore_descriptor(wrapper):return wrapper.detach()
class _InheritedDescriptor:
    def __init__(self,fd):self.fd=fd
    def __reduce__(self):
        from multiprocessing.context import get_spawning_popen
        from multiprocessing.reduction import DupFd
        if get_spawning_popen() is None:raise ValueError('Execution descriptors can only cross an active spawn boundary')
        return _restore_descriptor,(DupFd(self.fd),)


def _guard_argument(value):
    if value is None:return None
    if type(value) is int:return _InheritedDescriptor(value)
    if isinstance(value,tuple) and 1<=len(value)<=8 and all(type(fd) is int for fd in value) and len(set(value))==len(value):return tuple(_InheritedDescriptor(fd) for fd in value)
    raise ValueError('Use explicit native execution descriptors')

def _close_guards(value):
    for fd in (() if value is None else value if isinstance(value,tuple) else (value,)):os.close(fd)

def _encode(value):return json.dumps(value,ensure_ascii=False,separators=(',',':'),allow_nan=False).encode()
def _remaining(deadline):
    value=deadline-time.monotonic()
    if value<=0:fail('GATEWAY_DEADLINE','The complete MCP transport budget expired; no request replay.')
    return value

def _read(channel,deadline):
    fd=channel.fileno();data=bytearray();length=4;header=True
    with selectors.DefaultSelector() as selector:
        selector.register(fd,selectors.EVENT_READ)
        while len(data)<length:
            if not selector.select(_remaining(deadline)):fail('GATEWAY_DEADLINE','MCP transport exceeded its total budget.')
            try:part=os.read(fd,min(65536,length-len(data)))
            except BlockingIOError:continue
            if not part:fail('GATEWAY_TRANSPORT_ERROR','Network worker ended before a complete reply.')
            data.extend(part)
            if header and len(data)==4:
                header=False
                size=struct.unpack('!i',data)[0]
                if not 1<=size<=MAX_FRAME:fail('GATEWAY_PROCESS_PROTOCOL','Invalid network worker frame.')
                data.clear();length=size
    try:result=strict_json(bytes(data).decode())
    except (ValueError,UnicodeError):fail('GATEWAY_PROCESS_PROTOCOL','Invalid network worker response.')
    if not isinstance(result,dict):fail('GATEWAY_PROCESS_PROTOCOL','Expected a network worker envelope.')
    return result

def _write(channel,value,deadline):
    body=_encode(value)
    if len(body)>524288:fail('GATEWAY_ARGUMENTS','Network request exceeds the transport envelope budget.')
    data=memoryview(struct.pack('!i',len(body))+body);fd=channel.fileno()
    with selectors.DefaultSelector() as selector:
        selector.register(fd,selectors.EVENT_WRITE)
        while data:
            if not selector.select(_remaining(deadline)):fail('GATEWAY_DEADLINE','Network worker admission exceeded its total budget.')
            try:n=os.write(fd,data)
            except BlockingIOError:continue
            if n<=0:fail('GATEWAY_TRANSPORT_ERROR','Network worker admission failed.')
            data=data[n:]


def _message(response,token):
    def decode(raw):
        try:
            if token and token.encode() in raw:raise ValueError()
            result=strict_json(raw.decode('utf-8'))
            if token and token in json.dumps(result,ensure_ascii=False):raise ValueError()
            if not isinstance(result,dict):raise ValueError()
            return result
        except Exception:fail('GATEWAY_RESPONSE_INVALID','Invalid JSON or credential echo; diagnostic body withheld.')
    kind=response.headers.get_content_type()
    if kind=='application/json':
        raw=response.read(2097153)
        if len(raw)>2097152:fail('GATEWAY_RESPONSE_SIZE','MCP response exceeds its exchange budget.')
        return decode(raw)
    if kind!='text/event-stream':fail('GATEWAY_RESPONSE_INVALID','Expected JSON or POST SSE.')
    total=events=0;data=[]
    while True:
        line=response.readline(1048577);total+=len(line)
        if total>2097152 or len(line)>1048576:fail('GATEWAY_RESPONSE_SIZE','SSE exceeds its exchange budget.')
        if not line:fail('GATEWAY_STREAM_INCOMPLETE','SSE ended before its matching response.')
        line=line.rstrip(b'\r\n')
        if not line:
            events+=1
            if events>256:fail('GATEWAY_RESPONSE_SIZE','Too many SSE events.')
            if not data:continue
            raw=b'\n'.join(data);data=[]
            if not raw:continue
            item=decode(raw)
            if 'id' in item:
                if 'method' in item:fail('GATEWAY_SERVER_REQUEST_UNSUPPORTED','Server requests are disabled.')
                return item
            if item.get('method')=='notifications/tools/list_changed':fail('GATEWAY_TOOLS_CHANGED','Catalog changed; explicitly discover again.')
            if item.get('jsonrpc')!='2.0' or not isinstance(item.get('method'),str):fail('GATEWAY_RESPONSE_INVALID','Invalid SSE notification.')
        elif line.startswith(b'data:'):data.append(line[5:].removeprefix(b' '))


def _secure_child(parent_pid):
    if resource is not None:resource.setrlimit(resource.RLIMIT_CORE,(0,0))
    if sys.platform.startswith('linux') and ctypes.CDLL(None,use_errno=True).prctl(1,signal.SIGKILL,0,0,0)!=0:raise RuntimeError()
    if os.getppid()!=parent_pid:raise RuntimeError()


def _exchange_child(channel,parent_pid,guard_fd):
    try:
        _secure_child(parent_pid)
        channel.send_bytes(_encode({'event':'ready'}));p=strict_json(channel.recv_bytes(524288).decode())
        opener=urllib.request.build_opener(urllib.request.ProxyHandler({}),_NoRedirect(),urllib.request.HTTPSHandler(context=ssl.create_default_context(cafile=p['ca_file'])))
        request=urllib.request.Request(p['endpoint'],method=p['method'],data=None if p['method']=='DELETE' else p['data'].encode(),headers=p['headers'])
        try:response=opener.open(request,timeout=15)
        except urllib.error.HTTPError as error:
            status=error.code;error.close()
            if p['method']=='DELETE' and status in (404,405):channel.send_bytes(_encode({'event':'result','cleanup':'expired' if status==404 else 'not_supported'}));return
            code='GATEWAY_SESSION_EXPIRED' if status==404 and p['headers'].get('MCP-Session-Id') else {401:'GATEWAY_AUTHENTICATION',403:'GATEWAY_FORBIDDEN',404:'GATEWAY_ENDPOINT_UNAVAILABLE'}.get(status,'GATEWAY_HTTP_ERROR')
            fail(code,'HTTP response body withheld.')
        with response:
            if p['method']=='DELETE':
                if not 200<=response.status<300:fail('GATEWAY_HTTP_ERROR','Session cleanup failed.')
                channel.send_bytes(_encode({'event':'result','cleanup':'closed'}));return
            if p['initialize']:
                sessions=response.headers.get_all('MCP-Session-Id',[])
                if len(sessions)>1 or sessions and (not 1<=len(sessions[0])<=512 or any(not 33<=ord(c)<=126 for c in sessions[0]) or p['token'] and p['token'] in sessions[0]):fail('GATEWAY_PROTOCOL','Invalid session metadata.')
                channel.send_bytes(_encode({'event':'session','session':sessions[0] if sessions else None}))
            if p['notification']:
                if response.status!=202 or response.read(1):fail('GATEWAY_PROTOCOL','Notification requires empty 202.')
                result=None
            else:
                if response.status!=200:fail('GATEWAY_PROTOCOL','Expected HTTP 200.')
                result=_message(response,p['token'])
            channel.send_bytes(_encode({'event':'result','message':result}))
    except PlatformError as error:
        try:channel.send_bytes(_encode({'event':'error','code':error.code}))
        except Exception:pass
    except BaseException:
        try:channel.send_bytes(_encode({'event':'error','code':'GATEWAY_TRANSPORT_ERROR'}))
        except Exception:pass
    finally:
        _close_guards(guard_fd)
        channel.close()


def exchange(payload,*,deadline,before_send,on_session,execution_fd=None,_worker=None):
    guards=_guard_argument(execution_fd)
    context=multiprocessing.get_context('spawn');parent,child=context.Pipe();process=context.Process(target=_worker or _exchange_child,args=(child,os.getpid(),guards),daemon=True)
    try:
        _remaining(deadline);process.start();child.close();os.set_blocking(parent.fileno(),False)
        ready=_read(parent,deadline)
        if ready.get('event')!='ready':fail('GATEWAY_PROCESS_PROTOCOL','Network worker failed to initialize.')
        before_send();_write(parent,payload,deadline)
        while True:
            item=_read(parent,deadline);event=item.get('event')
            if event=='session':on_session(item.get('session'))
            elif event=='result':return item
            elif event=='error':
                code=item.get('code')
                if not isinstance(code,str) or not code.startswith('GATEWAY_') or len(code)>100:code='GATEWAY_PROCESS_PROTOCOL'
                fail(code,'MCP network exchange failed; diagnostic bodies withheld.')
            else:fail('GATEWAY_PROCESS_PROTOCOL','Unexpected network worker message.')
    except (OSError,EOFError):fail('GATEWAY_TRANSPORT_ERROR','Network worker connection failed.')
    finally:
        child.close();parent.close()
        if process.pid is not None:
            process.join(.1)
            if process.is_alive():process.kill();process.join(.8)
            if process.is_alive():raise GatewayExecutorStillRunning('Network executor has not stopped; leave the call pending and preserve its inherited execution lock.')
        process.close()
