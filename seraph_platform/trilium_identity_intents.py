"""Explicit existing-note review staging. No delivery or sync-resume authority.

The host read gate is independent of local administrator authorization. Complete
rich text stays in the private database; public receipts contain metadata only.
"""
import hashlib
import json
from .core import fail,text,revision,digest,encode,identifier
from .client import ClientError
from .privacy import credential_like
from .trust import EvidenceTrust
from .migration_quarantine import source_held
from .trilium_connections import TriliumConnections
from .trilium_connector import TriliumConnector
from .trilium_mapping import TriliumMapping
from .trilium_identity_review import TriliumIdentityReview
from .trilium_html import rewrite_identity,decode


class TriliumIdentityIntents:
    def __init__(self,store,*,resolver=None,read_enabled=False):
        if type(read_enabled) is not bool or (read_enabled and not callable(resolver)):
            raise ValueError('Explicit host read gate and resolver required')
        self.store,self.resolver,self.read_enabled=store,resolver,read_enabled

    def _authority(self,session,scope):
        self.store._admin(session)
        for permission in ('read','write','accept'):self.store._authorize(session,scope,permission)

    def _receipt(self,session,scope,operation,kind,payload):
        principal=self.store._admin(session)
        if self.store.db.execute('SELECT 1 FROM operations WHERE workspace_id=? AND principal_id=? AND operation_id=?',
                (principal['workspace_id'],session.principal_id,operation)).fetchone():
            return self.store._command(session,scope,'admin',operation,kind,payload,
                lambda:fail('OPERATION_STATE_CHANGED','Review receipt changed.'))

    def _inputs(self,session,scope,payload,*,review_id=None):
        self._authority(session,scope)
        self.store.get_source(session,scope,payload['decision_source_id'],payload['decision_source_revision'])
        proof=EvidenceTrust(self.store).source_get(session,scope,payload['decision_source_id'])
        if (proof['status']!='verified' or proof.get('source_revision')!=payload['decision_source_revision']
                or proof['lineage']['model_derived'] or proof['lineage']['invalid_ancestor']
                or source_held(self.store,scope,payload['decision_source_id'])):
            fail('IDENTITY_REVIEW_REQUIRED','Use current verified independent review evidence.')
        reader=self.store.open_reader()
        try:
            plan=TriliumIdentityReview(reader).preview(session,scope,mapping_id=payload['mapping_id'],expected_revision=payload['expected_revision'])
        finally:reader.close()
        if review_id is not None:
            # Only this exact durable attempt may be excluded from its own
            # revalidation. Every other pending remote effect remains a blocker.
            own=self.store.db.execute('SELECT id FROM trilium_identity_review_attempts WHERE review_id=? AND scope_id=?',
                (review_id,scope)).fetchone()
            if own and own[0] in plan['sync_interlock']['unresolved_identity_review_attempt_ids']:
                lock=plan['sync_interlock']
                lock['unresolved_identity_review_attempt_ids'].remove(own[0])
                lock['blocked']=bool(lock['unresolved_push_attempt_ids'] or lock['unresolved_adoption_attempt_ids'] or lock['unresolved_identity_review_attempt_ids'])
                if not lock['blocked']:plan['blockers'].remove('SYNCHRONIZATION_IN_FLIGHT')
                plan['execution_available']=not plan['blockers']
                del plan['plan_digest'];plan['plan_digest']=digest(plan)
        if plan['plan_digest']!=payload['plan_digest']:fail('REVISION_CONFLICT','Review a fresh complete mapping preview.')
        if plan['blockers']:
            fail('IDENTITY_REVIEW_REQUIRED','Resolve identity, endpoint, competing-note and synchronization blockers first.')
        mapping=plan['mapping']
        if self.store.db.execute('''SELECT 1 FROM trilium_identity_reviews r
                WHERE r.scope_id=? AND r.mapping_id=? AND r.mapping_revision=? AND r.id<>? AND NOT EXISTS
                (SELECT 1 FROM trilium_identity_review_cancellations c WHERE c.review_id=r.id)''',
                (scope,mapping['id'],mapping['revision'],review_id or '')).fetchone():
            fail('TRILIUM_IDENTITY_REVIEW_EXISTS','Reuse the existing review intent for this mapping revision.')
        config=TriliumConnections(self.store).get(session,scope,instance_id=mapping['instance_id'])
        if (config['revision']!=payload['configuration_revision'] or not config['values']['enabled']
                or config['values']['mode']!='read_write'):
            fail('TRILIUM_WRITES_DISABLED','Use the reviewed current writable connection.')
        baseline=self.store.db.execute('SELECT * FROM trilium_sync_baselines WHERE mapping_id=? AND revision=? AND scope_id=?',
                (mapping['id'],mapping['revision'],scope)).fetchone()
        snapshot=TriliumMapping(self.store).snapshot(session,scope,plan['canonical_entity_id'])
        return plan,config,dict(baseline),snapshot

    def stage(self,session,scope_id,*,mapping_id,expected_revision,plan_digest,configuration_revision,
              decision_source_id,decision_source_revision,reason,operation_id):
        with self.store._lock:
            if self.store.db.in_transaction:
                fail('TRILIUM_IDENTITY_REVIEW_CONTEXT','Stage outside caller transactions so host observation holds no writer lock.')
        payload=dict(mapping_id=text(mapping_id,'mapping_id'),expected_revision=revision(expected_revision),
            plan_digest=text(plan_digest,'plan_digest'),configuration_revision=revision(configuration_revision),
            decision_source_id=text(decision_source_id,'decision_source_id'),decision_source_revision=revision(decision_source_revision),
            reason=text(reason,'reason',1500))
        if credential_like(reason):fail('CREDENTIAL_CONTENT','Do not retain credentials in review reasons.')
        if not isinstance(operation_id,str) or operation_id!=operation_id.strip():fail('INPUT_INVALID','Use a stable operation ID.')
        operation_id=text(operation_id,'operation_id')
        with self.store.transaction():
            self._authority(session,scope_id)
            old=self._receipt(session,scope_id,operation_id,'trilium.identity_review_stage',payload)
            if old is not None:return old
            inputs=self._inputs(session,scope_id,payload)
        if not self.read_enabled:fail('TRILIUM_HOST_READ_DISABLED','Host observations are disabled.')
        plan,config,baseline,snapshot=inputs
        values=config['values'];mapping=plan['mapping']
        client=TriliumConnector(values['endpoint'],mapping['instance_id'],values['credential_ref'],self.resolver,
            timeout=values['timeout'],allow_writes=False)
        try:
            observed=client.observe(mapping['note_id']);parsed=decode(observed.content)
            # Never overwrite unsynchronized managed edits or opaque manual changes.
            if (digest(parsed.document)!=digest(json.loads(baseline['document_json']))
                    or hashlib.sha256(parsed.manual_html.encode()).hexdigest()!=baseline['manual_hash']
                    or observed.blob_id!=baseline['remote_revision']):
                fail('TRILIUM_IDENTITY_REMOTE_CHANGED','Reconcile the exact existing note before identity review.')
            target=rewrite_identity(observed.content,snapshot['document'],expected_entity_id=mapping['entity_id'])
            if decode(target).manual_html!=parsed.manual_html:
                fail('TRILIUM_IDENTITY_CONTENT_CHANGED','The complete manual region must be retained.')
        except ClientError as error:fail(error.code,'Existing note observation or rich-text validation failed.')
        if len(observed.content.encode())+len(target.encode())>900000:
            fail('TRILIUM_IDENTITY_REVIEW_TOO_LARGE','Retain complete rich text without truncation.')
        def action():
            if digest(self._inputs(session,scope_id,payload))!=digest(inputs):
                fail('REVISION_CONFLICT','Review inputs changed during host observation.')
            key=identifier()
            row=dict(id=key,scope_id=scope_id,mapping_id=mapping['id'],mapping_revision=mapping['revision'],
                instance_id=mapping['instance_id'],note_id=mapping['note_id'],original_entity_id=mapping['entity_id'],
                canonical_entity_id=plan['canonical_entity_id'],binding_event_id=plan['binding_event_id'],
                component_digest=digest(plan['members']),plan_digest=plan['plan_digest'],platform_version_json=encode(snapshot['version']),
                configuration_revision=configuration_revision,expected_blob_id=observed.blob_id,expected_content=observed.content,
                target_content=target,content_digest=digest([observed.content,target]),document_json=encode(snapshot['document']),
                manual_hash=baseline['manual_hash'],decision_source_id=payload['decision_source_id'],decision_source_revision=payload['decision_source_revision'],
                reason=payload['reason'],principal_id=session.principal_id,operation_id=operation_id,created_at=self.store.clock())
            self.store.db.execute('INSERT INTO trilium_identity_reviews ('+','.join(row)+') VALUES ('+','.join(':'+key for key in row)+')',row)
            return {'review_id':key,'mapping_id':mapping['id'],'state':'staged','content_digest':row['content_digest'],
                    'remote_write_sent':False,'sync_resumed':False}
        return self.store._command(session,scope_id,'admin',operation_id,'trilium.identity_review_stage',payload,action)

    def get(self,session,scope_id,*,review_id):
        review_id=text(review_id,'review_id')
        with self.store.transaction(read_only=True):
            self.store._admin(session);self.store._authorize(session,scope_id,'read')
            row=self.store.db.execute('SELECT * FROM trilium_identity_reviews WHERE id=? AND scope_id=?',(review_id,scope_id)).fetchone()
            if row is None:fail('NOT_FOUND','Review intent unavailable.')
            if digest([row['expected_content'],row['target_content']])!=row['content_digest']:
                fail('TRILIUM_IDENTITY_REVIEW_INTEGRITY','Review content changed.')
            attempt=self.store.db.execute('SELECT id FROM trilium_identity_review_attempts WHERE review_id=? AND scope_id=?',(review_id,scope_id)).fetchone()
            confirmed=self.store.db.execute('SELECT 1 FROM trilium_identity_review_confirmations WHERE review_id=? AND scope_id=?',(review_id,scope_id)).fetchone()
            cancelled=self.store.db.execute('SELECT 1 FROM trilium_identity_review_cancellations WHERE review_id=? AND scope_id=?',(review_id,scope_id)).fetchone()
            state='confirmed' if confirmed else 'cancelled' if cancelled else 'attempted' if attempt else 'staged'
            observed=self.store.db.execute('''SELECT revision,state,error_code,created_at FROM trilium_identity_review_observations
                WHERE attempt_id=? ORDER BY revision DESC LIMIT 1''',(attempt[0],)).fetchone() if attempt else None
            return {key:row[key] for key in ('id','mapping_id','mapping_revision','original_entity_id','canonical_entity_id',
                'plan_digest','content_digest','configuration_revision','created_at')}|{'review_id':row['id'],'state':state,
                    'latest_observation':dict(observed) if observed else None,'sync_resumed':False}

    def cancel(self,session,scope_id,*,review_id,expected_content_digest,reason,operation_id):
        payload=dict(review_id=text(review_id,'review_id'),expected_content_digest=text(expected_content_digest,'expected_content_digest'),reason=text(reason,'reason',1500))
        if credential_like(reason):fail('CREDENTIAL_CONTENT','Do not retain credentials in review reasons.')
        def action():
            self._authority(session,scope_id)
            intent=self.get(session,scope_id,review_id=review_id)
            if intent['content_digest']!=expected_content_digest:fail('REVISION_CONFLICT','Review the exact staged content first.')
            if intent['state']!='staged':fail('TRILIUM_IDENTITY_REVIEW_NOT_CANCELLABLE','Only an unattempted review can be cancelled.')
            self.store.db.execute('INSERT INTO trilium_identity_review_cancellations VALUES (?,?,?,?,?,?)',
                (review_id,scope_id,reason,session.principal_id,operation_id,self.store.clock()))
            return {'review_id':review_id,'state':'cancelled','remote_write_sent':False,'sync_resumed':False}
        with self.store.transaction():
            self._authority(session,scope_id)
            return self.store._command(session,scope_id,'admin',operation_id,'trilium.identity_review_cancel',payload,action)

    def list(self,session,scope_id,*,mapping_id,after=None,limit=50):
        mapping_id=text(mapping_id,'mapping_id')
        if type(limit) is not int or not 1<=limit<=100:fail('INPUT_INVALID','Use a page limit from 1 to 100.')
        with self.store.transaction(read_only=True):
            self.store._admin(session);self.store._authorize(session,scope_id,'read')
            if not self.store.db.execute('SELECT 1 FROM trilium_sync_maps WHERE id=? AND scope_id=?',(mapping_id,scope_id)).fetchone():
                fail('NOT_FOUND','Mapping unavailable.')
            seek='';args=[scope_id,mapping_id]
            if after is not None:
                after=text(after,'after')
                previous=self.store.db.execute('SELECT created_at,id FROM trilium_identity_reviews WHERE id=? AND scope_id=? AND mapping_id=?',
                    (after,scope_id,mapping_id)).fetchone()
                if previous is None:fail('INPUT_INVALID','Use a review cursor from this mapping.')
                seek=' AND (r.created_at,r.id)>(?,?)';args+=list(previous)
            # Do not load private rich text into the inventory response.
            rows=self.store.db.execute('''SELECT r.id AS review_id,r.mapping_revision,r.content_digest,r.created_at,
                CASE WHEN EXISTS(SELECT 1 FROM trilium_identity_review_confirmations WHERE review_id=r.id) THEN 'confirmed'
                WHEN EXISTS(SELECT 1 FROM trilium_identity_review_cancellations WHERE review_id=r.id) THEN 'cancelled'
                WHEN EXISTS(SELECT 1 FROM trilium_identity_review_attempts WHERE review_id=r.id) THEN 'attempted'
                ELSE 'staged' END AS state FROM trilium_identity_reviews r WHERE r.scope_id=? AND r.mapping_id=?'''
                +seek+' ORDER BY r.created_at,r.id LIMIT ?',(*args,limit+1)).fetchall()
            items=[dict(row) for row in rows[:limit]]
            return {'mapping_id':mapping_id,'items':items,'has_more':len(rows)>limit,
                    'cursor':items[-1]['review_id'] if items else after}
