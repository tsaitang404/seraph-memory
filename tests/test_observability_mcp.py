"""The Web dashboard and authenticated MCP share one scoped statistics view."""
import hashlib
import http.client
import json
import secrets
import threading
from urllib.parse import urlencode

from test_platform_core import PlatformCase
from seraph_platform import HermesInstances
from seraph_platform.cache import MemoryCache
from seraph_platform.mcp import dispatch
from seraph_platform.service import Credential, ToolService, local_server
from seraph_platform.web_auth import WebAccounts
from seraph_platform.web_server import COOKIE, website


class ObservabilityMCPTests(PlatformCase):
    def setUp(self):
        super().setUp()
        self.instances = HermesInstances(self.store)
        self.first = self.instances.register(self.admin, self.scope, profile_id='first', home='/synthetic/first',
            principal_id=self.agent.principal_id, operation_id=self.op())
        self.second = self.instances.register(self.admin, self.scope, profile_id='second', home='/synthetic/second',
            principal_id=self.worker.principal_id, operation_id=self.op())
        self.cache = MemoryCache(self.store)
        self.token = secrets.token_urlsafe(24)
        self.credential = Credential(hashlib.sha256(self.token.encode()).hexdigest(), self.agent.principal_id,
            frozenset({self.scope}), self.store.clock() + 10000, frozenset({'read'}))
        self.second_token = secrets.token_urlsafe(24)
        second_credential = Credential(hashlib.sha256(self.second_token.encode()).hexdigest(),
            self.worker.principal_id, frozenset({self.scope}), self.store.clock() + 10000, frozenset({'read'}))
        self.service = ToolService(self.store, [self.credential, second_credential])
        self.accounts = WebAccounts(self.path.parent / 'accounts.db')
        self.addCleanup(self.accounts.close)
        self.accounts.create('agent', 'synthetic-password', principal_id=self.agent.principal_id, scope_ids=[self.scope])
        self.server = website(self.service, self.accounts, origin='https://seraph.example')
        self.thread = threading.Thread(target=self.server.serve_forever, kwargs={'poll_interval': .01}, daemon=True)
        self.thread.start()
        self.addCleanup(self.close_server)
        self.mcp_server = local_server(self.service)
        self.mcp_thread = threading.Thread(target=self.mcp_server.serve_forever,
                                           kwargs={'poll_interval': .01}, daemon=True)
        self.mcp_thread.start()
        self.addCleanup(self.close_mcp_server)

    def close_mcp_server(self):
        self.mcp_server.shutdown()
        self.mcp_thread.join()
        self.mcp_server.server_close()

    def close_server(self):
        self.server.shutdown()
        self.thread.join()
        self.server.server_close()

    def bind(self, cid, instance, suffix):
        source = self.store.db.execute('SELECT source_id FROM memory_caches WHERE id=?', (cid,)).fetchone()[0]
        self.store.db.execute('''INSERT INTO plugin_documents
            (id,scope_id,plugin_id,profile_id,relative_path,note_id,source_id,revision,cache_id,instance_id)
            VALUES (?,?,?,?,?,?,?,1,?,?)''',
            ('doc-'+suffix, self.scope, 'hermes', instance['profile_id'], suffix+'.md', 'note-'+suffix,
             source, cid, instance['id']))
        return source

    def web(self, path, *, login=False, cookie=None, username='agent'):
        conn = http.client.HTTPConnection('127.0.0.1', self.server.server_port, timeout=10)
        headers = {'Host': 'seraph.example'}
        if login:
            headers.update({'Content-Type': 'application/json', 'Origin': 'https://seraph.example'})
        if cookie:
            headers['Cookie'] = COOKIE + '=' + cookie
        conn.request('POST' if login else 'GET', path,
                     json.dumps({'username':username, 'password':'synthetic-password'}) if login else None,
                     headers)
        response = conn.getresponse()
        body, status, result_headers = response.read(), response.status, dict(response.getheaders())
        conn.close()
        return status, body, result_headers

    def mcp(self, **arguments):
        return dispatch(self.service, self.credential, {'jsonrpc':'2.0','id':1,'method':'tools/call',
            'params':{'name':'observability_snapshot','arguments':{'scope_id':self.scope, **arguments}}})['result']

    def mcp_http(self, method, *, arguments=None, token=None):
        conn = http.client.HTTPConnection('127.0.0.1', self.mcp_server.server_port, timeout=10)
        params = {'name':'observability_snapshot', 'arguments':{'scope_id':self.scope, **arguments}} if arguments is not None else {}
        packet = {'jsonrpc':'2.0','id':1,'method':method,'params':params if method=='tools/call' else {}}
        headers = {'Content-Type':'application/json', 'Accept':'application/json, text/event-stream',
                   'MCP-Protocol-Version':'2025-11-25'}
        if token is not None:
            headers['Authorization'] = 'Bearer ' + token
        conn.request('POST', '/mcp', json.dumps(packet), headers)
        response = conn.getresponse()
        status, raw = response.status, response.read()
        conn.close()
        return status, json.loads(raw)

    def test_web_mcp_same_scope_interval_dedup_and_private_visibility(self):
        shared = self.cache.create(self.admin, self.scope, name='shared.md', content='SECRET_SOURCE_BODY',
            auto_compress=False, operation_id=self.op())['cache_id']
        hidden = self.cache.create(self.admin, self.scope, name='hidden.md', content='PRIVATE_SOURCE_BODY',
            auto_compress=False, operation_id=self.op())['cache_id']
        source = self.bind(shared, self.first, 'first')
        self.bind(shared, self.second, 'second-shared')
        hidden_source = self.bind(hidden, self.second, 'second-private')
        claim = self.store.create_assertion(self.admin, self.scope, body={'text':'SECRET_CANDIDATE_BODY'},
            source_id=source, source_revision=1, operation_id=self.op())['assertion_id']
        mixed = self.store.create_assertion(self.admin, self.scope, body={'text':'MIXED_PRIVATE_BODY'},
            source_id=source, source_revision=1, operation_id=self.op())['assertion_id']
        self.store.db.execute('''INSERT INTO assertion_evidence
            (assertion_id,assertion_revision,scope_id,source_id,source_revision) VALUES (?,?,?,?,?)''',
            (mixed,1,self.scope,hidden_source,1))
        self.clock.now = 2000
        self.cache.write(self.admin, self.scope, shared, content='SECRET_SOURCE_BODY_UPDATED',
            expected_revision=1, reason='synthetic', operation_id=self.op())
        before = self.store.db.total_changes
        names = {tool['name'] for tool in self.service.mcp_descriptors(self.credential)['tools']}
        self.assertIn('observability_snapshot', names)
        descriptor = next(t for t in self.service.descriptors() if t['name']=='observability_snapshot')
        self.assertEqual(descriptor['inputSchema']['properties']['start']['type'], ['number','null'])
        self.assertEqual(self.web('/api/observability?scope='+self.scope)[0], 401)
        status, _, headers = self.web('/auth/login', login=True)
        self.assertEqual(status, 200)
        cookie = headers['Set-Cookie'].split(';')[0].split('=',1)[1]
        args = {'instance_id':self.first['id'], 'start':1000, 'end':2000}
        url = '/api/observability?' + urlencode({'scope':self.scope, 'instance':self.first['id'],
                                                   'start':1000, 'end':2000})
        status, raw, _ = self.web(url, cookie=cookie)
        self.assertEqual(status, 200)
        result = self.mcp(**args)
        self.assertFalse(result['isError'], result)
        value = json.loads(result['content'][0]['text'])
        self.assertEqual(value, json.loads(raw))
        http_status, http_result = self.mcp_http('tools/call', arguments=args, token=self.token)
        self.assertEqual(http_status, 200)
        self.assertEqual(json.loads(http_result['result']['content'][0]['text']), value)
        self.assertEqual(value['summary']['l1_files'], 1)
        self.assertEqual(value['summary']['distinct_l2_candidates'], 1)
        self.assertEqual(value['summary']['source_change_events'], 1)  # [1000, 2000)
        self.assertEqual(value['current_review']['confidence_buckets']['unassessed'], 1)
        self.assertIn('graph_changes', value)
        self.assertIn('recall_coverage', value)
        self.assertIn('recall_observations', value)
        self.assertNotIn(hidden, str(value))
        self.assertNotIn(mixed, str(value))
        self.assertNotIn(self.second['id'], str(value))
        self.assertNotIn('SECRET_SOURCE_BODY', raw.decode())
        self.assertNotIn('SECRET_CANDIDATE_BODY', str(result))
        self.assertEqual(self.store.db.total_changes, before)
        self.assertEqual(self.mcp(instance_id=self.first['id'],start=2000,end=2001)['isError'], False)
        self.assertEqual(json.loads(self.mcp(instance_id=self.first['id'],start=2000,end=2001)['content'][0]['text'])['summary']['source_change_events'],1)
        self.assertEqual(claim, value['l2_candidate_ids'][0])

    def test_second_instance_authorized_web_matches_mcp(self):
        only_second = self.cache.create(self.admin, self.scope, name='second.md', content='synthetic',
            auto_compress=False, operation_id=self.op())['cache_id']
        self.bind(only_second, self.second, 'second')
        self.accounts.create('worker', 'synthetic-password', principal_id=self.worker.principal_id,
            scope_ids=[self.scope])
        status, _, headers = self.web('/auth/login', login=True, username='worker')
        self.assertEqual(status, 200)
        cookie = headers['Set-Cookie'].split(';')[0].split('=', 1)[1]
        args = {'instance_id': self.second['id'], 'start': 1000, 'end': 2000}
        url = '/api/observability?' + urlencode({'scope': self.scope, 'instance': args['instance_id'],
            'start': args['start'], 'end': args['end']})
        status, raw, _ = self.web(url, cookie=cookie)
        self.assertEqual(status, 200)
        http_status, payload = self.mcp_http('tools/call', arguments=args, token=self.second_token)
        self.assertEqual(http_status, 200)
        self.assertFalse(payload['result']['isError'])
        value = json.loads(payload['result']['content'][0]['text'])
        self.assertEqual(value, json.loads(raw))
        self.assertEqual(value['summary']['l1_files'], 1)
        self.assertNotIn(self.first['id'], str(value))

    def test_cross_instance_and_scope_are_denied_without_data(self):
        self.assertEqual(self.mcp(instance_id=self.second['id'])['content'][0]['text'], 'ACCESS_DENIED')
        self.assertEqual(self.mcp(scope_id=self.private)['content'][0]['text'], 'NOT_FOUND')
        self.assertEqual(self.mcp(start=2000,end=1000)['content'][0]['text'], 'INPUT_INVALID')
        self.assertEqual(self.mcp(start=True)['content'][0]['text'], 'INPUT_INVALID')
        self.assertEqual(self.mcp_http('tools/list')[0], 401)
        http_status, catalog = self.mcp_http('tools/list', token=self.token)
        self.assertEqual(http_status, 200)
        names = {tool['name'] for tool in catalog['result']['tools']}
        cursor = catalog['result'].get('nextCursor')
        while cursor:
            packet = {'jsonrpc':'2.0','id':1,'method':'tools/list','params':{'cursor':cursor}}
            conn = http.client.HTTPConnection('127.0.0.1', self.mcp_server.server_port, timeout=10)
            conn.request('POST','/mcp',json.dumps(packet),{'Authorization':'Bearer '+self.token,
                'Content-Type':'application/json','Accept':'application/json, text/event-stream',
                'MCP-Protocol-Version':'2025-11-25'})
            response = conn.getresponse()
            self.assertEqual(response.status, 200)
            page = json.loads(response.read())['result']
            conn.close()
            names.update(tool['name'] for tool in page['tools'])
            cursor = page.get('nextCursor')
        self.assertIn('observability_snapshot', names)
        self.assertNotIn('memory_cache_write', names)
        status, denied = self.mcp_http('tools/call', arguments={'instance_id':self.second['id']}, token=self.token)
        self.assertEqual(status, 200)
        self.assertEqual(denied['result']['content'][0]['text'], 'ACCESS_DENIED')
        status, denied = self.mcp_http('tools/call', arguments={'scope_id':self.private}, token=self.token)
        self.assertEqual(status, 200)
        self.assertEqual(denied['result']['content'][0]['text'], 'NOT_FOUND')
        status, _, headers = self.web('/auth/login', login=True)
        self.assertEqual(status, 200)
        cookie = headers['Set-Cookie'].split(';')[0].split('=',1)[1]
        self.assertEqual(self.web('/api/observability?'+urlencode({'scope':self.scope,
            'instance':self.second['id']}), cookie=cookie)[0], 403)
        self.store.set_grants(self.admin, self.agent.principal_id, self.scope, [])
        self.assertEqual(self.mcp()['content'][0]['text'], 'NOT_FOUND')
        self.assertEqual(self.web('/api/observability?scope='+self.scope, cookie=cookie)[0], 403)
