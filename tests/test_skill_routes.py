import copy
import io
import json
import unittest
from contextlib import redirect_stderr, redirect_stdout
from unittest.mock import patch

from seraph_platform import HermesInstances, PlatformError
from seraph_platform.config_sync import HermesFiles, note_decode, note_encode
from seraph_platform.plugin_worker import NativePluginWorker, main

import test_config_sync as fixtures


class FixtureTransport:
    def __init__(self):
        self.notes = {'fixtureNote': ['1', 'Initial profile.'], 'skillNote': ['1', 'Initial skill.']}
        self.observations = []
        self.writes = []
        self.drop_write_response = False

    def send(self, endpoint, body, authorization, *, timeout, max_response):
        request = json.loads(body)
        action = request['action']
        if action == 'capabilities':
            result = dict(protocol='seraph.trilium-cas/1', write_enabled=True, atomic_observe=True,
                          concurrency='synchronous_transaction', replay='desired_state', operation_ledger=False)
        else:
            note = request['note_id']
            blob, content = self.notes[note]
            if action == 'observe':
                self.observations.append(note)
                result = dict(protocol='seraph.trilium-cas/1', note_id=note, blob_id=blob, content=content)
            else:
                if action != 'compare_replace' or (blob, content) != (
                        request['expected_blob_id'], request['expected_content']):
                    raise AssertionError('Unexpected operation or stale write')
                blob = str(int(blob) + 1)
                self.notes[note] = [blob, request['content']]
                self.writes.append(note)
                if self.drop_write_response:
                    self.drop_write_response = False
                    raise OSError('Fixture lost the write response')
                result = dict(note_id=note, blob_id=blob, state='updated')
        return json.dumps(result).encode()


class SkillRouteTests(unittest.TestCase):
    relative = 'skills/category/example/SKILL.md'

    def setUp(self):
        self.fx = fixtures.SyncTests()
        self.fx.setUp()
        self.addCleanup(self.fx.doCleanups)
        self.store, self.admin, self.scope = self.fx.store, self.fx.admin, self.fx.scope
        self.home = self.fx.home
        (self.home / 'skills').mkdir()
        self.original = self.home / self.relative
        self.root = self.fx.root / 'library-root'
        self.root.mkdir(mode=0o700)
        self.target = self.root / 'library' / 'skills' / 'example' / 'SKILL.md'
        self.target.parent.mkdir(parents=True)
        self.target.write_text('Initial skill.', encoding='utf-8')
        self.registry = self.root / 'library.json'
        origin = str(self.original.parent)
        self.registration = {'name': 'example', 'agents': ['hermes'],
                             'home': {'dir': origin, 'entries': [{'agent': 'hermes', 'path': origin}]}}
        self.save_registry([self.registration])
        self.manifest = self.fx.root / 'routes.json'
        self.manifest.touch(mode=0o600)
        self.binding = self.bind(self.relative, 'skillNote')
        self.config = dict(schema='seraph.magpie-skills/1', home=str(self.home), profile_id='fixture',
                           scope_id=self.scope, instance_id=None, root=str(self.root),
                           documents={self.relative: {'document_id': self.binding, 'note_id': 'skillNote'}})
        self.save_manifest(self.config)
        self.transport = FixtureTransport()
        self.locked_paths = []

    def bind(self, relative, note, *, instance_id=None):
        return self.fx.docs.bind(
            self.admin, self.scope, profile_id='fixture', relative_path=relative, note_id=note,
            local_content='Initial skill.', remote_content='Initial skill.', remote_blob_id='1',
            instance_id=instance_id, reason='Existing skill binding', operation_id='bind-' + note)['document_id']

    def save_manifest(self, value):
        self.manifest.write_text(json.dumps(value), encoding='utf-8')

    def save_registry(self, skills):
        self.registry.write_text(json.dumps(dict(skillRouter=True, skills=skills)), encoding='utf-8')

    def files_factory(self, home):
        def lock(path):
            self.locked_paths.append(path)
            return fixtures.lock(path)
        return HermesFiles(home, lock=lock)

    def worker(self, *, routes=True, instance_id=None):
        return NativePluginWorker(self.store, resolver=lambda _: 'synthetic-fixture-value',
                                  files_factory=self.files_factory, plugin_http_transport=self.transport,
                                  instance_id=instance_id, **({'skill_routes': self.manifest} if routes else {}))

    def document_result(self, outcome):
        return next(item for item in outcome['checked'] if item['document_id'] == self.binding)

    def test_cli_flag_and_default_launch(self):
        self.original.parent.mkdir(parents=True)
        self.original.write_text('Initial skill.', encoding='utf-8')
        args = ['--database', str(self.store.path), '--principal', self.admin.principal_id,
                '--scope', self.scope, '--once']
        secrets_file = self.fx.root / 'fixture-secrets.json'
        secrets_file.touch(mode=0o600)
        secrets_file.write_text(json.dumps({'secret://trilium/fixture': 'synthetic-fixture-value'}), encoding='utf-8')
        args += ['--trilium-secrets', str(secrets_file)]
        route_args = ['--skill-routes', str(self.manifest)]

        def run(flags):
            with patch.object(NativePluginWorker, '_hermes_files', side_effect=self.files_factory), \
                    patch('seraph_platform.plugin_network.BoundedHTTPTransport', return_value=self.transport), \
                    redirect_stdout(io.StringIO()) as stdout, redirect_stderr(io.StringIO()) as stderr:
                status = main(args + flags)
            self.assertEqual(status, 0, stderr.getvalue())
            self.assertEqual(stderr.getvalue(), '')
            return json.loads(stdout.getvalue())['documents']

        self.assertEqual(self.document_result(run([]))['state'], 'unchanged')
        self.assertNotIn(self.target, self.locked_paths)
        self.original.unlink()
        self.assertEqual(self.document_result(run(route_args))['state'], 'unchanged')
        self.assertIn(self.target, self.locked_paths)
        self.manifest.write_text('invalid-json-fixture', encoding='utf-8')
        self.assertEqual(run(route_args), {'error_code': 'PLUGIN_SKILL_ROUTE'})
        self.assertEqual(self.transport.writes, [])

    def test_opt_in_keeps_original_binding_and_is_idempotent_in_both_directions(self):
        worker = self.worker()
        self.target.write_text('Edited in the library.', encoding='utf-8')
        first = worker.documents(self.admin, self.scope)
        self.assertEqual(first['delivery'], 'succeeded')
        self.assertEqual(note_decode(self.transport.notes['skillNote'][1]), 'Edited in the library.')
        self.assertEqual(self.transport.writes, ['skillNote'])
        self.assertIn(self.target, self.locked_paths)
        self.assertIn(self.fx.file, self.locked_paths)
        self.assertNotIn(self.original, self.locked_paths)
        self.assertFalse(self.original.exists())
        self.transport.notes['skillNote'] = ['3', note_encode('Edited in Trilium.')]
        second = worker.documents(self.admin, self.scope)
        self.assertEqual(second['delivery'], 'succeeded')
        self.assertEqual(self.target.read_text(encoding='utf-8'), 'Edited in Trilium.')
        document = self.fx.docs.get(self.admin, self.scope, document_id=self.binding)
        self.assertEqual(document['relative_path'], self.relative)
        self.assertEqual(document['note_id'], 'skillNote')
        self.assertEqual(document['source']['content'], 'Edited in Trilium.')
        for _ in range(3):
            retry = self.worker().documents(self.admin, self.scope)
            self.assertEqual(self.document_result(retry)['state'], 'unchanged')
            self.assertEqual(retry['delivery'], 'idle')
        self.assertEqual(self.transport.writes, ['skillNote'])
        self.assertEqual(self.fx.docs.get(self.admin, self.scope, document_id=self.binding), document)
        for table in ('plugin_sync_attempts', 'plugin_sync_results'):
            self.assertEqual(self.store.db.execute(f'SELECT count(*) FROM {table}').fetchone()[0], 2)

    def test_lost_response_reconciles_without_repeating_remote_write(self):
        self.target.write_text('Library edit with uncertain delivery.', encoding='utf-8')
        self.transport.drop_write_response = True
        self.assertEqual(self.worker().documents(self.admin, self.scope)['delivery'], 'retry_wait')
        self.assertEqual(self.transport.writes, ['skillNote'])
        self.fx.now[0] += 100
        self.assertEqual(self.worker().documents(self.admin, self.scope)['delivery'], 'succeeded')
        self.assertEqual(self.transport.writes, ['skillNote'])
        self.assertEqual(self.store.db.execute('SELECT count(*) FROM plugin_sync_attempts').fetchone()[0], 1)
        self.assertEqual(self.store.db.execute('SELECT count(*) FROM plugin_sync_results').fetchone()[0], 1)

    def test_revoked_plugin_cannot_use_an_existing_route(self):
        worker = self.worker()
        self.assertEqual(self.document_result(worker.documents(self.admin, self.scope))['state'], 'unchanged')
        self.transport.observations.clear()
        plugin = self.fx.registry.get(self.admin, self.scope, plugin_id='hermes')
        self.fx.registry.configure(self.admin, self.scope, plugin_id='hermes', enabled=False,
                                   grants=plugin['grants'], config=plugin['config'], expected_revision=plugin['revision'],
                                   reason='Disable Hermes fixture', operation_id='disable-hermes')
        self.target.write_text('Changed after revocation.', encoding='utf-8')
        with self.assertRaises(PlatformError):
            worker.documents(self.admin, self.scope)
        self.assertEqual(self.transport.observations, [])
        self.assertEqual(self.transport.writes, [])

    def test_no_flag_uses_only_the_hermes_path(self):
        self.original.parent.mkdir(parents=True)
        self.original.write_text('Edited in Hermes.', encoding='utf-8')
        self.manifest.write_text('ignored', encoding='utf-8')
        self.assertEqual(self.worker(routes=False).documents(self.admin, self.scope)['delivery'], 'succeeded')
        self.assertEqual(note_decode(self.transport.notes['skillNote'][1]), 'Edited in Hermes.')
        self.assertEqual(self.target.read_text(encoding='utf-8'), 'Initial skill.')
        self.assertNotIn(self.target, self.locked_paths)

    def test_opt_in_preserves_unlisted_skill_paths(self):
        relative = 'skills/ordinary/SKILL.md'
        self.bind(relative, 'ordinaryNote')
        self.transport.notes['ordinaryNote'] = ['1', 'Initial skill.']
        ordinary = self.home / relative
        ordinary.parent.mkdir()
        ordinary.write_text('Edited at the original path.', encoding='utf-8')

        self.assertEqual(self.worker().documents(self.admin, self.scope)['delivery'], 'succeeded')
        self.assertEqual(self.transport.writes, ['ordinaryNote'])
        self.assertEqual(note_decode(self.transport.notes['ordinaryNote'][1]), 'Edited at the original path.')
        self.assertIn(ordinary, self.locked_paths)
        self.assertEqual(self.target.read_text(encoding='utf-8'), 'Initial skill.')

    def test_two_edits_preserve_local_remote_and_baseline(self):
        self.target.write_text('Library edit.', encoding='utf-8')
        self.transport.notes['skillNote'] = ['2', note_encode('Trilium edit.')]
        for _ in range(2):
            result = self.worker().documents(self.admin, self.scope)
            self.assertEqual(self.document_result(result)['state'], 'conflict')
            self.assertEqual(result['delivery'], 'idle')
        document = self.fx.docs.get(self.admin, self.scope, document_id=self.binding)
        self.assertEqual(document['revision'], 2)
        self.assertEqual(document['baseline']['local_content'], 'Library edit.')
        self.assertEqual(note_decode(document['baseline']['remote_content']), 'Trilium edit.')
        self.assertEqual(document['source']['content'], 'Initial skill.')
        self.assertEqual(self.transport.writes, [])

    def test_bad_manifest_shape_identity_and_permissions_block_documents(self):
        mismatches = {'schema': 'wrong', 'home': '/wrong', 'scope_id': 'wrong', 'profile_id': 'wrong',
                      'instance_id': 'wrong', 'root': str(self.home), 'documents': {}, 'extra': 'wrong'}
        for key, value in mismatches.items():
            with self.subTest(key=key):
                self.save_manifest({**self.config, key: value})
                self.assert_configuration_error()
        for key in ('document_id', 'note_id'):
            config = copy.deepcopy(self.config)
            config['documents'][self.relative][key] = 'wrong'
            self.save_manifest(config)
            self.assert_configuration_error()
        self.save_manifest({**self.config, 'documents': {'SOUL.md': {'document_id': self.fx.key, 'note_id': 'fixtureNote'}}})
        self.assert_configuration_error()
        self.manifest.write_text('{"schema":"one","schema":"two"}', encoding='utf-8')
        self.assert_configuration_error()
        self.save_manifest(self.config)
        self.manifest.chmod(0o644)
        self.assert_configuration_error()
        self.manifest.unlink()
        self.assert_configuration_error()

    def assert_configuration_error(self, *, instance_id=None):
        with self.assertRaises(PlatformError) as caught:
            self.worker(instance_id=instance_id).documents(self.admin, self.scope)
        self.assertEqual(caught.exception.code, 'PLUGIN_SKILL_ROUTE')
        self.assertEqual(self.transport.observations, [])
        self.assertEqual(self.transport.writes, [])

    def test_two_bound_paths_cannot_share_one_library_target(self):
        other = 'skills/other/example/SKILL.md'
        self.config['documents'][other] = {'document_id': self.bind(other, 'otherNote'), 'note_id': 'otherNote'}
        self.save_manifest(self.config)
        self.assert_configuration_error()

    def test_registry_is_rechecked_and_only_accepts_one_exact_hermes_origin(self):
        worker = self.worker()
        self.assertEqual(self.document_result(worker.documents(self.admin, self.scope))['state'], 'unchanged')
        for skills in ([], [self.registration] * 2, [{**self.registration, 'agents': ['hermes', 'other']}],
                       [{**self.registration, 'home': {'dir': str(self.root), 'entries': []}}]):
            with self.subTest(skills=skills):
                self.save_registry(skills)
                self.assert_route_error(worker)

    def assert_route_error(self, worker):
        self.transport.observations.clear()
        result = worker.documents(self.admin, self.scope)
        self.assertEqual(self.document_result(result)['error_code'], 'PLUGIN_SKILL_ROUTE')
        self.assertNotIn('skillNote', self.transport.observations)
        self.assertEqual(self.transport.writes, [])

    def test_original_collision_and_symlinks_are_rejected(self):
        worker = self.worker()
        self.original.parent.mkdir(parents=True)
        self.original.write_text('Local collision.', encoding='utf-8')
        self.assert_route_error(worker)
        self.assertEqual(self.original.read_text(encoding='utf-8'), 'Local collision.')
        self.original.unlink()
        self.original.symlink_to(self.target)
        self.assert_route_error(worker)
        self.original.unlink()
        self.target.unlink()
        self.assert_route_error(worker)
        self.target.symlink_to(self.fx.file)
        self.assert_route_error(worker)
        self.assertEqual(self.fx.file.read_text(encoding='utf-8'), 'Initial profile.')

    def test_instance_id_must_match_both_manifest_and_binding(self):
        instance = HermesInstances(self.store).register(
            self.admin, self.scope, profile_id='fixture', home=str(self.home),
            principal_id=self.admin.principal_id, operation_id='register-instance')['id']
        self.save_manifest({**self.config, 'instance_id': instance})
        self.assert_configuration_error(instance_id=instance)
        instance_path = 'skills/instance/example/SKILL.md'
        self.binding = self.bind(instance_path, 'instanceNote', instance_id=instance)
        self.transport.notes['instanceNote'] = ['1', 'Initial skill.']
        origin = str((self.home / instance_path).parent)
        self.registration['home'] = {'dir': origin, 'entries': [{'agent': 'hermes', 'path': origin}]}
        self.save_registry([self.registration])
        self.save_manifest({**self.config, 'instance_id': instance,
                            'documents': {instance_path: {'document_id': self.binding, 'note_id': 'instanceNote'}}})
        self.assert_configuration_error()
        self.target.write_text('Instance library edit.', encoding='utf-8')
        result = self.worker(instance_id=instance).documents(self.admin, self.scope)
        self.assertEqual(result['delivery'], 'succeeded')
        self.assertEqual(self.transport.writes, ['instanceNote'])
        self.assertNotIn('skillNote', self.transport.observations)
        self.assertNotIn('fixtureNote', self.transport.observations)
        self.assertEqual(note_decode(self.transport.notes['instanceNote'][1]), 'Instance library edit.')
