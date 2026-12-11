"""Public views of native alias commands, without a second mutable ledger.

The native receipt is the durable command. Public plan tokens wrap its exact
plan digest deterministically, so retry/readback never needs a fresh projection.
"""
import json
from .core import fail, digest, encode, text, revision
from .privacy import credential_like
from .entity_split_routes import exact_id
from .entity_split_alias_release import AliasPartitionRelease
from .alias_partition_compensation import AliasPartitionCompensation
from .alias_partition_receipts import _load

PLAN = 'seraph.entity-split-alias-plan/1'
UNDO_PLAN = 'seraph.entity-split-alias-compensation-plan/1'
APPLY = 'seraph.entity-split-alias-command/1'
UNDO = 'seraph.entity-split-alias-compensation-command/1'
SCOPE = 'alias_identity_partition_preserve_existing_knowledge'


def plan_token(schema, scope, native_digest):
    return digest(dict(schema=schema, scope_id=scope, core_plan_digest=native_digest, execution_scope=SCOPE))


class EntitySplitAliasCommands:
    def __init__(self, store):
        self.store = store
        self.core = AliasPartitionRelease(store)
        self.compensation = AliasPartitionCompensation(store)

    def _authority(self, session, scope, write=False):
        self.store._admin(session)
        for permission in (('read', 'write', 'accept') if write else ('read',)):
            self.store._authorize(session, scope, permission)

    def preview(self, session, scope_id, *, source_entity_id, expected_source_revision, targets=None, decisions=None,
                decision_source_id=None, decision_source_revision=None, knowledge_dispositions=None,preserve_notes=False):
        if type(preserve_notes) is not bool:fail('INPUT_INVALID','Use an explicit original-note preservation choice.')
        with self.store.transaction(read_only=True):
            self._authority(session, scope_id)
            source = exact_id(source_entity_id, 'source_entity_id')
            version = revision(expected_source_revision)
            if targets is None:
                from .entity_redirects import EntityRedirects
                from .assertion_identity import _aliases
                entity = self.store.get_entity(session, scope_id, source)
                if entity['current_revision'] != version:
                    fail('REVISION_CONFLICT', 'Source entity changed; refresh before partition review.')
                root = EntityRedirects(self.store)._resolve_in_snapshot(scope_id, source)['canonical_id']
                others = sorted(set(_aliases(self.store, scope_id, root)) - {source})
                if not others:
                    fail('SPLIT_NO_ACTIVE_ALIAS', 'This component has no alias to release; use candidate partition for knowledge reassignment.')
                other = self.store.get_entity(session, scope_id, others[0])
                targets = [dict(entity_id=others[0], expected_revision=other['current_revision'])]
            args = json.loads(encode(dict(source_entity_id=source, expected_source_revision=version, targets=targets,
                decisions=decisions, decision_source_id=decision_source_id, decision_source_revision=decision_source_revision,
                knowledge_dispositions=knowledge_dispositions)))
            if preserve_notes:args['preserve_notes']=True
            core = self.core.preview(session, scope_id, **args)
            from .entity_split_identity import SplitIdentityPreview
            identity = SplitIdentityPreview(self.store).preview(session, scope_id, **args)
            if identity['plan_digest'] != core['identity_plan_digest']:
                fail('MAPPING_INTEGRITY', 'Complete identity review differs from the native partition plan.')
            names = {m['entity_id']: self.store.get_entity(session, scope_id, m['entity_id'])['name'] for m in core['members']}
            result = dict(core, schema=PLAN, core_plan_digest=core['plan_digest'], normalized_targets=args['targets'],
                entity_names=names, identity_review=identity['identity_review'], knowledge_disposition=identity['knowledge_disposition'],
                execution_available=core['internal_release_available'], execution_scope=SCOPE,
                public_write_available=core['internal_release_available'], authorization_granted=False,
                explicit_confirmation_required=True)
            result['plan_digest'] = plan_token(PLAN, scope_id, core['plan_digest'])
            if len(encode(result).encode()) > 1500000:
                fail('SPLIT_PLAN_LIMIT', 'Complete public alias review exceeds its response budget.')
            return result

    def _record(self, session, scope, actor, operation, budget):
        _, value = _load(self.store, session, actor, operation, budget)
        if value.get('scope_id') != scope or value.get('principal_id') != actor or value.get('operation_id') != operation:
            fail('NOT_FOUND', 'Matching scoped alias command required.')
        schema = value.get('schema')
        if schema in ('seraph.alias-partition-release/1', 'seraph.alias-partition-release/2'):
            native = self.core._get(session, scope, operation_id=operation, principal_id=actor, _budget=budget)
            payload = dict(native['request']['arguments'], plan_digest=plan_token(PLAN, scope, native['plan_digest']),
                reason=native['request']['reason'], confirm_release=True)
            result=dict(schema=APPLY, scope_id=scope, principal_id=actor, operation_id=operation, request=payload,
                source_entity_id=payload['source_entity_id'], native_schema=native['schema'],
                aliases_released=len(native['releases']), preserved_versions=native['preserved_versions'],
                projected_groups=native['projected_groups'], compensation_preview_required=native['schema'].endswith('/2'),
                history_retained=True, knowledge_reassigned=False, registration_keys_changed=False,
                identity_attestations_transferred=False, full_split_complete=False, execution_scope=SCOPE)
            if payload.get('preserve_notes') is True:
                result.update(notes_preserved=len(native['compensation_checkpoint']['current_knowledge']['mapped_notes']),synchronization_resumed=False)
            return result
        if schema == 'seraph.alias-partition-compensation/1':
            native = self.compensation.get(session, scope, operation_id=operation, principal_id=actor, _budget=budget)
            payload = dict(native['request'], plan_digest=plan_token(UNDO_PLAN, scope, native['request']['plan_digest']))
            result=dict(schema=UNDO, scope_id=scope, principal_id=actor, operation_id=operation, request=payload,
                native_schema=native['schema'], aliases_restored=len(native['restored']), compensation_applied=True,
                history_retained=True, knowledge_reassigned=False, registration_keys_changed=False,
                identity_attestations_transferred=False, full_split_complete=False, execution_scope=SCOPE)
            if native['compensation_checkpoint']['schema']=='seraph.alias-partition-checkpoint/3':
                result.update(notes_preserved=len(native['compensation_checkpoint']['current_knowledge']['mapped_notes']),synchronization_resumed=False)
            return result
        fail('NOT_FOUND', 'A verified native alias release or compensation receipt is required.')

    def get(self, session, scope_id, *, operation_id, original_principal_id=None):
        actor = session.principal_id if original_principal_id is None else exact_id(original_principal_id, 'original_principal_id')
        with self.store.transaction(read_only=True):
            self._authority(session, scope_id)
            record = self._record(session, scope_id, actor, exact_id(operation_id, 'operation_id'), [0])
            return dict(record=record, historical_record_only=True, current_eligibility_checked=False, authorization_granted=False)

    def list(self, session, scope_id, *, after='', limit=25):
        if type(limit) is not int or not 1 <= limit <= 100:
            fail('INPUT_INVALID', 'Use a page size from 1 to 100.')
        if type(after) is not str or after and (not after.isascii() or not after.isdecimal() or len(after) > 19 or not 0 < int(after) < 2**63):
            fail('INPUT_INVALID', 'Use the returned scoped alias history cursor.')
        with self.store.transaction(read_only=True):
            self._authority(session, scope_id)
            allowed = ('alias_partition_release', 'alias_partition_compensation')
            if after and not self.store.db.execute('SELECT 1 FROM outbox WHERE scope_id=? AND sequence=? AND aggregate_type IN (?,?)',
                    (scope_id, int(after), *allowed)).fetchone():
                fail('INPUT_INVALID', 'Use an alias history cursor from this scope.')
            rows = self.store.db.execute('SELECT sequence,aggregate_id,aggregate_type,event_type,operation_id FROM outbox WHERE scope_id=? AND sequence>? AND aggregate_type IN (?,?) ORDER BY sequence LIMIT ?',
                (scope_id, int(after or '0'), *allowed, limit + 1)).fetchall()
            items, budget = [], [0]
            for row in rows[:limit]:
                try:
                    reference = json.loads(row['aggregate_id'])
                except (ValueError, TypeError, RecursionError):
                    fail('MAPPING_INTEGRITY', 'Alias history identity is invalid.')
                if type(reference) is not list or len(reference) != 2 or any(type(v) is not str or not v for v in reference) or reference[1] != row['operation_id']:
                    fail('MAPPING_INTEGRITY', 'Alias history context is invalid.')
                record = self._record(session, scope_id, *reference, budget)
                expected = ('alias_partition_release', 'identity.alias_partition_released') if record['schema'] == APPLY else ('alias_partition_compensation', 'identity.alias_partition_compensated')
                if (row['aggregate_type'], row['event_type']) != expected:
                    fail('MAPPING_INTEGRITY', 'Alias history kind differs from its native proof.')
                items.append(record)
            return dict(items=items, has_more=len(rows) > limit, next_after=str(rows[limit - 1]['sequence']) if len(rows) > limit else None,
                historical_record_only=True, authorization_granted=False)

    def _existing(self, session, scope, operation, payload):
        with self.store.transaction(read_only=True):
            workspace = self.store._principal(session)['workspace_id']
            if not self.store.db.execute('SELECT 1 FROM operations WHERE workspace_id=? AND principal_id=? AND operation_id=?',
                    (workspace, session.principal_id, operation)).fetchone():
                return None
            record = self._record(session, scope, session.principal_id, operation, [0])
            if encode(record['request']) != encode(payload):
                fail('OPERATION_REUSED', 'Alias operation ID was already used for different input.')
            return record

    def apply(self, session, scope_id, *, source_entity_id, expected_source_revision, targets, decisions,
              decision_source_id, decision_source_revision, knowledge_dispositions, plan_digest, reason, operation_id,
              confirm_release=False,preserve_notes=False):
        if type(preserve_notes) is not bool:fail('INPUT_INVALID','Use an explicit original-note preservation choice.')
        if confirm_release is not True:
            fail('REVIEW_CONFIRMATION_REQUIRED', 'Explicitly confirm the complete alias partition while preserving existing knowledge.')
        args = json.loads(encode(dict(source_entity_id=source_entity_id, expected_source_revision=expected_source_revision,
            targets=targets, decisions=decisions, decision_source_id=decision_source_id,
            decision_source_revision=decision_source_revision, knowledge_dispositions=knowledge_dispositions)))
        if preserve_notes:args['preserve_notes']=True
        reason = text(reason, 'reason', 1500); operation = exact_id(operation_id, 'operation_id')
        if credential_like(reason):
            fail('CREDENTIAL_CONTENT', 'Do not put credentials in alias partition reasons.')
        payload = dict(args, plan_digest=text(plan_digest, 'plan_digest', 64), reason=reason, confirm_release=True)
        with self.store._lock:
            if self.store.db.in_transaction:
                fail('SPLIT_EXECUTION_CONTEXT', 'Use an independent alias command.')
            self._authority(session, scope_id, True)
            previous = self._existing(session, scope_id, operation, payload)
            if previous is not None:
                return previous
            reader = self.store.open_reader()
            try:
                fresh = EntitySplitAliasCommands(reader).preview(session, scope_id, **args)
            finally:
                reader.close()
            if fresh['plan_digest'] != payload['plan_digest']:
                fail('REVISION_CONFLICT', 'Read a fresh complete public alias partition plan.')
            if not fresh['execution_available']:
                fail('SPLIT_REVIEW_REQUIRED', 'Resolve all alias partition and preservation prerequisites.')
            self.core._release_local(session, scope_id, arguments=args, plan_digest=fresh['core_plan_digest'], reason=reason,
                operation_id=operation, confirm_release=True)
            return self.get(session, scope_id, operation_id=operation)['record']

    def compensation_preview(self, session, scope_id, *, original_operation_id, original_principal_id=None):
        actor = session.principal_id if original_principal_id is None else exact_id(original_principal_id, 'original_principal_id')
        with self.store.transaction(read_only=True):
            self._authority(session, scope_id)
            original = self._record(session, scope_id, actor, exact_id(original_operation_id, 'original_operation_id'), [0])
            if original['schema'] != APPLY:
                fail('NOT_FOUND', 'Use an original alias release, not a compensation receipt.')
            native = self.compensation.preview(session, scope_id, original_operation_id=original_operation_id, original_principal_id=actor)
            result = dict(native, schema=UNDO_PLAN, core_plan_digest=native['plan_digest'], authorization_granted=False,
                explicit_confirmation_required=True, execution_scope=SCOPE)
            result['plan_digest'] = plan_token(UNDO_PLAN, scope_id, native['plan_digest'])
            return result

    def compensate(self, session, scope_id, *, original_operation_id, plan_digest, reason, operation_id,
                   original_principal_id=None, confirm_compensation=False):
        if confirm_compensation is not True:
            fail('REVIEW_CONFIRMATION_REQUIRED', 'Explicitly confirm a fresh complete original alias topology restoration.')
        actor = session.principal_id if original_principal_id is None else exact_id(original_principal_id, 'original_principal_id')
        operation = exact_id(operation_id, 'operation_id'); reason = text(reason, 'reason', 1500)
        if credential_like(reason):
            fail('CREDENTIAL_CONTENT', 'Do not put credentials in alias compensation reasons.')
        payload = dict(original_operation_id=exact_id(original_operation_id, 'original_operation_id'), original_principal_id=actor,
            plan_digest=text(plan_digest, 'plan_digest', 64), reason=reason, confirm_compensation=True)
        with self.store._lock:
            if self.store.db.in_transaction:
                fail('SPLIT_EXECUTION_CONTEXT', 'Use an independent alias compensation command.')
            self._authority(session, scope_id, True)
            previous = self._existing(session, scope_id, operation, payload)
            if previous is not None:
                return previous
            reader = self.store.open_reader()
            try:
                fresh = EntitySplitAliasCommands(reader).compensation_preview(session, scope_id,
                    original_operation_id=payload['original_operation_id'], original_principal_id=actor)
            finally:
                reader.close()
            if fresh['plan_digest'] != payload['plan_digest']:
                fail('REVISION_CONFLICT', 'Read a fresh complete public alias compensation plan.')
            if not fresh['execution_available']:
                fail('ALIAS_PARTITION_COMPENSATION_BLOCKED', 'Later changes prevent this original alias restoration.')
            self.compensation._compensate_local(session, scope_id, **dict(payload, plan_digest=fresh['core_plan_digest']), operation_id=operation)
            return self.get(session, scope_id, operation_id=operation)['record']
