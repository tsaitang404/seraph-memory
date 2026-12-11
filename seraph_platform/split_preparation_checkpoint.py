"""Bounded protection and append-only local knowledge-preparation compensation.

Snapshots are evidence, never authority to split aliases or overwrite new work.
Retained interpretation rows and expired lease generations cannot be deleted.
"""
import json
from functools import lru_cache
from pathlib import Path
from .core import digest,encode,fail,text
from .assertion_interpretation import AssertionInterpretation
from .entity_redirects import EntityRedirects
from .assertion_identity import _aliases
from .trust import EvidenceTrust


def _embedding_payload_shape(payload):
    expected={'assertion_id','expected_assertion_revision','expected_model_revision','assertion_revision','evidence_epoch'}
    if not isinstance(payload,dict):return False
    if 'endpoint_review_digest' in payload:
        value=payload['endpoint_review_digest']
        if type(value) is not str or len(value)!=64 or any(c not in '0123456789abcdef' for c in value):return False
        expected.add('endpoint_review_digest')
    return set(payload)==expected


@lru_cache(maxsize=1)
def _receipt_guard_definitions():
    sql=Path(__file__).with_name('schema.sql').read_text()
    names=('immutable_outbox_update','immutable_outbox_delete','immutable_operations_update','immutable_operations_delete')
    return {name:'CREATE TRIGGER '+name+sql.split('CREATE TRIGGER '+name,1)[1].split('END;',1)[0]+'END' for name in names}


def receipt_ledger_intact(store):
    expected=_receipt_guard_definitions()
    actual={r['name']:r['sql'] for r in store.db.execute("SELECT name,sql FROM sqlite_master WHERE type='trigger'") if r['name'] in expected}
    return actual==expected


def capture(store,session,scope,*,plans,entity_ids,protected_member_ids=None,allow_empty=False):
    if not store.db.in_transaction or store._transaction_token is None:
        fail('SPLIT_EXECUTION_CONTEXT','Capture preparation protection in a managed snapshot.')
    store._authorize(session,scope,'read')
    if (type(allow_empty) is not bool or type(plans) is not list
            or not (0 if allow_empty else 1)<=len(plans)<=2000 or len(entity_ids)>65
            or (not plans and not entity_ids)):
        fail('SPLIT_PLAN_LIMIT','Use a complete bounded preparation inventory.')
    if protected_member_ids is not None and (type(protected_member_ids) is not list or len(protected_member_ids)>1024
            or any(type(v) is not str or not v for v in protected_member_ids)
            or len(set(protected_member_ids))!=len(protected_member_ids)):
        fail('SPLIT_PLAN_LIMIT','Use a complete distinct bounded protected identity member inventory.')
    assertions=[];sources=set();edges=0;body_bytes=0;entities=set(entity_ids)|set(protected_member_ids or [])
    if len(entities)>1024:fail('SPLIT_PLAN_LIMIT','Complete protected identity inventory exceeds its budget.')
    resolver=EntityRedirects(store);trust=EvidenceTrust(store);lineage_cache={};lineage_visits=0
    for plan in sorted(plans,key=lambda p:(p['assertion_id'],p['assertion_revision'])):
        key,version=plan['assertion_id'],plan['assertion_revision']
        size=store.db.execute('SELECT length(CAST(body_json AS BLOB)) FROM assertion_revisions WHERE scope_id=? AND assertion_id=? AND revision=?',(scope,key,version)).fetchone()
        if size is None:fail('NOT_FOUND','Protected knowledge is unavailable.')
        body_bytes+=size[0]
        if body_bytes>800000:fail('SPLIT_PLAN_LIMIT','Complete preparation bodies exceed the shared budget.')
        count=len(store.db.execute('SELECT 1 FROM active_assertion_evidence WHERE scope_id=? AND assertion_id=? AND assertion_revision=? LIMIT 2001',
            (scope,key,version)).fetchall())
        if edges+count>2000:fail('SPLIT_PLAN_LIMIT','Complete preparation evidence exceeds its budget.')
        record=store.get_assertion(session,scope,key,version)
        meaning=AssertionInterpretation(store)._interpret_in_snapshot(scope,key,version)
        for endpoint in meaning['endpoints'].values():
            entities.update((endpoint['stored_entity_id'],endpoint['interpreted_entity_id']))
            if len(entities)>1024:fail('SPLIT_PLAN_LIMIT','Complete preparation endpoints exceed their budget.')
        refs=record['evidence'];edges+=len(refs)
        if edges>2000:fail('SPLIT_PLAN_LIMIT','Complete preparation evidence exceeds its budget.')
        lineage=[]
        for ref in refs:
            pair=(ref['source_id'],ref['source_revision'])
            if pair not in lineage_cache:
                lineage_cache[pair]=trust.lineage(scope,*pair);lineage_visits+=len(lineage_cache[pair]['visited'])
                if lineage_visits>10000:fail('SPLIT_PLAN_LIMIT','Complete preparation ancestry traversal exceeds its shared budget.')
            state=lineage_cache[pair]
            sources.update(state['visited'])
            if len(sources)>1024:fail('SPLIT_PLAN_LIMIT','Complete preparation ancestry exceeds its budget.')
            lineage.append(dict(source_id=ref['source_id'],source_revision=ref['source_revision'],
                digest=digest({k:sorted(v) if type(v) is set else v for k,v in state.items()})))
        review=store.db.execute('SELECT * FROM review_revisions WHERE scope_id=? AND assertion_id=? AND assertion_revision=? ORDER BY revision DESC LIMIT 1',(scope,key,version)).fetchone()
        head=store.db.execute('SELECT revision FROM review_heads WHERE scope_id=? AND assertion_id=?',(scope,key)).fetchone()
        accepted=store.db.execute('SELECT * FROM acceptances WHERE scope_id=? AND assertion_id=?',(scope,key)).fetchone()
        assertions.append(dict(assertion_id=key,assertion_revision=version,current_revision=record['current_revision'],
            body_fingerprint=meaning['body_fingerprint'],interpretation=meaning,evidence_digest=digest(refs),lineage_digest=digest(lineage),
            selected_review_revision=review['revision'] if review else 0,selected_review_digest=digest(dict(review)) if review else None,
            review_head_revision=head[0] if head else 0,acceptance=dict(accepted) if accepted else None))
    component=set()
    for entity in sorted(entities):
        component.update(_aliases(store,scope,resolver._resolve_in_snapshot(scope,entity)['canonical_id']))
        if len(component)>1024:fail('SPLIT_PLAN_LIMIT','Complete preparation identity component exceeds its budget.')
    entity_guards=[]
    key_count=0;key_bytes=0
    for entity in sorted(component|entities):
        resolution=resolver._resolve_in_snapshot(scope,entity)
        sizes=store.db.execute('SELECT length(namespace)+length(external_key) bytes FROM entity_keys WHERE scope_id=? AND entity_id=? LIMIT 1025',(scope,entity)).fetchall()
        key_count+=len(sizes);key_bytes+=sum(r['bytes'] for r in sizes)
        if key_count>1024 or key_bytes>800000:fail('SPLIT_PLAN_LIMIT','Complete preparation key inventory exceeds its shared budget.')
        keys=[dict(r) for r in store.db.execute('SELECT * FROM entity_keys WHERE scope_id=? AND entity_id=? ORDER BY namespace,external_key',(scope,entity))]
        entity_guards.append(dict(entity_id=entity,resolution=resolution,keys_digest=digest(keys),identity=trust._identity_state(session,scope,entity)))
    source_guards=[]
    from .migration_quarantine import source_held
    for source in sorted(sources):
        row=store.db.execute('''SELECT s.current_revision,coalesce(h.revision,0) attestation_revision FROM sources s
            LEFT JOIN source_attestation_heads h ON h.scope_id=s.scope_id AND h.source_id=s.id WHERE s.scope_id=? AND s.id=?''',(scope,source)).fetchone()
        if row is None:fail('NOT_FOUND','Protected source is unavailable.')
        source_guards.append(dict(source_id=source,**dict(row),migration_held=source_held(store,scope,source)))
    ids=encode(sorted({p['assertion_id'] for p in plans}))
    jobs=store.db.execute('''SELECT id,length(CAST(payload_json AS BLOB))+length(CAST(input_versions_json AS BLOB))+coalesce(length(CAST(result_json AS BLOB)),0) bytes
        FROM jobs WHERE scope_id=? AND kind IN ('knowledge.embed','knowledge.verify','knowledge.adjudicate','knowledge.reconcile')
        AND json_extract(payload_json,'$.assertion_id') IN (SELECT value FROM json_each(?)) ORDER BY id LIMIT 5001''',(scope,ids)).fetchall()
    if len(jobs)>5000 or sum(row['bytes'] for row in jobs)>800000:fail('SPLIT_PLAN_LIMIT','Complete preparation task history exceeds its budget.')
    job_guards=[]
    for r in jobs:
        row=dict(store.db.execute('SELECT * FROM jobs WHERE scope_id=? AND id=?',(scope,r['id'])).fetchone())
        job_guards.append(dict(job_id=r['id'],kind=row['kind'],state=row['state'],fingerprint=digest(row)))
    encoded=encode(sorted(component|entities))
    maps=store.db.execute('SELECT id,revision FROM trilium_sync_maps WHERE scope_id=? AND entity_id IN (SELECT value FROM json_each(?)) ORDER BY id LIMIT 129',(scope,encoded)).fetchall()
    if len(maps)>128:fail('SPLIT_PLAN_LIMIT','Complete mapping inventory exceeds its budget.')
    from .sync_identity_interlock import inspect_sync_interlock
    sync=inspect_sync_interlock(store,scope,sorted(component|entities))
    from .read_mutation_tracking import OrdinaryMutationPlan
    tracking=OrdinaryMutationPlan.inspect(store.db).audit(store.db)['ordinary_tracking_intact']
    frontier=store.db.execute('SELECT coalesce(max(sequence),0) FROM outbox WHERE scope_id=?',(scope,)).fetchone()[0]
    result=dict(schema='seraph.split-preparation-checkpoint/2',scope_id=scope,assertions=assertions,
        scope_event_sequence=frontier,schema_cookie=store.db.execute('PRAGMA schema_version').fetchone()[0],native_tracking_intact=tracking,
        receipt_ledger_intact=receipt_ledger_intact(store),
        entities=entity_guards,sources=source_guards,jobs=job_guards,mappings=[dict(r) for r in maps],sync_digest=digest(sync),sync_blocked=sync['blocked'])
    if len(encode(result).encode())>800000:fail('SPLIT_PLAN_LIMIT','Complete preparation checkpoint exceeds its storage budget.')
    return dict(**result,fingerprint=digest(result))


class PreparationCompensation:
    def __init__(self,store):self.store=store

    def _receipt(self,session,scope_id,*,original_operation_id,original_principal_id=None):
        operation=text(original_operation_id,'original_operation_id')
        actor=session.principal_id if original_principal_id is None else text(original_principal_id,'original_principal_id')
        with self.store.transaction(read_only=True):
            workspace=self.store._admin(session)['workspace_id'];self.store._authorize(session,scope_id,'read')
            row=self.store.db.execute('SELECT length(CAST(result_json AS BLOB)) bytes,input_digest FROM operations WHERE workspace_id=? AND principal_id=? AND operation_id=?',(workspace,actor,operation)).fetchone()
            if row is None:fail('NOT_FOUND','Original preparation receipt is unavailable.')
            if row['bytes']>2000000:fail('SPLIT_PLAN_LIMIT','Preparation receipt exceeds its verification budget.')
            try:value=json.loads(self.store.db.execute('SELECT result_json FROM operations WHERE workspace_id=? AND principal_id=? AND operation_id=?',(workspace,actor,operation)).fetchone()[0])
            except (ValueError,TypeError):fail('MAPPING_INTEGRITY','Original preparation receipt is invalid.')
            try:
                request=value['request'];before=value['before_checkpoint'];after=value['after_checkpoint']
                valid=(value['schema']=='seraph.split-knowledge-preparation/1' and value['scope_id']==scope_id
                    and value['principal_id']==actor and value['operation_id']==operation
                    and row['input_digest']==digest(dict(kind='entity.split_knowledge_prepare',scope_id=scope_id,payload=request)))
                valid=valid and all(c['scope_id']==scope_id and c['schema'] in ('seraph.split-preparation-checkpoint/1','seraph.split-preparation-checkpoint/2')
                    and c['fingerprint']==digest({k:v for k,v in c.items() if k!='fingerprint'}) for c in (before,after))
                if request.get('allow_identity_only') is True:
                    valid=valid and set(request)==({'arguments','plan_digest','reason','confirm_prepare','allow_identity_only'}|({'allow_preserved_notes'} if request.get('allow_preserved_notes') is True else set()))
                    valid=valid and request['confirm_prepare'] is True and value.get('identity_only') is True and request['arguments'].get('knowledge_dispositions')==[]
                    valid=valid and all(value.get(k)==[] for k in ('anchors','holds','paused_acceptances','pending_historical_reconciliation','refreshed_current_verification_jobs'))
                    valid=valid and all(c['assertions']==[] and c['entities'] for c in (before,after))
                else:
                    valid=valid and 'allow_identity_only' not in request and 'identity_only' not in value
                if request.get('allow_preserved_notes') is True:
                    valid=valid and request['arguments'].get('preserve_notes') is True and value.get('preserved_note_fencing_deferred') is True
                else:
                    valid=valid and 'allow_preserved_notes' not in request and 'preserved_note_fencing_deferred' not in value
                for c in (before,after):
                    if c['schema']=='seraph.split-preparation-checkpoint/2':
                        valid=valid and set(c)=={'schema','scope_id','assertions','entities','sources','jobs','mappings','sync_digest','sync_blocked',
                            'scope_event_sequence','schema_cookie','native_tracking_intact','receipt_ledger_intact','fingerprint'}
                        valid=valid and type(c['scope_event_sequence']) is int and c['scope_event_sequence']>=0 and type(c['schema_cookie']) is int
                        valid=valid and all(type(c[field]) is bool for field in ('native_tracking_intact','receipt_ledger_intact','sync_blocked'))
            except (KeyError,TypeError):valid=False
            if not valid:fail('SPLIT_COMPENSATION_UNSUPPORTED','Use a native preparation receipt with complete original protection snapshots.')
            if not self.store.db.execute("SELECT 1 FROM outbox WHERE scope_id=? AND event_type='identity.split_knowledge_prepared' AND operation_id=? AND aggregate_id=?",(scope_id,operation,request['arguments']['source_entity_id'])).fetchone():
                fail('MAPPING_INTEGRITY','Original preparation event is unavailable.')
            return value

    def preview(self,session,scope_id,*,original_operation_id,original_principal_id=None):
        with self.store.transaction(read_only=True):
            value=self._receipt(session,scope_id,original_operation_id=original_operation_id,original_principal_id=original_principal_id)
            if value.get('identity_only') or value.get('preserved_note_fencing_deferred'):
                fail('PREPARATION_COMPENSATION_UNSUPPORTED','This preparation belongs to the guarded alias parent; use alias partition compensation.')
            before=value['before_checkpoint'];after=value['after_checkpoint'];request=value['request']
            operation=value['operation_id'];actor=value['principal_id']
            plans=[dict(assertion_id=r['assertion_id'],assertion_revision=r['assertion_revision']) for r in after['assertions']]
            args=request['arguments'];entities=[args['source_entity_id']]+[r['entity_id'] for r in args['targets']]
            fresh=capture(self.store,session,scope_id,plans=plans,entity_ids=entities)
            keys=('assertions','entities','sources','jobs','mappings','sync_digest','sync_blocked')
            if after['schema']=='seraph.split-preparation-checkpoint/2':keys+=('scope_event_sequence','schema_cookie','native_tracking_intact','receipt_ledger_intact')
            changed=[key for key in keys if encode(fresh[key])!=encode(after[key])]
            blockers=[]
            if before['schema']!='seraph.split-preparation-checkpoint/2' or after['schema']!='seraph.split-preparation-checkpoint/2':
                blockers.append('PREPARATION_PROTECTION_CONTEXT_REQUIRED')
            if not fresh['native_tracking_intact']:blockers.append('SPLIT_NATIVE_MUTATION_TRACKING_REQUIRED')
            if not fresh['receipt_ledger_intact'] or not before.get('receipt_ledger_intact') or not after.get('receipt_ledger_intact'):
                blockers.append('PREPARATION_RECEIPT_LEDGER_REQUIRED')
            if changed:blockers.append('PREPARATION_STATE_CHANGED')
            if fresh['mappings'] or fresh['sync_blocked']:blockers.append('SPLIT_NOTE_FENCING_REQUIRED')
            old_versions={(r['assertion_id'],r['assertion_revision']):r for r in before['assertions']}
            review_restorations=[]
            for hold in value['holds']:
                old=old_versions[(hold['assertion_id'],hold['assertion_revision'])]
                previous=self.store.db.execute('SELECT status,confidence FROM review_revisions WHERE scope_id=? AND assertion_id=? AND revision=?',
                    (scope_id,hold['assertion_id'],old['selected_review_revision'])).fetchone() if old['selected_review_revision'] else None
                review_restorations.append(dict(assertion_id=hold['assertion_id'],assertion_revision=hold['assertion_revision'],
                    status=previous['status'] if previous else 'unassessed',confidence=previous['confidence'] if previous else None))
            acceptance_restorations=[]
            for paused in value['paused_acceptances']:
                target=next((r for r in review_restorations if r['assertion_id']==paused['assertion_id'] and r['assertion_revision']==paused['accepted_revision']),None)
                if target is None or target['status'] in ('needs_review','rejected'):blockers.append('PREPARATION_ACCEPTANCE_REVIEW_REQUIRED')
                acceptance_restorations.append(dict(assertion_id=paused['assertion_id'],assertion_revision=paused['accepted_revision'],
                    expected_acceptance_revision=paused['acceptance_revision'],status='accepted'))
            # Old opaque/manual task shapes must not silently disappear during
            # compensation. Replace only the established native protocols.
            from .evidence_tasks import target_revision
            for saved in before['jobs']:
                if saved.get('state') not in ('queued','running','retry_wait'):continue
                row=self.store.db.execute('SELECT kind,payload_json FROM jobs WHERE scope_id=? AND id=?',(scope_id,saved['job_id'])).fetchone()
                if row is None:blockers.append('PREPARATION_TASK_REVIEW_REQUIRED');continue
                p=json.loads(row['payload_json'])
                if type(p) is not dict:blockers.append('PREPARATION_TASK_REVIEW_REQUIRED');continue
                version=target_revision(row['kind'],p)
                original=next((r for r in before['assertions'] if r['assertion_id']==p.get('assertion_id') and r['assertion_revision']==version),None)
                # Independent current work may be refreshed after an old hold.
                if original is None:original=next((r for r in before['assertions'] if r['assertion_id']==p.get('assertion_id') and r['current_revision']==version),None)
                if original is None and row['kind']=='knowledge.reconcile' and version is not None:
                    from .historical_reconciliation import payload_shape
                    if payload_shape(p):continue  # unrelated retained historical task is not rewritten
                if original is None and row['kind']=='knowledge.embed' and version is not None:
                    original=next((r for r in before['assertions'] if r['assertion_id']==p.get('assertion_id')
                        and r['acceptance'] and r['acceptance']['accepted_revision']==version
                        and r['acceptance']['status']=='accepted'),None)
                if original is None:blockers.append('PREPARATION_TASK_REVIEW_REQUIRED');continue
                if row['kind']=='knowledge.embed':
                    model=self.store.db.execute('SELECT revision FROM model_configuration_heads WHERE scope_id=?',(scope_id,)).fetchone()
                    if (not _embedding_payload_shape(p)
                        or type(p.get('expected_model_revision')) is not int or not model or model[0]!=p['expected_model_revision']):
                        blockers.append('PREPARATION_TASK_REVIEW_REQUIRED')
                elif row['kind'] in ('knowledge.verify','knowledge.adjudicate'):
                    previous=self.store.db.execute('''SELECT status FROM review_revisions WHERE scope_id=? AND assertion_id=?
                        AND assertion_revision=? AND revision<=? ORDER BY revision DESC LIMIT 1''',
                        (scope_id,p['assertion_id'],version,original['review_head_revision'])).fetchone()
                    if (type(p.get('review_revision')) is not int or p['review_revision']<1 or p['review_revision']!=original['review_head_revision']
                            or not previous or previous[0]!='needs_review'):
                        blockers.append('PREPARATION_TASK_REVIEW_REQUIRED')
            blockers=sorted(set(blockers))
            result=dict(schema='seraph.split-preparation-compensation-plan/1',scope_id=scope_id,original_operation_id=operation,
                original_principal_id=actor,before_fingerprint=before['fingerprint'],after_fingerprint=after['fingerprint'],
                current_fingerprint=fresh['fingerprint'],protected_state_unchanged=not changed,changed_sections=changed,
                review_restorations=review_restorations,acceptance_restorations=acceptance_restorations,
                blockers=blockers,execution_available=not blockers,retained_interpretations_preserved=True,old_leases_reactivated=False,
                review_restoration_requires_explicit_policy=True,acceptance_restoration_requires_explicit_policy=True)
            return dict(**result,plan_digest=digest(result))

    def _compensate_local(self,session,scope_id,*,original_operation_id,plan_digest,reason,operation_id,
            original_principal_id=None,confirm_compensation=False):
        """Undo only the local knowledge preparation, never an alias split."""
        if confirm_compensation is not True:fail('REVIEW_CONFIRMATION_REQUIRED','Explicitly confirm the complete preparation compensation.')
        operation_id=text(operation_id,'operation_id');reason=text(reason,'reason',1500)
        from .privacy import credential_like
        if credential_like(reason):fail('CREDENTIAL_CONTENT','Do not retain credentials in compensation reasons.')
        payload=dict(original_operation_id=text(original_operation_id,'original_operation_id'),
            original_principal_id=original_principal_id,plan_digest=text(plan_digest,'plan_digest',64),reason=reason,confirm_compensation=True)
        with self.store._lock:
            if self.store.db.in_transaction:fail('SPLIT_EXECUTION_CONTEXT','Use an independent managed compensation command.')
            self.store._admin(session)
            for permission in ('read','write','accept'):self.store._authorize(session,scope_id,permission)
            def action():
                self.store.verify_reader_identity()
                preview=self.preview(session,scope_id,original_operation_id=payload['original_operation_id'],original_principal_id=original_principal_id)
                if preview['plan_digest']!=payload['plan_digest']:fail('REVISION_CONFLICT','Compensation protection changed; inspect a fresh preview.')
                if not preview['execution_available']:fail('PREPARATION_COMPENSATION_BLOCKED','Resolve every preparation compensation blocker.')
                receipt=self._receipt(session,scope_id,original_operation_id=payload['original_operation_id'],original_principal_id=original_principal_id)
                before=receipt['before_checkpoint'];after=receipt['after_checkpoint']
                from .review import KnowledgeReview
                from .knowledge_lifecycle import supersede_revision_jobs
                review=KnowledgeReview(self.store);prefix='split-preparation-undo:'+digest([session.principal_id,operation_id])
                original={(r['assertion_id'],r['assertion_revision']):r for r in before['assertions']}
                held={(r['assertion_id'],r['assertion_revision']) for r in receipt['holds']}
                choices=receipt['request']['arguments']['knowledge_dispositions']
                expected={(r['assertion_id'],r['assertion_revision']) for r in choices if r['action']=='require_reverification'}
                if held!=expected or not held<=original.keys():fail('MAPPING_INTEGRITY','Preparation hold inventory is incomplete.')
                child_operations=[prefix+':accept:'+r['assertion_id'] for r in receipt['paused_acceptances']]
                for child in child_operations:
                    if self.store.db.execute('SELECT 1 FROM operations WHERE principal_id=? AND operation_id=?',(session.principal_id,child)).fetchone():
                        fail('SPLIT_OPERATION_REUSED','A compensation child operation is already occupied.')
                restored=[];fenced=0
                for key,version in sorted(held,key=lambda pair:(pair[0],pair[1]==original[pair]['current_revision'],pair[1])):
                    old=original[(key,version)];head=review.get(session,scope_id,key,assertion_revision=version)
                    child=prefix+':review:'+digest([key,version])
                    if not old['selected_review_revision']:
                        result=review._restore_unassessed_in_transaction(session,scope_id,key,assertion_revision=version,
                            expected_review_revision=head['review_revision'],reason=reason,operation_id=child)
                        fenced+=result['fenced_jobs'];restored.append(result);continue
                    row=self.store.db.execute('SELECT * FROM review_revisions WHERE scope_id=? AND assertion_id=? AND revision=?',
                        (scope_id,key,old['selected_review_revision'])).fetchone()
                    if row is None or digest(dict(row))!=old['selected_review_digest']:fail('MAPPING_INTEGRITY','Original immutable review is unavailable.')
                    evidence=json.loads(row['evidence_json'])
                    fenced+=supersede_revision_jobs(self.store,scope_id,key,version)
                    restored_revision=review._write(session,scope_id,key,version,row['status'],row['confidence'],reason,evidence,child)
                    restored.append(dict(assertion_id=key,assertion_revision=version,review_revision=restored_revision,
                        status=row['status'],confidence=row['confidence'],restored_from_review_revision=row['revision']))
                acceptances=[]
                for paused in receipt['paused_acceptances']:
                    key=paused['assertion_id'];version=paused['accepted_revision'];old=original[(key,version)]['acceptance']
                    if not old or old['status']!='accepted' or old['accepted_revision']!=version:fail('MAPPING_INTEGRITY','Original acceptance boundary is unavailable.')
                    acceptances.append(self.store.accept(session,scope_id,key,assertion_revision=version,
                        expected_assertion_revision=original[(key,version)]['current_revision'],expected_acceptance_revision=paused['acceptance_revision'],
                        reason=reason,operation_id=prefix+':accept:'+key))
                # Replace requests, never reuse a lease or adopt an old completion.
                from .evidence_tasks import enqueue,target_revision
                from .queue import JobQueue
                queue=JobQueue(self.store);jobs=[];withdrawn_work=[]
                from .knowledge_lifecycle import withdrawn
                old_job_ids={r['job_id'] for r in after['jobs']};new_job_ids=set()
                def replacement(job):
                    if job['id'] in old_job_ids or job['id'] in new_job_ids or job['state']!='queued':
                        fail('SPLIT_OPERATION_REUSED','Replacement task identity is occupied or not runnable; inspect the rejected operation.')
                    new_job_ids.add(job['id']);jobs.append(dict(job_id=job['id'],kind=job['kind']))
                for key in sorted({key for key,_ in held}):
                    current=review.get(session,scope_id,key)
                    if withdrawn(self.store,scope_id,key):
                        withdrawn_work.append(key);continue
                    if current['status']=='needs_review':
                        job=enqueue(self.store,scope_id,kind='knowledge.verify',dedupe_key=prefix+':verify:'+key+':'+str(current['review_revision']),
                            payload=dict(assertion_id=key,assertion_revision=current['assertion_revision'],review_revision=current['review_revision']),
                            input_versions=[dict(type='assertion',id=key,revision=current['assertion_revision']),dict(type='review',id=key,revision=current['review_revision'])])
                        replacement(job)
                from .historical_reconciliation import HistoricalReconciliation
                for row in restored:
                    if withdrawn(self.store,scope_id,row['assertion_id']):continue
                    if row['status']=='needs_review' and row['assertion_revision']!=original[(row['assertion_id'],row['assertion_revision'])]['current_revision']:
                        job=HistoricalReconciliation(self.store)._request(session,scope_id,row['assertion_id'],row['assertion_revision'],dedupe_prefix=prefix)
                        replacement(job)
                for old in before['jobs']:
                    if old['state'] not in ('queued','running','retry_wait') or old['kind']!='knowledge.embed':continue
                    task=queue.get(session,scope_id,old['job_id']);p=task['payload'];target=target_revision(task['kind'],p)
                    if (p.get('assertion_id'),target) not in held:continue
                    if not _embedding_payload_shape(p):
                        fail('PREPARATION_TASK_REVIEW_REQUIRED','An old embedding task requires explicit protocol review.')
                    refs=[dict(type='assertion',id=p['assertion_id'],revision=p['expected_assertion_revision']),
                        dict(type='model_configuration',id=scope_id,revision=p['expected_model_revision'])]
                    if p['assertion_revision'] is not None:
                        accepted=self.store.db.execute("SELECT revision FROM acceptances WHERE scope_id=? AND assertion_id=? AND accepted_revision=? AND status='accepted'",
                            (scope_id,p['assertion_id'],p['assertion_revision'])).fetchone()
                        if not accepted:fail('PREPARATION_TASK_REVIEW_REQUIRED','Historical embedding acceptance is unavailable.')
                        refs.append(dict(type='acceptance',id=p['assertion_id'],revision=accepted[0]))
                    job=enqueue(self.store,scope_id,kind='knowledge.embed',dedupe_key=prefix+':embed:'+old['job_id'],payload=p,input_versions=refs)
                    replacement(job)
                self.store._event(scope_id,'entity',receipt['request']['arguments']['source_entity_id'],
                    receipt['request']['arguments']['expected_source_revision'],'identity.split_knowledge_compensated',operation_id)
                return dict(schema='seraph.split-knowledge-compensation/1',scope_id=scope_id,original_operation_id=receipt['operation_id'],
                    original_principal_id=receipt['principal_id'],operation_id=operation_id,restored_reviews=restored,
                    restored_acceptances=acceptances,replacement_jobs=jobs,fenced_jobs=fenced,
                    withdrawn_assertions_not_requeued=withdrawn_work,
                    original_bodies_changed=False,retained_interpretations_preserved=True,aliases_changed=False,
                    old_leases_reactivated=False,independent_support_created=False,preparation_compensated=True,full_split_compensated=False,receipt_is_historical=True)
            return self.store._command(session,scope_id,'accept',operation_id,'entity.split_knowledge_compensate',payload,action)
