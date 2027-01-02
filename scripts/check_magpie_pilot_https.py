"""Check authorization through a staged pilot's approved private TLS endpoint."""

import argparse
from contextlib import suppress
import http.client
import os
from pathlib import Path
import re
import secrets
import socket
import ssl
import stat

from probe_magpie_pilot import INIT, denied, request, result_of
from render_magpie_pilot import load_plan


class CheckFailed(ValueError):
    pass


def expect(condition, check):
    if not condition:
        raise CheckFailed(check)


def token_file(path, pattern):
    fd = os.open(path, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK)
    with os.fdopen(fd, encoding='ascii') as stream:
        info = os.fstat(fd)
        expect(stat.S_ISREG(info.st_mode) and not (info.st_mode & 0o077), 'Credential file must be a private regular file')
        value = stream.read(1024).removesuffix('\n')
        expect(re.fullmatch(pattern, value), 'Invalid credential file format')
        return value


class PrivateTLS(http.client.HTTPSConnection):
    def __init__(self, row, context):
        super().__init__(row['tls_name'], row['tls_port'], context=context, timeout=10)
        self.address = row['bind_ipv4']
        self.context = context

    def connect(self):
        # Pin the approved private address while checking the DNS name via TLS.
        sock = socket.create_connection((self.address, self.port), self.timeout)
        try:
            self.sock = self.context.wrap_socket(sock, server_hostname=self.host)
        except BaseException:
            sock.close()
            raise


def verify(row, context, token, denied_tokens=(), other_scope=None):
    path = f"/pilot/{row['slug']}/mcp"
    prefix = f"pilot-{row['slug']}__"
    sessions = {}

    def rpc(method, params=None, *, bearer=token, url=path, **kwargs):
        return request(row['tls_port'], url, bearer, method, params, sessions=sessions,
                       connection=PrivateTLS(row, context), **kwargs)

    def tool(name, **arguments):
        return rpc('tools/call', {'name': prefix + name, 'arguments': arguments})

    status, initialized = rpc('initialize', INIT)
    expect(status == 200 and initialized.get('result', {}).get('serverInfo') and path in sessions, 'MCP initialize')
    try:
        expect(rpc('notifications/initialized', notification=True)[0] == 202, 'MCP initialized notification')
        status, catalog = rpc('tools/list')
        expect(status == 200 and sorted(tool['name'] for tool in catalog['result']['tools']) == [
            prefix + 'memory_capabilities', prefix + 'memory_search'], 'Exact two-tool catalog')
        binding = result_of(tool('memory_capabilities', scope_id=row['scope_id']))['credential_binding']
        expect(binding == {
            'id': row['credential_id'], 'scope_id': row['scope_id'], 'instance_id': row['instance_id'],
            'principal_id': row['principal_id'], 'channel': 'magpie', 'permissions': ['read'], 'layer': 'L3',
            'final_caller_verified': False,
        }, 'Expected Seraph credential binding and read/L3 ceiling')
        query = 'pilot-empty-' + secrets.token_hex(16)
        expect(result_of(tool('memory_search', scope_id=row['scope_id'], layer='L3', query=query))['items'] == [],
               'Empty scoped L3 read')
        expect(denied(tool('memory_search', scope_id=row['scope_id'], layer='L2', query=query)), 'L2 denial')
        if other_scope is not None:
            expect(denied(tool('memory_search', scope_id=other_scope, layer='L3', query=query)), 'Cross-scope denial')
        for name in (prefix + 'source_record', 'run_code', 'memory_search'):
            status, refusal = rpc('tools/call', {'name': name, 'arguments': {}})
            expect(status == 200 and refusal.get('error', {}).get('code') == -32602, 'Unlisted tool denial')
        for bad in (None, secrets.token_hex(32), *denied_tokens):
            expect(bad != token and rpc('tools/list', bearer=bad)[0] == 401, 'Unauthorized Bearer denial on existing session')
        for url in ('/mcp/magpie/hub', path + '/', path + '?tools=on-demand'):
            expect(rpc('tools/list', url=url)[0] == 404, 'Unlisted route denial')
        expect(rpc('tools/list', verb='GET')[0] == 405, 'Unsupported GET denial')
    except Exception:
        with suppress(OSError, ValueError, http.client.HTTPException):
            rpc('session-close', verb='DELETE')
        raise
    status, _ = rpc('session-close', verb='DELETE')
    expect(status in (200, 204, 405), 'MCP session close response')


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('plan', type=Path)
    parser.add_argument('slug')
    parser.add_argument('--ca', type=Path, required=True)
    parser.add_argument('--edge-token-file', type=Path, required=True)
    parser.add_argument('--other-edge-token-file', type=Path)
    parser.add_argument('--default-key-file', type=Path)
    args = parser.parse_args()
    try:
        rows = load_plan(args.plan)
        row = next(row for row in rows if row['slug'] == args.slug)
        other_scope = next((peer['scope_id'] for peer in rows if peer is not row), None)
        token = token_file(args.edge_token_file, r'[0-9a-f]{64}')
        denied_tokens = [token_file(path, pattern) for path, pattern in (
            (args.other_edge_token_file, r'[0-9a-f]{64}'), (args.default_key_file, r'[A-Za-z0-9_-]{16,512}')
        ) if path is not None]
        verify(row, ssl.create_default_context(cafile=str(args.ca)), token, denied_tokens, other_scope)
    except CheckFailed as err:
        parser.exit(1, f'Pilot HTTPS check failed: {err}.\n')
    except (OSError, ValueError, KeyError, TypeError, StopIteration, AssertionError, http.client.HTTPException):
        parser.exit(1, 'Pilot HTTPS check failed: input, TLS transport or MCP response.\n')
    print('Private TLS, MCP catalog, Seraph read/L3 binding, empty L3 read and denial checks passed.')


if __name__ == '__main__':
    main()
