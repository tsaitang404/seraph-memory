"""Native historical proof, separate from current compensation eligibility."""
import json
from .core import fail, digest, encode, text, revision
from .entity_split_support import _unique_pairs

RELEASE = 'entity.split_alias_release'
UNDO = 'entity.split_alias_compensate'


def _load(store, session, actor, operation, budget):
    workspace = store._admin(session)['workspace_id']
    args = (workspace, actor, operation)
    size = store.db.execute('SELECT length(CAST(result_json AS BLOB)) FROM operations WHERE workspace_id=? AND principal_id=? AND operation_id=?', args).fetchone()
    if size is None:
        fail('NOT_FOUND', 'Original alias partition receipt is unavailable.')
    budget[0] += size[0]
    if size[0] > 2000000 or budget[0] > 8000000:
        fail('SPLIT_PLAN_LIMIT', 'Complete alias receipt proof exceeds its byte budget.')
    row = store.db.execute('SELECT input_digest,result_json FROM operations WHERE workspace_id=? AND principal_id=? AND operation_id=?', args).fetchone()
    try:
        value = json.loads(row['result_json'], object_pairs_hook=_unique_pairs)
    except (ValueError, TypeError, RecursionError):
        fail('MAPPING_INTEGRITY', 'Alias partition receipt is invalid.')
    if type(value) is not dict:
        fail('MAPPING_INTEGRITY', 'Alias partition receipt context is invalid.')
    return row['input_digest'], value


def _event(store, scope, *, aggregate, key, version, kind, operation):
    rows = store.db.execute('SELECT aggregate_revision FROM outbox WHERE scope_id=? AND aggregate_type=? AND aggregate_id=? AND event_type=? AND operation_id=? LIMIT 2',
        (scope, aggregate, key, kind, operation)).fetchall()
    if len(rows) != 1 or rows[0][0] != version:
        fail('MAPPING_INTEGRITY', 'Exact original alias partition event is unavailable.')


def _checkpoint(value, scope, store=None):
    try:
        expected = {'schema', 'scope_id', 'redirect_history_intact',
            'current_knowledge', 'historical_knowledge', 'scope_contract', 'imported', 'fingerprint'}
        if type(value) is not dict:raise ValueError('Invalid native checkpoint')
        modern=value.get('schema') in ('seraph.alias-partition-checkpoint/2','seraph.alias-partition-checkpoint/3')
        expected.add('scope_mutation_guard' if modern else 'ordinary_nonoperation_frontier')
        valid = (type(value) is dict and set(value) == expected and value['schema'] in ('seraph.alias-partition-checkpoint/1','seraph.alias-partition-checkpoint/2','seraph.alias-partition-checkpoint/3')
            and value['scope_id'] == scope and value['redirect_history_intact'] is True
            and value['fingerprint'] == digest({k: v for k, v in value.items() if k != 'fingerprint'}))
        if modern:
            guard=value['scope_mutation_guard']
            valid=valid and set(guard)=={'schema','scope_id','revision','global_control_frontier','ownership_policy_fingerprint'}
            valid=valid and guard['schema']=='seraph.scope-mutation-guard/1' and guard['scope_id']==scope
            valid=valid and type(guard['revision']) is int and guard['revision']>0
            valid=valid and type(guard['global_control_frontier']) is int and guard['global_control_frontier']>=0
            valid=valid and type(guard['ownership_policy_fingerprint']) is str and len(guard['ownership_policy_fingerprint'])==64
        else:
            valid=valid and type(value['ordinary_nonoperation_frontier']) is int and value['ordinary_nonoperation_frontier']>0
        for name, schema in (('current_knowledge', 'seraph.entity-split-checkpoint/2'), ('historical_knowledge', 'seraph.split-preparation-checkpoint/2')):
            part = value[name]
            valid = valid and part['schema'] == schema and part['scope_id'] == scope and part['fingerprint'] == digest({k: v for k, v in part.items() if k != 'fingerprint'})
        if value['schema']=='seraph.alias-partition-checkpoint/3':
            from .entity_split_notes import verify_preserved_notes
            notes=value['current_knowledge']['mapped_notes']
            valid=valid and {n['note']['mapping_id'] for n in notes}=={n['id'] for n in value['historical_knowledge']['mappings']}
            valid=valid and len(notes)==len(value['historical_knowledge']['mappings'])
            if store is not None:verify_preserved_notes(store,scope,notes)
        else:
            valid = valid and not value['current_knowledge']['mapped_notes'] and not value['historical_knowledge']['mappings']
        valid = valid and value['scope_contract']['supported'] is True and value['historical_knowledge']['native_tracking_intact'] is True
        valid = valid and value['historical_knowledge']['receipt_ledger_intact'] is True
    except (KeyError, TypeError, ValueError):
        valid = False
    if not valid:
        fail('MAPPING_INTEGRITY', 'Complete native alias protection checkpoint is invalid.')


def release_receipt(store, session, scope, actor, operation, budget=None):
    try:
        return _read_release_receipt(store, session, scope, actor, operation, budget)
    except (KeyError, TypeError, ValueError, RecursionError):
        fail('MAPPING_INTEGRITY', 'Complete native alias receipt proof is malformed.')


def _read_release_receipt(store, session, scope, actor, operation, budget=None):
    store._admin(session)
    store._authorize(session, scope, 'read')
    from .split_preparation_checkpoint import receipt_ledger_intact, PreparationCompensation
    from .alias_partition_checkpoint import history_intact
    if not receipt_ledger_intact(store) or not history_intact(store):
        fail('ALIAS_RECEIPT_LEDGER_REQUIRED', 'Native alias history and receipt guards are required.')
    budget = [0] if budget is None else budget
    fingerprint, value = _load(store, session, actor, operation, budget)
    try:
        request = value['request']; args = request['arguments']
        valid = (value['schema'] in ('seraph.alias-partition-release/1', 'seraph.alias-partition-release/2')
            and value['scope_id'] == scope and value['principal_id'] == actor and value['operation_id'] == operation
            and set(request) == {'arguments', 'plan_digest', 'reason', 'confirm_release'} and request['confirm_release'] is True
            and fingerprint == digest(dict(kind=RELEASE, scope_id=scope, payload=request))
            and value['plan_digest'] == request['plan_digest'] and value['aliases_changed'] is True
            and value['historical_meanings_preserved'] is True and value['registration_keys_changed'] is False
            and value['knowledge_reassigned'] is False and value['identity_attestations_transferred'] is False
            and value['public_write_available'] is False and value['full_split_complete'] is False
            and value['receipt_is_historical'] is True)
        decisions = args['decisions']
        valid = valid and type(decisions) is list and 1 <= len(decisions) <= 1024
        choices = {d['entity_id']: d for d in decisions}
        valid = valid and len(choices) == len(decisions)
        for d in decisions:
            valid = valid and set(d) == {'entity_id', 'expected_entity_revision', 'expected_redirect_revision', 'expected_keys_fingerprint', 'action'}
            revision(d['expected_entity_revision']); revision(d['expected_redirect_revision'], zero=True)
            valid = valid and d['action'] in ('retain_redirect_edge', 'release_alias')
        selected = {key: d for key, d in choices.items() if d['action'] == 'release_alias'}
        releases = value['releases']
        valid = valid and type(releases) is list and len(releases) == len(selected) and len({r['source_id'] for r in releases}) == len(releases)
        child = 'split-alias-knowledge:' + digest([actor, operation])
        valid = valid and value['knowledge_preparation_operation_id'] == child
    except (KeyError, TypeError, ValueError):
        valid = False
    if not valid:
        fail('MAPPING_INTEGRITY', 'Exact native alias release receipt required.')
    # Reuse the original native preparation proof, never a fresh projection
    # whose meaning would already have changed after the release.
    _load(store, session, actor, child, budget)
    prepared = PreparationCompensation(store)._receipt(session, scope, original_operation_id=child, original_principal_id=actor)
    if (prepared['request']['arguments'] != args or prepared['request']['reason'] != request['reason']
            or bool(prepared['request'].get('allow_preserved_notes')) != (args.get('preserve_notes') is True)
            or prepared['plan_digest'] != value['knowledge_preparation_plan_digest']
            or prepared['holds'] or prepared['paused_acceptances'] or prepared['pending_historical_reconciliation']
            or any(d['action'] != 'preserve_current_interpretation' for d in args['knowledge_dispositions'])
            or type(value['preserved_versions']) is not int or value['preserved_versions'] != len(prepared['anchors'])):
        fail('MAPPING_INTEGRITY', 'Alias release does not match its exact preserve-only native preparation.')
    aggregate, key = (('entity', args['source_entity_id']) if value['schema'] == 'seraph.alias-partition-release/1'
        else ('alias_partition_release', encode([actor, operation])))
    _event(store, scope, aggregate=aggregate, key=key, version=args['expected_source_revision'],
        kind='identity.alias_partition_released', operation=operation)
    for released in releases:
        d = selected.get(released['source_id'])
        expected_op = 'split-alias-edge:' + digest([actor, operation, released['source_id']])
        if d is None or released != dict(source_id=d['entity_id'], target_id=None,
                redirect_revision=d['expected_redirect_revision'] + 1, state='released', merge_complete=False, operation_id=expected_op):
            fail('MAPPING_INTEGRITY', 'Alias release edge proof is incomplete.')
        row = store.db.execute('SELECT target_id,state,operation_id,reason FROM entity_redirect_revisions WHERE scope_id=? AND source_id=? AND revision=?',
            (scope, d['entity_id'], released['redirect_revision'])).fetchone()
        if row is None or tuple(row) != (None, 'released', expected_op, request['reason']):
            fail('MAPPING_INTEGRITY', 'Original immutable alias release edge is unavailable.')
        _event(store, scope, aggregate='entity', key=d['entity_id'], version=d['expected_entity_revision'],
            kind='entity.identity_changed', operation=expected_op)
    if value['schema'] == 'seraph.alias-partition-release/2':
        _checkpoint(value.get('compensation_checkpoint'), scope, store)
        if value['compensation_checkpoint']['schema'].endswith('/3') != (args.get('preserve_notes') is True):
            fail('MAPPING_INTEGRITY','Note protection does not match the original explicit preservation choice.')
        members = value.get('original_members')
        if type(members) is not list or len(members) != len(choices) or len({m['entity_id'] for m in members}) != len(members):
            fail('MAPPING_INTEGRITY', 'Original complete alias member guards are unavailable.')
        current = {m['entity_id']: m for m in value['compensation_checkpoint']['current_knowledge']['entities']}
        original = {m['entity_id']: m for m in prepared['before_checkpoint']['entities']}
        if set(current) != set(choices) or not set(choices) <= set(original):
            fail('MAPPING_INTEGRITY', 'Alias checkpoint omits complete original members.')
        groups = {}
        for member in members:
            key = member['entity_id']; d = choices.get(key); saved = original[key]
            old = saved['resolution']; path = old['path']; direct = path[0] if path else None
            valid = (d is not None and member['entity_revision'] == d['expected_entity_revision']
                and member['redirect_revision'] == d['expected_redirect_revision']
                and member['key_inventory_fingerprint'] == d['expected_keys_fingerprint']
                and member['identity'] == saved['identity'] and member['current_canonical_id'] == old['canonical_id']
                and member['entity_revision'] == saved['identity']['current_entity_revision']
                and member['direct_target_id'] == (direct['target_id'] if direct else None)
                and member['redirect_revision'] == (direct['revision'] if direct else 0)
                and current[key]['key_digest'] == member['key_inventory_fingerprint'])
            if not valid:
                fail('MAPPING_INTEGRITY', 'Original member guards do not match native preparation history.')
            if member['redirect_revision']:
                record = store.db.execute('SELECT target_id,state FROM entity_redirect_revisions WHERE scope_id=? AND source_id=? AND revision=?',
                    (scope, key, member['redirect_revision'])).fetchone()
                if record is None or tuple(record) != (direct['target_id'], direct['state']):
                    fail('MAPPING_INTEGRITY', 'Exact original direct alias edge is unavailable.')
            groups.setdefault(current[key]['resolution']['canonical_id'], []).append(key)
        actual = [dict(canonical_entity_id=root, member_ids=sorted(ids)) for root, ids in sorted(groups.items())]
        if actual != value['projected_groups']:
            fail('MAPPING_INTEGRITY', 'Original projected partition does not match its checkpoint.')
    return value
