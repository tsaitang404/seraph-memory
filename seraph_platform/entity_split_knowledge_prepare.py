"""Internal atomic knowledge preparation, never an alias split grant.

Historical reconciliation uses its separate proposal protocol. Protection
snapshots preserve the basis for later append-only compensation.
"""
import json
from .core import fail, digest, encode, text, identifier, PlatformError
from .privacy import credential_like
from .entity_split_identity import SplitIdentityPreview
from .assertion_interpretation import AssertionInterpretation
from .review import KnowledgeReview
from .knowledge_lifecycle import supersede_revision_jobs
from .evidence_tasks import enqueue


class SplitKnowledgePreparation:
    def __init__(self, store):
        self.store = store

    def _authority(self, session, scope, write=False):
        self.store._admin(session)
        for permission in (('read', 'write', 'accept') if write else ('read',)):
            self.store._authorize(session, scope, permission)

    def preview(self, session, scope_id, *, allow_identity_only=False, allow_preserved_notes=False, **arguments):
        if type(allow_preserved_notes) is not bool or (allow_preserved_notes and arguments.get('preserve_notes') is not True):
            fail('INPUT_INVALID','Private note preparation requires explicit original-note preservation.')
        if type(allow_identity_only) is not bool:
            fail('INPUT_INVALID', 'Use an explicit private identity-only preparation mode.')
        with self.store.transaction(read_only=True):
            self._authority(session, scope_id)
            base = SplitIdentityPreview(self.store).preview(session, scope_id, **arguments)
            knowledge = base['knowledge_disposition']
            blockers = set()
            from .read_mutation_tracking import OrdinaryMutationPlan
            if not OrdinaryMutationPlan.inspect(self.store.db).audit(self.store.db)['ordinary_tracking_intact']:
                blockers.add('SPLIT_NATIVE_MUTATION_TRACKING_REQUIRED')
            from .split_preparation_checkpoint import receipt_ledger_intact
            if not receipt_ledger_intact(self.store):blockers.add('PREPARATION_RECEIPT_LEDGER_REQUIRED')
            if not base['decisions_complete'] or not knowledge['decisions_complete']:
                blockers.add('SPLIT_KNOWLEDGE_DISPOSITION_REQUIRED')
            if not base['identity_review']['reviewed']:
                blockers.add('SPLIT_IDENTITY_DECISION_REVIEW_REQUIRED')
            if (base['mapped_note_count'] and not allow_preserved_notes) or base['synchronization_blocked']:
                blockers.add('SPLIT_NOTE_FENCING_REQUIRED')
            identity_only = allow_identity_only and not knowledge['plans']
            if not knowledge['plans']:
                if not identity_only:
                    blockers.add('SPLIT_NO_KNOWLEDGE_CHANGES')
                elif (not knowledge['projection_complete'] or not knowledge['decisions_complete']
                        or knowledge['pending_revision_count'] != 0 or arguments.get('knowledge_dispositions') != []):
                    blockers.add('SPLIT_KNOWLEDGE_DISPOSITION_REQUIRED')
                if identity_only and not any(d['action']=='release_alias' for d in base['decisions']):
                    blockers.add('SPLIT_ALIAS_RELEASE_REQUIRED')
            from .knowledge_views import KnowledgeViews
            guards = []
            for plan in knowledge['plans']:
                record = self.store.get_assertion(session, scope_id, plan['assertion_id'], plan['assertion_revision'])
                if record.get('content_suppressed'):
                    blockers.add('SOURCE_USE_BLOCKED')
                if KnowledgeViews(self.store)._held(scope_id, record):
                    blockers.add('MIGRATION_REVIEW_REQUIRED')
                review = KnowledgeReview(self.store).get(session, scope_id, record['assertion_id'], assertion_revision=record['revision'])
                guards.append(dict(assertion_id=record['assertion_id'], assertion_revision=record['revision'],
                    current_revision=record['current_revision'], review=review, evidence_digest=digest(record['evidence'])))
            # Include active/failed direct task records in the fresh-plan guard.
            # Their payloads are fingerprinted, never returned as Agent prose.
            keys = encode(sorted({p['assertion_id'] for p in knowledge['plans']}))
            jobs = self.store.db.execute('''SELECT id,length(CAST(payload_json AS BLOB))+length(CAST(input_versions_json AS BLOB))+coalesce(length(CAST(result_json AS BLOB)),0) body_bytes
                FROM jobs WHERE scope_id=? AND kind IN ('knowledge.embed','knowledge.verify','knowledge.adjudicate','knowledge.reconcile')
                AND state IN ('queued','running','retry_wait','failed')
                AND json_extract(payload_json,'$.assertion_id') IN (SELECT value FROM json_each(?)) ORDER BY id LIMIT 5001''',
                (scope_id, keys)).fetchall()
            if len(jobs) > 5000 or sum(r['body_bytes'] for r in jobs) > 800000:
                fail('SPLIT_PLAN_LIMIT', 'Complete knowledge task inventory exceeds its budget.')
            result = dict(schema='seraph.split-knowledge-preparation-plan/1', scope_id=scope_id,
                identity_plan_digest=base['plan_digest'], knowledge_disposition=knowledge, guards=guards,
                job_guards=[dict(job_id=r['id'], fingerprint=digest(dict(self.store.db.execute('SELECT * FROM jobs WHERE scope_id=? AND id=?',(scope_id,r['id'])).fetchone()))) for r in jobs],
                blockers=sorted(blockers), internal_preparation_available=not blockers,
                execution_available=False, full_split_complete=False, aliases_changed=False,
                public_write_available=False, historical_task_execution_available=False)
            if identity_only:
                result['identity_only'] = True
            if allow_preserved_notes:result['preserved_note_fencing_deferred']=True
            result['plan_digest'] = digest(result)
            return result

    def _hold(self, session, scope, plan, reason, operation):
        key, version = plan['assertion_id'], plan['assertion_revision']
        payload = dict(assertion_id=key, assertion_revision=version, body_fingerprint=plan['expected_body_fingerprint'], reason=reason)
        def effect():
            fenced = supersede_revision_jobs(self.store, scope, key, version)
            feedback = identifier()
            self.store.db.execute('INSERT INTO knowledge_feedback VALUES (?,?,?,?,?,?,?,?,?)',
                (feedback, scope, key, version, 'uncertain', reason, session.principal_id, operation, self.store.clock()))
            self.store._event(scope, 'assertion', key, version, 'feedback.recorded', operation)
            review_version = KnowledgeReview(self.store)._write(session, scope, key, version, 'needs_review', None, reason, [], operation)
            current = self.store.db.execute('SELECT current_revision FROM assertions WHERE scope_id=? AND id=?', (scope, key)).fetchone()[0]
            job = None
            if current == version:
                job = enqueue(self.store, scope, kind='knowledge.verify', dedupe_key=f'verify:{key}:{review_version}',
                    payload=dict(assertion_id=key, assertion_revision=version, review_revision=review_version),
                    input_versions=[dict(type='assertion', id=key, revision=version), dict(type='review', id=key, revision=review_version)])
            return dict(assertion_id=key, assertion_revision=version, feedback_id=feedback,
                review_revision=review_version, status='needs_review', confidence=None, fenced_jobs=fenced,
                verification_job_id=job['id'] if job else None, historical_reconciliation_required=current != version)
        return self.store._command(session, scope, 'write', operation, 'entity.split_knowledge_hold', payload, effect)

    def _prepare_local(self, session, scope_id, *, arguments, plan_digest, reason, operation_id,
                       confirm_prepare=False, _within_command=False, allow_identity_only=False, allow_preserved_notes=False):
        if type(allow_preserved_notes) is not bool or (allow_preserved_notes and arguments.get('preserve_notes') is not True):
            fail('INPUT_INVALID','Private note preparation requires explicit original-note preservation.')
        if type(allow_identity_only) is not bool:
            fail('INPUT_INVALID', 'Use an explicit private identity-only preparation mode.')
        if confirm_prepare is not True:
            fail('REVIEW_CONFIRMATION_REQUIRED', 'Explicitly confirm the complete knowledge preparation.')
        reason = text(reason, 'reason', 1500)
        operation_id = text(operation_id, 'operation_id')
        if credential_like(reason):
            fail('CREDENTIAL_CONTENT', 'Do not retain credentials in preparation reasons.')
        payload = json.loads(encode(dict(arguments=arguments, plan_digest=text(plan_digest, 'plan_digest'), reason=reason, confirm_prepare=True)))
        if allow_identity_only:
            payload['allow_identity_only'] = True
        if allow_preserved_notes:payload['allow_preserved_notes']=True
        with self.store._lock:
            if allow_preserved_notes and not (_within_command is True and self.store.db.in_transaction and self.store._transaction_token is not None):
                fail('SPLIT_EXECUTION_CONTEXT','Deferred note fencing is only a step of its managed parent command.')
            if self.store.db.in_transaction and not (_within_command is True and self.store._transaction_token is not None
                    and not self.store.db.execute('PRAGMA query_only').fetchone()[0]):
                fail('SPLIT_EXECUTION_CONTEXT', 'Use an independent command or its managed write transaction.')
            self._authority(session, scope_id, True)
            def effect():
                reader = self.store.open_reader()
                try:
                    with reader.transaction(read_only=True):
                        fresh = SplitKnowledgePreparation(reader).preview(session, scope_id,
                            allow_identity_only=allow_identity_only,allow_preserved_notes=allow_preserved_notes, **payload['arguments'])
                        from .read_mutation_tracking import OrdinaryMutationPlan
                        if not OrdinaryMutationPlan.inspect(reader.db).audit(reader.db)['ordinary_tracking_intact']:
                            fail('SPLIT_EXECUTION_CONTEXT', 'Complete native mutation tracking is required before preparation.')
                        checkpoint=tuple(reader.db.execute('SELECT min(sequence),max(sequence) FROM read_mutation_events').fetchone())
                        schema_version=reader.db.execute('PRAGMA schema_version').fetchone()[0]
                except PlatformError as error:
                    if error.code == 'SPLIT_IDENTITY_REVIEW_REQUIRED':
                        fail('REVISION_CONFLICT', 'Identity review no longer matches this preparation; inspect a fresh complete plan.')
                    raise
                finally:
                    reader.close()
                if (checkpoint!=tuple(self.store.db.execute('SELECT min(sequence),max(sequence) FROM read_mutation_events').fetchone())
                        or schema_version!=self.store.db.execute('PRAGMA schema_version').fetchone()[0]):
                    fail('SPLIT_EXECUTION_CONTEXT', 'Knowledge preparation must precede other writes in the parent transaction.')
                if fresh['plan_digest'] != payload['plan_digest']:
                    fail('REVISION_CONFLICT', 'Knowledge, tasks or identity review changed; inspect a fresh complete plan.')
                if fresh['blockers']:
                    fail('SPLIT_REVIEW_REQUIRED', 'Resolve all knowledge preparation prerequisites.')
                plans = fresh['knowledge_disposition']['plans']
                if allow_identity_only and (plans or fresh.get('identity_only') is not True):
                    fail('INPUT_INVALID', 'Identity-only mode requires a complete empty affected-version inventory.')
                from .split_preparation_checkpoint import capture
                entity_ids=[payload['arguments']['source_entity_id']]+[t['entity_id'] for t in payload['arguments']['targets']]
                before_checkpoint=capture(self.store,session,scope_id,plans=plans,entity_ids=entity_ids,allow_empty=allow_identity_only)
                prefix = 'split-knowledge:'+digest([session.principal_id, operation_id])
                child = lambda p: prefix+':hold:'+digest([p['assertion_id'],p['assertion_revision']])
                leaves = [child(p) for p in plans if p['action']=='require_reverification']
                leaves += [prefix+':pause:'+p['assertion_id'] for p in plans if p['requires_acceptance_pause']]
                principal = self.store._principal(session)
                for leaf in leaves:
                    if self.store.db.execute('SELECT 1 FROM operations WHERE workspace_id=? AND principal_id=? AND operation_id=?',
                            (principal['workspace_id'],session.principal_id,leaf)).fetchone():
                        fail('SPLIT_OPERATION_REUSED', 'A child command cannot be adopted as a new preparation.')
                anchors = []
                # Historical holds advance the shared review CAS. Preserve a
                # valid independent current verification request by rebinding
                # it to the new audit head, without changing its knowledge.
                held_current={p['assertion_id'] for p in plans if p['current'] and p['action']=='require_reverification'}
                carry_current={};checked_current=set(held_current)
                from .queue import JobQueue
                for p in plans:
                    key=p['assertion_id']
                    if p['current'] or p['action']!='require_reverification' or key in checked_current:
                        continue
                    checked_current.add(key)
                    current=KnowledgeReview(self.store).get(session,scope_id,key)
                    if current['status']!='needs_review':continue
                    for row in self.store.db.execute("""SELECT * FROM jobs WHERE scope_id=?
                        AND kind IN ('knowledge.verify','knowledge.adjudicate') AND state IN ('queued','running','retry_wait')
                        AND json_extract(payload_json,'$.assertion_id')=?
                        AND json_extract(payload_json,'$.assertion_revision')=?""",(scope_id,key,current['assertion_revision'])):
                        task=JobQueue._decode(row)
                        if JobQueue(self.store)._input_current(scope_id,task['kind'],task['payload'],task['input_versions']):
                            carry_current[key]=current['assertion_revision'];break
                for p in plans:
                    anchors.append(AssertionInterpretation(self.store)._capture_in_transaction(session, scope_id,
                        assertion_id=p['assertion_id'], assertion_revision=p['assertion_revision'],
                        expected_body_fingerprint=p['expected_body_fingerprint'], basis_digest=fresh['identity_plan_digest'], operation_id=operation_id))
                # Historical review writes advance a shared audit token. Finish
                # historical holds first so every new current task binds the
                # final token for its assertion, never an intermediate head.
                ordered = sorted(plans, key=lambda p:(p['assertion_id'],p['current'],p['assertion_revision']))
                holds = [self._hold(session, scope_id, p, reason, child(p)) for p in ordered if p['action']=='require_reverification']
                refreshed=[]
                for key,version in sorted(carry_current.items()):
                    current=KnowledgeReview(self.store).get(session,scope_id,key)
                    job=enqueue(self.store,scope_id,kind='knowledge.verify',dedupe_key=f"verify:{key}:{current['review_revision']}",
                        payload=dict(assertion_id=key,assertion_revision=version,review_revision=current['review_revision']),
                        input_versions=[dict(type='assertion',id=key,revision=version),dict(type='review',id=key,revision=current['review_revision'])])
                    refreshed.append(dict(assertion_id=key,assertion_revision=version,verification_job_id=job['id'],
                        reason='historical_review_audit_token_changed',current_knowledge_changed=False))
                paused = []
                for p in plans:
                    if p['requires_acceptance_pause']:
                        current = next(g['current_revision'] for g in fresh['guards'] if g['assertion_id']==p['assertion_id'])
                        paused.append(self.store.accept(session, scope_id, p['assertion_id'], assertion_revision=p['assertion_revision'],
                            expected_assertion_revision=current, expected_acceptance_revision=p['expected_acceptance_revision'],
                            status='disputed', reason=reason, operation_id=prefix+':pause:'+p['assertion_id']))
                self.store._event(scope_id, 'entity', payload['arguments']['source_entity_id'],
                    payload['arguments']['expected_source_revision'], 'identity.split_knowledge_prepared', operation_id)
                pending = [dict(assertion_id=h['assertion_id'],assertion_revision=h['assertion_revision'],review_revision=h['review_revision'])
                           for h in holds if h['historical_reconciliation_required']]
                from .historical_reconciliation import HistoricalReconciliation
                for item in pending:
                    job=HistoricalReconciliation(self.store)._request(session,scope_id,item['assertion_id'],item['assertion_revision'])
                    item['reconciliation_job_id']=job['id']
                after_checkpoint=capture(self.store,session,scope_id,plans=plans,entity_ids=entity_ids,allow_empty=allow_identity_only)
                result=dict(schema='seraph.split-knowledge-preparation/1', scope_id=scope_id, operation_id=operation_id,
                    principal_id=session.principal_id,request=payload,before_checkpoint=before_checkpoint,after_checkpoint=after_checkpoint,
                    plan_digest=fresh['plan_digest'], anchors=anchors, holds=holds, paused_acceptances=paused,
                    refreshed_current_verification_jobs=refreshed,
                    pending_historical_reconciliation=pending, all_verification_requests_have_task_protocol=True,
                    historical_reports_require_separate_resolution=True,
                    original_bodies_changed=False, aliases_changed=False, registration_keys_changed=False,
                    independent_support_created=False, full_split_complete=False, alias_release_authorized=False,
                    fresh_identity_review_required_before_later_split=True, receipt_is_historical=True)
                if allow_identity_only:
                    result['identity_only'] = True
                if allow_preserved_notes:result['preserved_note_fencing_deferred']=True
                if len(encode(result).encode())>2000000:
                    fail('SPLIT_PLAN_LIMIT','Complete preparation receipt exceeds its compensation verification budget.')
                return result
            return self.store._command(session, scope_id, 'write', operation_id, 'entity.split_knowledge_prepare', payload, effect)
