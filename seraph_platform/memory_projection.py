"""Instance-scoped projection of canonical L1 memory into Hermes files."""
import hashlib
from .cache import MemoryCache
from .core import digest, fail, identifier, revision, text
from .hermes_instances import HermesInstances
from .client import ClientError
from .core import PlatformError


def _hash(content):
    return hashlib.sha256(content.encode('utf-8')).hexdigest()


def _path(value):
    value = text(value, 'relative_path', 240)
    if value != 'memories/MEMORY.md':
        fail('MEMORY_PROJECTION_PATH', 'Only the instance memories/MEMORY.md projection is supported.')
    return value


class HermesMemoryProjection:
    def __init__(self, store):
        self.store = store
        self.cache = MemoryCache(store)
        self.instances = HermesInstances(store)

    def get(self, session, scope_id, *, instance_id):
        with self.store.transaction():
            self.store._authorize(session, scope_id, 'read')
            row = self.store.db.execute(
                'SELECT * FROM hermes_memory_projections WHERE scope_id=? AND instance_id=?',
                (scope_id, instance_id)).fetchone()
            if row is None:
                fail('MEMORY_PROJECTION_NOT_FOUND', 'The Hermes instance has no memory projection.')
            return dict(row)

    def bind(self, session, scope_id, *, instance_id, cache_id, local_content,
             expected_cache_revision, relative_path='memories/MEMORY.md', reason,
             operation_id):
        relative_path = _path(relative_path)
        revision(expected_cache_revision)
        if not isinstance(local_content, str):
            fail('INPUT_INVALID', 'Projection content must be text.')
        payload = dict(instance_id=instance_id, cache_id=cache_id,
                       expected_cache_revision=expected_cache_revision,
                       relative_path=relative_path, local_hash=_hash(local_content),
                       reason=text(reason, 'reason', 1500))

        def apply():
            instance = self.instances.get(session, scope_id, instance_id=instance_id)
            if instance['status'] != 'active':
                fail('HERMES_INSTANCE_NOT_ACTIVE', 'The Hermes instance is not active.')
            cache = self.cache.get(session, scope_id, cache_id)
            if cache['current_revision'] != expected_cache_revision:
                fail('REVISION_CONFLICT', 'Canonical memory changed; read it again.')
            if cache['content'] != local_content:
                fail('MEMORY_PROJECTION_CONFLICT', 'The file and canonical memory differ during binding.')
            if self.store.db.execute(
                    'SELECT 1 FROM hermes_memory_projections WHERE scope_id=? AND instance_id=?',
                    (scope_id, instance_id)).fetchone():
                fail('MEMORY_PROJECTION_EXISTS', 'Reuse the existing memory projection binding.')
            key = identifier()
            now = self.store.clock()
            self.store.db.execute(
                '''INSERT INTO hermes_memory_projections
                   (id,scope_id,instance_id,cache_id,relative_path,cache_revision,file_hash,
                    state,failure_code,revision,updated_at)
                   VALUES (?,?,?,?,?,?,?,?,?,?,?)''',
                (key, scope_id, instance_id, cache_id, relative_path,
                 expected_cache_revision, _hash(local_content), 'bound', None, 1, now))
            self.store._event(scope_id, 'hermes_memory_projection', key, 1,
                              'hermes.memory_projection_bound', operation_id)
            return self.get(session, scope_id, instance_id=instance_id)

        return self.store._command(session, scope_id, 'admin', operation_id,
                                   'hermes.memory_projection_bind', payload, apply)

    def _state(self, row, *, cache_revision=None, file_hash=None, state=None,
               failure_code=None):
        next_revision = row['revision'] + 1
        self.store.db.execute(
            '''UPDATE hermes_memory_projections
               SET cache_revision=COALESCE(?,cache_revision),
                   file_hash=COALESCE(?,file_hash), state=COALESCE(?,state),
                   failure_code=?, revision=?, updated_at=?
               WHERE id=?''',
            (cache_revision, file_hash, state, failure_code, next_revision,
             self.store.clock(), row['id']))
        self.store._event(row['scope_id'], 'hermes_memory_projection', row['id'],
                          next_revision, 'hermes.memory_projection_updated',
                          'projection:' + digest([row['id'], next_revision]))
        return next_revision

    def project(self, session, scope_id, *, instance_id, files):
        with self.store.transaction():
            self.store._authorize(session, scope_id, 'work')
            instance = self.instances.active_for_worker(session, scope_id, instance_id=instance_id)
            if instance['status'] != 'active':
                fail('HERMES_INSTANCE_NOT_ACTIVE', 'The Hermes instance is not active.')
            row = self.store.db.execute(
                'SELECT * FROM hermes_memory_projections WHERE scope_id=? AND instance_id=?',
                (scope_id, instance_id)).fetchone()
            if row is None:
                return {'state': 'disabled', 'instance_id': instance_id}
            cache = self.cache.get(session, scope_id, row['cache_id'])
        try:
            with files.locked(row['relative_path']):
                local = files.read(row['relative_path'])
                local_hash = _hash(local)
                local_changed = local_hash != row['file_hash']
                remote_changed = cache['current_revision'] != row['cache_revision']
                if not local_changed and not remote_changed:
                    state = 'unchanged'
                elif local_changed and not remote_changed:
                    with self.store.transaction():
                        current = self.store.db.execute(
                            'SELECT * FROM hermes_memory_projections WHERE id=?', (row['id'],)).fetchone()
                        self._state(current, state='local_changed', failure_code='LOCAL_EDIT_PENDING')
                    return {'state': 'local_changed', 'instance_id': instance_id}
                elif local_changed and cache['content'] != local:
                    with self.store.transaction():
                        current = self.store.db.execute(
                            'SELECT * FROM hermes_memory_projections WHERE id=?', (row['id'],)).fetchone()
                        self._state(current, state='conflict', failure_code='MEMORY_PROJECTION_CONFLICT')
                    return {'state': 'conflict', 'instance_id': instance_id}
                else:
                    files.replace(row['relative_path'], local, cache['content'])
                    state = 'projected'
            with self.store.transaction():
                current = self.store.db.execute(
                    'SELECT * FROM hermes_memory_projections WHERE id=?', (row['id'],)).fetchone()
                self._state(current, cache_revision=cache['current_revision'],
                            file_hash=_hash(cache['content']), state=state,
                            failure_code=None)
            return {'state': state, 'instance_id': instance_id,
                    'cache_revision': cache['current_revision']}
        except (PlatformError, ClientError, OSError) as exc:
            code = getattr(exc, 'code', 'MEMORY_PROJECTION_IO')
            with self.store.transaction():
                current = self.store.db.execute(
                    'SELECT * FROM hermes_memory_projections WHERE id=?', (row['id'],)).fetchone()
                self._state(current, state='failed', failure_code=code)
            return {'state': 'failed', 'instance_id': instance_id, 'error_code': code}
