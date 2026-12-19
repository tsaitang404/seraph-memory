"""Instance-scoped Hermes registration and fenced runtime state."""
import json
from .core import fail, text, revision, identifier, encode


class HermesInstances:
    def __init__(self, store):
        self.store = store

    def _row(self, session, scope_id, instance_id):
        self.store._authorize(session, scope_id, 'read')
        row = self.store.db.execute(
            'SELECT * FROM hermes_instances WHERE scope_id=? AND id=?',
            (scope_id, instance_id)).fetchone()
        if row is None:
            fail('HERMES_INSTANCE_NOT_FOUND', 'The Hermes instance is not registered in this scope.')
        return row

    def register(self, session, scope_id, *, profile_id, home, principal_id,
                 namespace=None, reason='Register Hermes instance', operation_id):
        self.store._admin(session)
        profile_id = text(profile_id, 'profile_id', 100)
        home = text(home, 'home', 4096)
        principal_id = text(principal_id, 'principal_id', 200)
        namespace = text(namespace or profile_id, 'namespace', 200)
        reason = text(reason, 'reason', 1500)
        instance_id = identifier()
        payload = dict(profile_id=profile_id, home=home, principal_id=principal_id,
                       namespace=namespace, reason=reason)
        with self.store.transaction():
            def apply():
                if self.store.db.execute(
                    'SELECT 1 FROM principals WHERE id=?', (principal_id,)).fetchone() is None:
                    fail('HERMES_INSTANCE_PRINCIPAL', 'Use an existing principal identity.')
                now = self.store.clock()
                self.store.db.execute(
                    'INSERT INTO hermes_instances VALUES (?,?,?,?,?,?,?,?,?,?)',
                    (instance_id, scope_id, profile_id, home, principal_id, namespace,
                     'active', 1, now, now))
                self.store._event(scope_id, 'hermes_instance', instance_id,
                                  1, 'hermes.instance_registered', operation_id)
                return self.get(session, scope_id, instance_id=instance_id)
            return self.store._command(session, scope_id, 'admin', operation_id,
                                       'hermes.instance_register', payload, apply)

    def get(self, session, scope_id, *, instance_id):
        with self.store.transaction():
            row = self._row(session, scope_id, text(instance_id, 'instance_id', 128))
            return dict(row)

    def active_for_worker(self, session, scope_id, *, instance_id):
        with self.store.transaction():
            row = self._row(session, scope_id, text(instance_id, 'instance_id', 128))
            if row['status'] != 'active':
                fail('HERMES_INSTANCE_NOT_ACTIVE', 'The Hermes instance is not active.')
            if row['principal_id'] != session.principal_id:
                fail('HERMES_INSTANCE_PRINCIPAL', 'The caller is not the registered Hermes instance principal.')
            return dict(row)

    def list(self, session, scope_id, *, status=None):
        with self.store.transaction():
            self.store._authorize(session, scope_id, 'read')
            query = 'SELECT * FROM hermes_instances WHERE scope_id=?'
            args = [scope_id]
            if status is not None:
                status = text(status, 'status', 20)
                query += ' AND status=?'; args.append(status)
            query += ' ORDER BY id'
            return {'items': [dict(r) for r in self.store.db.execute(query, args)]}

    def update(self, session, scope_id, *, instance_id, expected_revision,
               status=None, home=None, reason, operation_id):
        self.store._admin(session); revision(expected_revision)
        reason = text(reason, 'reason', 1500)
        if status is not None and status not in ('active', 'paused', 'revoked'):
            fail('INPUT_INVALID', 'Use an allowed Hermes instance status.')
        with self.store.transaction():
            def apply():
                row = self._row(session, scope_id, instance_id)
                if row['revision'] != expected_revision:
                    fail('REVISION_CONFLICT', 'Hermes instance changed; read it again.')
                new_home = row['home'] if home is None else text(home, 'home', 4096)
                new_status = row['status'] if status is None else status
                now = self.store.clock()
                self.store.db.execute(
                    'UPDATE hermes_instances SET home=?,status=?,revision=?,updated_at=? WHERE scope_id=? AND id=?',
                    (new_home, new_status, expected_revision + 1, now, scope_id, instance_id))
                self.store._event(scope_id, 'hermes_instance', instance_id,
                                  expected_revision + 1, 'hermes.instance_updated', operation_id)
                return self.get(session, scope_id, instance_id=instance_id)
            return self.store._command(session, scope_id, 'admin', operation_id,
                                       'hermes.instance_update',
                                       {'instance_id': instance_id, 'expected_revision': expected_revision,
                                        'status': status, 'home': home, 'reason': reason}, apply)

    def state_get(self, session, scope_id, *, instance_id, plugin_id, key, default=None):
        with self.store.transaction():
            self._row(session, scope_id, instance_id)
            row = self.store.db.execute(
                'SELECT value_json FROM hermes_instance_runtime_state WHERE scope_id=? AND instance_id=? AND plugin_id=? AND key=?',
                (scope_id, instance_id, plugin_id, key)).fetchone()
            return default if row is None else json.loads(row[0])

    def state_put(self, session, scope_id, *, instance_id, plugin_id, key, value,
                  expected_revision=None):
        with self.store.transaction():
            self.store._authorize(session, scope_id, 'work')
            self._row(session, scope_id, instance_id)
            row = self.store.db.execute(
                'SELECT revision FROM hermes_instance_runtime_state WHERE scope_id=? AND instance_id=? AND plugin_id=? AND key=?',
                (scope_id, instance_id, plugin_id, key)).fetchone()
            current = 0 if row is None else row['revision']
            if expected_revision is not None and expected_revision != current:
                fail('REVISION_CONFLICT', 'Instance runtime state changed; retry from a fresh read.')
            next_revision = current + 1
            self.store.db.execute(
                '''INSERT INTO hermes_instance_runtime_state
                   VALUES (?,?,?,?,?,?,?)
                   ON CONFLICT(scope_id,instance_id,plugin_id,key) DO UPDATE SET
                   value_json=excluded.value_json,revision=excluded.revision,updated_at=excluded.updated_at''',
                (scope_id, instance_id, plugin_id, key, encode(value), next_revision, self.store.clock()))
            return {'instance_id': instance_id, 'plugin_id': plugin_id, 'key': key,
                    'revision': next_revision, 'value': value}
