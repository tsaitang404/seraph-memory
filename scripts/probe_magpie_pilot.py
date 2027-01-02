"""Drive the real pilot with disposable data, from an isolated client process."""

from contextlib import ExitStack, closing, contextmanager
import hashlib
import http.client
import json
import os
from pathlib import Path
import re
import secrets
import signal
import socket
import subprocess
import sys
import time
from typing import Any

from seraph_platform import HermesInstances, PlatformStore, Session
from seraph_platform.instance_credentials import InstanceCredentials

ROOT = Path('/home/lab')
EDGE = ROOT / 'edge'
DB = ROOT / 'lab.db'
BACKEND_PORTS = (38671, 38672)
EDGE_PORT = 38670
INIT = {'protocolVersion': '2025-03-26', 'capabilities': {},
        'clientInfo': {'name': 'synthetic-pilot', 'version': '1'}}


def cli(*args, env=None):
    result = subprocess.run(args, env=env, capture_output=True, text=True, timeout=25)
    if result.returncode:
        raise RuntimeError(f'{Path(args[0]).name} command failed: {result.returncode}')
    return result.stdout


@contextmanager
def process(*args, env=None):
    child = subprocess.Popen(args, env=env, stdout=subprocess.DEVNULL,
                             stderr=subprocess.DEVNULL, start_new_session=True)
    try:
        yield child
    finally:
        if child.poll() is None:
            os.killpg(child.pid, signal.SIGTERM)
            try:
                child.wait(timeout=12)
            except subprocess.TimeoutExpired:
                os.killpg(child.pid, signal.SIGKILL)
                child.wait(timeout=5)


def wait_for(child, ready):
    for _ in range(150):
        assert child.poll() is None, f'pilot process exited: {child.returncode}'
        if ready():
            return
        time.sleep(.1)
    raise RuntimeError('Pilot readiness timed out')


def reachable(port):
    with socket.socket() as sock:
        sock.settimeout(.5)
        return sock.connect_ex(('127.0.0.1', port)) == 0


def seed(store, owner, label):
    scope = store.create_scope(owner, label)
    principal = store.provision_principal(owner, label)
    store.set_grants(owner, principal, scope, ['read', 'write'])
    inst = HermesInstances(store).register(owner, scope, profile_id=label, home='/fixture/' + label,
        principal_id=principal, namespace=label, operation_id='reg-' + label)['id']
    text = 'synthetic pilot fixture ' + label
    source = store.record_source(owner, scope, system='pilot', external_id=label,
                                  content=text, operation_id='source-' + label)
    assertion = store.create_assertion(owner, scope, body={'text': text}, source_id=source['source_id'],
                                         source_revision=1, operation_id='assertion-' + label)['assertion_id']
    store.accept(owner, scope, assertion, assertion_revision=1, expected_assertion_revision=1,
                 expected_acceptance_revision=0, reason='synthetic acceptance', operation_id='accept-' + label)
    manager = InstanceCredentials(store)
    bound = manager.issue(owner, scope, instance_id=inst, channel='magpie', operation_id='magpie-' + label)
    hermes = manager.issue(owner, scope, instance_id=inst, channel='hermes', operation_id='hermes-' + label)
    return {'instance': inst, 'scope': scope, 'principal': principal, 'assertion': assertion,
            'binding': bound['id'], 'upstream': bound['token'], 'hermes': hermes['token'],
            'client': secrets.token_hex(32)}


def request(port, path, token, method, params=None, *, notification=False, verb='POST', sessions=None,
            connection=None):
    headers = {'Content-Type': 'application/json', 'Accept': 'application/json, text/event-stream'}
    if sessions is not None and path in sessions:
        headers['Mcp-Session-Id'] = sessions[path]
        headers['MCP-Protocol-Version'] = INIT['protocolVersion']
    if token is not None:
        headers['Authorization'] = 'Bearer ' + token
    body = {'jsonrpc': '2.0', 'method': method, 'params': params or {}}
    if not notification:
        body['id'] = 22
    conn = connection if connection is not None else http.client.HTTPConnection('127.0.0.1', port, timeout=10)
    with closing(conn):
        conn.request(verb, path, json.dumps(body) if verb == 'POST' else None, headers)
        reply = conn.getresponse()
        issued = reply.headers.get('Mcp-Session-Id')
        if sessions is not None and issued is not None and method == 'initialize' and reply.status == 200:
            sessions[path] = issued
        raw = reply.read()
        value = json.loads(raw) if raw and reply.headers.get_content_type() == 'application/json' else {}
        return reply.status, value


def backend(label, data):
    cli('ip', 'link', 'set', 'lo', 'up')
    assert not any(reachable(port) for port in (*BACKEND_PORTS, EDGE_PORT))
    directory = ROOT / label
    directory.mkdir(mode=0o700)
    env = dict(os.environ, HOME=str(directory), XDG_CONFIG_HOME=str(directory / 'config'),
               XDG_DATA_HOME=str(directory / 'data'), XDG_CACHE_HOME=str(directory / 'cache'),
               MAGPIE_NO_ACCOUNTS='1', MAGPIE_ADDR=f'127.0.0.1:{BACKEND_PORTS[0]}',
               SERAPH_PILOT_UPSTREAM_TOKEN=data['upstream'])
    library = 'pilot-' + label
    with ExitStack() as stack:
        upstream = stack.enter_context(process(sys.executable, '-m', 'seraph_platform.magpie_pilot', 'upstream',
            '--database', str(DB), '--instance-id', data['instance'], '--port', str(BACKEND_PORTS[1])))
        wait_for(upstream, lambda: reachable(BACKEND_PORTS[1]))
        for token in [None, data['other_upstream'], data['hermes']]:
            assert request(BACKEND_PORTS[1], '/mcp', token, 'initialize', INIT)[0] == 401
        assert request(BACKEND_PORTS[1], '/v1/tools/list', data['upstream'], 'tools/list')[0] == 404
        status, response = request(BACKEND_PORTS[1], '/mcp', data['upstream'], 'tools/call', {
            'name': 'source_record', 'arguments': {'scope_id': data['scope'], 'system': 'pilot',
                'external_id': 'denied', 'content': 'synthetic rejected write', 'operation_id': 'denied-write'}})
        assert status == 200 and response['result']['isError'] is True
        assert response['result']['content'][0]['text'] == 'FORBIDDEN'

        magpie = stack.enter_context(process('magpie', 'serve', env=env))
        wait_for(magpie, lambda: reachable(BACKEND_PORTS[0]))
        cli('magpie', 'library', 'mcp', 'add', library, f'http://127.0.0.1:{BACKEND_PORTS[1]}/mcp',
            'agents=codex', 'header=Authorization=Bearer ${SERAPH_PILOT_UPSTREAM_TOKEN}', '--local', env=env)
        key = cli('magpie', 'gateway-key', 'add', library, env=env).strip().split()[-1]
        key_id = re.search(r'^([a-f0-9]{24})\s+' + library + r'\s',
                           cli('magpie', 'gateway-key', 'list', env=env), re.M)
        assert key_id is not None
        cli('magpie', 'gateway-key', 'mcp', key_id.group(1), library, env=env)
        # An issued key with untouched default permissions is used only at Caddy.
        default_key = cli('magpie', 'gateway-key', 'add', 'fixture-default', env=env).strip().split()[-1]
        (directory / 'default-key').write_text(default_key)
        cli('magpie', 'library', 'mcp', 'router', 'on', env=env)
        key_file = directory / 'gateway-key'
        key_file.write_text(key)
        sock = EDGE / (label + '.sock')
        worker = stack.enter_context(process(sys.executable, '-m', 'seraph_platform.magpie_pilot', 'ingress',
            '--socket', str(sock), '--gateway-port', str(BACKEND_PORTS[0]), '--library', library,
            '--key-file', str(key_file)))
        wait_for(worker, sock.is_socket)
        print('ready', flush=True)
        # Parent owns this process and sends EOF after the verification phases.
        sys.stdin.read()
        assert worker.poll() is None and magpie.poll() is None and upstream.poll() is None


def public_config(data, *, allow_a=True):
    routes = '\n'.join(f'import seraph_pilot_route {label} {data[label]["client"]} {EDGE}/{label}.sock'
                       for label in ('a', 'b') if label == 'b' or allow_a)
    return f'''{{
        admin unix//home/lab/admin.sock
        persist_config off
        auto_https off
    }}
    import /work/deploy/magpie-pilot/routes.caddy
    http://127.0.0.1:{EDGE_PORT} {{
        {routes}
        respond 404
    }}
    '''


def result_of(response):
    status, value = response
    assert status == 200, ('tool status', status)
    assert 'result' in value, ('tool response', value.get('error', {}).get('code'))
    assert not value['result'].get('isError'), ('tool error', value['result'].get('isError'))
    result = value['result']
    if 'structuredContent' in result:
        return result['structuredContent']
    return json.loads(result['content'][0]['text'])


def denied(response):
    status, value = response
    # A failed transport or stale session cannot prove authorization held.
    return status == 200 and ('error' in value or value.get('result', {}).get('isError') is True)


def client(data, phase):
    assert not Path('/home/lab').exists(), 'Private sockets and config must not be mounted'
    assert all(not reachable(port) for port in BACKEND_PORTS), 'Only the Caddy port is reachable'
    assert not reachable(3430) and reachable(EDGE_PORT)

    sessions = data.get('sessions', {})

    def edge(label, method, params=None, **kwargs):
        target = '/pilot/' + label + '/mcp'
        key = kwargs.get('token', data[label]['client'])
        return request(EDGE_PORT, kwargs.get('path', target), key, method, params,
                       notification=kwargs.get('notification', False), verb=kwargs.get('verb', 'POST'),
                       sessions=sessions if method != 'initialize' or 'token' not in kwargs else None)

    def tool(label, name, **args):
        return edge(label, 'tools/call', {'name': 'pilot-' + label + '__' + name,
            'arguments': {'scope_id': data[label]['scope'], **args}})

    def verify_read(label):
        row = data[label]
        binding = result_of(tool(label, 'memory_capabilities'))['credential_binding']
        assert binding == {'id': row['binding'], 'scope_id': row['scope'], 'instance_id': row['instance'],
            'principal_id': row['principal'], 'channel': 'magpie', 'permissions': ['read'], 'layer': 'L3',
            'final_caller_verified': False}
        items = result_of(tool(label, 'memory_search', layer='L3', query='synthetic pilot fixture'))['items']
        assert [item['assertion_id'] for item in items] == [row['assertion']]

    if phase == 'normal':
        for label, other in [('a', 'b'), ('b', 'a')]:
            status, initialized = edge(label, 'initialize', INIT)
            assert status == 200 and initialized.get('result', {}).get('serverInfo'), ('initialize', status)
            assert initialized['result']['capabilities'] == {'tools': {'listChanged': False}}
            assert edge(label, 'notifications/initialized', notification=True)[0] == 202
            status, catalog = edge(label, 'tools/list')
            assert status == 200 and 'result' in catalog, ('catalog', status)
            assert {t['name'] for t in catalog['result']['tools']} == {
                f'pilot-{label}__memory_capabilities', f'pilot-{label}__memory_search'}
            verify_read(label)
            assert edge(label, 'initialize', INIT, token=data[other]['client'])[0] == 401
            assert edge(label, 'tools/list', token=data[other]['client'])[0] == 401
            assert edge(label, 'initialize', INIT, token=None)[0] == 401
            assert edge(label, 'initialize', INIT, token=data['default'])[0] == 401
            assert edge(label, 'initialize', INIT, token='invalid')[0] == 401
            assert denied(tool(label, 'memory_search', layer='L3', query='synthetic', scope_id=data[other]['scope']))
            assert denied(tool(label, 'memory_search', layer='L2', query='synthetic'))
            assert denied(tool(label, 'memory_capabilities', instance_id=data[other]['instance']))
            for name in ('run_code', 'memory_search', f'pilot-{other}__memory_search', f'pilot-{label}__source_record'):
                status, error = edge(label, 'tools/call', {'name': name, 'arguments': {}})
                assert status == 200 and error['error']['code'] == -32602, name
            for path in ('/mcp/magpie/hub', f'/mcp/pilot-{label}', f'/pilot/{label}/mcp?tools=on-demand',
                         f'/pilot/{label}/mcp/', '/v1/tools/call', '/'):
                assert edge(label, 'tools/list', path=path)[0] == 404, path
            assert edge(label, 'tools/list', verb='GET')[0] == 405
        print('normal: A/B MCP initialize, notify, exact catalogs, own L3 rows, native credential identity, scope/L2/write/other route denials, isolated listeners', flush=True)
        return sessions
    elif phase == 'upstream-revoked':
        assert denied(tool('a', 'memory_search', layer='L3', query='synthetic')), 'Revoked upstream still returned data'
        verify_read('b')
        print('upstream-revoked: A L3 call refused on existing discovery; B still reads', flush=True)
        assert edge('b', 'session-close', verb='DELETE')[0] in (200, 204, 405)
    elif phase == 'edge-revoked':
        assert tool('a', 'memory_search', layer='L3', query='synthetic')[0] == 404
        assert edge('a', 'initialize', INIT)[0] == 404
        verify_read('b')
        print('edge-revoked: A route removed for new and established sessions; B still reads', flush=True)
    elif phase == 'edge-restored':
        verify_read('a')
        verify_read('b')
        print('edge-restored: both existing sessions read before Seraph credential revocation', flush=True)
    else:
        raise ValueError('Unknown probe phase')


def run_client(data, phase):
    result = subprocess.run(['bwrap', '--die-with-parent', '--unshare-pid', '--clearenv',
        '--ro-bind', '/usr', '/usr', '--ro-bind', '/lib', '/lib', '--ro-bind', '/lib64', '/lib64',
        '--dev', '/dev', '--proc', '/proc', '--dir', '/home', '--ro-bind', '/work', '/work',
        '--setenv', 'PYTHONPATH', '/work', '--setenv', 'PYTHONDONTWRITEBYTECODE', '1',
        sys.executable, __file__, 'client', phase], input=json.dumps(data), text=True,
        stdout=subprocess.PIPE, timeout=60)
    result.check_returncode()
    *lines, session_line = result.stdout.splitlines()
    for line in lines:
        print(line, flush=True)
    return json.loads(session_line)


def run():
    assert not Path('/home/joy').exists() and not reachable(3430)
    os.umask(0o077)
    EDGE.mkdir()
    with closing(PlatformStore(DB)) as store, ExitStack() as stack:
        owner = Session(store.bootstrap('pilot', 'owner')['principal_id'])
        data = {label: seed(store, owner, label) for label in ('a', 'b')}
        sources_before = store.db.execute('SELECT count(*) FROM sources').fetchone()[0]
        for label, other in [('a', 'b'), ('b', 'a')]:
            child = stack.enter_context(backend_process(label, {**data[label], 'other_upstream': data[other]['upstream']}))
            wait_for(child, (EDGE / (label + '.sock')).is_socket)
        config = ROOT / 'Caddyfile'
        config.write_text(public_config(data))
        cli('caddy', 'validate', '--config', str(config))
        caddy = stack.enter_context(process('caddy', 'run', '--config', str(config)))
        wait_for(caddy, lambda: (ROOT / 'admin.sock').is_socket() and reachable(EDGE_PORT))
        client_data: dict[str, Any] = {
            label: {k: v for k, v in row.items() if k not in ('upstream', 'hermes')}
            for label, row in data.items()
        }
        client_data['default'] = (ROOT / 'a' / 'default-key').read_text()
        client_data['sessions'] = run_client(client_data, 'normal')
        assert set(client_data['sessions']) == {'/pilot/a/mcp', '/pilot/b/mcp'}
        assert store.db.execute('SELECT count(*) FROM sources').fetchone()[0] == sources_before
        row = data['a']
        manager = InstanceCredentials(store)
        active = manager.list(owner, row['scope'], instance_id=row['instance'])['items']
        assert next(item for item in active if item['id'] == row['binding'])['last_used_at'] is not None
        upstream_digest = hashlib.sha256(row['upstream'].encode()).hexdigest()
        assert manager.lookup(upstream_digest) is None, 'Shared listener accepted a pilot credential'
        dedicated = InstanceCredentials(store, magpie_instance_id=row['instance'])
        assert dedicated.lookup(upstream_digest) is not None
        config.write_text(public_config(data, allow_a=False))
        cli('caddy', 'validate', '--config', str(config))
        cli('caddy', 'reload', '--address', 'unix//home/lab/admin.sock', '--config', str(config))
        run_client(client_data, 'edge-revoked')
        assert dedicated.lookup(upstream_digest) is not None
        config.write_text(public_config(data))
        cli('caddy', 'reload', '--address', 'unix//home/lab/admin.sock', '--config', str(config))
        run_client(client_data, 'edge-restored')
        manager.revoke(owner, row['scope'], instance_id=row['instance'], credential_id=row['binding'],
                       operation_id='revoke-a')
        assert dedicated.lookup(upstream_digest) is None
        run_client(client_data, 'upstream-revoked')
        assert manager.lookup(hashlib.sha256(row['hermes'].encode()).hexdigest()) is not None
        print(cli('magpie', '--version').strip() + '; Caddy ' + cli('caddy', 'version').strip(), flush=True)


@contextmanager
def backend_process(label, row):
    child = subprocess.Popen(['unshare', '-Urn', sys.executable, __file__, 'backend', label],
                             stdin=subprocess.PIPE, text=True)
    assert child.stdin is not None
    try:
        # Separate the credentials from the EOF used to request teardown.
        child.stdin.write(json.dumps(row) + '\n')
        child.stdin.flush()
        yield child
    finally:
        child.stdin.close()
        try:
            child.wait(timeout=15)
        except subprocess.TimeoutExpired:
            child.terminate()
            child.wait(timeout=5)


if __name__ == '__main__':
    if len(sys.argv) == 1:
        run()
    else:
        mode, argument = sys.argv[1:]
        if mode == 'backend':
            backend(argument, json.loads(sys.stdin.readline()))
        elif mode == 'client':
            print(json.dumps(client(json.load(sys.stdin), argument)))
        else:
            raise ValueError('Unknown execution mode')
