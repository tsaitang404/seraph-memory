"""Internal guarded split compensation: append versions, never restore a DB."""
import json
from .core import fail, digest, encode, text
from .entity_split_routes import exact_id
from .entity_split_checkpoint import capture_split_checkpoint
from .entity_reference_inventory import EntityReferenceInventory
from .entity_merge_scope import scope_reference_contract
from .entity_merge_core import RETAINED_TABLES
from .identity_revision_batch import revise_candidates
from .privacy import credential_like


def _receipt(store, session, scope, actor, operation):
    workspace = store._admin(session)['workspace_id']
    args = (workspace, actor, operation)
    size = store.db.execute('SELECT length(CAST(result_json AS BLOB)) FROM operations WHERE workspace_id=? AND principal_id=? AND operation_id=?', args).fetchone()
    if size is None:
        fail('NOT_FOUND', 'Original split receipt is unavailable.')
    if size[0] > 1_000_000:
        fail('SPLIT_PLAN_LIMIT', 'Original split receipt exceeds its verification budget.')
    row = store.db.execute('SELECT input_digest,result_json FROM operations WHERE workspace_id=? AND principal_id=? AND operation_id=?', args).fetchone()
    try:
        value = json.loads(row['result_json'])
        request = value['request']
        valid = (value['schema'] == 'seraph.core-entity-split/1' and value['scope_id'] == scope
            and value['principal_id'] == actor and value['operation_id'] == operation
            and value['source_entity_id'] == request['source_entity_id']
            and row['input_digest'] == digest(dict(kind='entity.split_candidates', scope_id=scope, payload=request)))
        checkpoint = value['compensation_checkpoint']
        from .entity_split_endpoint_reviews import normalize
        if 'endpoint_reviews' in request and normalize(request['endpoint_reviews']) != request['endpoint_reviews']:
            fail('MAPPING_INTEGRITY', 'Noncanonical native endpoint reviews.')
        valid = valid and set(request) == ({'source_entity_id', 'expected_source_revision', 'targets', 'routes', 'support_reviews', 'plan_digest', 'reason', 'confirm_split'} | ({'endpoint_reviews'} if 'endpoint_reviews' in request else set()) | ({'preserve_notes'} if request.get('preserve_notes') is True else set()))
        valid = valid and request['confirm_split'] is True and type(request['expected_source_revision']) is int and request['expected_source_revision'] >= 1
        valid = valid and isinstance(request['source_entity_id'], str)
        valid = valid and isinstance(request['targets'], list) and 1 <= len(request['targets']) <= 64
        valid = valid and all(isinstance(t, dict) and set(t) == {'entity_id', 'expected_revision'} and isinstance(t['entity_id'], str) and type(t['expected_revision']) is int for t in request['targets'])
        valid = valid and isinstance(request['routes'], list) and len(request['routes']) <= 2000
        valid = valid and isinstance(request['support_reviews'], list) and len(request['support_reviews']) <= 1000
        valid = valid and all(isinstance(r, dict) and set(r) == {'assertion_id', 'decision_source_id', 'decision_source_revision'}
            and isinstance(r['assertion_id'], str) and isinstance(r['decision_source_id'], str)
            and type(r['decision_source_revision']) is int and r['decision_source_revision'] >= 1 for r in request['support_reviews'])
        valid = valid and checkpoint['schema'] == 'seraph.entity-split-checkpoint/2' and checkpoint['scope_id'] == scope
        valid = valid and checkpoint['fingerprint'] == digest({k: v for k, v in checkpoint.items() if k != 'fingerprint'})
    except (ValueError, KeyError, TypeError):
        valid = False
    if not valid:
        fail('SPLIT_COMPENSATION_UNSUPPORTED', 'Use an exact native split receipt with its original protection checkpoint.')
    if not store.db.execute("SELECT 1 FROM outbox WHERE scope_id=? AND aggregate_type='entity_split' AND aggregate_id=? AND event_type='entity.split_candidates_revised' AND operation_id=?",
                            (scope, request['source_entity_id'], operation)).fetchone():
        fail('MAPPING_INTEGRITY', 'Original split event is unavailable.')
    return value


def prepare(store, session, scope, *, original_operation_id, original_principal_id=None):
    store._admin(session)
    store._authorize(session, scope, 'read')
    actor = session.principal_id if original_principal_id is None else exact_id(original_principal_id, 'original_principal_id')
    operation = exact_id(original_operation_id, 'original_operation_id')
    receipt = _receipt(store, session, scope, actor, operation)
    request, checkpoint = receipt['request'], receipt['compensation_checkpoint']
    if request.get('preserve_notes'):
        from .entity_split_notes import verify_preserved_notes
        verify_preserved_notes(store,scope,checkpoint['mapped_notes'])
    entity_ids = [request['source_entity_id']] + [t['entity_id'] for t in request['targets']]
    fresh = capture_split_checkpoint(store, session, scope, entity_ids=entity_ids, support_reviews=request['support_reviews'], endpoint_reviews=request.get('endpoint_reviews'), preserve_notes=request.get('preserve_notes',False))
    if encode(fresh) != encode(checkpoint):
        fail('REVISION_CONFLICT', 'Knowledge, identity, evidence or approval changed after the split.')
    from .sync_identity_interlock import inspect_sync_interlock
    interlock = inspect_sync_interlock(store, scope, entity_ids)
    if interlock['blocked']:
        fail('SYNC_IDENTITY_IN_FLIGHT', 'Reconcile attempted remote effects before compensation.')
    contract = scope_reference_contract(store, scope)
    if not contract['supported']:
        fail('SPLIT_SCOPE_UNSUPPORTED', 'Review current scoped data and recoverable tasks before compensation.')
    roots = [('entities', {'id': key}, {'source'}) for key in entity_ids]
    roots += [('assertions', {'id': row['assertion_id']}, {'source'}) for row in fresh['related_assertions']]
    census = EntityReferenceInventory(store).census(scope, roots)
    if any(row['table'] not in RETAINED_TABLES for row in census['tables']):
        fail('SPLIT_SCOPE_UNSUPPORTED', 'A new reference requires a separate compensation contract.')
    migrated = receipt.get('migrated_assertions')
    if not isinstance(migrated, list) or not 1 <= len(migrated) <= 1000:
        fail('SPLIT_COMPENSATION_UNSUPPORTED', 'Original migrated assertion inventory is incomplete.')
    from .entity_split_routes import partition_routes
    original_records = {}
    for route in request['routes']:
        if not isinstance(route, dict) or not isinstance(route.get('assertion_id'), str) or type(route.get('expected_revision')) is not int:
            fail('SPLIT_COMPENSATION_UNSUPPORTED', 'Original endpoint choices are invalid.')
        key = route['assertion_id']
        if key not in original_records:
            old = store.get_assertion(session, scope, key, route['expected_revision'])
            original_records[key] = dict(assertion_id=key, revision=old['revision'], body=old['body'])
    from .assertion_interpretation import AssertionInterpretation
    interpretation = AssertionInterpretation(store)
    retained_source = {}
    for key, record in original_records.items():
        meaning = interpretation._interpret_in_snapshot(scope,key,record['revision'])
        fields = {f:v['stored_entity_id'] for f,v in meaning['endpoints'].items() if v['pinned']
            and v['interpreted_entity_id'] == request['source_entity_id'] and v['stored_entity_id'] != request['source_entity_id']}
        if fields: retained_source[key] = fields
    original_partition = partition_routes(source_entity_id=request['source_entity_id'],
        target_entity_ids=[t['entity_id'] for t in request['targets']], assertions=list(original_records.values()), routes=request['routes'], retained_source_endpoints=retained_source)
    expected_changes = {c['assertion_id']: c for c in original_partition['changes']}
    if len(migrated) != len(expected_changes):
        fail('SPLIT_COMPENSATION_UNSUPPORTED', 'Original changed endpoint inventory is incomplete.')
    changes, seen = [], set()
    for item in migrated:
        fields = {'assertion_id', 'before_revision', 'after_revision', 'before_body_digest', 'after_body_digest', 'inheritance_operation_id'}
        if (not isinstance(item, dict) or set(item) != fields or not isinstance(item['assertion_id'], str) or type(item['before_revision']) is not int
                or type(item['after_revision']) is not int or item['before_revision'] < 1
                or item['after_revision'] != item['before_revision']+1 or item['assertion_id'] in seen):
            fail('SPLIT_COMPENSATION_UNSUPPORTED', 'Original migration guards are invalid.')
        seen.add(item['assertion_id'])
        expected_change = expected_changes.get(item['assertion_id'])
        if (expected_change is None or expected_change['expected_revision'] != item['before_revision']
                or expected_change['before_body_digest'] != item['before_body_digest']
                or digest(expected_change['body']) != item['after_body_digest']):
            fail('MAPPING_INTEGRITY', 'Migrated assertion does not match the original endpoint partition.')
        old = store.get_assertion(session, scope, item['assertion_id'], item['before_revision'])
        now = store.get_assertion(session, scope, item['assertion_id'])
        if (old.get('content_suppressed') or now.get('content_suppressed') or now['revision'] != item['after_revision']
                or digest(old['body']) != item['before_body_digest'] or digest(now['body']) != item['after_body_digest']):
            fail('REVISION_CONFLICT', 'Original or current knowledge no longer matches the split.')
        child = 'split-revision:'+digest([actor, operation, item['assertion_id']])
        if item['inheritance_operation_id'] != 'split-inheritance:'+digest(child):
            fail('MAPPING_INTEGRITY', 'Original inheritance operation differs.')
        native = store.db.execute('SELECT input_digest,result_json FROM operations WHERE workspace_id=? AND principal_id=? AND operation_id=?',
            (store._admin(session)['workspace_id'], actor, child)).fetchone()
        if native is None:
            fail('MAPPING_INTEGRITY', 'Original native split revision receipt is missing.')
        original_evidence = old['evidence']
        if not original_evidence or now['evidence'] != original_evidence:
            fail('REVISION_CONFLICT', 'Original evidence must remain fully active and unchanged.')
        first = original_evidence[0]
        expected = dict(assertion_id=item['assertion_id'], body=now['body'], source_id=first['source_id'], source_revision=first['source_revision'],
                        expected_revision=item['before_revision'], reason=request['reason'])
        for ref in request.get('endpoint_reviews', []):
            if ref['assertion_id'] == item['assertion_id']:
                expected['endpoint_review'] = {k:ref[k] for k in ('source_id','source_revision','fields')}
                from .interpretation_decision import inspect
                if not inspect(store,session,scope,item['assertion_id'],item['after_revision']).get('native_binding_verified'):
                    fail('MAPPING_INTEGRITY','Reviewed split lacks its exact native endpoint binding.')
        try:
            valid = (native['input_digest'] == digest(dict(kind='assertion.revise', scope_id=scope, payload=expected))
                and encode(json.loads(native['result_json'])) == encode(dict(assertion_id=item['assertion_id'], revision=item['after_revision'])))
        except (ValueError, TypeError):
            valid = False
        if not valid:
            fail('MAPPING_INTEGRITY', 'Original native revision receipt is invalid.')
        changes.append(dict(assertion_id=item['assertion_id'], current_revision=now['revision'],
                            restore_body=old['body'], restore_revision=item['before_revision'], evidence=now['evidence'], current_body_digest=digest(now['body'])))
    plan = dict(schema='seraph.core-split-compensation-plan/1', scope_id=scope, principal_id=session.principal_id,
                original_principal_id=actor, original_operation_id=operation, original_receipt_digest=digest(receipt),
                checkpoint_digest=fresh['fingerprint'], reference_census_digest=digest(census),
                sync_interlock_digest=digest(interlock),
                assertions=[dict(assertion_id=c['assertion_id'], expected_revision=c['current_revision'],
                                 current_body_digest=c['current_body_digest'], restore_body_digest=digest(c['restore_body'])) for c in changes],
                internal_execution_available=True, authorization_granted=False, full_split_complete=False)
    plan['plan_digest'] = digest(plan)
    return plan, receipt, changes


def compensate(engine, session, scope, *, original_operation_id, plan_digest, reason, operation_id,
               original_principal_id=None, confirm_compensation=False, _within_command=False):
    if confirm_compensation is not True:
        fail('REVIEW_CONFIRMATION_REQUIRED', 'Explicitly confirm the freshly reviewed compensation.')
    store = engine.store
    reason = text(reason, 'reason', 2000)
    if credential_like(reason):
        fail('CREDENTIAL_CONTENT', 'Do not store credentials in compensation reasons.')
    operation_id = exact_id(operation_id, 'operation_id')
    payload = dict(original_operation_id=exact_id(original_operation_id, 'original_operation_id'),
                   original_principal_id=session.principal_id if original_principal_id is None else exact_id(original_principal_id, 'original_principal_id'),
                   plan_digest=text(plan_digest, 'plan_digest'), reason=reason, confirm_compensation=True)
    with store._lock:
        if store.db.in_transaction and not (_within_command is True and store._transaction_token is not None and not store.db.execute('PRAGMA query_only').fetchone()[0]):
            fail('SPLIT_EXECUTION_CONTEXT', 'Use an independent top-level compensation command.')
        store._admin(session)
        for permission in ('read', 'write', 'accept'):
            store._authorize(session, scope, permission)
        def action():
            reader = store.open_reader()
            try:
                with reader.transaction(read_only=True):
                    plan, receipt, changes = prepare(reader, session, scope, original_operation_id=payload['original_operation_id'],
                        original_principal_id=payload['original_principal_id'])
            finally:
                reader.close()
            if plan['plan_digest'] != payload['plan_digest']:
                fail('REVISION_CONFLICT', 'Compensation plan changed; review again.')
            from .promotion_policy_retention import checkpoint as policy_checkpoint
            policy_before=policy_checkpoint(store,scope)
            restored = [];batch=[]
            for change in changes:
                child = 'split-compensating-revision:'+digest([session.principal_id, operation_id, change['assertion_id']])
                row=dict(assertion_id=change['assertion_id'],body=change['restore_body'],expected_revision=change['current_revision'],
                    revision_operation_id=child,attachment_operation_prefix='split-compensating-evidence:',registration_operation_id='split-compensating-inheritance:'+digest(child))
                if store.db.execute('SELECT 1 FROM assertion_interpretations WHERE scope_id=? AND assertion_id=? AND assertion_revision IN (?,?) LIMIT 1',
                    (scope,change['assertion_id'],change['restore_revision'],change['current_revision'])).fetchone():row['interpretation_from_revision']=change['restore_revision']
                batch.append(row)
            updates=revise_candidates(store,session,scope,batch,reason=reason) if batch else []
            for change,updated in zip(changes,updates):
                restored.append(dict(assertion_id=change['assertion_id'], before_revision=change['current_revision'], after_revision=updated['revision']))
            store._event(scope, 'entity_split_compensation', receipt['source_entity_id'], receipt['request']['expected_source_revision'],
                         'entity.split_compensated', operation_id)
            if policy_checkpoint(store,scope)!=policy_before:fail('REVISION_CONFLICT','Promotion policy changed during split compensation.')
            return dict(schema='seraph.core-entity-split-compensation/1', scope_id=scope, principal_id=session.principal_id,
                        operation_id=operation_id, request=payload, restored_assertions=restored, history_retained=True,
                        independent_support_created=False, accepted_revisions_transferred=False, confidence_transferred=False,
                        synchronization_resumed=False, full_split_complete=False)
        return store._command(session, scope, 'admin', operation_id, 'entity.split_compensate', payload, action)
