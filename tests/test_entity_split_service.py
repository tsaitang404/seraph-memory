"""Public preview discovery and authenticated HTTP/MCP paths remain read-only."""
import hashlib
import http.client
import json
import secrets
import threading
import unittest
from seraph_platform import PlatformError
from seraph_platform.service import ToolService, Credential, local_server
import test_entity_split_preview as fixtures


class SplitServiceTests(unittest.TestCase):
    def setUp(self):
        self.h = h = fixtures.SplitPreviewTests()
        h.setUp()
        self.addCleanup(h.doCleanups)
        self.f = h.f
        self.service = ToolService(self.f.store, [])

    def args(self, **kw):
        value = dict(scope_id=self.f.scope, source_entity_id=self.h.ids[0], expected_source_revision=1,
                     targets=[dict(entity_id=self.h.ids[1], expected_revision=1)])
        value.update(kw)
        return value

    def credential(self, rights=frozenset({'read', 'admin'}), **kw):
        value = dict(digest='0'*64, principal_id=self.f.admin.principal_id, scope_ids=frozenset({self.f.scope}),
                     expires_at=self.f.store.clock()+60, permissions=rights)
        value.update(kw)
        return Credential(**value)

    def test_nested_schema_and_readonly_description_are_discoverable(self):
        catalog = {d['name']: d for d in self.service.descriptors()}
        item = catalog['entity_split_preview']
        schema = item['inputSchema']
        self.assertIn('Eligibility covers only', item['description'])
        self.assertEqual(schema['properties']['expected_source_revision']['type'], 'integer')
        self.assertIn('targets', schema['required'])
        self.assertNotIn('routes', schema['required'])
        for field in ('targets', 'routes', 'support_reviews'):
            nested = schema['properties'][field]['items']
            self.assertFalse(nested['additionalProperties'])
            if field == 'routes':
                self.assertEqual(set(nested['required']), {'assertion_id','expected_revision','field','target_entity_id'})
                self.assertEqual(set(nested['properties']), set(nested['required']) | {'reinterpret_fixed'})
                self.assertEqual(nested['properties']['reinterpret_fixed']['type'], 'boolean')
                self.assertIs(nested['properties']['reinterpret_fixed']['const'], True)
            else:
                self.assertEqual(set(nested['required']), set(nested['properties']))
        self.assertEqual(schema['properties']['routes']['maxItems'], 2000)
        self.assertIn('entity_split_apply', catalog)
        write = catalog['entity_split_apply']['inputSchema']
        for field in ('routes', 'support_reviews'):
            self.assertEqual(write['properties'][field]['type'], 'array')
            self.assertEqual(write['properties'][field]['minItems'], 1)
            self.assertIn(field, write['required'])
        self.assertEqual(write['properties']['confirm_split']['type'], 'boolean')
        self.assertNotIn('reinterpret_fixed', write['properties']['routes']['items']['required'])
        self.assertIs(write['properties']['routes']['items']['properties']['reinterpret_fixed']['const'], True)

    def test_service_read_admin_can_preview_without_write_or_accept(self):
        before = self.f.store.db.total_changes
        result = self.service.call(self.credential(), 'entity_split_preview', self.args(routes=self.h.routes()))
        self.assertEqual(result['schema'], 'seraph.entity-split-application-plan/1')
        self.assertFalse(result['execution_available'])
        self.assertEqual(before, self.f.store.db.total_changes)

    def test_admin_delegation_and_live_database_role_are_both_required(self):
        for credential, code in ((self.credential(frozenset({'read'})), 'INSUFFICIENT_SCOPE'),
                                 (self.credential(principal_id=self.f.agent.principal_id), 'FORBIDDEN'),
                                 (self.credential(scope_ids=frozenset({'other-scope'})), 'NOT_FOUND')):
            with self.assertRaises(PlatformError) as error:
                self.service.call(credential, 'entity_split_preview', self.args())
            self.assertEqual(error.exception.code, code)

    def test_agent_capabilities_include_preview_without_granting_split(self):
        credential=self.credential();self.service.credentials=(credential,)
        result = self.service.call(credential, 'memory_capabilities', dict(scope_id=self.f.scope))
        self.assertIn('entity_split_preview', [x['name'] for x in result['groups']['identity']])
        self.assertFalse(result['tool_visibility_grants_permission'])

    def test_controlled_identity_and_malformed_nested_input_are_rejected(self):
        for args in (self.args(principal_id=self.f.admin.principal_id), self.args(targets='target'),
                     self.args(targets=[dict(entity_id=self.h.ids[1], expected_revision=True)])):
            with self.assertRaises(PlatformError) as error:
                self.service.call(self.credential(), 'entity_split_preview', args)
            self.assertEqual(error.exception.code, 'INPUT_INVALID')

    def test_real_http_and_mcp_share_authenticated_readonly_implementation(self):
        token = secrets.token_urlsafe(32)
        credential = self.credential(digest=hashlib.sha256(token.encode()).hexdigest())
        server = local_server(ToolService(self.f.store, [credential]))
        thread = threading.Thread(target=server.serve_forever, kwargs={'poll_interval': .01}, daemon=True)
        thread.start()
        try:
            def request(path, body, *, authenticated=True):
                connection = http.client.HTTPConnection('127.0.0.1', server.server_port, timeout=10)
                try:
                    headers = {'Content-Type': 'application/json', 'Accept': 'application/json, text/event-stream'}
                    if authenticated:
                        headers['Authorization'] = 'Bearer '+token
                    connection.request('POST', path, body=json.dumps(body), headers=headers)
                    response = connection.getresponse()
                    value = json.loads(response.read())
                    self.assertEqual(response.getheader('Cache-Control'), 'no-store')
                    return response.status, value
                finally:
                    connection.close()
            before = self.f.store.db.total_changes
            status, value = request('/v1/tools/call', dict(name='entity_split_preview', arguments=self.args()))
            self.assertEqual(status, 200)
            self.assertFalse(value['result']['execution_available'])
            status, rpc = request('/mcp', dict(jsonrpc='2.0', id=1, method='tools/call',
                params=dict(name='entity_split_preview', arguments=self.args(routes=self.h.routes()))))
            self.assertEqual(status, 200)
            self.assertFalse(rpc['result']['isError'])
            plan = json.loads(rpc['result']['content'][0]['text'])
            self.assertTrue(plan['target_support_reviews']['review_templates'])
            self.assertNotIn('private original text', json.dumps(rpc))
            status, _ = request('/v1/tools/call', dict(name='entity_split_preview', arguments=self.args()), authenticated=False)
            self.assertEqual(status, 401)
            self.assertEqual(before, self.f.store.db.total_changes)
        finally:
            server.shutdown()
            server.server_close()
            thread.join(5)
            self.assertFalse(thread.is_alive())


if __name__ == '__main__':
    unittest.main()
