"""Durable reviewed push proposals. This module never sends remote writes."""
import json
import hashlib
from .core import fail,identifier,revision,text,digest,encode,PlatformError
from .client import ClientError
from .trilium_mapping import TriliumMapping
from .trilium_connections import TriliumConnections
from .trilium_html import rewrite,decode
from .privacy import credential_like
from .trilium_connector import TriliumObservation,TriliumConnector


class TriliumWriteIntents:
    def __init__(self,store):self.store=store

    def get(self,session,scope_id,*,intent_id):
        with self.store.transaction():
            self.store._authorize(session,scope_id,'read')
            row=self.store.db.execute('SELECT * FROM trilium_write_intents WHERE id=? AND scope_id=?',(intent_id,scope_id)).fetchone()
            if row is None:fail('NOT_FOUND','Write intent is unavailable.')
            result=dict(row)
            if digest([result['expected_content'],result['target_content']])!=result['content_digest']:
                fail('TRILIUM_INTENT_INTEGRITY','Intent content differs.')
            return result

    def classify_observation(self,session,scope_id,*,intent_id,observation):
        """Recovery diagnosis only; never marks an intent sent or acknowledged.

        The host must supply an observation obtained through its configured
        connector. A DTO is not cryptographic proof of remote provenance.
        """
        intent=self.get(session,scope_id,intent_id=intent_id)
        try:
            valid=(isinstance(observation,TriliumObservation) and observation.binding_id==intent['binding_id']
                and observation.note_id==intent['note_id'] and isinstance(observation.content,str)
                and len(observation.content.encode())<=1048576
                and hashlib.sha256(observation.content.encode()).hexdigest()==observation.content_hash)
        except UnicodeError:valid=False
        if not valid:
            fail('TRILIUM_OBSERVATION_MISMATCH','Observe the same bound destination.')
        state=('target_present' if observation.content==intent['target_content'] else
            'expected_present' if observation.content==intent['expected_content'] and observation.blob_id==intent['expected_blob_id']
            else 'conflict')
        return {'intent_id':intent_id,'state':state,'applied':False,'baseline_advanced':False}

    def confirm(self,session,scope_id,*,intent_id,operation_id,resolver,before_commit=None):
        """Re-observe through the bound connector, then atomically acknowledge.

        No remote write is sent. A lost confirmation response is replayed from
        the authorized operation receipt before making another network request.
        """
        if not isinstance(operation_id,str) or operation_id!=operation_id.strip():
            fail('INPUT_INVALID','Operation ID must not contain surrounding whitespace.')
        operation_id=text(operation_id,'operation_id')
        payload={'intent_id':intent_id}
        with self.store.transaction():
            principal=self.store._admin(session)
            self.store._authorize(session,scope_id,'write')
            previous=self.store.db.execute('SELECT 1 FROM operations WHERE workspace_id=? AND principal_id=? AND operation_id=?',
                (principal['workspace_id'],principal['id'],operation_id)).fetchone()
            if previous:
                return self.store._command(session,scope_id,'admin',operation_id,'trilium.confirm_push',payload,
                    lambda:fail('OPERATION_STATE_CHANGED','Receipt changed.'))
        mapping=TriliumMapping(self.store)
        registry=TriliumConnections(self.store)

        def validate():
            intent=self.get(session,scope_id,intent_id=intent_id)
            current=mapping.get(session,scope_id,mapping_id=intent['mapping_id'])
            mapping._writable(scope_id,current,session=session,mapping_id=current['id'])
            if current['revision']!=intent['mapping_revision']:fail('REVISION_CONFLICT','Mapping changed.')
            configured=registry.get(session,scope_id,instance_id=intent['instance_id'])
            if (configured['revision']!=intent['configuration_revision'] or not configured['values']['enabled']
                    or configured['values']['binding_id']!=intent['binding_id']):
                fail('TRILIUM_CONNECTION_INACTIVE','Connection changed or is inactive.')
            snapshot=mapping.snapshot(session,scope_id,current['entity_id'])
            if digest(snapshot['version'])!=digest(json.loads(intent['platform_version_json'])):
                fail('TRILIUM_INTENT_STALE','Knowledge changed after staging.')
            return intent,configured

        with self.store.transaction():intent,configured=validate()
        values=configured['values']
        connector=TriliumConnector(values['endpoint'],intent['instance_id'],values['credential_ref'],resolver,timeout=values['timeout'])
        observation=connector.observe(intent['note_id'])
        with self.store.transaction():
            self.store._admin(session)
            def action():
                current,_=validate()
                if before_commit is not None:before_commit()
                diagnosed=self.classify_observation(session,scope_id,intent_id=intent_id,observation=observation)
                if diagnosed['state']!='target_present':fail('TRILIUM_TARGET_NOT_CONFIRMED','Remote target is not present.')
                prepared=mapping.prepare_html(session,scope_id,mapping_id=current['mapping_id'],
                    expected_revision=current['mapping_revision'],raw_content=observation.content,
                    remote_revision=observation.blob_id,operation_id='trilium-confirm-observe:'+digest(operation_id))
                if prepared['plan']['status']!='unchanged':fail('TRILIUM_NOT_CONVERGED','Fresh documents differ.')
                acknowledged=mapping.acknowledge(session,scope_id,plan_id=prepared['plan_id'],
                    expected_revision=current['mapping_revision'],operation_id='trilium-confirm-ack:'+digest(operation_id))
                return {'intent_id':intent_id,'state':'confirmed','baseline_advanced':True,**acknowledged}
            return self.store._command(session,scope_id,'admin',operation_id,'trilium.confirm_push',payload,action)

    def stage(self,session,scope_id,*,plan_id,configuration_revision,reason,operation_id):
        revision(configuration_revision);reason=text(reason,'reason',2000)
        if credential_like(reason):fail('INPUT_INVALID','Do not store credentials in a reason.')
        payload=dict(plan_id=plan_id,configuration_revision=configuration_revision,reason=reason)
        with self.store.transaction():
            self.store._admin(session)
            def action():
                prepared=self.store.db.execute('SELECT * FROM trilium_sync_plans WHERE id=? AND scope_id=?',(plan_id,scope_id)).fetchone()
                if prepared is None:fail('NOT_FOUND','Plan is unavailable.')
                mapping=TriliumMapping(self.store)
                current=mapping.get(session,scope_id,mapping_id=prepared['mapping_id'])
                mapping._writable(scope_id,current,session=session,mapping_id=current['id'])
                if current['revision']!=prepared['mapping_revision']:fail('REVISION_CONFLICT','Mapping changed.')
                configured=TriliumConnections(self.store).get(session,scope_id,instance_id=current['instance_id'])
                if configured['revision']!=configuration_revision:fail('REVISION_CONFLICT','Connection changed.')
                if self.store.db.execute('SELECT 1 FROM trilium_write_intents WHERE scope_id=? AND plan_id=? AND configuration_revision=?',
                        (scope_id,plan_id,configuration_revision)).fetchone():
                    fail('TRILIUM_INTENT_EXISTS','Reuse the existing intent for this plan and configuration.')
                snapshot=mapping.snapshot(session,scope_id,current['entity_id'])
                if digest(snapshot['version'])!=digest(json.loads(prepared['platform_version_json'])):
                    fail('TRILIUM_PLAN_STALE','Knowledge changed after observation.')
                plan=json.loads(prepared['plan_json'])
                if (plan['direction']!='push' or plan['status']!='blocked' or plan['conflicts'] or plan['review']
                        or plan['blocker']!='REMOTE_COMPARE_AND_SET_REQUIRED'
                        or digest(plan['merged'])!=digest(snapshot['document'])):
                    fail('TRILIUM_PUSH_REQUIRES_REVIEW','Only a pure conflict-free platform push can be staged.')
                observed=mapping.get_html_observation(session,scope_id,plan_id=plan_id)
                entities={}
                for row in self.store.db.execute('SELECT id FROM trilium_sync_maps WHERE scope_id=? AND instance_id=?',
                        (scope_id,current['instance_id'])).fetchall():
                    try:bound=mapping._get(session,scope_id,row['id'])
                    except PlatformError as exc:
                        if exc.code=='TRILIUM_MAPPING_STALE':continue
                        raise
                    entities[bound['note_id']]=bound['entity_id']
                try:
                    target=rewrite(observed['content'],plan['merged'],note_entities=entities)
                    before=decode(observed['content'],note_entities=entities)
                    after=decode(target,note_entities=entities)
                    if digest(after.document)!=digest(plan['merged']) or before.manual_html!=after.manual_html:
                        fail('TRILIUM_PUSH_REQUIRES_REVIEW','Manual region changed.')
                except ClientError as exc:fail(exc.code,'Managed HTML needs review.')
                if len(target.encode())+len(observed['content'].encode())>1048576:
                    fail('TRILIUM_PUSH_TOO_LARGE','Complete expected and target contents exceed protocol limit.')
                key=identifier()
                args=(key,scope_id,plan_id,current['id'],current['revision'],current['instance_id'],configuration_revision,
                    configured['values']['binding_id'],encode(snapshot['version']),current['note_id'],prepared['remote_revision'],
                    observed['content'],target,digest([observed['content'],target]),session.principal_id,operation_id,reason,self.store.clock())
                self.store.db.execute('INSERT INTO trilium_write_intents VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)',args)
                return {'intent_id':key,'state':'staged','remote_write_enabled':False}
            return self.store._command(session,scope_id,'write',operation_id,'trilium.stage_push',payload,action)
