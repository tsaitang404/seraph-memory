"""Explicit one-shot CAS delivery and durable attempts. No background activation."""
import json
from dataclasses import asdict
from .core import fail,identifier,digest,encode,text
from .client import ClientError
from .trilium_connector import TriliumConnector
from .trilium_connections import TriliumConnections
from .trilium_mapping import TriliumMapping
from .trilium_intents import TriliumWriteIntents


class TriliumPushDelivery:
    def __init__(self,store,*,resolver,enabled=False,host_guard=None):
        if type(enabled) is not bool or not callable(resolver):raise ValueError('Explicit delivery configuration required')
        if host_guard is not None and not callable(host_guard):raise ValueError('Invalid host authority callback')
        self.host_guard=host_guard
        self.store,self.resolver,self.enabled=store,resolver,enabled
        self.intents=TriliumWriteIntents(store)

    def _admit(self,session,scope,intent_id,*,allow_stale_knowledge=False):
        self.store._admin(session);self.store._authorize(session,scope,'write')
        intent=self.intents.get(session,scope,intent_id=intent_id)
        config=TriliumConnections(self.store).get(session,scope,instance_id=intent['instance_id'])
        if (config['revision']!=intent['configuration_revision'] or not config['values']['enabled']
                or config['values']['mode']!='read_write' or config['values']['binding_id']!=intent['binding_id']):
            fail('TRILIUM_WRITES_DISABLED','Use the same explicitly enabled writable connection revision.')
        if self.host_guard is not None:self.host_guard(session,scope,intent,config)
        mapping=TriliumMapping(self.store)
        current=mapping.get(session,scope,mapping_id=intent['mapping_id'])
        mapping._writable(scope,current,session=session,mapping_id=current['id'])
        if current['revision']!=intent['mapping_revision']:fail('REVISION_CONFLICT','Mapping changed.')
        knowledge_current=digest(mapping.snapshot(session,scope,current['entity_id'])['version'])==digest(json.loads(intent['platform_version_json']))
        if not knowledge_current and not allow_stale_knowledge:
            fail('TRILIUM_INTENT_STALE','Knowledge changed.')
        values=config['values']
        client=TriliumConnector(values['endpoint'],intent['instance_id'],values['credential_ref'],self.resolver,
            timeout=values['timeout'],allow_writes=not allow_stale_knowledge)
        return intent,client,knowledge_current

    def _guard(self,session,scope,intent_id):
        intent,client,_=self._admit(session,scope,intent_id)
        return intent,client

    def reconcile(self,session,scope_id,*,attempt_id,error_code=None,before_commit=None):
        with self.store.transaction():
            self.store._admin(session);self.store._authorize(session,scope_id,'write')
            attempt=self.store.db.execute('SELECT * FROM trilium_push_attempts WHERE id=? AND scope_id=?',(attempt_id,scope_id)).fetchone()
            if attempt is None:fail('NOT_FOUND','Attempt unavailable.')
            # Existing authority, destination, mapping and source-stop guards
            # remain strict. Only stale knowledge permits read-only diagnosis.
            intent,client,_=self._admit(session,scope_id,attempt['intent_id'],allow_stale_knowledge=True)
        observation=client.observe(intent['note_id'])
        state=self.intents.classify_observation(session,scope_id,intent_id=intent['id'],observation=observation)['state']
        # Error codes are host-owned, never arbitrary remote exception strings.
        if error_code not in (None,'TRILIUM_TRANSPORT_ERROR','TRILIUM_NOTE_CHANGED','TRILIUM_REMOTE_ERROR',
                'TRILIUM_RESPONSE_INVALID','TRILIUM_AUTHENTICATION','TRILIUM_FORBIDDEN','TRILIUM_REMOTE_WRITES_DISABLED'):
            error_code='TRILIUM_REQUEST_FAILED'
        with self.store.transaction():
            _,_,knowledge_current=self._admit(session,scope_id,intent['id'],allow_stale_knowledge=True)
            # Current knowledge state is part of the observation receipt input:
            # replaying the same remote bytes must not replay an obsolete True.
            payload=dict(attempt_id=attempt_id,observation=asdict(observation),state=state,error_code=error_code,knowledge_current=knowledge_current)
            def action():
                if before_commit is not None:before_commit()
                _,_,current=self._admit(session,scope_id,intent['id'],allow_stale_knowledge=True)
                if current!=knowledge_current:fail('REVISION_CONFLICT','Knowledge changed during observation commit.')
                rev=self.store.db.execute('SELECT COALESCE(MAX(revision),0)+1 FROM trilium_push_observations WHERE attempt_id=?',(attempt_id,)).fetchone()[0]
                self.store.db.execute('INSERT INTO trilium_push_observations VALUES (?,?,?,?,?,?,?,?)',
                    (attempt_id,rev,scope_id,state,encode(asdict(observation)),error_code,session.principal_id,self.store.clock()))
                return {'attempt_id':attempt_id,'revision':rev,'state':state,'knowledge_current':knowledge_current,
                        'baseline_advanced':False,'requires_review':not knowledge_current or state!='target_present'}
            return self.store._command(session,scope_id,'admin','trilium-reconcile:'+digest(payload),'trilium.reconcile_push',payload,action)

    def send(self,session,scope_id,*,intent_id,operation_id,barrier=None):
        if not self.enabled:fail('TRILIUM_DELIVERY_DISABLED','Host delivery is disabled.')
        if not isinstance(operation_id,str) or operation_id!=operation_id.strip():fail('INPUT_INVALID','Invalid operation ID.')
        operation_id=text(operation_id,'operation_id')
        with self.store.transaction():
            if barrier is not None:barrier()
            self.store._admin(session)
            initial=self.intents.get(session,scope_id,intent_id=intent_id)
            if self.host_guard is not None:self.host_guard(session,scope_id,initial,TriliumConnections(self.store).get(session,scope_id,instance_id=initial['instance_id']))
            # Reserve the public operation even if preflight can confirm without
            # a write, so it cannot later be reused for a different intent.
            self.store._command(session,scope_id,'admin',operation_id,'trilium.delivery_request',
                {'intent_id':intent_id},lambda:{'request_id':identifier()})
        # A completed confirmation is replayable; otherwise this also performs
        # fresh preflight and handles a previous write whose response was lost.
        from .core import PlatformError
        confirmation='trilium-delivery-confirm:'+digest(intent_id)
        try:return self.intents.confirm(session,scope_id,intent_id=intent_id,operation_id=confirmation,resolver=self.resolver,before_commit=barrier)
        except PlatformError as exc:
            if exc.code!='TRILIUM_TARGET_NOT_CONFIRMED':raise
        created=False
        with self.store.transaction():
            intent,client=self._guard(session,scope_id,intent_id)
            def begin():
                nonlocal created
                if barrier is not None:barrier()
                # An unresolved prior attempt must be inspected, never resent
                # by opening another operation under a new name.
                rows=self.store.db.execute('SELECT a.id,(SELECT state FROM trilium_push_observations o WHERE o.attempt_id=a.id ORDER BY revision DESC LIMIT 1) AS state FROM trilium_push_attempts a WHERE a.scope_id=? AND a.intent_id=?',
                    (scope_id,intent_id)).fetchall()
                if any(row['state']!='expected_present' for row in rows):fail('TRILIUM_ATTEMPT_UNRESOLVED','Reconcile the existing attempt before another send.')
                key=identifier()
                self.store.db.execute('INSERT INTO trilium_push_attempts VALUES (?,?,?,?,?,?)',
                    (key,scope_id,intent_id,session.principal_id,operation_id,self.store.clock()))
                created=True
                return {'attempt_id':key}
            attempt=self.store._command(session,scope_id,'admin','trilium-delivery-begin:'+digest([operation_id,intent_id]),
                'trilium.begin_push',{'intent_id':intent_id},begin)
        error=None
        if created:
            def revalidate():
                with self.store.transaction():
                    self._guard(session,scope_id,intent_id)
                    if barrier is not None:barrier()
            try:client.compare_replace(note_id=intent['note_id'],expected_blob_id=intent['expected_blob_id'],
                expected_content=intent['expected_content'],content=intent['target_content'],before_write=revalidate)
            except ClientError as exc:error=exc.code
        result=self.reconcile(session,scope_id,attempt_id=attempt['attempt_id'],error_code=error,before_commit=barrier)
        if result['state']=='target_present' and result.get('knowledge_current',True):
            return self.intents.confirm(session,scope_id,intent_id=intent_id,operation_id=confirmation,resolver=self.resolver,before_commit=barrier)
        return result
