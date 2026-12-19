"""Instance-scoped Hermes registration and fenced runtime state."""
import json
from .core import fail, text, revision, identifier, encode
from .privacy import credential_like, credential_like_json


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
                self.store.db.execute(
                    '''INSERT INTO hermes_instance_revisions
                       (instance_id,revision,config_json,reason,principal_id,operation_id,created_at)
                       VALUES (?,?,?,?,?,?,?)''',
                    (instance_id, 1, encode({
                        'profile_id': profile_id, 'home': home, 'namespace': namespace,
                        'soul_path': 'SOUL.md', 'skills_path': 'skills',
                        'tool_grants': [], 'model_config': {}
                    }), reason, session.principal_id, operation_id, now))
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

    def config_get(self, session, scope_id, *, instance_id):
        with self.store.transaction():
            instance = self._row(session, scope_id, text(instance_id, 'instance_id', 128))
            row = self.store.db.execute(
                'SELECT config_json FROM hermes_instance_revisions WHERE instance_id=? AND revision=?',
                (instance_id, instance['revision'])).fetchone()
            if row is None:
                fail('HERMES_INSTANCE_CONFIG_MISSING', 'Instance configuration history is incomplete.')
            return {'instance_id': instance_id, 'revision': instance['revision'],
                    'config': json.loads(row['config_json'])}

    def runtime_config(self, session, scope_id, *, instance_id):
        """Resolve the complete local runtime binding for one active worker."""
        with self.store.transaction():
            instance = self.active_for_worker(session, scope_id, instance_id=text(instance_id, 'instance_id', 128))
            row = self.store.db.execute(
                'SELECT config_json FROM hermes_instance_revisions WHERE instance_id=? AND revision=?',
                (instance_id, instance['revision'])).fetchone()
            if row is None:
                fail('HERMES_INSTANCE_CONFIG_MISSING', 'Instance configuration history is incomplete.')
            config = json.loads(row['config_json'])
            if config.get('profile_id') != instance['profile_id'] or config.get('home') != instance['home']:
                fail('HERMES_INSTANCE_CONFIG_STALE', 'Instance registration and local configuration disagree.')
            if credential_like_json(config, row['config_json']):
                fail('CREDENTIAL_CONTENT', 'Instance configuration contains credential-like content.')
            return {'instance_id': instance_id, 'revision': instance['revision'], **config}

    def load_local_files(self, session, scope_id, *, instance_id, files):
        """Read one instance's real SOUL and skill files through its fenced home."""
        config = self.runtime_config(session, scope_id, instance_id=instance_id)
        soul_path = config['soul_path']
        with files.locked(soul_path):
            soul = files.read(soul_path)
        if credential_like(soul):
            fail('CREDENTIAL_CONTENT', 'SOUL.md contains credential-like content.')
        skill_paths = files.list_files(config['skills_path'], limit=256)
        skills = {}
        for path in skill_paths:
            with files.locked(path):
                content = files.read(path)
            if credential_like_json(content, content):
                fail('CREDENTIAL_CONTENT', 'A skill file contains credential-like content.')
            skills[path] = content
        return {'instance_id': instance_id, 'revision': config['revision'],
                'profile_id': config['profile_id'], 'home': config['home'],
                'soul': soul, 'skills': skills,
                'tool_grants': config['tool_grants'], 'model_config': config['model_config']}

    def config_update(self, session, scope_id, *, instance_id, expected_revision,
                      config, reason, operation_id):
        self.store._admin(session); revision(expected_revision)
        if not isinstance(config, dict):
            fail('INPUT_INVALID', 'Instance config must be an object.')
        allowed = {'soul_path', 'skills_path', 'tool_grants', 'model_config'}
        if set(config) - allowed:
            fail('INPUT_INVALID', 'Only instance-local soul, skills, tool grants and model config may change.')
        if any('key' in key.lower() or 'token' in key.lower() or 'pass' in key.lower()
               for key in config.get('model_config', {}) if isinstance(config.get('model_config'), dict)):
            fail('CREDENTIAL_CONTENT', 'Model config may contain credential references, not credential values.')
        for key in ('soul_path', 'skills_path'):
            if key in config:
                value = text(config[key], key, 512)
                if value.startswith('/') or value == '..' or value.startswith('../') or '/..' in value:
                    fail('INPUT_INVALID', 'Instance config paths must stay inside the Hermes home.')
                config[key] = value
        if 'tool_grants' in config:
            if not isinstance(config['tool_grants'], list) or len(config['tool_grants']) > 128:
                fail('INPUT_INVALID', 'tool_grants must be a bounded list.')
            config['tool_grants'] = [text(item, 'tool_grants', 128) for item in config['tool_grants']]
        if 'model_config' in config and not isinstance(config['model_config'], dict):
            fail('INPUT_INVALID', 'model_config must be an object.')
        reason = text(reason, 'reason', 1500)
        with self.store.transaction():
            def apply():
                instance = self._row(session, scope_id, text(instance_id, 'instance_id', 128))
                if instance['revision'] != expected_revision:
                    fail('REVISION_CONFLICT', 'Hermes instance config changed; read it again.')
                current = self.config_get(session, scope_id, instance_id=instance_id)['config']
                merged = {**current, **config}
                now = self.store.clock(); next_revision = expected_revision + 1
                self.store.db.execute(
                    '''INSERT INTO hermes_instance_revisions
                       (instance_id,revision,config_json,reason,principal_id,operation_id,created_at)
                       VALUES (?,?,?,?,?,?,?)''',
                    (instance_id, next_revision, encode(merged), reason, session.principal_id, operation_id, now))
                self.store.db.execute(
                    'UPDATE hermes_instances SET revision=?,updated_at=? WHERE scope_id=? AND id=?',
                    (next_revision, now, scope_id, instance_id))
                self.store._event(scope_id, 'hermes_instance', instance_id, next_revision,
                                  'hermes.instance_config_updated', operation_id)
                return {'instance_id': instance_id, 'revision': next_revision, 'config': merged}
            return self.store._command(session, scope_id, 'admin', operation_id,
                                       'hermes.instance_config_update',
                                       {'instance_id': instance_id, 'expected_revision': expected_revision,
                                        'config': config, 'reason': reason}, apply)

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
                config_row = self.store.db.execute(
                    'SELECT config_json FROM hermes_instance_revisions WHERE instance_id=? AND revision=?',
                    (instance_id, expected_revision)).fetchone()
                if config_row is not None:
                    config = json.loads(config_row['config_json'])
                    config['home'] = new_home
                    self.store.db.execute(
                        '''INSERT INTO hermes_instance_revisions
                           (instance_id,revision,config_json,reason,principal_id,operation_id,created_at)
                           VALUES (?,?,?,?,?,?,?)''',
                        (instance_id, expected_revision + 1, encode(config), reason,
                         session.principal_id, operation_id, now))
                self.store._event(scope_id, 'hermes_instance', instance_id,
                                  expected_revision + 1, 'hermes.instance_updated', operation_id)
                return self.get(session, scope_id, instance_id=instance_id)
            return self.store._command(session, scope_id, 'admin', operation_id,
                                       'hermes.instance_update',
                                       {'instance_id': instance_id, 'expected_revision': expected_revision,
                                        'status': status, 'home': home, 'reason': reason}, apply)

    def state_get(self, session, scope_id, *, instance_id, plugin_id, key, default=None):
        with self.store.transaction():
            self.active_for_worker(session, scope_id, instance_id=instance_id)
            row = self.store.db.execute(
                'SELECT value_json FROM hermes_instance_runtime_state WHERE scope_id=? AND instance_id=? AND plugin_id=? AND key=?',
                (scope_id, instance_id, plugin_id, key)).fetchone()
            return default if row is None else json.loads(row[0])

    def state_put(self, session, scope_id, *, instance_id, plugin_id, key, value,
                  expected_revision=None):
        with self.store.transaction():
            self.active_for_worker(session, scope_id, instance_id=instance_id)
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
