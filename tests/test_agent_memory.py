"""Isolated HTTP/MCP clients sharing native project policy and receipts."""

from contextlib import closing
from dataclasses import replace
import hashlib
import http.client
import json
from pathlib import Path
import secrets
import tempfile
import threading
import unittest
from unittest.mock import patch

from seraph_platform import PlatformStore, Session
from seraph_platform.service import Credential, ToolService, load_credentials, local_server


class AgentMemoryTests(unittest.TestCase):
    def setUp(self):
        scratch = tempfile.TemporaryDirectory()
        self.addCleanup(scratch.cleanup)
        self.store = PlatformStore(Path(scratch.name) / 'fixture.db')
        self.addCleanup(self.store.close)
        self.owner = Session(self.store.bootstrap('fixture', 'owner')['principal_id'])
        self.project = self.store.create_scope(self.owner, 'A')
        self.other = self.store.create_scope(self.owner, 'B')
        self.writer = self.store.provision_principal(self.owner, 'writer')
        self.reader = self.store.provision_principal(self.owner, 'reader')
        self.rights = ['read', 'write', 'accept']
        self.store.set_grants(self.owner, self.writer, self.project, self.rights)
        self.store.set_grants(self.owner, self.reader, self.other, self.rights)
        channels = [
            ('hermes', self.writer, self.project, 'hermes', self.rights),
            ('magpie', self.writer, self.project, 'magpie', self.rights),
            ('other', self.reader, self.other, 'magpie', ['read']),
            ('legacy', self.writer, self.project, None, None),
        ]
        self.keys = {}
        records = []
        for name, principal, scope, channel, rights in channels:
            key = self.keys[name] = secrets.token_urlsafe(24)
            record = {'sha256': hashlib.sha256(key.encode()).hexdigest(), 'principal_id': principal,
                      'scope_ids': [scope], 'expires_at': self.store.clock() + 600}
            if channel is not None:
                record.update(agent_memory_channel=channel, permissions=rights)
            records.append(record)
        config = Path(scratch.name) / 'credentials.json'
        config.touch(mode=0o600)
        config.write_text(json.dumps({'credentials': records}))
        self.service = ToolService(self.store, load_credentials(config), gateway_routing_enabled=True)
        self.api = local_server(self.service)
        self.thread = threading.Thread(target=self.api.serve_forever, kwargs={'poll_interval': .01}, daemon=True)
        self.thread.start()
        self.addCleanup(self.stop)

    def stop(self):
        self.api.shutdown()
        self.thread.join(timeout=5)
        self.api.server_close()

    def request(self, client, path, data):
        headers = {'Authorization': 'Bearer ' + self.keys[client], 'Content-Type': 'application/json',
                   'Accept': 'application/json, text/event-stream', 'MCP-Protocol-Version': '2025-11-25'}
        with closing(http.client.HTTPConnection('127.0.0.1', self.api.server_port, timeout=6)) as conn:
            conn.request('POST', path, json.dumps(data), headers)
            reply = conn.getresponse()
            return reply.status, json.loads(reply.read())

    def native(self, client, name, args):
        return self.request(client, '/v1/tools/call', {'name': name, 'arguments': args})

    def mcp(self, client, method, params):
        return self.request(client, '/mcp', {'jsonrpc': '2.0', 'id': 1, 'method': method, 'params': params})

    def call(self, client, verb, **args):
        scope = self.other if client == 'other' else self.project
        status, result = self.native(client, 'agent_memory_' + verb, {'scope_id': scope, **args})
        self.assertEqual(status, 200, result.get('error'))
        return result['result']

    def save(self):
        return self.call('hermes', 'save', content='synthetic project marker', operation_id='fixture-save')

    def accept(self, memory):
        return self.store.accept(self.owner, self.project, memory['assertion_id'],
                                 assertion_revision=memory['revision'], expected_assertion_revision=memory['revision'],
                                 expected_acceptance_revision=0, reason='fixture review', operation_id='fixture-accept')

    def test_operational_contributions_deduplicate_across_channels(self):
        saved = self.save()
        self.assertEqual(self.call('magpie', 'save', content='synthetic project marker',
                                   operation_id='fixture-save'), saved)
        from seraph_platform.observability import snapshot
        counts = snapshot(self.store, self.owner, self.project)['operations']['contributions']
        self.assertEqual((counts['memory_saved'], counts['memory_updated']), (1, 0))
        self.assertIsNone(snapshot(self.store, self.owner, self.other)['operations']
                          ['contributions']['memory_saved'])
        self.assertNotIn('synthetic project marker', json.dumps(counts))

    def test_native_and_mcp_discovery_and_identity(self):
        status, rpc = self.mcp('magpie', 'initialize', {'protocolVersion': '2025-11-25', 'capabilities': {},
                                                       'clientInfo': {'name': 'fixture', 'version': '1'}})
        self.assertEqual(status, 200)
        self.assertEqual(rpc['result']['protocolVersion'], '2025-11-25')
        _, catalog = self.mcp('magpie', 'tools/list', {})
        self.assertEqual({tool['name'] for tool in catalog['result']['tools']}, {
            'agent_memory_context', 'agent_memory_search', 'agent_memory_save', 'agent_memory_update',
            'agent_memory_forget_preview', 'agent_memory_forget',
        })
        _, listed = self.request('other', '/v1/tools/list', {})
        self.assertEqual({tool['name'] for tool in listed['result']['tools']}, {'agent_memory_context', 'agent_memory_search'})
        query = {'scope_id': self.project, 'query': 'marker'}
        for name, args in [('agent_memory_search', {**query, 'principal_id': self.writer}),
                           ('agent_memory_search', {**query, 'agent_memory_channel': 'hermes'}),
                           ('agent_memory_search', {**query, 'project': self.project})]:
            self.assertEqual(self.native('magpie', name, args)[0], 400)
        self.assertEqual(self.native('other', 'agent_memory_search', query), (404, {'error': 'NOT_FOUND'}))
        self.assertEqual(self.native('legacy', 'agent_memory_search', query), (403, {'error': 'FORBIDDEN'}))
        self.assertEqual(self.native('magpie', 'memory_search', query), (403, {'error': 'FORBIDDEN'}))
        _, routed = self.mcp('magpie', 'tools/call', {'name': 'gw_fixture', 'arguments': query})
        self.assertEqual(routed['error']['code'], -32602)
        _, result = self.mcp('magpie', 'tools/call', {'name': 'agent_memory_search', 'arguments': query})
        self.assertEqual(result['result']['structuredContent']['layer'], 'L3')

    def test_source_replay_and_live_grants_across_channels(self):
        memory = self.save()
        replay_args = {'scope_id': self.project, 'content': 'synthetic project marker', 'operation_id': 'fixture-save'}
        _, replay = self.mcp('magpie', 'tools/call', {'name': 'agent_memory_save', 'arguments': replay_args})
        self.assertEqual(replay['result']['structuredContent'], memory)
        args = {**replay_args, 'content': 'another fixture value'}
        self.assertEqual(self.native('magpie', 'agent_memory_save', args), (400, {'error': 'OPERATION_REUSED'}))
        self.assertEqual(self.call('magpie', 'search', query='marker')['total'], 0)
        self.assertEqual(self.call('magpie', 'search', query='marker', layer='L2')['total'], 1)
        self.assertEqual(self.call('other', 'search', query='marker', layer='L2')['total'], 0)
        source = self.store.get_source(self.owner, self.project, memory['source_id'], memory['source_revision'])
        self.assertEqual(source['content'], replay_args['content'])
        self.assertEqual(self.store.db.execute('SELECT count(*) FROM sources').fetchone()[0], 1)
        self.assertEqual(self.store.db.execute('SELECT count(*) FROM acceptances').fetchone()[0], 0)
        self.assertEqual(self.native('other', 'agent_memory_save', {**replay_args, 'scope_id': self.other})[1],
                         {'error': 'INSUFFICIENT_SCOPE'})
        self.store.set_grants(self.owner, self.writer, self.project, ['read'])
        for client in ('magpie', 'hermes'):
            self.assertEqual(self.native(client, 'agent_memory_save', replay_args), (404, {'error': 'NOT_FOUND'}))
        self.store.set_grants(self.owner, self.writer, self.project, [])
        for client in ('magpie', 'hermes'):
            self.assertEqual(self.native(client, 'agent_memory_context', {'scope_id': self.project, 'task': 'marker'}),
                             (404, {'error': 'NOT_FOUND'}))

    def test_update_conflict_forget_and_l3_recall(self):
        memory = self.save()
        self.accept(memory)
        key = memory['assertion_id']
        from seraph_platform.context_pins import ContextPins
        ContextPins(self.store).set(Session(self.writer), self.project, references=[{
            'assertion_id': key, 'assertion_revision': 1, 'acceptance_revision': 1,
        }], expected_revision=0, reason='fixture pin', operation_id='fixture-pin')
        for client in ('magpie', 'hermes'):
            self.assertEqual(self.call(client, 'search', query='marker')['total'], 1)
            self.assertTrue(self.call(client, 'context', task='fixture')['items'][0]['pinned'])
        before = self.call('magpie', 'forget_preview', assertion_id=key)
        revision_args = {'assertion_id': key, 'expected_assertion_revision': 1, 'expected_acceptance_revision': 1}
        update_args = {**revision_args, 'content': 'updated project marker', 'reason': 'fixture correction',
                       'operation_id': 'fixture-update'}
        self.assertEqual(self.call('magpie', 'update', **update_args)['revision'], 2)
        self.assertEqual(self.call('hermes', 'update', **update_args)['revision'], 2)
        self.assertEqual(self.native('hermes', 'agent_memory_update', {'scope_id': self.project, **update_args,
                         'operation_id': 'stale-update'})[1], {'error': 'REVISION_CONFLICT'})
        self.assertEqual(self.call('hermes', 'search', query='marker')['items'][0]['revision'], 1)
        stale = {'scope_id': self.project, **revision_args, 'plan_digest': before['plan_digest'],
                 'reason': 'fixture withdrawal', 'operation_id': 'fixture-forget'}
        self.assertEqual(self.native('hermes', 'agent_memory_forget', stale)[1], {'error': 'REVISION_CONFLICT'})
        current = self.call('hermes', 'forget_preview', assertion_id=key)
        forget = {k: v for k, v in stale.items() if k != 'scope_id'}
        forget.update(plan_digest=current['plan_digest'], expected_assertion_revision=2)
        result = self.call('hermes', 'forget', **forget)
        self.assertEqual(result, self.call('magpie', 'forget', **forget))
        self.assertEqual(result['acceptance']['status'], 'retracted')
        self.assertFalse(result['physical_deletion_performed'])
        for client in ('hermes', 'magpie'):
            for layer in ('L3', 'L2'):
                self.assertEqual(self.call(client, 'search', query='marker', layer=layer)['total'], 0)
            self.assertEqual(self.call(client, 'context', task='marker')['items'], [])
        self.assertEqual(self.store.get_assertion(self.owner, self.project, key, 1)['revision'], 1)
        audit = [row['event_type'] for row in self.store.events(self.owner, self.project)['items']
                 if row['event_type'].startswith('agent_memory.')]
        self.assertEqual(audit, ['agent_memory.save.hermes', 'agent_memory.update.magpie', 'agent_memory.forget.hermes'])

    def test_failed_output_rolls_back_source_assertion_and_audit(self):
        from seraph_platform.tool_outputs import OUTPUTS
        with patch.dict(OUTPUTS, {'agent_memory_save': OUTPUTS['agent_memory_forget']}):
            status, error = self.native('hermes', 'agent_memory_save', {
                'scope_id': self.project, 'content': 'fixture payload', 'operation_id': 'fixture-save',
            })
        self.assertEqual((status, error), (400, {'error': 'OUTPUT_CONTRACT_INVALID'}))
        for table in ('sources', 'assertions', 'operations', 'outbox'):
            self.assertEqual(self.store.db.execute(f'SELECT count(*) FROM {table}').fetchone()[0], 0)
        self.assertEqual(self.save()['revision'], 1)

    def test_dedicated_key_configuration_is_bounded(self):
        base = ('0' * 64, self.writer, frozenset({self.project}), self.store.clock() + 60)
        for rights in (None, frozenset({'write'}), frozenset({'read', 'admin'})):
            with self.assertRaises(ValueError):
                Credential(*base, permissions=rights, agent_memory_channel='magpie')
        with self.assertRaises(ValueError):
            Credential(*base, permissions=frozenset({'read'}), agent_memory_channel='caller-label')
        with self.assertRaises(ValueError):
            Credential(base[0], self.writer, frozenset({self.project, self.other}), base[-1],
                       permissions=frozenset({'read'}), agent_memory_channel='magpie')
        hermes, magpie = self.service.credentials[:2]
        with self.assertRaises(ValueError):
            ToolService(self.store, [hermes, replace(magpie, permissions=frozenset({'read'}))])
        with self.assertRaises(ValueError):
            ToolService(self.store, [hermes, replace(magpie, digest=hermes.digest)])

    def test_channel_credential_removal_and_project_positive_control(self):
        native = self.store.record_source(self.owner, self.other, system='fixture', external_id='other',
                                          content='other marker', operation_id='fixture-other-source')
        own = self.store.create_assertion(self.owner, self.other, body={'kind': 'fact', 'text': 'other marker'},
                                          source_id=native['source_id'], source_revision=1, operation_id='fixture-other-memory')
        self.store.accept(self.owner, self.other, own['assertion_id'], assertion_revision=1,
                          expected_assertion_revision=1, expected_acceptance_revision=0,
                          reason='fixture review', operation_id='fixture-other-accept')
        self.accept(self.save())
        ids = {client: self.call(client, 'search', query='marker')['items'][0]['assertion_id']
               for client in ('hermes', 'magpie', 'other')}
        self.assertEqual(ids['hermes'], ids['magpie'])
        self.assertEqual(ids['other'], own['assertion_id'])
        self.assertNotEqual(ids['hermes'], ids['other'])
        self.service.credentials = tuple(credential for credential in self.service.credentials
                                         if credential.agent_memory_channel != 'magpie'
                                         or credential.principal_id != self.writer)
        self.assertEqual(self.native('magpie', 'agent_memory_search', {'scope_id': self.project, 'query': 'marker'}),
                         (401, {'error': 'UNAUTHENTICATED'}))
        self.assertEqual(self.call('hermes', 'search', query='marker')['total'], 1)
        self.assertEqual(self.call('other', 'search', query='marker')['total'], 1)
