"""Plan, apply and roll back a legacy single-Hermes instance migration.

The migration only changes ownership metadata. Canonical memory and note bodies
remain in place; every changed row is recorded in a durable migration ledger.
"""
import json

from .core import digest, encode, fail, identifier, text
from .hermes_instances import HermesInstances
from .plugins import PluginRegistry


class HermesInstanceMigration:
    def __init__(self, store):
        self.store = store
        self.plugins = PluginRegistry(store)
        self.instances = HermesInstances(store)

    def _legacy(self, session, scope_id, *, profile_id, home, namespace, principal_id):
        profile_id = text(profile_id, 'profile_id', 100)
        home = text(home, 'home', 4096)
        namespace = text(namespace or profile_id, 'namespace', 200)
        principal_id = text(principal_id, 'principal_id', 200)
        plugin = self.plugins.get(session, scope_id, plugin_id='hermes')
        config = plugin['config']
        if config.get('profile_id') != profile_id or config.get('home') != home:
            fail('MIGRATION_PROFILE_MISMATCH', 'The legacy Hermes plugin does not match the migration input.')
        if self.store.db.execute('SELECT 1 FROM principals WHERE id=?', (principal_id,)).fetchone() is None:
            fail('HERMES_INSTANCE_PRINCIPAL', 'Use an existing principal identity.')
        existing = self.store.db.execute(
            "SELECT id,status FROM hermes_instances WHERE scope_id=? AND (profile_id=? OR namespace=?)",
            (scope_id, profile_id, namespace)).fetchall()
        if existing:
            fail('MIGRATION_INSTANCE_EXISTS', 'This profile or namespace already has a Hermes instance.')
        documents = [dict(row) for row in self.store.db.execute(
            """SELECT id,profile_id,relative_path,note_id,revision,source_id
               FROM plugin_documents
               WHERE scope_id=? AND profile_id=? AND (instance_id IS NULL OR instance_id='')
               ORDER BY id""", (scope_id, profile_id))]
        document_ids = [row['id'] for row in documents]
        attempts = []
        if document_ids:
            placeholders = ','.join('?' for _ in document_ids)
            attempts = [dict(row) for row in self.store.db.execute(
                f"SELECT id,document_id,document_revision FROM plugin_sync_attempts "
                f"WHERE scope_id=? AND instance_id IS NULL AND document_id IN ({placeholders}) ORDER BY id",
                [scope_id, *document_ids])]
        runtime = [dict(row) for row in self.store.db.execute(
            "SELECT plugin_id,key,value_json FROM plugin_runtime_state WHERE scope_id=? ORDER BY plugin_id,key",
            (scope_id,))]
        for row in runtime:
            row['revision'] = 1
        plan = {
            'schema': 'seraph.hermes-instance-migration/1',
            'scope_id': scope_id,
            'profile_id': profile_id,
            'home': home,
            'namespace': namespace,
            'principal_id': principal_id,
            'plugin_revision': plugin['revision'],
            'documents': documents,
            'attempts': attempts,
            'runtime': runtime,
        }
        return plan

    def preview(self, session, scope_id, *, profile_id, home, principal_id, namespace=None):
        with self.store.transaction(read_only=True):
            self.store._admin(session)
            plan = self._legacy(session, scope_id, profile_id=profile_id, home=home,
                                namespace=namespace, principal_id=principal_id)
            return {**plan, 'plan_digest': digest(plan), 'will_modify_files': False,
                    'canonical_memory_modified': False, 'remote_requests_made': False}

    def apply(self, session, scope_id, *, profile_id, home, principal_id,
              expected_plan_digest, reason, operation_id, namespace=None):
        reason = text(reason, 'reason', 1500)
        if not isinstance(expected_plan_digest, str) or len(expected_plan_digest) != 64:
            fail('INPUT_INVALID', 'Supply the reviewed migration plan digest.')
        payload = dict(profile_id=profile_id, home=home, principal_id=principal_id,
                       namespace=namespace, expected_plan_digest=expected_plan_digest,
                       reason=reason)

        def action():
            plan = self._legacy(session, scope_id, profile_id=profile_id, home=home,
                                namespace=namespace, principal_id=principal_id)
            if digest(plan) != expected_plan_digest:
                fail('MIGRATION_PLAN_STALE', 'Legacy rows or plugin configuration changed after preview.')
            now = self.store.clock()
            instance_id = identifier()
            namespace_value = plan['namespace']
            self.store.db.execute(
                'INSERT INTO hermes_instances VALUES (?,?,?,?,?,?,?,?,?,?)',
                (instance_id, scope_id, plan['profile_id'], plan['home'], plan['principal_id'],
                 namespace_value, 'active', 1, now, now))
            self.store.db.execute(
                '''INSERT INTO hermes_instance_revisions
                   (instance_id,revision,config_json,reason,principal_id,operation_id,created_at)
                   VALUES (?,?,?,?,?,?,?)''',
                (instance_id, 1, encode({
                    'profile_id': plan['profile_id'], 'home': plan['home'],
                    'namespace': namespace_value, 'soul_path': 'SOUL.md',
                    'skills_path': 'skills', 'tool_grants': [], 'model_config': {}
                }), reason, session.principal_id, operation_id, now))
            document_snapshot = [{'id': row['id'], 'revision': row['revision']}
                                 for row in plan['documents']]
            for row in document_snapshot:
                self.store.db.execute(
                    "UPDATE plugin_documents SET instance_id=? WHERE scope_id=? AND id=? AND (instance_id IS NULL OR instance_id='')",
                    (instance_id, scope_id, row['id']))
            attempt_ids = [row['id'] for row in plan['attempts']]
            # plugin_sync_attempts are immutable evidence rows. Their NULL instance_id
            # remains an explicit legacy marker; only new attempts are instance-bound.
            runtime_snapshot = []
            for row in plan['runtime']:
                self.store.db.execute(
                    '''INSERT INTO hermes_instance_runtime_state
                       (scope_id,instance_id,plugin_id,key,value_json,revision,updated_at)
                       VALUES (?,?,?,?,?,?,?)''',
                    (scope_id, instance_id, row['plugin_id'], row['key'], row['value_json'],
                     row['revision'], now))
                runtime_snapshot.append(row)
            migration_id = identifier()
            self.store.db.execute(
                '''INSERT INTO hermes_instance_migrations
                   (id,scope_id,profile_id,home,namespace,instance_id,plan_digest,state,
                    document_snapshot_json,attempt_ids_json,runtime_snapshot_json,
                    principal_id,operation_id,reason,created_at,rolled_back_at)
                   VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,NULL)''',
                (migration_id, scope_id, plan['profile_id'], plan['home'], namespace_value,
                 instance_id, expected_plan_digest, 'applied', encode(document_snapshot),
                 encode(attempt_ids), encode(runtime_snapshot), session.principal_id,
                 operation_id, reason, now))
            self.store._event(scope_id, 'hermes_instance_migration', migration_id, 1,
                              'hermes.instance_migration_applied', operation_id)
            return {'migration_id': migration_id, 'instance_id': instance_id,
                    'state': 'applied', 'documents': len(document_snapshot),
                    'attempts': len(attempt_ids), 'runtime_rows': len(runtime_snapshot),
                    'agent_files_modified': False, 'remote_requests_made': False}

        with self.store.transaction():
            self.store._admin(session)
            return self.store._command(session, scope_id, 'admin', operation_id,
                                       'hermes.instance_migration_apply', payload, action)

    def rollback(self, session, scope_id, *, migration_id, reason, operation_id):
        reason = text(reason, 'reason', 1500)
        migration_id = text(migration_id, 'migration_id', 128)
        payload = {'migration_id': migration_id, 'reason': reason}

        def action():
            row = self.store.db.execute(
                'SELECT * FROM hermes_instance_migrations WHERE scope_id=? AND id=?',
                (scope_id, migration_id)).fetchone()
            if row is None:
                fail('NOT_FOUND', 'The Hermes migration ledger entry is unavailable.')
            assert row is not None
            if row['state'] == 'rolled_back':
                return {'migration_id': migration_id, 'instance_id': row['instance_id'],
                        'state': 'rolled_back', 'idempotent': True}
            documents = json.loads(row['document_snapshot_json'])
            attempts = json.loads(row['attempt_ids_json'])
            runtime = json.loads(row['runtime_snapshot_json'])
            document_ids = [item['id'] for item in documents]
            for item in documents:
                current = self.store.db.execute(
                    'SELECT revision,instance_id FROM plugin_documents WHERE scope_id=? AND id=?',
                    (scope_id, item['id'])).fetchone()
                if current is None or current['revision'] != item['revision'] or current['instance_id'] != row['instance_id']:
                    fail('MIGRATION_ROLLBACK_CONFLICT', 'A migrated document changed after the migration.')
                assert current is not None
            if document_ids:
                placeholders = ','.join('?' for _ in document_ids)
                extra = self.store.db.execute(
                    f"SELECT 1 FROM plugin_sync_attempts WHERE scope_id=? AND instance_id=? "
                    f"AND id NOT IN ({','.join('?' for _ in attempts) or "'__none__'"}) "
                    f"AND document_id IN ({placeholders}) LIMIT 1",
                    [scope_id, row['instance_id'], *attempts, *document_ids]).fetchone()
                if extra:
                    fail('MIGRATION_ROLLBACK_CONFLICT', 'A migrated document has a newer sync attempt.')
            for item in runtime:
                current = self.store.db.execute(
                    '''SELECT value_json,revision FROM hermes_instance_runtime_state
                       WHERE scope_id=? AND instance_id=? AND plugin_id=? AND key=?''',
                    (scope_id, row['instance_id'], item['plugin_id'], item['key'])).fetchone()
                if current is None or current['value_json'] != item['value_json'] or current['revision'] != item['revision']:
                    fail('MIGRATION_ROLLBACK_CONFLICT', 'Instance runtime state changed after the migration.')
                assert current is not None
            for item in runtime:
                self.store.db.execute(
                    '''DELETE FROM hermes_instance_runtime_state
                       WHERE scope_id=? AND instance_id=? AND plugin_id=? AND key=?''',
                    (scope_id, row['instance_id'], item['plugin_id'], item['key']))
            for item in documents:
                self.store.db.execute(
                    "UPDATE plugin_documents SET instance_id=NULL WHERE scope_id=? AND id=?",
                    (scope_id, item['id']))
            self.store.db.execute(
                "UPDATE hermes_instances SET status='revoked',revision=revision+1,updated_at=? WHERE scope_id=? AND id=?",
                (self.store.clock(), scope_id, row['instance_id']))
            now = self.store.clock()
            self.store.db.execute(
                "UPDATE hermes_instance_migrations SET state='rolled_back',rolled_back_at=?,reason=? WHERE scope_id=? AND id=?",
                (now, reason, scope_id, migration_id))
            self.store._event(scope_id, 'hermes_instance_migration', migration_id, 2,
                              'hermes.instance_migration_rolled_back', operation_id)
            return {'migration_id': migration_id, 'instance_id': row['instance_id'],
                    'state': 'rolled_back', 'documents': len(documents),
                    'attempts': len(attempts), 'runtime_rows': len(runtime),
                    'agent_files_modified': False, 'remote_requests_made': False}

        with self.store.transaction():
            self.store._admin(session)
            return self.store._command(session, scope_id, 'admin', operation_id,
                                       'hermes.instance_migration_rollback', payload, action)
