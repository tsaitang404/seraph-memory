"""Host-owned Trilium observations; callers cannot supply alleged remote content."""
from .core import fail, text, revision, digest
from .client import ClientError
from .trilium_connections import TriliumConnections
from .trilium_mapping import TriliumMapping
from .trilium_connector import TriliumConnector


class TriliumTools:
    def __init__(self, store, *, resolver=None, read_enabled=False, write_enabled=False):
        if type(read_enabled) is not bool or (resolver is not None and not callable(resolver)):
            raise ValueError('Invalid Trilium host configuration')
        if read_enabled and resolver is None:
            raise ValueError('Enabled Trilium reads require a host credential resolver')
        if type(write_enabled) is not bool or (write_enabled and not read_enabled):
            raise ValueError('Trilium delivery requires explicit host read and write gates')
        from .trilium_intents import TriliumWriteIntents
        from .trilium_push_queue import TriliumPushQueue
        from .trilium_adoption import TriliumAdoption
        self.adoption = TriliumAdoption(store,resolver=resolver,read_enabled=read_enabled,write_enabled=write_enabled)
        self.intents = TriliumWriteIntents(store)
        self.push_queue = TriliumPushQueue(store,resolver=resolver or (lambda _:None),enabled=write_enabled)
        self.store = store
        self._resolver = resolver
        self._read_enabled = read_enabled
        self.connections = TriliumConnections(store)
        self.mapping = TriliumMapping(store)

    def observe(self, session, scope_id, *, instance_id, configuration_revision,
                mapping_id, expected_revision, operation_id):
        # A stored enabled connection never enables networking by itself.
        with self.store.transaction():
            self.store._admin(session)
            self.store._authorize(session, scope_id, 'write')
        if not self._read_enabled:
            fail('TRILIUM_HOST_READ_DISABLED', 'Host Trilium observations are disabled.')
        try:
            return self.connections.prepare(session, scope_id, instance_id=instance_id,
                configuration_revision=configuration_revision, mapping=self.mapping,
                mapping_id=mapping_id, expected_revision=expected_revision,
                operation_id=operation_id, resolver=self._resolver, require_admin=True)
        except ClientError as exc:
            # Transport codes are fixed local identifiers; never relay remote bodies.
            fail(exc.code, 'Trilium observation failed; no remote write was sent.')

    def apply_pull(self, session, scope_id, *, plan_id, configuration_revision,
                   expected_revision, reason, operation_id):
        """Re-observe the exact note before applying a reviewed local correction."""
        revision(configuration_revision)
        revision(expected_revision)
        reason = text(reason, 'reason', 1500)
        if not isinstance(operation_id, str) or operation_id != operation_id.strip():
            fail('INPUT_INVALID', 'Use a stable operation ID without surrounding whitespace.')
        operation_id = text(operation_id, 'operation_id')
        payload = dict(plan_id=plan_id, configuration_revision=configuration_revision,
                       expected_revision=expected_revision, reason=reason)
        with self.store.transaction():
            principal = self.store._admin(session)
            self.store._authorize(session, scope_id, 'write')
            self.store._authorize(session, scope_id, 'accept')
            previous = self.store.db.execute(
                'SELECT 1 FROM operations WHERE workspace_id=? AND principal_id=? AND operation_id=?',
                (principal['workspace_id'], principal['id'], operation_id)).fetchone()
            if previous:
                return self.store._command(session, scope_id, 'admin', operation_id,
                    'trilium.host_apply_pull', payload,
                    lambda: fail('OPERATION_STATE_CHANGED', 'Receipt changed.'))
        if not self._read_enabled:
            fail('TRILIUM_HOST_READ_DISABLED', 'Host Trilium observations are disabled.')

        def validate():
            self.store._admin(session)
            self.store._authorize(session, scope_id, 'write')
            self.store._authorize(session, scope_id, 'accept')
            observation = self.mapping.get_html_observation(session, scope_id, plan_id=plan_id)
            mapping = self.mapping.get(session, scope_id, mapping_id=observation['mapping_id'])
            if mapping['revision'] != expected_revision:
                fail('REVISION_CONFLICT', 'Mapping baseline changed.')
            plan = self.store.db.execute('SELECT * FROM trilium_sync_plans WHERE id=? AND scope_id=?',
                                         (plan_id, scope_id)).fetchone()
            if plan['mapping_revision'] != expected_revision:
                fail('REVISION_CONFLICT', 'Plan belongs to another mapping revision.')
            configuration = self.connections.get(session, scope_id, instance_id=mapping['instance_id'])
            if configuration['revision'] != configuration_revision or not configuration['values']['enabled']:
                fail('TRILIUM_CONNECTION_INACTIVE', 'Use the current enabled configuration.')
            return observation, mapping, dict(plan), configuration

        with self.store.transaction():
            saved, mapping, plan, configuration = validate()
        values = configuration['values']
        connector = TriliumConnector(values['endpoint'], mapping['instance_id'],
            values['credential_ref'], self._resolver, timeout=values['timeout'])
        try:
            current = connector.observe(mapping['note_id'])
        except ClientError as exc:
            fail(exc.code, 'Trilium observation failed; no knowledge correction was applied.')
        if current.blob_id != plan['remote_revision'] or current.content != saved['content']:
            fail('TRILIUM_REMOTE_STALE', 'Remote note changed after the reviewed observation.')
        with self.store.transaction():
            def action():
                latest = validate()
                if digest(latest) != digest((saved, mapping, plan, configuration)):
                    fail('REVISION_CONFLICT', 'Synchronization inputs changed during observation.')
                return self.mapping.apply_pull(session, scope_id, plan_id=plan_id,
                    expected_revision=expected_revision, expected_remote_revision=current.blob_id,
                    reason=reason, operation_id='trilium-host-pull:'+digest(operation_id))
            return self.store._command(session, scope_id, 'admin', operation_id,
                'trilium.host_apply_pull', payload, action)


    def push_run_one(self, session, scope_id):
        """Run only the existing trusted administrator-submitted queue lane."""
        try:
            return self.push_queue.process_one(session, scope_id)
        except ClientError as exc:
            fail(exc.code, 'Trilium delivery failed; inspect the persistent task and attempt.')

    def push_confirm(self, session, scope_id, *, intent_id, operation_id):
        with self.store.transaction():
            self.store._admin(session)
            self.store._authorize(session, scope_id, 'write')
        if not self._read_enabled:
            fail('TRILIUM_HOST_READ_DISABLED', 'Host Trilium observations are disabled.')
        try:
            return self.intents.confirm(session, scope_id, intent_id=intent_id,
                                       operation_id=operation_id, resolver=self._resolver)
        except ClientError as exc:
            fail(exc.code, 'Trilium confirmation failed; no remote write was sent.')

    def push_reconcile(self, session, scope_id, *, attempt_id):
        with self.store.transaction():
            self.store._admin(session)
            self.store._authorize(session, scope_id, 'write')
        if not self._read_enabled:
            fail('TRILIUM_HOST_READ_DISABLED', 'Host Trilium observations are disabled.')
        try:
            return self.push_queue.delivery.reconcile(session, scope_id, attempt_id=attempt_id)
        except ClientError as exc:
            fail(exc.code, 'Trilium reconciliation failed; no remote write was sent.')
