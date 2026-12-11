"""Internal atomic split executor composed by reviewed public commands.

This stage preserves independent singleton entity IDs and all registration keys.
Alias disposition, mapped-note fencing and unknown references remain blocked.
"""
from .core import fail, text, revision, digest, encode
from .privacy import credential_like
from .entity_split_preview import EntitySplitPreview
from .identity_revision_batch import revise_candidates


class CoreEntitySplit:
    def __init__(self, store):
        self.store = store

    def _compensation_preview(self, session, scope_id, *, original_operation_id, original_principal_id=None):
        from .entity_split_compensation import prepare
        with self.store.transaction(read_only=True):
            plan, _, _ = prepare(self.store, session, scope_id, original_operation_id=original_operation_id,
                                 original_principal_id=original_principal_id)
            return plan

    def _compensate_local(self, session, scope_id, **arguments):
        from .entity_split_compensation import compensate
        return compensate(self, session, scope_id, **arguments)

    def _apply_local(self, session, scope_id, *, source_entity_id, expected_source_revision,
                    targets, routes, support_reviews, plan_digest, reason, operation_id,
                    confirm_split=False, _within_command=False, endpoint_reviews=None, preserve_notes=False):
        if confirm_split is not True:
            fail('REVIEW_CONFIRMATION_REQUIRED', 'Explicitly confirm the reviewed endpoint partition.')
        from .entity_split_routes import exact_id
        source = exact_id(source_entity_id, 'source_entity_id')
        version = revision(expected_source_revision)
        operation_id = exact_id(operation_id, 'operation_id')
        reason = text(reason, 'reason', 2000)
        if credential_like(reason):
            fail('CREDENTIAL_CONTENT', 'Do not store credentials in split reasons.')
        payload = dict(source_entity_id=source, expected_source_revision=version, targets=targets,
                       routes=routes, support_reviews=support_reviews, plan_digest=text(plan_digest, 'plan_digest'),
                       reason=reason, confirm_split=True)
        # Snapshot caller-owned lists before beginning the command or hashing it.
        import json
        from .entity_split_endpoint_reviews import normalize
        endpoint_reviews = normalize(endpoint_reviews)
        if endpoint_reviews is not None: payload['endpoint_reviews'] = endpoint_reviews
        if type(preserve_notes) is not bool: fail('INPUT_INVALID', 'Use an explicit note preservation choice.')
        if preserve_notes: payload['preserve_notes'] = True
        payload = json.loads(encode(payload))
        store = self.store
        with store._lock:
            if store.db.in_transaction and not (_within_command is True and store._transaction_token is not None and not store.db.execute('PRAGMA query_only').fetchone()[0]):
                fail('SPLIT_EXECUTION_CONTEXT', 'Use an independent top-level split command.')
            store._admin(session)
            for permission in ('read', 'write', 'accept'):
                store._authorize(session, scope_id, permission)

            def action():
                # _command owns BEGIN IMMEDIATE before this independent census,
                # so another writer cannot race its guards or new revisions.
                reader = store.open_reader()
                try:
                    fresh = EntitySplitPreview(reader).preview(session, scope_id,
                        source_entity_id=source, expected_source_revision=version,
                        targets=payload['targets'], routes=payload['routes'], support_reviews=payload['support_reviews'], endpoint_reviews=endpoint_reviews, preserve_notes=preserve_notes)
                finally:
                    reader.close()
                if fresh['plan_digest'] != payload['plan_digest']:
                    fail('REVISION_CONFLICT', 'Split inputs changed; review a fresh complete preview.')
                unresolved = set(fresh['blockers']) - {'SPLIT_EXECUTOR_NOT_IMPLEMENTED', 'SPLIT_REFERENCE_HANDLING_INCOMPLETE'}
                if unresolved or not fresh['target_support_reviews']['semantic_review_complete']:
                    fail('SPLIT_REVIEW_REQUIRED', 'Resolve the exact identity, evidence, note and reference obligations.')
                from .entity_merge_scope import scope_reference_contract
                from .entity_merge_core import RETAINED_TABLES
                contract = scope_reference_contract(store, scope_id)
                if not contract['supported'] or any(r['table'] not in RETAINED_TABLES for r in fresh['declared_dependencies']['tables']):
                    fail('SPLIT_SCOPE_UNSUPPORTED', 'Review complete scoped data and reference contracts before execution.')
                from .promotion_policy_retention import checkpoint as policy_checkpoint
                policy_before=policy_checkpoint(store,scope_id)
                # These are enforcement, not just preview annotations.
                if any(e['component_members'] != [e['entity_id']] for e in fresh['entities']):
                    fail('SPLIT_REVIEW_REQUIRED', 'Alias identities require their own disposition before execution.')
                if (fresh['note_obligations']['notes'] and not preserve_notes) or fresh['note_obligations']['sync_interlock']['blocked']:
                    fail('SPLIT_REVIEW_REQUIRED', 'Mapped notes and attempted remote effects need explicit disposition.')
                from .entity_merge_notes import note_preservation
                members={e['entity_id'] for e in fresh['entities']}
                before_notes=note_preservation(store,session,scope_id,members)
                if preserve_notes:
                    from .entity_split_notes import pause_preserved_notes
                    pause_preserved_notes(store,session,scope_id,members,fresh['note_obligations'],operation_id=operation_id)
                choices = {(r['assertion_id'], r['field']): r['target_entity_id'] for r in fresh['partition']['assignments']}
                reviewed = {r['assertion_id']: r['reference'] for r in fresh['fixed_endpoint_reviews']['verified']}
                migrated = [];batch=[];pending=[]
                for change in fresh['partition']['changes']:
                    old = store.get_assertion(session, scope_id, change['assertion_id'])
                    if old['revision'] != change['expected_revision'] or old.get('content_suppressed') or digest(old['body']) != change['before_body_digest']:
                        fail('REVISION_CONFLICT', 'Original knowledge changed before its split revision.')
                    body = dict(old['body'])
                    for field in ('subject_id', 'object_entity_id'):
                        if (old['assertion_id'], field) in choices:
                            body[field] = choices[old['assertion_id'], field]
                    if digest(body) != change['after_body_digest']:
                        fail('MAPPING_INTEGRITY', 'The reviewed split body fingerprint differs.')
                    child = 'split-revision:'+digest([session.principal_id, operation_id, old['assertion_id']])
                    registration = 'split-inheritance:'+digest(child)
                    batch.append(dict(assertion_id=old['assertion_id'],expected_revision=old['revision'],body=body,
                        revision_operation_id=child,attachment_operation_prefix='split-evidence:',registration_operation_id=registration))
                    if old['assertion_id'] in reviewed: batch[-1]['endpoint_review'] = reviewed[old['assertion_id']]
                    pending.append((change,old,registration))
                updates=revise_candidates(store,session,scope_id,batch,reason=reason) if batch else []
                for (change,old,registration),updated in zip(pending,updates):
                    migrated.append(dict(assertion_id=old['assertion_id'], before_revision=old['revision'],
                                         after_revision=updated['revision'], before_body_digest=change['before_body_digest'],
                                         after_body_digest=change['after_body_digest'], inheritance_operation_id=registration))
                from .entity_split_checkpoint import capture_split_checkpoint
                protection = capture_split_checkpoint(store, session, scope_id,
                    entity_ids=[e['entity_id'] for e in fresh['entities']], support_reviews=payload['support_reviews'], endpoint_reviews=endpoint_reviews, preserve_notes=preserve_notes)
                if note_preservation(store,session,scope_id,members)!=before_notes:fail('MAPPING_INTEGRITY','Split must preserve every original mapping, baseline and binding.')
                if policy_checkpoint(store,scope_id)!=policy_before:fail('REVISION_CONFLICT','Promotion policy changed during entity split.')
                store._event(scope_id, 'entity_split', source, version, 'entity.split_candidates_revised', operation_id)
                return dict(schema='seraph.core-entity-split/1', scope_id=scope_id, principal_id=session.principal_id,
                            operation_id=operation_id, request=payload, migrated_assertions=migrated,
                            compensation_checkpoint=protection,
                            source_entity_id=source, identity_ids_retained=True, registration_keys_retained=True,
                            original_evidence_roots_retained=True, independent_support_created=False,
                            accepted_revisions_transferred=False, confidence_transferred=False,
                            aliases_changed=False, notes_changed=False, synchronization_resumed=False,
                            compensation_available=False, full_split_complete=False)
            return store._command(session, scope_id, 'admin', operation_id, 'entity.split_candidates', payload, action)
