"""Host-owned Trilium observations; callers cannot supply alleged remote content."""
from .core import fail, text, revision, digest, PlatformError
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
            self.mapping._writable(scope_id,mapping,session=session,mapping_id=observation['mapping_id'])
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


    def bind_observed(self,session,scope_id,*,instance_id,entity_id,note_id,
                      configuration_revision,reason,operation_id):
        """Bind an existing managed note only after real host observation."""
        self.adoption._context()
        from .privacy import credential_like
        from .trilium_html import decode
        instance_id=text(instance_id,'instance_id');entity_id=text(entity_id,'entity_id')
        note_id=text(note_id,'note_id');revision(configuration_revision)
        reason=text(reason,'reason',1500)
        if credential_like(reason):fail('CREDENTIAL_CONTENT','Do not store credentials in reasons.')
        if not isinstance(operation_id,str) or operation_id!=operation_id.strip():
            fail('INPUT_INVALID','Use a stable operation ID.')
        operation_id=text(operation_id,'operation_id')
        payload=dict(instance_id=instance_id,entity_id=entity_id,note_id=note_id,
                     configuration_revision=configuration_revision,reason=reason)
        def inputs():
            self.store._admin(session);self.store._authorize(session,scope_id,'write')
            self.mapping._writable(scope_id,dict(entity_id=entity_id,instance_id=instance_id),session=session)
            self.adoption._existing(session,scope_id,instance_id,entity_id,note_id)
            if self.store.db.execute('SELECT 1 FROM trilium_adoptions a WHERE scope_id=? AND instance_id=? AND '
                    '(entity_id=? OR note_id=?) AND NOT EXISTS '
                    '(SELECT 1 FROM trilium_adoption_cancellations c WHERE c.adoption_id=a.id)',
                    (scope_id,instance_id,entity_id,note_id)).fetchone():
                fail('TRILIUM_ADOPTION_EXISTS','Recover the existing adoption instead of bypassing it.')
            config=self.connections.get(session,scope_id,instance_id=instance_id)
            if config['revision']!=configuration_revision or not config['values']['enabled']:
                fail('TRILIUM_CONNECTION_INACTIVE','Use the current enabled connection.')
            snapshot=self.mapping.snapshot(session,scope_id,entity_id)
            note_entities={note_id:entity_id}
            for row in self.store.db.execute('SELECT id FROM trilium_sync_maps WHERE scope_id=? AND instance_id=?',
                                            (scope_id,instance_id)).fetchall():
                try:bound=self.mapping._get(session,scope_id,row['id'])
                except PlatformError as exc:
                    if exc.code=='TRILIUM_MAPPING_STALE':continue
                    raise
                note_entities[bound['note_id']]=bound['entity_id']
            return config,snapshot,note_entities
        with self.store.transaction():
            self.store._admin(session);self.store._authorize(session,scope_id,'write')
            previous=self.adoption._receipt(session,scope_id,operation_id,'trilium.bind_observed',payload)
            if previous is not None:return previous
            config,snapshot,note_entities=inputs()
        if not self._read_enabled:fail('TRILIUM_HOST_READ_DISABLED','Host observations are disabled.')
        values=config['values']
        client=TriliumConnector(values['endpoint'],instance_id,values['credential_ref'],self._resolver,timeout=values['timeout'])
        try:
            observed=client.observe(note_id)
            if len(observed.content.encode())>500000:
                fail('TRILIUM_OBSERVATION_TOO_LARGE','Retain complete evidence; no truncation is permitted.')
            parsed=decode(observed.content,note_entities=note_entities)
        except ClientError as exc:fail(exc.code,'Existing managed note needs review; no remote write was sent.')
        if digest(parsed.document)!=digest(snapshot['document']):
            fail('TRILIUM_BASELINE_MISMATCH','Existing note and native knowledge must agree before binding.')
        def action():
            if digest(inputs())!=digest((config,snapshot,note_entities)):
                fail('REVISION_CONFLICT','Binding inputs changed during observation.')
            bound=self.mapping.bind(session,scope_id,instance_id=instance_id,entity_id=entity_id,note_id=note_id,
                note_document=parsed.document,manual_html=parsed.manual_html,remote_revision=observed.blob_id,
                operation_id='trilium-observed-bind:'+digest(operation_id))
            source=self.store.record_source(session,scope_id,system='trilium.observation/1',
                external_id=digest([instance_id,note_id,observed.blob_id]),external_revision=observed.blob_id,
                content=observed.content,operation_id='trilium-bind-source:'+digest(operation_id))
            plan=self.mapping.prepare_html(session,scope_id,mapping_id=bound['mapping_id'],expected_revision=1,
                raw_content=observed.content,remote_revision=observed.blob_id,
                operation_id='trilium-bind-observation:'+digest(operation_id))
            self.store.db.execute('INSERT INTO trilium_sync_sources VALUES (?,?,?,?)',
                                 (source['source_id'],scope_id,bound['mapping_id'],plan['plan_id']))
            return {**bound,'source_id':source['source_id'],'remote_revision':observed.blob_id,
                    'observed_content_hash':parsed.content_hash,'reason':reason,'remote_write_sent':False}
        return self.store._command(session,scope_id,'admin',operation_id,'trilium.bind_observed',payload,action)
