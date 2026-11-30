"""Explicit companion transport. Writes opt in; no discovery or retries."""
from dataclasses import dataclass
import hashlib
import json
import re
import urllib.error
import urllib.parse
import urllib.request

from .client import ClientError, PlatformClient, _NoRedirect, _object


@dataclass(frozen=True)
class TriliumObservation:
    note_id: str
    blob_id: str
    content: str
    content_hash: str
    binding_id: str


class TriliumConnector:
    def __init__(self, endpoint, instance_id, credential_ref, resolver, *, timeout=30,allow_writes=False,host_request=None):
        try:
            if not isinstance(endpoint,str) or any(ord(c)<=32 or ord(c)==127 for c in endpoint):
                raise ValueError()
            parsed = urllib.parse.urlsplit(endpoint)
            if (not parsed.path.startswith('/') or parsed.path.startswith('//')
                    or parsed.query or parsed.fragment or '%' in parsed.path
                    or not re.fullmatch(r'/[A-Za-z0-9_/-]+', parsed.path)
                    or any(part in ('.', '..') for part in parsed.path.split('/'))):
                raise ValueError()
            origin = urllib.parse.urlunsplit((parsed.scheme, parsed.netloc, '', '', ''))
            # Reuse the common HTTPS/loopback, secret-reference and timeout rules.
            PlatformClient(origin, instance_id, credential_ref, resolver, timeout=timeout)
            if type(allow_writes) is not bool or (host_request is not None and not callable(host_request)):raise ValueError()
        except (ValueError, TypeError, AttributeError, ClientError):
            raise ClientError('TRILIUM_CONNECTOR_CONFIGURATION') from None
        self.endpoint, self.instance_id = endpoint, instance_id
        self._reference, self._resolver, self._timeout = credential_ref, resolver, timeout
        self.allow_writes=allow_writes;self._host_request=host_request
        self.binding_id = hashlib.sha256(json.dumps([endpoint, instance_id, credential_ref]).encode()).hexdigest()
        self._opener = urllib.request.build_opener(urllib.request.ProxyHandler({}), _NoRedirect())

    def _request(self,payload):
        try:body=json.dumps(payload,ensure_ascii=False,allow_nan=False).encode()
        except (ValueError,TypeError,UnicodeError):raise ClientError('TRILIUM_CONNECTOR_ARGUMENTS') from None
        if len(body)>2097152:raise ClientError('TRILIUM_REQUEST_TOO_LARGE')
        if self._host_request is not None:
            from .core import PlatformError
            try:return self._host_request(payload)
            except PlatformError as error:raise ClientError(error.code) from None
        try:
            token = self._resolver(self._reference)
            if not isinstance(token, str) or not re.fullmatch(r'[A-Za-z0-9_+/=-]{16,2040}', token):
                raise ValueError()
        except Exception:
            raise ClientError('TRILIUM_CREDENTIAL_UNAVAILABLE') from None
        request = urllib.request.Request(self.endpoint, method='POST',
            data=body,
            headers={'Authorization': 'Bearer '+token, 'Content-Type': 'text/plain; charset=utf-8'})
        try:
            response = self._opener.open(request, timeout=self._timeout)
        except urllib.error.HTTPError as exc:
            status = exc.code
            exc.close()
            raise ClientError({401:'TRILIUM_AUTHENTICATION',403:'TRILIUM_FORBIDDEN',
                404:'TRILIUM_NOTE_UNAVAILABLE',409:'TRILIUM_NOTE_CHANGED',413:'TRILIUM_NOTE_TOO_LARGE'}.get(status,'TRILIUM_REMOTE_ERROR')) from None
        except Exception:
            raise ClientError('TRILIUM_TRANSPORT_ERROR') from None
        try:
            with response:
                if response.status != 200 or response.headers.get_content_type() != 'application/json':
                    raise ValueError()
                raw = response.read(8388609)
                if len(raw)>8388608: raise ValueError()
                result = json.loads(raw.decode('utf-8'), object_pairs_hook=_object,
                    parse_constant=lambda _: (_ for _ in ()).throw(ValueError()))
                if not isinstance(result,dict):raise ValueError()
                return result
        except Exception:
            raise ClientError('TRILIUM_RESPONSE_INVALID') from None

    @staticmethod
    def _note_id(note_id):
        if not isinstance(note_id,str) or not re.fullmatch(r'[A-Za-z0-9]{1,64}',note_id) or note_id=='root':
            raise ClientError('TRILIUM_CONNECTOR_ARGUMENTS')

    def capabilities(self):
        result=self._request({'action':'capabilities'})
        if (set(result)!={'protocol','write_enabled','atomic_observe','concurrency','replay','operation_ledger'}
                or result['protocol']!='seraph.trilium-cas/1' or type(result['write_enabled']) is not bool
                or type(result['atomic_observe']) is not bool or result['concurrency']!='synchronous_transaction'
                or result['replay']!='desired_state' or result['operation_ledger'] is not False):
            raise ClientError('TRILIUM_RESPONSE_INVALID')
        return result

    def compare_replace(self,*,note_id,expected_blob_id,expected_content,content,before_write=None):
        if not self.allow_writes:raise ClientError('TRILIUM_WRITES_DISABLED')
        self._note_id(note_id)
        try:
            if (not isinstance(expected_blob_id,str) or not 1<=len(expected_blob_id)<=200
                    or any(ord(c)<=32 for c in expected_blob_id)
                    or not isinstance(expected_content,str) or not isinstance(content,str)
                    or len(expected_content.encode())+len(content.encode())>1048576):raise ValueError()
        except (ValueError,UnicodeError):raise ClientError('TRILIUM_CONNECTOR_ARGUMENTS') from None
        capability=self.capabilities()
        if not capability['write_enabled'] or not capability['atomic_observe']:
            raise ClientError('TRILIUM_REMOTE_WRITES_DISABLED')
        if before_write is not None:before_write()
        result=self._request(dict(action='compare_replace',note_id=note_id,expected_blob_id=expected_blob_id,
            expected_content=expected_content,content=content))
        if (set(result)!={'note_id','blob_id','state'} or result['note_id']!=note_id
                or not isinstance(result['blob_id'],str) or not 1<=len(result['blob_id'])<=200
                or any(ord(c)<=32 or ord(c)==127 for c in result['blob_id'])
                or result['state'] not in ('updated','already_current')):
            raise ClientError('TRILIUM_RESPONSE_INVALID')
        return result

    def observe(self, note_id):
        self._note_id(note_id)
        result=self._request({'action':'observe','note_id':note_id})
        try:
            if (not isinstance(result,dict) or set(result)!={'protocol','note_id','blob_id','content'}
                    or result['protocol']!='seraph.trilium-cas/1' or result['note_id']!=note_id
                    or not isinstance(result['blob_id'],str) or not 1<=len(result['blob_id'])<=200
                    or any(ord(c)<=32 or ord(c)==127 for c in result['blob_id'])
                    or not isinstance(result['content'],str) or len(result['content'].encode())>1048576):
                raise ValueError()
            content_hash = hashlib.sha256(result['content'].encode()).hexdigest()
        except (ValueError,TypeError,UnicodeError):
            raise ClientError('TRILIUM_RESPONSE_INVALID') from None
        return TriliumObservation(note_id,result['blob_id'],result['content'],content_hash,self.binding_id)

    def prepare_mapping(self, mapping, session, scope_id, *, mapping_id, expected_revision, operation_id):
        """Only a host with the configured instance can prepare; never accepts L3."""
        current = mapping.get(session,scope_id,mapping_id=mapping_id)
        if current['instance_id'] != self.instance_id or current['revision'] != expected_revision:
            raise ClientError('TRILIUM_MAPPING_BINDING_CHANGED')
        observed = self.observe(current['note_id'])
        return mapping.prepare_html(session,scope_id,mapping_id=mapping_id,
            expected_revision=expected_revision, raw_content=observed.content,
            remote_revision=observed.blob_id,operation_id=operation_id)
