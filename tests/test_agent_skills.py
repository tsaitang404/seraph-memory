"""Project isolation, native tool receipts and document synchronization fixtures."""

from contextlib import closing
import hashlib
import json
from pathlib import Path
import secrets
import sqlite3
import tempfile
import threading
import unittest
from unittest.mock import patch

from seraph_platform import PlatformStore, PlatformError, Session
from seraph_platform.agent_skills import ROLES, attachments_for
from seraph_platform.config_sync import ConfigDocuments, DocumentSync, HermesFiles, note_decode
from seraph_platform.entity_merge_scope import scope_reference_contract
from seraph_platform.plugins import PluginRegistry
from seraph_platform.service import Credential, ToolService, load_credentials, local_server
from test_agent_memory import AgentMemoryTests as _MemoryHTTP
from test_config_sync import Remote, lock
from test_schema_fixture import assert_current_schema, without_agent_skill_schema

# Share the wire client methods without importing its test cases into discovery.
_STOP, _REQUEST, _NATIVE, _MCP = _MemoryHTTP.stop, _MemoryHTTP.request, _MemoryHTTP.native, _MemoryHTTP.mcp
del _MemoryHTTP


class AgentSkillTests(unittest.TestCase):
    name = 'fixture-skill'
    original = 'Synthetic skill version one.\n'
    revised = 'Synthetic skill version two.\n'
    files = [{'path': 'references/guide.md', 'content': 'Synthetic reference.\n'}]
    stop, request, native, mcp = _STOP, _REQUEST, _NATIVE, _MCP

    def setUp(self):
        scratch = tempfile.TemporaryDirectory()
        self.addCleanup(scratch.cleanup)
        self.root = Path(scratch.name)
        self.db = self.root / 'fixture.db'
        self.store = PlatformStore(self.db)
        self.addCleanup(lambda: self.store.close())
        self.owner = Session(self.store.bootstrap('fixture', 'owner')['principal_id'])
        self.scope = self.store.create_scope(self.owner, 'A')
        self.other = self.store.create_scope(self.owner, 'B')
        self.writer = self.store.provision_principal(self.owner, 'writer')
        self.reader = self.store.provision_principal(self.owner, 'reader')
        for target in (self.scope, self.other):
            self.store.set_grants(self.owner, self.writer, target, ['read', 'write', 'accept'])
            self.store.set_grants(self.owner, self.reader, target, ['read'])
        self.home = self.root / 'hermes'
        self.home.mkdir(mode=0o700)
        relative = 'skills/fixtures/' + self.name + '/SKILL.md'
        self.file = self.home / relative
        self.file.parent.mkdir(parents=True)
        self.file.write_text(self.original)
        registry = PluginRegistry(self.store)
        for plugin, grants, config in (
            ('hermes', ['files.read', 'files.write'], {'home': str(self.home), 'profile_id': 'fixture'}),
            ('trilium', ['notes.read', 'notes.write'], {'instance_id': 'fixture',
                'endpoint': 'http://127.0.0.1:9/custom/seraph-memory', 'credential_ref': 'secret://trilium/fixture'}),
        ):
            registry.configure(self.owner, self.scope, plugin_id=plugin, enabled=True, grants=grants, config=config,
                               expected_revision=0, reason='fixture', operation_id='configure-' + plugin)
        self.docs = ConfigDocuments(self.store)
        self.remote = Remote()
        self.remote.content = self.original
        self.sync = DocumentSync(self.store, files=HermesFiles(self.home, lock=lock), remote=self.remote)
        self.document = self.docs.bind(self.owner, self.scope, profile_id='fixture', relative_path=relative,
            note_id='fixtureNote', local_content=self.original, remote_content=self.original, remote_blob_id='1',
            reason='fixture', operation_id='bind')['document_id']
        self.keys = {}
        credentials = []
        for label, principal, scope, rights, names in (
            ('owner', self.owner.principal_id, self.scope, {'read', 'write', 'accept', 'admin'}, ROLES),
            ('writer', self.writer, self.scope, {'read', 'write', 'accept', 'admin'}, ROLES),
            ('reader', self.reader, self.scope, {'read'}, {'get_skill', 'agent_skill_get', 'agent_skill_history',
                                                           'agent_skill_search', 'agent_skill_proposal_get'}),
            ('other', self.reader, self.other, {'read'}, {'get_skill', 'agent_skill_get'}),
            ('legacy', self.owner.principal_id, self.scope, None, None),
        ):
            key = self.keys[label] = secrets.token_urlsafe(32)
            credentials.append(Credential(hashlib.sha256(key.encode()).hexdigest(), principal,
                frozenset({scope}), self.store.clock() + 600, None if rights is None else frozenset(rights),
                agent_skill_tools=None if names is None else frozenset(names)))
        self.service = ToolService(self.store, credentials, gateway_routing_enabled=True)
        self.api = local_server(self.service)
        self.thread = threading.Thread(target=self.api.serve_forever, kwargs={'poll_interval': .01}, daemon=True)
        self.thread.start()
        self.addCleanup(self.stop)

    def call(self, client, verb, *, status=200, **args):
        code, body = self.native(client, 'agent_skill_' + verb, {'scope_id': self.scope, **args})
        self.assertEqual(code, status, (verb, body.get('error')))
        return body['result'] if status == 200 else body['error']

    def register(self, **args):
        return self.call('owner', 'register', **{'name': self.name, 'document_id': self.document,
            'expected_document_revision': 1, 'expected_source_revision': 1, 'attachments': self.files,
            'operation_id': 'register', **args})

    def propose(self, operation_id='proposal', **args):
        base = self.call('writer', 'proposal_base', name=self.name)
        return self.call('writer', 'propose', **{'name': self.name, 'expected_revision': base['revision'],
            'expected_document_revision': base['document_revision'], 'expected_source_revision': base['source_revision'],
            'content': self.revised, 'operation_id': operation_id, **args})

    def decide(self, proposal, operation_id='decision', **args):
        return self.call('owner', 'decide', **{'proposal_id': proposal['proposal_id'],
            'plan_digest': proposal['plan_digest'], 'decision': 'approve', 'operation_id': operation_id, **args})

    def magpie(self, label, arguments):
        status, response = self.mcp(label, 'tools/call', {'name': 'get_skill', 'arguments': arguments})
        self.assertEqual(status, 200)
        return response['result']

    def test_discovery_exact_paths_and_project_permissions(self):
        self.register()
        for label in ('reader', 'other'):
            code, listing = self.mcp(label, 'tools/list', {})
            self.assertEqual(code, 200)
            listed = {tool['name']: tool for tool in listing['result']['tools']}
            self.assertIn('get_skill', listed)
            self.assertNotIn('agent_skill_decide', listed)
            self.assertEqual(set(listed['get_skill']['inputSchema']['properties']), {'name', 'file'})
        for request, content in (({'name': self.name}, self.original),
                                 ({'name': self.name, 'file': self.files[0]['path']}, self.files[0]['content'])):
            result = self.magpie('reader', request)
            self.assertEqual(result['content'], [{'type': 'text', 'text': content}])
            self.assertFalse(result['isError'])
            self.assertTrue(self.magpie('other', request)['isError'])
        self.assertTrue(self.magpie('reader', {'name': self.name, 'scope_id': self.other})['isError'])
        self.assertTrue(self.magpie('reader', {'name': self.name, 'file': '../SKILL.md'})['isError'])
        self.assertTrue(self.magpie('reader', {'name': self.name, 'file': 'References/guide.md'})['isError'])
        self.assertEqual(json.loads(self.magpie('reader', {})['content'][0]['text'])['items'][0]['name'], self.name)
        self.assertEqual(self.call('reader', 'search', query='TURE-SKI')['items'][0]['name'], self.name)
        self.assertEqual(self.call('legacy', 'get', name=self.name, status=403), 'FORBIDDEN')
        self.assertEqual(self.native('reader', 'plugin_document_get', {'scope_id': self.scope,
            'document_id': self.document})[0], 403)
        self.store.set_grants(self.owner, self.reader, self.scope, [])
        self.assertTrue(self.magpie('reader', {'name': self.name})['isError'])

    def test_proposal_approval_rollback_and_native_delivery(self):
        release = self.register()
        self.assertEqual(self.register(), release)
        base = self.call('owner', 'proposal_base', name=self.name)
        own_draft = self.call('owner', 'propose', name=self.name, expected_revision=base['revision'],
            expected_document_revision=base['document_revision'], expected_source_revision=base['source_revision'],
            content=self.revised, operation_id='owner-proposal')
        self.assertEqual(self.decide(own_draft, 'self-admin-approval', status=403), 'FORBIDDEN')
        draft = self.propose()
        self.assertEqual(self.propose(), draft)
        self.assertEqual(self.call('reader', 'get', name=self.name)['content'], self.original)
        self.assertEqual(self.call('reader', 'proposal_get', proposal_id=draft['proposal_id'], status=400), 'INSUFFICIENT_SCOPE')
        self.assertEqual(self.call('writer', 'proposals', name=self.name)['items'][0]['state'], 'pending')
        pending = self.call('owner', 'proposals', name=self.name, review_all=True)['items']
        self.assertEqual({item['proposal_id']: item['state'] for item in pending},
                         {draft['proposal_id']: 'pending', own_draft['proposal_id']: 'pending'})
        self.assertEqual(self.call('writer', 'decide', proposal_id=draft['proposal_id'], plan_digest=draft['plan_digest'],
                                   decision='approve', operation_id='self', status=403), 'FORBIDDEN')
        self.assertEqual(self.decide(draft, plan_digest='a' * 64, status=400), 'REVISION_CONFLICT')
        review = self.call('owner', 'proposal_get', proposal_id=draft['proposal_id'])
        self.assertEqual((review['plan_digest'], review['content']), (draft['plan_digest'], self.revised))
        version = self.decide(draft)
        self.assertEqual(self.decide(draft), version)
        self.assertEqual(version['revision'], 2)
        self.assertEqual(self.remote.writes, 0)
        self.assertEqual(self.file.read_text(), self.original)
        self.sync.enqueue(self.owner, self.scope, document_id=self.document)
        self.assertEqual(self.sync.process_one(self.owner, self.scope)['state'], 'succeeded')
        self.assertEqual(note_decode(self.remote.content), self.revised)
        self.assertEqual(self.file.read_text(), self.revised)
        self.assertEqual(self.call('reader', 'get', name=self.name)['attachments'], [self.files[0]['path']])
        rollback = self.propose('rollback', target_revision=1, content=None)
        self.assertEqual(self.decide(rollback, 'rollback-approved')['revision'], 3)
        self.assertEqual(self.call('reader', 'get', name=self.name)['content'], self.original)
        first = self.call('reader', 'history', name=self.name, limit=2)
        self.assertEqual([r['revision'] for r in first['items']], [3, 2])
        self.assertEqual(self.call('reader', 'history', name=self.name, before_revision=first['next_after'])['items'][0]['revision'], 1)
        self.assertEqual(self.store.db.execute('SELECT count(*) FROM plugin_documents').fetchone()[0], 1)
        self.assertEqual(self.store.db.execute('SELECT count(*) FROM plugin_sync_attempts').fetchone()[0], 1)

    def test_stale_conflict_and_failed_output_never_publish(self):
        self.register()
        stale = self.propose()
        self.docs.write(self.owner, self.scope, document_id=self.document, content='Concurrent platform version.',
                        expected_revision=1, reason='fixture', operation_id='platform-edit')
        self.assertEqual(self.decide(stale, status=400), 'REVISION_CONFLICT')
        latest = self.propose('after-change')
        self.sync.enqueue(self.owner, self.scope, document_id=self.document)
        self.assertEqual(self.decide(latest, status=400), 'PLUGIN_DELIVERY_ACTIVE')
        self.assertEqual(self.sync.process_one(self.owner, self.scope)['state'], 'succeeded')
        latest = self.propose('new-proposal')
        with patch('seraph_platform.tool_outputs.validate_write_receipt', side_effect=PlatformError('FIXTURE', 'rollback')):
            self.assertEqual(self.decide(latest, status=400), 'FIXTURE')
        self.assertEqual(self.docs.get(self.owner, self.scope, document_id=self.document)['source']['revision'], 2)
        self.assertEqual(self.call('reader', 'get', name=self.name)['revision'], 1)
        self.assertEqual(self.call('owner', 'proposal_get', proposal_id=latest['proposal_id'])['state'], 'pending')
        self.file.write_text('Concurrent local version.')
        self.remote.content = 'Concurrent remote version.'
        self.remote.version += 1
        self.assertEqual(self.sync.enqueue(self.owner, self.scope, document_id=self.document)['state'], 'conflict')
        self.assertEqual(self.decide(latest, status=400), 'DOCUMENT_CONFLICT')
        self.assertEqual(self.decide(latest, decision='reject')['state'], 'reject')
        self.assertEqual(self.call('reader', 'get', name=self.name)['revision'], 1)

    def test_attachment_bounds_and_feedback_deduplication(self):
        invalid = [[{'path': path, 'content': 'synthetic'}] for path in (
            '../test', '/absolute', 'a/../b', 'a//b', 'a\\b', 'c:stream', '.env', 'SKILL.md', 'skill.md/x', 'NUL.md',
        )]
        invalid.extend([
            [{'path': path, 'content': 'x'} for path in ('Refs/a', 'refs/b')],
            [{'path': path, 'content': 'x'} for path in ('refs', 'refs/b')],
            [{'path': path, 'content': 'x'} for path in ('test.md', 'Test.md')],
            [{'path': 'guide', 'content': '字' * 22000}],
            [{'path': str(i), 'content': 'x'} for i in range(33)],
            [{'path': 'guide', 'content': 'a\x00b'}],
            [{'path': 'guide', 'content': 'password' + '=fixture-example-unsafe'}],
        ])
        for files in invalid:
            with self.assertRaises(PlatformError):
                attachments_for(self.original, files)
        self.assertEqual(self.register()['revision'], 1)
        args = {'name': self.name, 'skill_revision': 1, 'kind': 'helpful', 'operation_id': 'feedback'}
        self.assertEqual(self.call('writer', 'feedback', **args), self.call('writer', 'feedback', **args))
        self.assertEqual(self.call('writer', 'feedback', **{**args, 'operation_id': 'new-feedback', 'kind': 'unsafe',
                                                           'status': 400}), 'REVISION_CONFLICT')
        self.assertEqual(self.call('reader', 'feedback', **{**args, 'status': 403}), 'FORBIDDEN')
        self.assertEqual(self.store.db.execute('SELECT count(*) FROM agent_skill_feedback').fetchone()[0], 1)
        self.assertEqual(self.store.db.execute("SELECT count(*) FROM outbox WHERE event_type='agent_skill.feedback'").fetchone()[0], 1)
        with self.store.transaction(read_only=True):
            contract = scope_reference_contract(self.store, self.scope)
        self.assertFalse(any(table.startswith('agent_skill') for table in contract['unreviewed_tables']))

    def test_host_configuration_requires_explicit_bounded_skill_authority(self):
        path = self.root / 'fixture-credentials.json'
        path.touch(mode=0o600)
        record = dict(sha256=hashlib.sha256(self.keys['reader'].encode()).hexdigest(),
            principal_id=self.reader, scope_ids=[self.scope], expires_at=self.store.clock() + 600,
            permissions=['read'], agent_skill_tools=['get_skill'])
        path.write_text(json.dumps({'credentials': [record]}))
        credential, = load_credentials(path)
        self.assertTrue(credential.admits_native_tool('get_skill'))
        self.assertFalse(credential.admits_native_tool('plugin_document_get'))
        for overrides in ({'scope_ids': [self.scope, self.other]}, {'agent_skill_tools': ['plugin_document_get']},
                          {'agent_skill_tools': []}, {'agent_skill_tools': ['get_skill', 'get_skill']},
                          {'agent_memory_channel': 'magpie'}, {'permissions': ['read', 'work']}):
            path.write_text(json.dumps({'credentials': [{**record, **overrides}]}))
            with self.assertRaises(ValueError):
                load_credentials(path)

    def test_operational_deliveries_and_outcomes_have_independent_counts(self):
        self.service.record_operational_observations = True
        self.register()
        for args in ({}, {'name':self.name}, {'name':self.name,'file':'references/guide.md'}):
            status, body = self.mcp('reader', 'tools/call', {'name':'get_skill', 'arguments':args})
            self.assertEqual(status, 200)
            self.assertFalse(body['result']['isError'])
        _, missing = self.mcp('reader', 'tools/call', {'name':'get_skill',
            'arguments':{'name':self.name,'file':'references/missing.md'}})
        self.assertTrue(missing['result']['isError'])
        op = '00000000-0000-0000-0000-000000000123'
        args = {'name':self.name,'skill_revision':1,'outcome':'failed','operation_id':op}
        report = self.call('writer', 'outcome_record', **args)
        self.assertEqual(self.call('writer', 'outcome_record', **args), report)
        self.assertEqual(self.call('writer', 'outcome_record', **{**args,'outcome':'succeeded','status':400}),
                         'OPERATION_REUSED')
        self.assertEqual(self.call('writer', 'outcome_record', **{**args,'outcome':'command body','status':400}),
                         'INPUT_INVALID')
        self.assertEqual(self.call('reader', 'outcome_record', **{**args,'status':403}), 'FORBIDDEN')
        self.propose()
        from seraph_platform.observability import snapshot
        overall = snapshot(self.store, self.owner, self.scope)['operations']
        self.assertEqual(overall['skills']['deliveries'], {'instructions':1,'attachments':1})
        self.assertEqual(overall['skills']['reported_outcomes'], {'succeeded':0,'failed':1,'unknown':0})
        self.assertEqual(overall['contributions']['skill_releases'], 1)
        self.assertEqual(overall['contributions']['skill_proposals'], 1)
        own = snapshot(self.store, Session(self.reader), self.scope)['operations']
        self.assertEqual(own['native_mcp']['error_rate']['numerator'], 1)
        self.assertIsNone(own['skills']['reported_outcomes'])
        self.assertEqual(own['contributions']['skill_proposals'], 0)
        self.assertIsNone(snapshot(self.store, Session(self.reader), self.other)['operations']['native_mcp'])
        for marker in (self.original, self.files[0]['path'], self.files[0]['content'], op, 'command body'):
            self.assertNotIn(marker, json.dumps(overall))

    def test_operational_schema_upgrade_preserves_registered_skill_and_is_atomic(self):
        from test_schema_fixture import without_operations_schema
        self.register()
        clone = self.root / 'operations-upgrade.db'
        with closing(sqlite3.connect(clone)) as db, db:
            with self.store._lock:
                self.store.db.backup(db)
            without_operations_schema(db)
            db.execute("UPDATE platform_meta SET value='104' WHERE key='schema_version'")
            before = list(db.iterdump())
        original = Path.read_text

        def interrupted(path, *args, **kwargs):
            sql = original(path, *args, **kwargs)
            return sql + '\nCREATE TABLE interrupted(' if path.name == 'migration_v105.sql' else sql

        with patch.object(Path, 'read_text', interrupted), self.assertRaises(PlatformError):
            PlatformStore(clone)
        with closing(sqlite3.connect(clone)) as db:
            self.assertEqual(list(db.iterdump()), before)
        for _ in range(2):
            with closing(PlatformStore(clone)) as upgraded:
                assert_current_schema(self, upgraded)
                self.assertEqual(upgraded.db.execute('SELECT name FROM agent_skill_versions').fetchone()[0], self.name)
                self.assertEqual(upgraded.db.execute('SELECT count(*) FROM operations_mcp_events').fetchone()[0], 0)
                self.assertEqual(upgraded.db.execute('PRAGMA foreign_key_check').fetchall(), [])
                self.assertEqual(upgraded.db.execute('PRAGMA integrity_check').fetchone()[0], 'ok')

    def test_migrate_populated_v103_without_registering_existing_binding(self):
        clone = self.root / 'migration.db'
        with closing(sqlite3.connect(clone)) as db, db:
            with self.store._lock:
                self.store.db.backup(db)
            without_agent_skill_schema(db)
            db.execute("UPDATE platform_meta SET value='103' WHERE key='schema_version'")
        with closing(PlatformStore(clone)) as upgraded:
            assert_current_schema(self, upgraded)
            self.assertEqual(upgraded.db.execute('SELECT id FROM plugin_documents').fetchone()[0], self.document)
            self.assertEqual(upgraded.db.execute('SELECT count(*) FROM agent_skills').fetchone()[0], 0)
            self.assertEqual(upgraded.db.execute('PRAGMA foreign_key_check').fetchall(), [])
            self.assertEqual(upgraded.db.execute('PRAGMA integrity_check').fetchone()[0], 'ok')
