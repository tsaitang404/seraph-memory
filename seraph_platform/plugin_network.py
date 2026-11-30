"""Host-owned exact-destination transport and ephemeral credential handles.

Audited native plugins only: this is not isolation from hostile Python code.
No redirects, proxy inheritance, arbitrary URLs/headers or credential read API.
"""
from dataclasses import dataclass
import json
import re
import secrets
import ssl
import time
import threading
import urllib.request
import urllib.error
from .core import fail,PlatformError
from .models import strict_json
from .client import _NoRedirect,ClientError


@dataclass(frozen=True,repr=False)
class SecretHandle:
    _key: str
    def __repr__(self):return '<host credential handle>'


class BoundedHTTPTransport:
    def __init__(self,*,ca_file=None):
        context=ssl.create_default_context(cafile=ca_file)
        self._opener=urllib.request.build_opener(urllib.request.ProxyHandler({}),_NoRedirect(),urllib.request.HTTPSHandler(context=context))
    def send(self,endpoint,body,authorization,*,timeout,max_response):
        request=urllib.request.Request(endpoint,method='POST',data=body,headers={'Authorization':authorization,'Content-Type':'text/plain; charset=utf-8','Accept':'application/json'})
        try:response=self._opener.open(request,timeout=timeout)
        except urllib.error.HTTPError as error:
            status=error.code;error.close()
            fail({401:'TRILIUM_AUTHENTICATION',403:'TRILIUM_FORBIDDEN',404:'TRILIUM_NOTE_UNAVAILABLE',409:'TRILIUM_NOTE_CHANGED',413:'TRILIUM_NOTE_TOO_LARGE'}.get(status,'TRILIUM_REMOTE_ERROR'),'Upstream rejected the request; response bodies and headers are not retained.')
        except Exception:fail('TRILIUM_TRANSPORT_ERROR','Transport failed; do not infer whether a write was applied.')
        try:
            with response:
                if response.status!=200 or response.headers.get_content_type()!='application/json':fail('TRILIUM_RESPONSE_INVALID','Expected a bounded JSON response.')
                raw=response.read(max_response+1)
                if len(raw)>max_response:fail('TRILIUM_RESPONSE_INVALID','Response exceeds the configured operation bound.')
                return raw
        except PlatformError:raise
        except Exception:fail('TRILIUM_TRANSPORT_ERROR','Response was interrupted; a write may need read-only reconciliation.')


class PluginNetworkHost:
    def __init__(self,owner,*,resolve_secret=None,transport=None,clock=None):
        self._owner=owner;self._resolver=resolve_secret;self._transport=transport or BoundedHTTPTransport();self._clock=clock or time.monotonic;self._handles={};self._lock=threading.RLock()
    def _identity(self,binding):
        if getattr(binding,'_host',None) is not self._owner:fail('PLUGIN_SECRET_BINDING','Use a binding issued by this host.')
        value=binding.check()
        if binding._plugin!='trilium':fail('PLUGIN_NETWORK_POLICY','No packaged network policy exists for this plugin.')
        return (binding._scope,binding._session.principal_id,binding._plugin,binding._revision,tuple(sorted(binding._capabilities)),value['manifest_digest']),value['config']
    def issue(self,binding):
        identity,config=self._identity(binding);binding.check('notes.read')
        # Handles retain only a reference and binding identity, never credential values.
        with self._lock:
            now=self._clock();self._handles={k:v for k,v in self._handles.items() if v['expires']>now}
            if len(self._handles)>=1024:fail('PLUGIN_SECRET_LIMIT','Too many active in-process credential handles.')
            key=secrets.token_hex(32);self._handles[key]={'identity':identity,'reference':config['credential_ref'],'endpoint':config['endpoint'],'expires':now+300}
        return SecretHandle(key)
    def _validate(self,binding,handle):
        identity,config=self._identity(binding)
        record=self._handles.get(handle._key) if type(handle) is SecretHandle else None
        if record is None or record['expires']<=self._clock() or record['identity']!=identity or record['reference']!=config['credential_ref'] or record['endpoint']!=config['endpoint']:fail('PLUGIN_SECRET_BINDING','Credential handle is expired, foreign or no longer bound to this connection.')
        return config,record
    @staticmethod
    def _payload(payload):
        if not isinstance(payload,dict):fail('TRILIUM_CONNECTOR_ARGUMENTS','Use an exact packaged operation payload.')
        action=payload.get('action')
        shapes={'capabilities':{'action'},'observe':{'action','note_id'},'compare_replace':{'action','note_id','expected_blob_id','expected_content','content'}}
        if not isinstance(action,str) or action not in shapes or set(payload)!=shapes[action]:fail('PLUGIN_NETWORK_POLICY','Operation is not in the packaged connection policy.')
        if action!='capabilities':
            from .trilium_connector import TriliumConnector
            try:TriliumConnector._note_id(payload['note_id'])
            except ClientError:fail('TRILIUM_CONNECTOR_ARGUMENTS','Use an existing ordinary note identity.')
        if action=='compare_replace':
            try:
                payload['expected_content'].encode();payload['content'].encode()
            except (AttributeError,UnicodeError):fail('TRILIUM_CONNECTOR_ARGUMENTS','Write content must be ordinary UTF-8 text.')
            version=payload['expected_blob_id'];old=payload['expected_content'];new=payload['content']
            if not isinstance(version,str) or not 1<=len(version)<=200 or any(ord(c)<=32 or ord(c)==127 for c in version) or not isinstance(old,str) or not isinstance(new,str) or len(old.encode())+len(new.encode())>1048576:fail('TRILIUM_CONNECTOR_ARGUMENTS','Use a bounded exact compare-and-set write.')
        try:raw=json.dumps(payload,ensure_ascii=False,allow_nan=False,separators=(',',':')).encode()
        except (ValueError,TypeError,UnicodeError):fail('TRILIUM_CONNECTOR_ARGUMENTS','Use ordinary UTF-8 JSON values.')
        if len(raw)>2097152:fail('TRILIUM_REQUEST_TOO_LARGE','Request exceeds the operation bound.')
        return action,raw
    def request_json(self,binding,handle,payload,*,timeout=30):
        if type(timeout) is not int or not 1<=timeout<=30:fail('PLUGIN_NETWORK_TIMEOUT','Use a bounded timeout from 1 to 30 seconds.')
        action,body=self._payload(payload);config,record=self._validate(binding,handle)
        capability='notes.write' if action=='compare_replace' else 'notes.read';binding.check(capability)
        with binding._store._lock:
            if binding._store.db.in_transaction:fail('PLUGIN_NETWORK_TRANSACTION','Network I/O cannot hold a database transaction open.')
        # Revalidate the same existing endpoint with the standalone adapter contract.
        from .trilium_connector import TriliumConnector
        try:TriliumConnector(config['endpoint'],config['instance_id'],config['credential_ref'],lambda _:None,timeout=timeout)
        except ClientError:fail('PLUGIN_NETWORK_POLICY','The configured endpoint does not match the packaged transport contract.')
        try:
            token=self._resolver(record['reference']) if self._resolver else None
            if not isinstance(token,str) or not re.fullmatch(r'[A-Za-z0-9_+/=-]{16,2040}',token):raise ValueError()
        except Exception:fail('TRILIUM_CREDENTIAL_UNAVAILABLE','The existing host-managed credential is unavailable.')
        # A secret resolver may block or withdraw authority. Check again at the wire boundary.
        self._validate(binding,handle);binding.check(capability)
        with binding._store._lock:
            if binding._store.db.in_transaction:fail('PLUGIN_NETWORK_TRANSACTION','Network I/O cannot hold a database transaction open.')
        try:raw=self._transport.send(config['endpoint'],body,'Bearer '+token,timeout=timeout,max_response=8388608)
        except PlatformError:raise
        except Exception:fail('TRILIUM_TRANSPORT_ERROR','Host transport failed; no upstream diagnostics retained.')
        self._validate(binding,handle);binding.check(capability)
        try:
            if not isinstance(raw,bytes) or len(raw)>8388608 or token.encode() in raw:raise ValueError()
            result=strict_json(raw.decode('utf-8'))
            if not isinstance(result,dict) or token in json.dumps(result,ensure_ascii=False,allow_nan=False,separators=(',',':')):raise ValueError()
            return result
        except Exception:fail('TRILIUM_RESPONSE_INVALID','Invalid response or credential echo was withheld from the plugin.')
