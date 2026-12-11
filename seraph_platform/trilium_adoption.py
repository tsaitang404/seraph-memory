"""Reviewed first adoption of an existing note, preserving its exact rich text."""
import json
from .core import fail,text,revision,digest,encode,identifier
from .client import ClientError
from .privacy import credential_like
from .legacy_access import LegacyAccess
from .trilium_connections import TriliumConnections
from .trilium_connector import TriliumConnector
from .trilium_mapping import TriliumMapping
from .trilium_html import compose,decode


class TriliumAdoption:
    def __init__(self,store,*,resolver=None,read_enabled=False,write_enabled=False):
        if type(read_enabled) is not bool or type(write_enabled) is not bool or (write_enabled and not read_enabled):
            raise ValueError('Explicit adoption gates required')
        if read_enabled and not callable(resolver):raise ValueError('Explicit resolver required')
        self.store,self.resolver,self.read_enabled,self.write_enabled=store,resolver,read_enabled,write_enabled
        self.mapping=TriliumMapping(store);self.connections=TriliumConnections(store)

    def _authority(self,session,scope):
        self.store._admin(session);self.store._authorize(session,scope,'write')

    def _context(self):
        with self.store._lock:
            if self.store.db.in_transaction:fail('TRILIUM_ADOPTION_CONTEXT','Perform host observations outside caller transactions.')

    def _read_gate(self):
        if not self.read_enabled:fail('TRILIUM_HOST_READ_DISABLED','Host observations are disabled.')

    def _existing(self,session,scope,instance,entity,note):
        binding=LegacyAccess(self.store).note_targets(session,scope,instance_id=instance,note_id=note)
        if binding['entity_ids'] != [entity]:fail('TRILIUM_MAPPING_UNRESOLVED','Review the imported identity first.')
        if self.store.db.execute('SELECT 1 FROM trilium_sync_maps WHERE scope_id=? AND instance_id=? AND (entity_id=? OR note_id=?)',
                (scope,instance,entity,note)).fetchone():fail('TRILIUM_MAPPING_EXISTS','Reuse the existing note mapping.')

    def _config(self,session,scope,instance,expected):
        config=self.connections.get(session,scope,instance_id=instance)
        if config['revision']!=expected or not config['values']['enabled'] or config['values']['mode']!='read_write':
            fail('TRILIUM_WRITES_DISABLED','Use the current enabled writable connection.')
        return config

    def _client(self,instance,config,write=False):
        v=config['values']
        return TriliumConnector(v['endpoint'],instance,v['credential_ref'],self.resolver,
                               timeout=v['timeout'],allow_writes=write)

    def _observe(self,client,note):
        try:return client.observe(note)
        except ClientError as exc:fail(exc.code,'Adoption observation failed; inspect the existing intent.')

    def _operation(self,value):
        if not isinstance(value,str) or value!=value.strip():fail('INPUT_INVALID','Use a stable operation ID.')
        return text(value,'operation_id')

    def _receipt(self,session,scope,operation,kind,payload):
        principal=self.store._admin(session)
        previous=self.store.db.execute('SELECT 1 FROM operations WHERE workspace_id=? AND principal_id=? AND operation_id=?',
            (principal['workspace_id'],session.principal_id,operation)).fetchone()
        if previous:return self.store._command(session,scope,'admin',operation,kind,payload,
                                                lambda:fail('OPERATION_STATE_CHANGED','Receipt changed.'))

    def stage(self,session,scope_id,*,instance_id,entity_id,note_id,configuration_revision,reason,operation_id):
        self._context()
        instance_id=text(instance_id,'instance_id');entity_id=text(entity_id,'entity_id');note_id=text(note_id,'note_id')
        revision(configuration_revision);reason=text(reason,'reason',1500);operation_id=self._operation(operation_id)
        if credential_like(reason):fail('CREDENTIAL_CONTENT','Do not store credentials in reasons.')
        payload=dict(instance_id=instance_id,entity_id=entity_id,note_id=note_id,
                     configuration_revision=configuration_revision,reason=reason)
        def inputs():
            self._authority(session,scope_id)
            self.mapping._writable(scope_id,{'entity_id':entity_id,'instance_id':instance_id},session=session)
            self._existing(session,scope_id,instance_id,entity_id,note_id)
            if self.store.db.execute('SELECT 1 FROM trilium_adoptions a WHERE scope_id=? AND instance_id=? AND (entity_id=? OR note_id=?) AND NOT EXISTS (SELECT 1 FROM trilium_adoption_cancellations c WHERE c.adoption_id=a.id)',
                    (scope_id,instance_id,entity_id,note_id)).fetchone():
                fail('TRILIUM_ADOPTION_EXISTS','Review and reuse the existing adoption intent.')
            return self._config(session,scope_id,instance_id,configuration_revision),self.mapping.snapshot(session,scope_id,entity_id)
        with self.store.transaction():
            self._authority(session,scope_id)
            receipt=self._receipt(session,scope_id,operation_id,'trilium.adoption_stage',payload)
            if receipt is not None:return receipt
            config,snapshot=inputs()
        self._read_gate()
        observed=self._observe(self._client(instance_id,config),note_id)
        try:decode(observed.content)
        except ClientError as exc:
            if exc.code!='TRILIUM_TEMPLATE_MISSING':fail(exc.code,'Existing managed or malformed content needs explicit review.')
        else:fail('TRILIUM_TEMPLATE_EXISTS','Bind an already managed note separately; do not add another template.')
        try:target=compose(snapshot['document'],manual_html=observed.content)
        except ClientError as exc:fail(exc.code,'Could not preserve the complete original rich text.')
        if len(observed.content.encode())+len(target.encode())>900000:
            fail('TRILIUM_ADOPTION_TOO_LARGE','Keep complete evidence; no truncation is permitted.')
        def action():
            if digest(inputs())!=digest((config,snapshot)):fail('REVISION_CONFLICT','Adoption inputs changed during observation.')
            key=identifier()
            self.store.db.execute('INSERT INTO trilium_adoptions VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)',
                (key,scope_id,instance_id,entity_id,note_id,configuration_revision,encode(config),encode(snapshot['version']),
                 encode(snapshot['document']),observed.blob_id,observed.content,target,
                 digest([observed.content,target]),reason,session.principal_id,operation_id,self.store.clock()))
            return {'adoption_id':key,'state':'staged','remote_write_sent':False}
        return self.store._command(session,scope_id,'admin',operation_id,'trilium.adoption_stage',payload,action)

    def get(self,session,scope_id,*,adoption_id):
        with self.store.transaction():
            self.store._authorize(session,scope_id,'read')
            row=self.store.db.execute('SELECT * FROM trilium_adoptions WHERE id=? AND scope_id=?',(adoption_id,scope_id)).fetchone()
            if row is None:fail('NOT_FOUND','Adoption intent unavailable.')
            value=dict(row)
            if digest([value['expected_content'],value['target_content']])!=value['content_digest']:
                fail('TRILIUM_ADOPTION_INTEGRITY','Adoption content changed.')
            confirmed=self.store.db.execute('SELECT mapping_id,remote_blob_id FROM trilium_adoption_confirmations WHERE adoption_id=? AND scope_id=?',
                                            (adoption_id,scope_id)).fetchone()
            cancelled=self.store.db.execute('SELECT reason,operation_id FROM trilium_adoption_cancellations WHERE adoption_id=?',(adoption_id,)).fetchone()
            return {**value,'confirmation':dict(confirmed) if confirmed else None,
                    'cancellation':dict(cancelled) if cancelled else None}

    def _guard(self,session,scope,adoption):
        self._authority(session,scope)
        self.mapping._writable(scope,adoption,session=session)
        if self.store.db.execute('SELECT 1 FROM trilium_adoption_cancellations WHERE adoption_id=?',(adoption['id'],)).fetchone():
            fail('TRILIUM_ADOPTION_CANCELLED','This unattempted intent was cancelled; review its replacement.')
        self._existing(session,scope,adoption['instance_id'],adoption['entity_id'],adoption['note_id'])
        config=self._config(session,scope,adoption['instance_id'],adoption['configuration_revision'])
        if digest(config)!=digest(json.loads(adoption['configuration_json'])):
            fail('REVISION_CONFLICT','Adoption connection changed.')
        snapshot=self.mapping.snapshot(session,scope,adoption['entity_id'])
        if digest(snapshot['version'])!=digest(json.loads(adoption['platform_version_json'])):
            fail('TRILIUM_ADOPTION_STALE','Knowledge changed after adoption was staged.')
        return config

    def status(self,session,scope_id,*,adoption_id):
        """Administrator metadata only; get remains the explicit full archive read."""
        adoption_id=text(adoption_id,'adoption_id')
        with self.store.transaction(read_only=True):
            self.store._admin(session);self.store._authorize(session,scope_id,'read')
            size=self.store.db.execute('SELECT length(CAST(expected_content AS BLOB))+length(CAST(target_content AS BLOB)) FROM trilium_adoptions WHERE id=? AND scope_id=?',(adoption_id,scope_id)).fetchone()
            if size is None:fail('NOT_FOUND','Adoption intent unavailable.')
            if size[0]>900000:fail('TRILIUM_ADOPTION_INTEGRITY','The complete adoption archive exceeds its native contract.')
            intent=dict(self.store.db.execute('''SELECT instance_id,entity_id,note_id,configuration_revision,content_digest,
                expected_content,target_content,created_at FROM trilium_adoptions WHERE id=? AND scope_id=?''',(adoption_id,scope_id)).fetchone())
            if digest([intent['expected_content'],intent['target_content']])!=intent['content_digest']:fail('TRILIUM_ADOPTION_INTEGRITY','Adoption content changed.')
            confirmed=self.store.db.execute('SELECT mapping_id FROM trilium_adoption_confirmations WHERE adoption_id=? AND scope_id=?',(adoption_id,scope_id)).fetchone()
            cancelled=self.store.db.execute('SELECT 1 FROM trilium_adoption_cancellations WHERE adoption_id=? AND scope_id=?',(adoption_id,scope_id)).fetchone()
            attempted=self.store.db.execute('SELECT 1 FROM trilium_adoption_attempts WHERE adoption_id=? AND scope_id=?',(adoption_id,scope_id)).fetchone()
            state='confirmed' if confirmed else 'cancelled' if cancelled else 'attempted' if attempted else 'staged'
            return dict(adoption_id=adoption_id,instance_id=intent['instance_id'],entity_id=intent['entity_id'],note_id=intent['note_id'],
                configuration_revision=intent['configuration_revision'],content_digest=intent['content_digest'],state=state,
                mapping_id=confirmed['mapping_id'] if confirmed else None,created_at=intent['created_at'],
                historical_confirmation=bool(confirmed),remote_observation_performed=False,authorization_granted=False)

    def confirm(self,session,scope_id,*,adoption_id,operation_id):
        self._context()
        operation_id=self._operation(operation_id)
        payload={'adoption_id':adoption_id}
        with self.store.transaction():
            self._authority(session,scope_id)
            receipt=self._receipt(session,scope_id,operation_id,'trilium.adoption_confirm',payload)
            if receipt is not None:return receipt
            intent=self.get(session,scope_id,adoption_id=adoption_id)
            config=self._guard(session,scope_id,intent)
        self._read_gate()
        current=self._observe(self._client(intent['instance_id'],config),intent['note_id'])
        if current.content!=intent['target_content']:
            return {'adoption_id':adoption_id,'state':'expected_present' if current.content==intent['expected_content'] and
                    current.blob_id==intent['expected_blob_id'] else 'conflict','mapping_created':False}
        def action():
            self._guard(session,scope_id,intent)
            bound=self.mapping.bind(session,scope_id,instance_id=intent['instance_id'],entity_id=intent['entity_id'],
                note_id=intent['note_id'],note_document=json.loads(intent['document_json']),manual_html=decode(intent['target_content']).manual_html,
                remote_revision=current.blob_id,operation_id='trilium-adoption-bind:'+digest(adoption_id))
            self.store.db.execute('INSERT INTO trilium_adoption_confirmations VALUES (?,?,?,?,?,?,?)',
                (adoption_id,scope_id,bound['mapping_id'],current.blob_id,session.principal_id,operation_id,self.store.clock()))
            return {'adoption_id':adoption_id,'state':'confirmed','mapping_id':bound['mapping_id'],'mapping_created':True}
        return self.store._command(session,scope_id,'admin',operation_id,'trilium.adoption_confirm',payload,action)

    def send(self,session,scope_id,*,adoption_id,operation_id):
        self._context()
        operation_id=self._operation(operation_id)
        if not self.write_enabled:fail('TRILIUM_DELIVERY_DISABLED','Host adoption delivery is disabled.')
        self._read_gate()
        with self.store.transaction():
            self._authority(session,scope_id)
            intent=self.get(session,scope_id,adoption_id=adoption_id)
            self.store._command(session,scope_id,'admin',operation_id,'trilium.adoption_request',
                {'adoption_id':adoption_id},lambda:{'adoption_id':adoption_id})
            # An existing confirmation is historical proof, not a fresh remote read.
            if intent['confirmation']:
                return {'adoption_id':adoption_id,'state':'confirmed',
                        'mapping_id':intent['confirmation']['mapping_id'],'mapping_created':True}
            config=self._guard(session,scope_id,intent)
        confirmation='trilium-adoption-confirm:'+digest(adoption_id)
        state=self.confirm(session,scope_id,adoption_id=adoption_id,operation_id=confirmation)
        if state['state']!='expected_present':return state
        created=False
        def begin():
            nonlocal created
            self._guard(session,scope_id,intent)
            if self.store.db.execute('SELECT 1 FROM trilium_adoption_attempts WHERE adoption_id=?',(adoption_id,)).fetchone():
                fail('TRILIUM_ATTEMPT_UNRESOLVED','Observe the prior attempt; do not automatically resend.')
            key=identifier();created=True
            self.store.db.execute('INSERT INTO trilium_adoption_attempts VALUES (?,?,?,?,?,?)',
                (key,adoption_id,scope_id,session.principal_id,operation_id,self.store.clock()))
            return {'attempt_id':key}
        self.store._command(session,scope_id,'admin','trilium-adoption-attempt:'+digest(operation_id),'trilium.adoption_attempt',{'adoption_id':adoption_id},begin)
        if created:
            def barrier():
                with self.store.transaction():self._guard(session,scope_id,intent)
            try:self._client(intent['instance_id'],config,write=True).compare_replace(note_id=intent['note_id'],
                expected_blob_id=intent['expected_blob_id'],expected_content=intent['expected_content'],
                content=intent['target_content'],before_write=barrier)
            except ClientError:pass  # A lost response is unknown until fresh observation.
        return self.confirm(session,scope_id,adoption_id=adoption_id,operation_id=confirmation)


    def cancel(self,session,scope_id,*,adoption_id,expected_content_digest,reason,operation_id):
        reason=text(reason,'reason',1500);operation_id=self._operation(operation_id)
        if credential_like(reason):fail('CREDENTIAL_CONTENT','Do not store credentials in reasons.')
        payload=dict(adoption_id=adoption_id,expected_content_digest=expected_content_digest,reason=reason)
        def action():
            self._authority(session,scope_id)
            intent=self.get(session,scope_id,adoption_id=adoption_id)
            if intent['content_digest']!=expected_content_digest:fail('REVISION_CONFLICT','Review the current intent first.')
            if intent['confirmation'] or self.store.db.execute('SELECT 1 FROM trilium_adoption_attempts WHERE adoption_id=?',(adoption_id,)).fetchone():
                fail('TRILIUM_ATTEMPT_UNRESOLVED','An attempted or confirmed adoption cannot be cancelled locally.')
            if intent['cancellation']:fail('TRILIUM_ADOPTION_CANCELLED','Reuse the original cancellation receipt.')
            self.store.db.execute('INSERT INTO trilium_adoption_cancellations VALUES (?,?,?,?,?,?)',
                (adoption_id,scope_id,reason,session.principal_id,operation_id,self.store.clock()))
            return {'adoption_id':adoption_id,'state':'cancelled','remote_write_sent':False}
        return self.store._command(session,scope_id,'admin',operation_id,'trilium.adoption_cancel',payload,action)
