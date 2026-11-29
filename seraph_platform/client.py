"""Explicit, scope-bound Agent transport. No environment discovery or retries."""
import ipaddress
import hashlib
import json
import re
import urllib.error
import urllib.parse
import urllib.request


class ClientError(Exception):
    def __init__(self, code):
        self.code = code
        super().__init__(code)


class _NoRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        return None


def _object(pairs):
    result = {}
    for key, value in pairs:
        if key in result:
            raise ValueError('duplicate')
        result[key] = value
    return result


class PlatformClient:
    """Host supplies the credential resolver; tools cannot choose another identity.

    A timeout may follow a successful write. Callers must reuse the same
    operation_id when explicitly retrying; this client never retries writes.
    """
    def __init__(self, endpoint, scope_id, credential_ref, resolver, *, timeout=30):
        try:
            parsed = urllib.parse.urlsplit(endpoint)
            host = parsed.hostname
            loopback = host == 'localhost'
            try:
                loopback = loopback or ipaddress.ip_address(host).is_loopback
            except ValueError:
                pass
            if (parsed.scheme not in ('https', 'http') or not host
                    or (parsed.scheme == 'http' and not loopback)
                    or parsed.username is not None or parsed.password is not None
                    or parsed.query or parsed.fragment or parsed.path not in ('', '/')
                    or any(ord(c) <= 32 or ord(c) == 127 for c in endpoint)):
                raise ValueError('endpoint')
            parsed.port
            if (not isinstance(scope_id, str) or not scope_id
                    or not isinstance(credential_ref, str) or not credential_ref.startswith('secret://')
                    or len(credential_ref) <= 9 or not callable(resolver)
                    or isinstance(timeout, bool) or not 1 <= timeout <= 300):
                raise ValueError('configuration')
        except (ValueError, TypeError, AttributeError):
            raise ClientError('CLIENT_CONFIGURATION') from None
        self._endpoint = endpoint.rstrip('/')
        self.scope_id = scope_id
        self._reference = credential_ref
        self._resolver = resolver
        self._timeout = timeout
        self._opener = urllib.request.build_opener(urllib.request.ProxyHandler({}), _NoRedirect())

    @property
    def binding_id(self):
        """Non-secret destination binding, including the host credential reference."""
        return hashlib.sha256(json.dumps([self._endpoint, self.scope_id, self._reference]).encode()).hexdigest()

    def _request(self, path, payload):
        try:
            token = self._resolver(self._reference)
            if not isinstance(token, str) or not re.fullmatch(r'[A-Za-z0-9._~+/=-]{16,4096}', token):
                raise ValueError('credential')
        except Exception:
            raise ClientError('CLIENT_CREDENTIAL_UNAVAILABLE') from None
        try:
            body = json.dumps(payload, allow_nan=False, ensure_ascii=False).encode('utf-8')
        except (ValueError, TypeError, UnicodeError):
            raise ClientError('CLIENT_ARGUMENTS') from None
        if len(body) > 262144:
            raise ClientError('CLIENT_REQUEST_TOO_LARGE')
        request = urllib.request.Request(self._endpoint + path, data=body, method='POST',
            headers={'Authorization': 'Bearer ' + token, 'Content-Type': 'application/json'})
        try:
            response = self._opener.open(request, timeout=self._timeout)
        except urllib.error.HTTPError as exc:
            status = exc.code
            exc.close()
            # Never surface remote error bodies, URLs or arbitrary messages.
            raise ClientError('CLIENT_AUTHENTICATION' if status == 401 else
                              'CLIENT_FORBIDDEN' if status == 403 else
                              'CLIENT_REMOTE_ERROR') from None
        except Exception:
            raise ClientError('CLIENT_TRANSPORT_ERROR') from None
        try:
            with response:
                if response.status != 200 or response.headers.get_content_type() != 'application/json':
                    raise ValueError('response')
                raw = response.read(4194305)
                if len(raw) > 4194304:
                    raise ValueError('size')
                data = json.loads(raw, object_pairs_hook=_object,
                                  parse_constant=lambda _: (_ for _ in ()).throw(ValueError('number')))
                if not isinstance(data, dict) or set(data) != {'result'}:
                    raise ValueError('envelope')
                return data['result']
        except Exception:
            raise ClientError('CLIENT_RESPONSE_INVALID') from None

    def tools(self):
        return self._request('/v1/tools/list', {})

    def call(self, name, arguments):
        if (not isinstance(name, str) or not name or not isinstance(arguments, dict)
                or any(k in arguments for k in ('scope_id', 'principal_id', 'session'))):
            raise ClientError('CLIENT_ARGUMENTS')
        return self._request('/v1/tools/call', {
            'name': name, 'arguments': {**arguments, 'scope_id': self.scope_id}})
