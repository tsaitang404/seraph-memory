"""One-shot identity CAS, durable uncertainty and atomic local confirmation.

Confirmation rebinds the existing mapping and imported decision overlay only.
No unlock flag is stored; ordinary sync derives current admission separately.
"""
import hashlib
import json
from .core import fail,text,digest,encode,identifier
from .client import ClientError
from .trilium_identity_intents import TriliumIdentityIntents
from .trilium_connector import TriliumConnector
from .trilium_mapping import TriliumMapping
from .trilium_html import decode,rewrite_identity
from .legacy_access import LegacyAccess
from .decision_executor import DecisionExecutor


class TriliumIdentityDelivery:
    def __init__(self,store,*,resolver=None,read_enabled=False,write_enabled=False):
        if type(write_enabled) is not bool or (write_enabled and not read_enabled):
            raise ValueError('Explicit host read and write gates required')
        self.intents=TriliumIdentityIntents(store,resolver=resolver,read_enabled=read_enabled)
        self.store,self.resolver,self.read_enabled,self.write_enabled=store,resolver,read_enabled,write_enabled

    def _context(self):
        with self.store._lock:
            if self.store.db.in_transaction:fail('TRILIUM_IDENTITY_REVIEW_CONTEXT','Observe outside caller transactions.')

    def _operation(self,value):
        if not isinstance(value,str) or value!=value.strip():fail('INPUT_INVALID','Use a stable operation ID.')
        return text(value,'operation_id')

    def _intent(self,session,scope,key):
        self.intents._authority(session,scope)
        row=self.store.db.execute('SELECT * FROM trilium_identity_reviews WHERE id=? AND scope_id=?',(key,scope)).fetchone()
        if row is None:fail('NOT_FOUND','Identity review intent unavailable.')
        value=dict(row)
        if digest([value['expected_content'],value['target_content']])!=value['content_digest']:
            fail('TRILIUM_IDENTITY_REVIEW_INTEGRITY','Review content differs from its immutable fingerprint.')
        return value

    def _guard(self,session,scope,intent):
        if self.store.db.execute('SELECT 1 FROM trilium_identity_review_cancellations WHERE review_id=?',(intent['id'],)).fetchone():
            fail('TRILIUM_IDENTITY_REVIEW_CANCELLED','Reuse the cancellation receipt; this review cannot be sent.')
        payload=dict(mapping_id=intent['mapping_id'],expected_revision=intent['mapping_revision'],plan_digest=intent['plan_digest'],
            configuration_revision=intent['configuration_revision'],decision_source_id=intent['decision_source_id'],
            decision_source_revision=intent['decision_source_revision'])
        plan,config,baseline,snapshot=self.intents._inputs(session,scope,payload,review_id=intent['id'])
        if (plan['mapping']['entity_id']!=intent['original_entity_id'] or plan['canonical_entity_id']!=intent['canonical_entity_id']
                or plan['binding_event_id']!=intent['binding_event_id'] or digest(plan['members'])!=intent['component_digest']
                or encode(snapshot['version'])!=intent['platform_version_json'] or encode(snapshot['document'])!=intent['document_json']
                or baseline['manual_hash']!=intent['manual_hash'] or baseline['remote_revision']!=intent['expected_blob_id']):
            fail('REVISION_CONFLICT','Identity review inputs changed; do not send or confirm stale content.')
        try:
            expected=decode(intent['expected_content'])
            target=rewrite_identity(intent['expected_content'],snapshot['document'],expected_entity_id=intent['original_entity_id'])
        except ClientError as error:fail(error.code,'Review rich text is invalid.')
        if (encode(expected.document)!=baseline['document_json'] or target!=intent['target_content']
                or hashlib.sha256(expected.manual_html.encode()).hexdigest()!=intent['manual_hash']
                or hashlib.sha256(decode(target).manual_html.encode()).hexdigest()!=intent['manual_hash']):
            fail('TRILIUM_IDENTITY_REVIEW_INTEGRITY','Review document differs from the pinned baseline.')
        values=config['values']
        return TriliumConnector(values['endpoint'],intent['instance_id'],values['credential_ref'],self.resolver,
            timeout=values['timeout'],allow_writes=self.write_enabled)

    def _confirmed(self,scope,intent):
        row=self.store.db.execute('SELECT * FROM trilium_identity_review_confirmations WHERE review_id=? AND scope_id=?',
            (intent['id'],scope)).fetchone()
        if row is None:return None
        baseline=self.store.db.execute('SELECT * FROM trilium_sync_baselines WHERE mapping_id=? AND revision=? AND scope_id=?',
            (row['mapping_id'],row['mapping_revision'],scope)).fetchone()
        mapping=self.store.db.execute('SELECT instance_id,note_id FROM trilium_sync_maps WHERE id=? AND scope_id=?',
            (intent['mapping_id'],scope)).fetchone()
        if (row['mapping_id']!=intent['mapping_id'] or row['mapping_revision']!=intent['mapping_revision']+1 or baseline is None
                or mapping is None or mapping['instance_id']!=intent['instance_id'] or mapping['note_id']!=intent['note_id']
                or baseline['document_json']!=intent['document_json'] or baseline['manual_hash']!=intent['manual_hash']
                or baseline['remote_revision']!=row['remote_blob_id']):
            fail('MAPPING_INTEGRITY','Stored confirmation does not match its exact baseline.')
        return {'review_id':intent['id'],'mapping_id':row['mapping_id'],'mapping_revision':row['mapping_revision'],
            'state':'confirmed','confirmation_is_historical':True,'sync_resumed':False}

    def _attempt(self,scope,key):
        return self.store.db.execute('SELECT id FROM trilium_identity_review_attempts WHERE review_id=? AND scope_id=?',(key,scope)).fetchone()

    def _observation(self,session,scope,intent,state,observation,error=None):
        # Host-owned fixed codes only; never retain raw exception strings.
        if error not in (None,'TRILIUM_TRANSPORT_ERROR','TRILIUM_NOTE_CHANGED','TRILIUM_REMOTE_ERROR',
                'TRILIUM_RESPONSE_INVALID','TRILIUM_AUTHENTICATION','TRILIUM_FORBIDDEN','TRILIUM_NOTE_UNAVAILABLE',
                'TRILIUM_REMOTE_WRITES_DISABLED'):error='TRILIUM_REQUEST_FAILED'
        with self.store.transaction():
            self.intents._authority(session,scope)
            attempt=self._attempt(scope,intent['id'])
            if attempt is None:return
            rev=self.store.db.execute('SELECT COALESCE(MAX(revision),0)+1 FROM trilium_identity_review_observations WHERE attempt_id=?',(attempt[0],)).fetchone()[0]
            metadata={} if observation is None else dict(note_id=observation.note_id,blob_id=observation.blob_id,
                content_hash=observation.content_hash,binding_id=observation.binding_id)
            self.store.db.execute('INSERT INTO trilium_identity_review_observations VALUES (?,?,?,?,?,?,?,?)',
                (attempt[0],rev,scope,state,encode(metadata),error,session.principal_id,self.store.clock()))

    def confirm(self,session,scope_id,*,review_id,expected_content_digest,operation_id):
        """Fresh observation or historical receipt; never sends a remote write."""
        self._context()
        operation_id=self._operation(operation_id)
        review_id=text(review_id,'review_id');expected_content_digest=text(expected_content_digest,'expected_content_digest')
        payload=dict(review_id=review_id,expected_content_digest=expected_content_digest)
        with self.store.transaction():
            intent=self._intent(session,scope_id,review_id)
            if expected_content_digest!=intent['content_digest']:fail('REVISION_CONFLICT','Review the exact staged content.')
            old=self.intents._receipt(session,scope_id,operation_id,'trilium.identity_review_confirm',payload)
            if old is not None:return old
            done=self._confirmed(scope_id,intent)
            if done is not None:return self.store._command(session,scope_id,'admin',operation_id,'trilium.identity_review_confirm',payload,lambda:done)
            if not self.read_enabled:fail('TRILIUM_HOST_READ_DISABLED','Host observations are disabled.')
            client=self._guard(session,scope_id,intent)
        try:current=client.observe(intent['note_id'])
        except ClientError as error:
            self._observation(session,scope_id,intent,'unavailable',None,error.code)
            fail(error.code,'Existing note could not be observed; the attempt remains unresolved.')
        state=('target_present' if current.content==intent['target_content'] else
            'expected_present' if current.content==intent['expected_content'] and current.blob_id==intent['expected_blob_id'] else 'conflict')
        self._observation(session,scope_id,intent,state,current)
        if state!='target_present':
            return {'review_id':review_id,'state':state,'mapping_changed':False,'sync_resumed':False}
        def action():
            existing=self._confirmed(scope_id,intent)
            if existing is not None:return existing
            self._guard(session,scope_id,intent)
            from .trilium_note_role_steps import begin_step,finish_step
            role_context=begin_step(self.store,session,scope_id,intent['mapping_id'])
            access=LegacyAccess(self.store);batch=access._batch(session,scope_id,intent['instance_id'])
            executor=DecisionExecutor(self.store);key='note:'+intent['note_id']
            if intent['binding_event_id'] is not None:
                previous=self.store.db.execute('SELECT review_id FROM migration_decision_events WHERE id=? AND scope_id=?',
                    (intent['binding_event_id'],scope_id)).fetchone()
                if previous is None or previous[0] not in (key,'invalid:'+key):fail('MAPPING_INTEGRITY','Original note decision is unavailable.')
                key=previous[0]
            executor._append(session,batch,key,'bind_entity',intent['canonical_entity_id'],intent['plan_digest'],
                {'identity_review_id':review_id,'decision_source_id':intent['decision_source_id'],
                 'decision_source_revision':intent['decision_source_revision'],'reason':intent['reason']},
                intent['binding_event_id'],operation_id)
            self.store.db.execute('UPDATE trilium_sync_maps SET entity_id=? WHERE id=? AND scope_id=?',
                (intent['canonical_entity_id'],intent['mapping_id'],scope_id))
            next_revision=intent['mapping_revision']+1
            TriliumMapping(self.store)._append(session,scope_id,intent['mapping_id'],next_revision,
                json.loads(intent['document_json']),current.blob_id,decode(intent['target_content']).manual_html,operation_id)
            self.store.db.execute('INSERT INTO trilium_identity_review_confirmations VALUES (?,?,?,?,?,?,?,?)',
                (review_id,scope_id,intent['mapping_id'],next_revision,current.blob_id,session.principal_id,operation_id,self.store.clock()))
            self.store._event(scope_id,'trilium_mapping',intent['mapping_id'],next_revision,
                'trilium.identity_review_confirmed',operation_id)
            finish_step(self.store,session,scope_id,role_context,kind='trilium.identity_review_confirm',payload=payload,operation_id=operation_id)
            return self._confirmed(scope_id,intent)
        with self.store.transaction():
            self.intents._authority(session,scope_id)
            return self.store._command(session,scope_id,'admin',operation_id,'trilium.identity_review_confirm',payload,action)

    def send(self,session,scope_id,*,review_id,expected_content_digest,operation_id):
        self._context()
        operation_id=self._operation(operation_id)
        if not self.write_enabled:fail('TRILIUM_DELIVERY_DISABLED','Host identity delivery is disabled.')
        review_id=text(review_id,'review_id');expected_content_digest=text(expected_content_digest,'expected_content_digest')
        payload=dict(review_id=review_id,expected_content_digest=expected_content_digest)
        with self.store.transaction():
            intent=self._intent(session,scope_id,review_id)
            if intent['content_digest']!=expected_content_digest:fail('REVISION_CONFLICT','Review the exact staged content.')
            self.store._command(session,scope_id,'admin',operation_id,'trilium.identity_review_request',payload,lambda:payload)
            done=self._confirmed(scope_id,intent)
            if done is not None:return done
            self._guard(session,scope_id,intent)
        confirmation='trilium-identity-confirm:'+digest(review_id)
        state=self.confirm(session,scope_id,review_id=review_id,expected_content_digest=expected_content_digest,operation_id=confirmation)
        if state['state']!='expected_present':return state
        created=False
        with self.store.transaction():
            self.intents._authority(session,scope_id)
            done=self._confirmed(scope_id,intent)
            if done is not None:return done
            client=self._guard(session,scope_id,intent)
            if self._attempt(scope_id,review_id) is None:
                self.store.db.execute('INSERT INTO trilium_identity_review_attempts VALUES (?,?,?,?,?,?)',
                    (identifier(),review_id,scope_id,session.principal_id,operation_id,self.store.clock()))
                created=True
        if created:
            def barrier():
                with self.store.transaction():
                    self._intent(session,scope_id,review_id);self._guard(session,scope_id,intent)
            try:client.compare_replace(note_id=intent['note_id'],expected_blob_id=intent['expected_blob_id'],
                expected_content=intent['expected_content'],content=intent['target_content'],before_write=barrier)
            except ClientError as error:self._observation(session,scope_id,intent,'unavailable',None,error.code)
        return self.confirm(session,scope_id,review_id=review_id,expected_content_digest=expected_content_digest,operation_id=confirmation)
