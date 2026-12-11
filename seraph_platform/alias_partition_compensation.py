"""Append-only restoration of a native, fully guarded alias partition."""
from .core import fail, digest, encode, text, PlatformError
from .privacy import credential_like
from .alias_partition_receipts import release_receipt, _load, _event, _checkpoint, UNDO
from .alias_partition_checkpoint import capture
from .entity_redirects import EntityRedirects


class AliasPartitionCompensation:
    def __init__(self, store):
        self.store = store

    def _authority(self, session, scope, write=False):
        self.store._admin(session)
        for permission in (('read', 'write', 'accept') if write else ('read',)):
            self.store._authorize(session, scope, permission)

    def _capture(self, session, scope, receipt):
        checkpoint = receipt['compensation_checkpoint']
        return capture(self.store, session, scope, arguments=receipt['request']['arguments'],
            checkpoint_schema=checkpoint['schema'],
            member_ids=[m['entity_id'] for m in receipt['original_members']],
            plans=[dict(assertion_id=a['assertion_id'], assertion_revision=a['assertion_revision'])
                for a in checkpoint['historical_knowledge']['assertions']])

    def preview(self, session, scope_id, *, original_operation_id, original_principal_id=None):
        actor = session.principal_id if original_principal_id is None else text(original_principal_id, 'original_principal_id')
        operation = text(original_operation_id, 'original_operation_id')
        with self.store.transaction(read_only=True):
            self._authority(session, scope_id)
            receipt = release_receipt(self.store, session, scope_id, actor, operation)
            if receipt['schema'] != 'seraph.alias-partition-release/2':
                result = dict(schema='seraph.alias-partition-compensation-plan/1', scope_id=scope_id,
                    original_operation_id=operation, original_principal_id=actor, original_receipt_digest=digest(receipt),
                    blockers=['ALIAS_PARTITION_CHECKPOINT_REQUIRED'], execution_available=False,
                    changed_sections=[], restorations=[], current_fingerprint=None, original_checkpoint_fingerprint=None,
                    public_write_available=False, knowledge_reassigned=False, full_split_complete=False)
                return dict(result, plan_digest=digest(result))
            saved = receipt['compensation_checkpoint']
            try:
                fresh = self._capture(session, scope_id, receipt)
            except PlatformError as error:
                if error.code!='SPLIT_NOTE_FENCING_REQUIRED':raise
                result=dict(schema='seraph.alias-partition-compensation-plan/1',scope_id=scope_id,
                    original_operation_id=operation,original_principal_id=actor,original_receipt_digest=digest(receipt),
                    original_checkpoint_fingerprint=saved['fingerprint'],current_fingerprint=None,
                    changed_sections=['current_knowledge'],restorations=[],blockers=['SPLIT_NOTE_FENCING_REQUIRED'],
                    execution_available=False,public_write_available=False,knowledge_reassigned=False,full_split_complete=False)
                return dict(result,plan_digest=digest(result))
            changed = [key for key in saved if key != 'fingerprint' and fresh.get(key) != saved[key]]
            blockers = []
            if changed:
                blockers.append('ALIAS_PARTITION_STATE_CHANGED')
            if not fresh['historical_knowledge']['native_tracking_intact']:
                blockers.append('SPLIT_NATIVE_MUTATION_TRACKING_REQUIRED')
            if not fresh['scope_contract']['supported']:
                blockers.append('SPLIT_ALIAS_REFERENCE_REVIEW_REQUIRED')
            original = {m['entity_id']: m for m in receipt['original_members']}
            current = {m['entity_id']: m for m in fresh['current_knowledge']['entities']}
            # Restore descendants before their original parents. A direct target
            # which remains an alias is allowed only through the exact old edge
            # primitive and its independently guarded target path.
            def depth(key):
                seen = set()
                while original[key]['direct_target_id'] is not None:
                    if key in seen or len(seen) >= EntityRedirects.MAX_HOPS:
                        fail('MAPPING_INTEGRITY', 'Original alias topology is cyclic or exceeds its complete budget.')
                    seen.add(key)
                    key = original[key]['direct_target_id']
                    if key not in original:
                        fail('MAPPING_INTEGRITY', 'Original alias topology lacks a direct parent.')
                return len(seen)
            selected = {d['entity_id'] for d in receipt['request']['arguments']['decisions'] if d['action'] == 'release_alias'}
            restores = []
            for key in sorted(selected, key=lambda k: (-depth(k), k)):
                member = original[key]; target = member['direct_target_id']
                if target not in original or target not in current:
                    fail('MAPPING_INTEGRITY', 'Original restoration target is unavailable.')
                restores.append(dict(source_id=key, target_id=target,
                    expected_redirect_revision=member['redirect_revision'] + 1,
                    expected_source_revision=member['entity_revision'], expected_target_revision=original[target]['entity_revision'],
                    released_operation_id='split-alias-edge:' + digest([actor, operation, key]),
                    expected_target_path_digest=digest(current[target]['resolution']['path'])))
            result = dict(schema='seraph.alias-partition-compensation-plan/1', scope_id=scope_id,
                original_operation_id=operation, original_principal_id=actor, original_receipt_digest=digest(receipt),
                original_checkpoint_fingerprint=saved['fingerprint'], current_fingerprint=fresh['fingerprint'],
                changed_sections=changed, restorations=restores, blockers=blockers, execution_available=not blockers,
                public_write_available=False, knowledge_reassigned=False, full_split_complete=False)
            return dict(result, plan_digest=digest(result))

    def _verify_restored(self, session, scope, receipt, checkpoint):
        original = {m['entity_id']: m for m in receipt['original_members']}
        selected = {d['entity_id'] for d in receipt['request']['arguments']['decisions'] if d['action'] == 'release_alias'}
        for member in checkpoint['current_knowledge']['entities']:
            old = original[member['entity_id']]; path = member['resolution']['path']
            direct = path[0] if path else None
            if (member['resolution']['canonical_id'] != old['current_canonical_id']
                    or (direct['target_id'] if direct else None) != old['direct_target_id']
                    or (direct['revision'] if direct else 0) != old['redirect_revision'] + (2 if member['entity_id'] in selected else 0)
                    or member['revision'] != old['entity_revision'] or member['key_digest'] != old['key_inventory_fingerprint']
                    or member['identity'] != old['identity']):
                fail('MAPPING_INTEGRITY', 'Restoration differs from the complete original direct-edge topology.')
        saved = receipt['compensation_checkpoint']
        for key, fields in (
                ('current_knowledge', ('interpretation_checkpoint', 'related_assertions', 'source_state_digests',
                    'provenance_head_guards', 'mapped_notes', 'edges_inspected', 'lineage_visits')),
                ('historical_knowledge', ('assertions', 'sources', 'jobs', 'mappings', 'sync_digest', 'sync_blocked'))):
            if any(saved[key][field] != checkpoint[key][field] for field in fields):
                fail('MAPPING_INTEGRITY', 'Alias restoration changed knowledge, evidence, review or task state.')
        if saved['imported'] != checkpoint['imported']:
            fail('MAPPING_INTEGRITY', 'Alias restoration changed original imported identities or note bindings.')

    def _compensate_local(self, session, scope_id, *, original_operation_id, plan_digest, reason, operation_id,
                          original_principal_id=None, confirm_compensation=False):
        if confirm_compensation is not True:
            fail('REVIEW_CONFIRMATION_REQUIRED', 'Explicitly confirm the complete alias topology restoration.')
        actor = session.principal_id if original_principal_id is None else text(original_principal_id, 'original_principal_id')
        operation_id = text(operation_id, 'operation_id'); reason = text(reason, 'reason', 1500)
        if credential_like(reason):
            fail('CREDENTIAL_CONTENT', 'Do not retain credentials in restoration reasons.')
        request = dict(original_operation_id=text(original_operation_id, 'original_operation_id'), original_principal_id=actor,
            plan_digest=text(plan_digest, 'plan_digest', 64), reason=reason, confirm_compensation=True)
        with self.store._lock:
            if self.store.db.in_transaction:
                fail('SPLIT_EXECUTION_CONTEXT', 'Run alias compensation as an independent managed command.')
            self._authority(session, scope_id, True)
            def effect():
                reader = self.store.open_reader()
                try:
                    fresh = AliasPartitionCompensation(reader).preview(session, scope_id,
                        original_operation_id=request['original_operation_id'], original_principal_id=actor)
                finally:
                    reader.close()
                if fresh['plan_digest'] != request['plan_digest']:
                    fail('REVISION_CONFLICT', 'Alias compensation protection changed; inspect a fresh complete plan.')
                if not fresh['execution_available']:
                    fail('ALIAS_PARTITION_COMPENSATION_BLOCKED', 'Resolve every original alias compensation guard.')
                receipt = release_receipt(self.store, session, scope_id, actor, request['original_operation_id'])
                if self._capture(session, scope_id, receipt)['fingerprint'] != fresh['current_fingerprint']:
                    fail('SPLIT_EXECUTION_CONTEXT', 'Alias compensation must precede any other parent write.')
                from .promotion_policy_retention import checkpoint as policy_checkpoint
                policy_before=policy_checkpoint(self.store,scope_id)
                ops = {r['source_id']: 'split-alias-restore:' + digest([session.principal_id, operation_id, r['source_id']])
                    for r in fresh['restorations']}
                for child in ops.values():
                    if self.store.db.execute('SELECT 1 FROM entity_redirect_revisions WHERE scope_id=? AND operation_id=?', (scope_id, child)).fetchone():
                        fail('SPLIT_OPERATION_REUSED', 'A restoration edge operation is already occupied.')
                restored = []
                for row in fresh['restorations']:
                    edge = EntityRedirects(self.store)._restore_released_in_transaction(session, scope_id,
                        **row, reason=reason, operation_id=ops[row['source_id']])
                    restored.append(dict(edge, operation_id=ops[row['source_id']]))
                args = receipt['request']['arguments']
                self.store._event(scope_id, 'alias_partition_compensation', encode([session.principal_id, operation_id]), args['expected_source_revision'],
                    'identity.alias_partition_compensated', operation_id)
                after = self._capture(session, scope_id, receipt)
                self._verify_restored(session, scope_id, receipt, after)
                result = dict(schema='seraph.alias-partition-compensation/1', scope_id=scope_id, principal_id=session.principal_id,
                    operation_id=operation_id, request=request, original_receipt_digest=digest(receipt),
                    original_checkpoint_fingerprint=fresh['original_checkpoint_fingerprint'], restored=restored,
                    compensation_checkpoint=after, original_topology_restored=True, knowledge_preserved=True,
                    registration_keys_changed=False, public_write_available=False, full_split_complete=False,
                    retained_interpretations_preserved=True, receipt_is_historical=True)
                if len(encode(result).encode()) > 2000000:
                    fail('SPLIT_PLAN_LIMIT', 'Complete alias compensation receipt exceeds its verification budget.')
                if policy_checkpoint(self.store,scope_id)!=policy_before:fail('REVISION_CONFLICT','Promotion policy changed during alias compensation.')
                return result
            return self.store._command(session, scope_id, 'write', operation_id, UNDO, request, effect)

    def get(self, session, scope_id, *, operation_id, principal_id=None, _budget=None):
        actor = session.principal_id if principal_id is None else text(principal_id, 'principal_id')
        operation = text(operation_id, 'operation_id')
        with self.store.transaction(read_only=True):
            self._authority(session, scope_id)
            try:
                budget = [0] if _budget is None else _budget
                fingerprint, value = _load(self.store, session, actor, operation, budget)
                request = value['request']
                valid = (value['schema'] == 'seraph.alias-partition-compensation/1' and value['scope_id'] == scope_id
                    and value['principal_id'] == actor and value['operation_id'] == operation
                    and set(request) == {'original_operation_id', 'original_principal_id', 'plan_digest', 'reason', 'confirm_compensation'}
                    and request['confirm_compensation'] is True and fingerprint == digest(dict(kind=UNDO, scope_id=scope_id, payload=request))
                    and value['original_topology_restored'] is True and value['knowledge_preserved'] is True
                    and value['retained_interpretations_preserved'] is True and value['registration_keys_changed'] is False
                    and value['public_write_available'] is False and value['full_split_complete'] is False and value['receipt_is_historical'] is True)
                if not valid:
                    fail('MAPPING_INTEGRITY', 'Exact native alias compensation receipt required.')
                original = release_receipt(self.store, session, scope_id, request['original_principal_id'], request['original_operation_id'], budget)
                _checkpoint(value['compensation_checkpoint'], scope_id,self.store)
                if (original['schema'] != 'seraph.alias-partition-release/2' or value['original_receipt_digest'] != digest(original)
                        or value['original_checkpoint_fingerprint'] != original['compensation_checkpoint']['fingerprint']):
                    fail('MAPPING_INTEGRITY', 'Alias compensation is not bound to its original protected release.')
                args = original['request']['arguments']; choices = {d['entity_id']: d for d in args['decisions'] if d['action'] == 'release_alias'}
                members = {m['entity_id']: m for m in original['original_members']}
                if (type(value['restored']) is not list or len(value['restored']) != len(choices)
                        or {r['source_id'] for r in value['restored']} != set(choices)):
                    fail('MAPPING_INTEGRITY', 'Complete alias restoration inventory is unavailable.')
                for edge in value['restored']:
                    member = members[edge['source_id']]
                    op = 'split-alias-restore:' + digest([actor, operation, edge['source_id']])
                    expected = dict(source_id=edge['source_id'], target_id=member['direct_target_id'],
                        redirect_revision=member['redirect_revision'] + 2, original_redirect_revision=member['redirect_revision'],
                        state='active', identity_verification_transferred=False, operation_id=op)
                    row = self.store.db.execute('SELECT target_id,state,operation_id,reason FROM entity_redirect_revisions WHERE scope_id=? AND source_id=? AND revision=?',
                        (scope_id, edge['source_id'], member['redirect_revision'] + 2)).fetchone()
                    if edge != expected or row is None or tuple(row) != (member['direct_target_id'], 'active', op, request['reason']):
                        fail('MAPPING_INTEGRITY', 'Exact immutable alias restoration edge is unavailable.')
                    _event(self.store, scope_id, aggregate='entity', key=edge['source_id'], version=member['entity_revision'],
                        kind='entity.identity_changed', operation=op)
                _event(self.store, scope_id, aggregate='alias_partition_compensation', key=encode([actor, operation]), version=args['expected_source_revision'],
                    kind='identity.alias_partition_compensated', operation=operation)
                self._verify_restored(session, scope_id, original, value['compensation_checkpoint'])
                return value
            except (KeyError, TypeError, ValueError, RecursionError):
                fail('MAPPING_INTEGRITY', 'Native alias compensation proof is malformed.')
