"""Browser-managed inbound identities. Bearer plaintext is delivered once only.

No Magpie header, clientInfo, project or caller label is trusted. The shared
listener only resolves Hermes credentials. A dedicated Magpie listener pins its
own instance from trusted host configuration.
"""
import hashlib
import re
import secrets

from .core import Session, PlatformError, fail, identifier

TOOLS = frozenset(('memory_capabilities', 'memory_search'))
CHANNELS = ('hermes', 'magpie')
CHANNEL_BLOCKS = {'magpie': 'blocked_native_isolation', 'direct': 'blocked_direct_channel'}


class InstanceCredentials:
    def __init__(self, store, *, magpie_instance_id=None):
        self.store = store
        self.magpie_instance_id = magpie_instance_id

    def _instance(self, session, scope_id, instance_id):
        actor = self.store._admin(session)
        self.store._authorize(session, scope_id, 'admin')
        row = self.store.db.execute('''SELECT i.* FROM hermes_instances i
            JOIN scopes s ON s.id=i.scope_id AND s.workspace_id=?
            WHERE i.id=? AND i.scope_id=?''',
            (actor['workspace_id'], instance_id, scope_id)).fetchone()
        if row is None:
            fail('NOT_FOUND', 'Instance unavailable.')
        return row

    @staticmethod
    def _duration(value):
        if type(value) is not int or not 60 <= value <= 2592000:
            fail('INPUT_INVALID', 'Use a lifetime between 60 seconds and 30 days.')

    def _summary(self, row):
        result = {k: row[k] for k in ('id', 'scope_id', 'instance_id', 'channel',
            'principal_id', 'expires_at', 'created_at', 'last_used_at', 'revoked_at', 'replaced_by')}
        result.update(permissions=['read'], tools=sorted(TOOLS), layer='L3',
                      final_caller_verified=False, credential_ref='secret://seraph/'+row['id'])
        result['state'] = ('revoked' if row['revoked_at'] is not None else
            'expired' if row['expires_at'] <= self.store.clock() else
            CHANNEL_BLOCKS.get(row['channel'], 'active'))
        return result

    def list(self, session, scope_id, *, instance_id):
        with self.store.transaction(read_only=True):
            self._instance(session, scope_id, instance_id)
            rows = self.store.db.execute('''SELECT * FROM instance_credentials
                WHERE scope_id=? AND instance_id=? ORDER BY created_at DESC,id LIMIT 101''',
                (scope_id, instance_id)).fetchall()
            events = self.store.db.execute('''SELECT e.id,e.credential_id,e.action,e.actor_id,e.occurred_at
                FROM instance_credential_events e JOIN instance_credentials c ON c.id=e.credential_id
                WHERE c.scope_id=? AND c.instance_id=? ORDER BY e.occurred_at DESC,e.id LIMIT 101''',
                (scope_id, instance_id)).fetchall()
            return {'items': [self._summary(r) for r in rows[:100]],
                    'events': [dict(r) for r in events[:100]],
                    'truncated': len(rows)>100 or len(events)>100}

    def _insert(self, session, instance, channel, lifetime, action, transient):
        token = 'srp_' + secrets.token_urlsafe(48)
        digest = hashlib.sha256(token.encode('ascii')).hexdigest()
        now, ident = self.store.clock(), identifier()
        self.store.db.execute('''INSERT INTO instance_credentials
            (id,scope_id,instance_id,channel,principal_id,digest,expires_at,created_at,issued_by)
            VALUES (?,?,?,?,?,?,?,?,?)''', (ident, instance['scope_id'], instance['id'], channel,
            instance['principal_id'], digest, now+lifetime, now, session.principal_id))
        self._event(session, ident, action)
        transient['token'] = token
        row = self.store.db.execute('SELECT * FROM instance_credentials WHERE id=?', (ident,)).fetchone()
        return self._summary(row)

    def _event(self, session, credential_id, action):
        self.store.db.execute('INSERT INTO instance_credential_events VALUES (?,?,?,?,?)',
            (identifier(), credential_id, action, session.principal_id, self.store.clock()))

    def issue(self, session, scope_id, *, instance_id, channel, lifetime_seconds=86400, operation_id):
        self._duration(lifetime_seconds)
        if channel not in CHANNELS:
            fail('INPUT_INVALID', 'Invalid channel.')
        transient = {}
        with self.store.transaction():
            instance = self._instance(session, scope_id, instance_id)
            def apply():
                if instance['status'] != 'active':
                    fail('INSTANCE_INACTIVE', 'Instance is not active.')
                self.store._authorize(Session(instance['principal_id']), scope_id, 'read')
                if self.store.db.execute('''SELECT 1 FROM instance_credentials
                    WHERE instance_id=? AND channel=? AND revoked_at IS NULL''', (instance_id, channel)).fetchone():
                    fail('BINDING_EXISTS', 'Rotate or revoke the existing channel credential.')
                return self._insert(session, instance, channel, lifetime_seconds, 'issued', transient)
            result = self.store._command(session, scope_id, 'admin', operation_id, 'instance_credential.issue',
                dict(instance_id=instance_id, channel=channel, lifetime_seconds=lifetime_seconds), apply)
        # Command receipts must never retain plaintext. An ambiguous delivery is
        # recovered by rotation, never by replaying a previously delivered token.
        return {**result, 'delivery_available': bool(transient), **transient}

    def rotate(self, session, scope_id, *, instance_id, credential_id, lifetime_seconds=86400, operation_id):
        self._duration(lifetime_seconds)
        transient = {}
        with self.store.transaction():
            instance = self._instance(session, scope_id, instance_id)
            def apply():
                if instance['status'] != 'active':
                    fail('INSTANCE_INACTIVE', 'Instance is not active.')
                self.store._authorize(Session(instance['principal_id']), scope_id, 'read')
                old = self._credential(scope_id, instance_id, credential_id)
                if old['revoked_at'] is not None:
                    fail('CREDENTIAL_REVOKED', 'Credential is already revoked.')
                if old['channel'] not in CHANNELS:
                    fail('INPUT_INVALID', 'Invalid channel.')
                self.store.db.execute('UPDATE instance_credentials SET revoked_at=? WHERE id=?',
                    (self.store.clock(), credential_id))
                self._event(session, credential_id, 'revoked')
                result = self._insert(session, instance, old['channel'], lifetime_seconds, 'rotated', transient)
                self.store.db.execute('UPDATE instance_credentials SET replaced_by=? WHERE id=?', (result['id'], credential_id))
                return result
            result = self.store._command(session, scope_id, 'admin', operation_id, 'instance_credential.rotate',
                dict(instance_id=instance_id, credential_id=credential_id, lifetime_seconds=lifetime_seconds), apply)
        return {**result, 'delivery_available': bool(transient), **transient}

    def _credential(self, scope_id, instance_id, credential_id):
        row = self.store.db.execute('''SELECT * FROM instance_credentials
            WHERE id=? AND scope_id=? AND instance_id=?''', (credential_id, scope_id, instance_id)).fetchone()
        if row is None:
            fail('NOT_FOUND', 'Credential unavailable.')
        return row

    def revoke(self, session, scope_id, *, instance_id, credential_id, operation_id):
        with self.store.transaction():
            self._instance(session, scope_id, instance_id)
            def apply():
                row = self._credential(scope_id, instance_id, credential_id)
                if row['revoked_at'] is None:
                    self.store.db.execute('UPDATE instance_credentials SET revoked_at=? WHERE id=?',
                        (self.store.clock(), credential_id))
                    self._event(session, credential_id, 'revoked')
                return {'id': credential_id, 'revoked': True}
            return self.store._command(session, scope_id, 'admin', operation_id, 'instance_credential.revoke',
                dict(instance_id=instance_id, credential_id=credential_id), apply)

    def lookup(self, digest):
        from .service import Credential
        if not isinstance(digest, str) or not re.fullmatch('[0-9a-f]{64}', digest):
            return None
        with self.store._lock:
            row = self.store.db.execute('''SELECT c.* FROM instance_credentials c
                JOIN hermes_instances i ON i.id=c.instance_id AND i.scope_id=c.scope_id
                WHERE c.digest=? AND c.revoked_at IS NULL AND c.expires_at>?
                AND c.channel=? AND i.status='active' AND i.principal_id=c.principal_id''',
                (digest, self.store.clock(), 'hermes' if self.magpie_instance_id is None else 'magpie')).fetchone()
            if row is None or (self.magpie_instance_id is not None and row['instance_id'] != self.magpie_instance_id):
                return None
            try:
                self.store._authorize(Session(row['principal_id']), row['scope_id'], 'read')
            except PlatformError:
                return None
            return Credential(row['digest'], row['principal_id'], frozenset((row['scope_id'],)),
                row['expires_at'], frozenset(('read',)), row['id'], row['instance_id'], row['channel'])

    def note_use(self, credential):
        with self.store.transaction():
            if self.lookup(credential.digest) != credential:
                fail('UNAUTHENTICATED', 'Credential unavailable.')
            self.store.db.execute('UPDATE instance_credentials SET last_used_at=? WHERE id=?',
                (self.store.clock(), credential.binding_id))

    def template(self, session, scope_id, *, instance_id, credential_id):
        with self.store.transaction(read_only=True):
            self._instance(session, scope_id, instance_id)
            row = self._credential(scope_id, instance_id, credential_id)
            metadata = self._summary(row)
            env = 'SERAPH_CHANNEL_' + row['id'].replace('-', '_').upper()
            name = 'seraph-' + instance_id + '-' + row['channel']
            return {'credential': metadata, 'enabled': False,
                'magpie_runtime_verified': False, 'final_caller_verified': False,
                'blockers': ['native_exclusive_key_binding_unverified', 'default_all_and_groups_require_live_audit',
                             'aggregate_direct_alias_and_revocation_require_live_audit'],
                'library_template': {'name': name, 'url': '<SERAPH_ORIGIN>/mcp', 'agents': [],
                    'hidden': True, 'hub': 'direct', 'headers': {'Authorization': 'Bearer ${'+env+'}'}},
                'secret_environment_name': env,
                'hermes_credential_ref': metadata['credential_ref'] if row['channel']=='hermes' else None,
                'reference_syntax': 'Library headers use ${NAME}; Seraph secret:// references belong only to the Hermes resolver.'}
