"""Opt-in, per-instance Magpie pilot services. Neither is a public listener."""

import argparse
from contextlib import closing
import http.client
from http.server import BaseHTTPRequestHandler
import json
import os
from pathlib import Path
import re
from socketserver import UnixStreamServer
import sqlite3

from .core import PlatformError, PlatformStore
from .instance_credentials import TOOLS, InstanceCredentials
from .mcp import VERSIONS, error
from .service import ToolService, _serve_until_signal, encode_response, local_server, unique_object

HUB = '/mcp/magpie/hub'
REQUEST_LIMIT = 262144
RESPONSE_LIMIT = 4000000
SESSION_ID = re.compile(r'[!-~]{1,256}')
METHODS = frozenset(('initialize', 'notifications/initialized', 'ping', 'tools/list', 'tools/call'))


def _current_schema(database):
    try:
        with closing(sqlite3.connect(database.absolute().as_uri() + '?mode=ro', uri=True)) as db:
            version = db.execute("SELECT value FROM platform_meta WHERE key='schema_version'").fetchone()
    except sqlite3.Error:
        return False
    return version == (PlatformStore.SCHEMA_VERSION,)


def instance_upstream(store, instance_id, *, port=0):
    if not store.db.execute("SELECT 1 FROM hermes_instances WHERE id=? AND status='active'", (instance_id,)).fetchone():
        raise ValueError('An active pilot instance is required')
    service = ToolService(store, [])
    service.instance_credentials = InstanceCredentials(store, magpie_instance_id=instance_id)
    return local_server(service, port=port)


def _upstream_rpc(port, key, payload, version, session):
    conn = http.client.HTTPConnection('127.0.0.1', port, timeout=8)
    headers = {'Content-Type': 'application/json', 'Accept': 'application/json, text/event-stream',
               'Authorization': 'Bearer ' + key}
    if version is not None:
        headers['MCP-Protocol-Version'] = version
    if session is not None:
        headers['Mcp-Session-Id'] = session
    try:
        conn.request('DELETE' if payload is None else 'POST', HUB,
                     None if payload is None else encode_response(payload), headers)
        reply = conn.getresponse()
        if reply.status == 404 and session is not None:
            return 404, None, None
        if payload is None:
            if reply.status in (200, 204, 405):
                return reply.status, None, None
            raise ValueError('Unexpected session termination response')
        if reply.status == 202 and payload['method'] == 'notifications/initialized':
            return 202, None, None
        if reply.status != 200:
            raise ValueError(f'Unexpected upstream HTTP {reply.status}')
        issued_session = reply.headers.get('Mcp-Session-Id') if payload['method'] == 'initialize' else None
        if issued_session is not None and not SESSION_ID.fullmatch(issued_session):
            raise ValueError('Invalid upstream session identifier')
        body = reply.read(RESPONSE_LIMIT + 1)
        if len(body) > RESPONSE_LIMIT:
            raise ValueError('Oversized MCP response')
        content_type = reply.headers.get_content_type()
        if content_type == 'text/event-stream':
            # Magpie can encode the single response in a finite SSE event.
            events = [line[6:] for line in body.splitlines() if line.startswith(b'data: ')]
            if len(events) != 1:
                raise ValueError('Unexpected upstream events')
            body = events[0]
        elif content_type != 'application/json':
            raise ValueError('Unexpected upstream format')
        result = json.loads(body, object_pairs_hook=unique_object)
        if not isinstance(result, dict) or result.get('id') != payload.get('id'):
            raise ValueError('Unexpected upstream response ID')
        return 200, result, issued_session
    finally:
        conn.close()


def ingress(socket_path, gateway_port, library, gateway_key):
    """Accept calls only over a filesystem socket owned by the trusted ingress."""
    if not re.fullmatch(r'[a-z0-9-]{1,50}', library) or not re.fullmatch(r'[A-Za-z0-9_-]{16,512}', gateway_key):
        raise ValueError('An explicit Library name and gateway key are required')
    allowed = frozenset(library + '__' + tool for tool in TOOLS)

    class Handler(BaseHTTPRequestHandler):
        def log_message(self, format, *args):
            pass

        def setup(self):
            super().setup()
            self.connection.settimeout(3)

        def reply(self, status, value=None, session=None):
            body = b'' if value is None else encode_response(value)
            self.send_response(status)
            self.send_header('Content-Type', 'application/json')
            self.send_header('Cache-Control', 'no-store')
            self.send_header('Content-Length', str(len(body)))
            if session is not None:
                self.send_header('Mcp-Session-Id', session)
            if status == 405:
                self.send_header('Allow', 'POST')
            try:
                self.end_headers()
                self.wfile.write(body)
            except ConnectionError:
                self.close_connection = True

        def do_GET(self):
            self.reply(405 if self.path == '/mcp' else 404)

        do_PUT = do_GET
        do_PATCH = do_GET
        do_OPTIONS = do_GET

        def transport_headers(self):
            versions = self.headers.get_all('MCP-Protocol-Version', [])
            sessions = self.headers.get_all('Mcp-Session-Id', [])
            if len(versions) > 1 or (versions and versions[0] not in VERSIONS):
                raise ValueError('Invalid protocol version')
            if len(sessions) > 1 or (sessions and not SESSION_ID.fullmatch(sessions[0])):
                raise ValueError('Invalid session identifier')
            return next(iter(versions), None), next(iter(sessions), None)

        def do_DELETE(self):
            if self.path != '/mcp':
                return self.reply(404)
            try:
                version, session = self.transport_headers()
            except ValueError:
                return self.reply(400)
            if session is None:
                return self.reply(400)
            self.forward(None, version, session)

        def do_POST(self):
            if self.path != '/mcp':
                return self.reply(404)
            lengths = self.headers.get_all('Content-Length', [])
            if len(lengths) != 1 or not lengths[0].isascii() or not lengths[0].isdigit() or len(lengths[0]) > 6 or self.headers.get_all('Transfer-Encoding'):
                return self.reply(400)
            length = int(lengths[0])
            if not 0 < length <= REQUEST_LIMIT:
                return self.reply(413)
            if self.headers.get_content_type() != 'application/json':
                return self.reply(415)
            try:
                version, session = self.transport_headers()
                raw = self.rfile.read(length)
                if len(raw) != length:
                    return self.reply(400)
                payload = json.loads(raw, object_pairs_hook=unique_object)
            except (ValueError, RecursionError):
                return self.reply(400)
            if not isinstance(payload, dict) or payload.get('jsonrpc') != '2.0' or set(payload) - {'jsonrpc', 'id', 'method', 'params'}:
                return self.reply(400)
            method, params = payload.get('method'), payload.get('params', {})
            if not isinstance(method, str) or not isinstance(params, dict):
                return self.reply(400)
            request_id = payload.get('id')
            if method == 'notifications/initialized':
                if 'id' in payload:
                    return self.reply(400)
            elif type(request_id) not in (int, str):
                return self.reply(400)
            if method not in METHODS:
                return self.reply(200, error(request_id, -32601, 'Method unavailable'))
            if method == 'tools/call':
                name = params.get('name')
                if not isinstance(name, str) or name not in allowed:
                    return self.reply(200, error(request_id, -32602, 'Tool unavailable'))
            if method == 'initialize' and session is not None:
                return self.reply(400)
            self.forward(payload, version, session)

        def forward(self, payload, version, session):
            try:
                status, result, issued = _upstream_rpc(gateway_port, gateway_key, payload, version, session)
                if payload and result is not None and 'result' in result:
                    if payload['method'] == 'initialize':
                        result['result']['capabilities'] = {'tools': {'listChanged': False}}
                    elif payload['method'] == 'tools/list':
                        tools = result['result']['tools']
                        result['result']['tools'] = [tool for tool in tools if tool['name'] in allowed]
                return self.reply(status, result, issued)
            except (ValueError, KeyError, TypeError, RecursionError, PlatformError, http.client.HTTPException, OSError):
                return self.reply(502, error(payload.get('id') if payload else None, -32603, 'MCP upstream unavailable'))

    # Production grants access through this socket's owning group and a private
    # parent directory. Never replace or unlink an existing socket on startup.
    mask = os.umask(0o117)
    try:
        return UnixStreamServer(os.fspath(socket_path), Handler)
    finally:
        os.umask(mask)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    commands = parser.add_subparsers(dest='command', required=True)
    upstream = commands.add_parser('upstream')
    upstream.add_argument('--database', required=True, type=Path)
    upstream.add_argument('--instance-id', required=True)
    upstream.add_argument('--port', required=True, type=int)
    edge = commands.add_parser('ingress')
    edge.add_argument('--socket', required=True, type=Path)
    edge.add_argument('--gateway-port', required=True, type=int)
    edge.add_argument('--library', required=True)
    edge.add_argument('--key-file', required=True, type=Path)
    args = parser.parse_args()
    if args.command == 'upstream':
        if not args.database.is_file() or args.database.is_symlink() or not 1 <= args.port <= 65535:
            parser.error('An existing database and valid loopback port are required')
        if not _current_schema(args.database):
            parser.error('The pilot requires an already migrated Seraph database')
        with closing(PlatformStore(args.database)) as store:
            with instance_upstream(store, args.instance_id, port=args.port) as server:
                _serve_until_signal(server)
    else:
        if not args.socket.is_absolute() or not args.socket.parent.is_dir() or not 1 <= args.gateway_port <= 65535:
            parser.error('A private absolute socket path and valid loopback port are required')
        with ingress(args.socket, args.gateway_port, args.library, args.key_file.read_text().strip()) as server:
            try:
                _serve_until_signal(server)
            finally:
                args.socket.unlink(missing_ok=True)


if __name__ == '__main__':
    main()
