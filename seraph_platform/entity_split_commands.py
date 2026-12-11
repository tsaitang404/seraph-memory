"""Public audited candidate partition commands and durable history.

Existing singleton identities only; alias/key/note disposition remains closed.
"""
import json
from .core import fail, text, digest, encode, PlatformError
from .entity_split_routes import exact_id
from .entity_split_core import CoreEntitySplit
from .entity_split_preview import EntitySplitPreview
from .entity_merge_scope import scope_reference_contract
from .entity_merge_core import RETAINED_TABLES
from .privacy import credential_like

APPLY = 'seraph.entity-split-command/1'
UNDO = 'seraph.entity-split-compensation-command/1'
KINDS = {APPLY: 'entity.split_apply', UNDO: 'entity.split_compensate_public'}
EVENTS = {APPLY: 'entity.split_applied', UNDO: 'entity.split_compensated_public'}


def native_id(schema, actor, operation):
    return ('entity-split-core:' if schema == APPLY else 'entity-split-compensation-core:')+digest([actor, operation])


class EntitySplitCommands:
    def __init__(self, store):
        self.store, self.core = store, CoreEntitySplit(store)

    def _authority(self, session, scope, write=False):
        self.store._admin(session)
        for permission in (('read', 'write', 'accept') if write else ('read',)):
            self.store._authorize(session, scope, permission)

    def preview(self, session, scope_id, *, source_entity_id, expected_source_revision, targets, routes=None, support_reviews=None, endpoint_reviews=None, preserve_notes=False):
        with self.store.transaction(read_only=True):
            self._authority(session, scope_id)
            raw = EntitySplitPreview(self.store).preview(session, scope_id, source_entity_id=source_entity_id,
                expected_source_revision=expected_source_revision, targets=targets, routes=routes, support_reviews=support_reviews, endpoint_reviews=endpoint_reviews, preserve_notes=preserve_notes)
            contract = scope_reference_contract(self.store, scope_id)
            blockers = set(raw['blockers']) - {'SPLIT_EXECUTOR_NOT_IMPLEMENTED', 'SPLIT_REFERENCE_HANDLING_INCOMPLETE'}
            if not contract['supported'] or any(r['table'] not in RETAINED_TABLES for r in raw['declared_dependencies']['tables']):
                blockers.add('SPLIT_SCOPE_UNSUPPORTED')
            if not raw['target_support_reviews']['semantic_review_complete']:
                blockers.add('SPLIT_TARGET_SUPPORT_REVIEW_REQUIRED')
            result = dict(raw, schema='seraph.entity-split-application-plan/1', core_plan_digest=raw['plan_digest'],
                          blockers=sorted(blockers), execution_available=not blockers, scope_reference_contract=contract,
                          full_split_complete=False, explicit_confirmation_required=True,
                          execution_scope='candidate_endpoints_only_existing_independent_entities',
                          aliases_and_registration_keys_retained=True)
            result.pop('plan_digest')
            result['plan_digest'] = digest(result)
            return result

    def _context(self):
        if self.store.db.in_transaction:
            fail('SPLIT_EXECUTION_CONTEXT', 'Use an independent top-level identity command.')

    def apply(self, session, scope_id, *, source_entity_id, expected_source_revision, targets, routes,
              support_reviews, plan_digest, reason, operation_id, confirm_split=False, endpoint_reviews=None, preserve_notes=False):
        if confirm_split is not True:
            fail('REVIEW_CONFIRMATION_REQUIRED', 'Explicitly confirm the complete reviewed endpoint partition.')
        operation_id = exact_id(operation_id, 'operation_id')
        payload = dict(source_entity_id=source_entity_id, expected_source_revision=expected_source_revision,
                       targets=targets, routes=routes, support_reviews=support_reviews, plan_digest=text(plan_digest, 'plan_digest'),
                       reason=text(reason, 'reason', 2000), confirm_split=True)
        if credential_like(payload['reason']):
            fail('CREDENTIAL_CONTENT', 'Do not put credentials in identity reasons.')
        from .entity_split_endpoint_reviews import normalize
        endpoint_reviews = normalize(endpoint_reviews)
        if endpoint_reviews is not None: payload['endpoint_reviews'] = endpoint_reviews
        if type(preserve_notes) is not bool: fail('INPUT_INVALID', 'Use an explicit note preservation choice.')
        if preserve_notes: payload['preserve_notes'] = True
        payload = json.loads(encode(payload))
        with self.store._lock:
            self._context()
            self._authority(session, scope_id, True)
            def action():
                reader = self.store.open_reader()
                try:
                    fresh = EntitySplitCommands(reader).preview(session, scope_id, **{k: payload[k] for k in
                        ('source_entity_id', 'expected_source_revision', 'targets', 'routes', 'support_reviews', 'endpoint_reviews', 'preserve_notes') if k in payload})
                finally:
                    reader.close()
                if fresh['plan_digest'] != payload['plan_digest']:
                    fail('REVISION_CONFLICT', 'Read a fresh complete public split plan.')
                if not fresh['execution_available']:
                    fail('SPLIT_REVIEW_REQUIRED', 'Resolve remaining split obligations before execution.')
                child = native_id(APPLY, session.principal_id, operation_id)
                native_args = dict(payload, plan_digest=fresh['core_plan_digest'], operation_id=child)
                native = self.core._apply_local(session, scope_id, **native_args, _within_command=True)
                self.store._event(scope_id, 'entity_split_command', encode([session.principal_id, operation_id]), 1, EVENTS[APPLY], operation_id)
                return dict(schema=APPLY, scope_id=scope_id, principal_id=session.principal_id, operation_id=operation_id,
                            request=payload, native_operation_id=child, core_plan_digest=fresh['core_plan_digest'],
                            source_entity_id=native['source_entity_id'], assertions_revised=len(native['migrated_assertions']),
                            **({'notes_preserved':len(native['compensation_checkpoint']['mapped_notes'])} if preserve_notes else {}),
                            history_retained=True, independent_support_created=False, accepted_revisions_transferred=False,
                            synchronization_resumed=False, full_split_complete=False)
            return self.store._command(session, scope_id, 'admin', operation_id, KINDS[APPLY], payload, action)

    def _load(self, session, actor, operation, budget):
        workspace = self.store._admin(session)['workspace_id']
        args = (workspace, actor, operation)
        size = self.store.db.execute('SELECT length(CAST(result_json AS BLOB)) FROM operations WHERE workspace_id=? AND principal_id=? AND operation_id=?', args).fetchone()
        if size is None:
            fail('NOT_FOUND', 'Identity command receipt unavailable.')
        budget[0] += size[0]
        if size[0] > 1_000_000 or budget[0] > 8*1024*1024:
            fail('SPLIT_PLAN_LIMIT', 'Complete receipt verification exceeds its byte budget.')
        row = self.store.db.execute('SELECT input_digest,result_json FROM operations WHERE workspace_id=? AND principal_id=? AND operation_id=?', args).fetchone()
        try:
            value = json.loads(row['result_json'])
        except (ValueError, TypeError, RecursionError):
            fail('MAPPING_INTEGRITY', 'Identity receipt is invalid.')
        if not isinstance(value, dict):
            fail('MAPPING_INTEGRITY', 'Identity receipt context is invalid.')
        return row['input_digest'], value

    def _record(self, session, scope, actor, operation, budget, apply_only=False):
        fingerprint, value = self._load(session, actor, operation, budget)
        schema, payload = value.get('schema'), value.get('request')
        if schema not in KINDS or apply_only and schema != APPLY or value.get('scope_id') != scope or value.get('principal_id') != actor or value.get('operation_id') != operation:
            fail('NOT_FOUND', 'Matching public scoped split receipt required.')
        if not isinstance(payload, dict) or fingerprint != digest(dict(kind=KINDS[schema], scope_id=scope, payload=payload)):
            fail('MAPPING_INTEGRITY', 'Public split request is invalid.')
        required = ({'source_entity_id', 'expected_source_revision', 'targets', 'routes', 'support_reviews', 'plan_digest', 'reason', 'confirm_split'} if schema == APPLY
                    else {'original_operation_id', 'original_principal_id', 'plan_digest', 'reason', 'confirm_compensation'})
        if schema == APPLY and 'endpoint_reviews' in payload:
            required = required | {'endpoint_reviews'}
            from .entity_split_endpoint_reviews import normalize
            if normalize(payload['endpoint_reviews']) != payload['endpoint_reviews']: fail('MAPPING_INTEGRITY', 'Noncanonical endpoint review references.')
        if schema == APPLY and 'preserve_notes' in payload:
            required = required | {'preserve_notes'}
            if payload['preserve_notes'] is not True: fail('MAPPING_INTEGRITY', 'Explicit preserved-note choice required.')
        if set(payload) != required:
            fail('MAPPING_INTEGRITY', 'Split request fields are incomplete.')
        child = native_id(schema, actor, operation)
        if value.get('native_operation_id') != child:
            fail('MAPPING_INTEGRITY', 'Split native receipt identity differs.')
        native_input, native = self._load(session, actor, child, budget)
        if schema == APPLY:
            expected = dict(payload, plan_digest=value.get('core_plan_digest'))
            native_schema, kind = 'seraph.core-entity-split/1', 'entity.split_candidates'
            if native.get('request') != expected or payload['confirm_split'] is not True:
                fail('MAPPING_INTEGRITY', 'Public split differs from its native request.')
        else:
            original = self._record(session, scope, payload['original_principal_id'], payload['original_operation_id'], budget, True)
            expected = dict(payload, original_operation_id=original['native_operation_id'], plan_digest=value.get('core_plan_digest'))
            native_schema, kind = 'seraph.core-entity-split-compensation/1', 'entity.split_compensate'
            if native.get('request') != expected or payload['confirm_compensation'] is not True:
                fail('MAPPING_INTEGRITY', 'Public compensation differs from its native request.')
        if (native_input != digest(dict(kind=kind, scope_id=scope, payload=expected)) or native.get('schema') != native_schema
                or native.get('scope_id') != scope or native.get('principal_id') != actor or native.get('operation_id') != child):
            fail('MAPPING_INTEGRITY', 'Split lacks its matching native execution receipt.')
        revisions = native.get('migrated_assertions' if schema == APPLY else 'restored_assertions')
        if schema == APPLY and payload.get('preserve_notes'):
            from .entity_split_notes import verify_preserved_notes
            checkpoint=native.get('compensation_checkpoint')
            if not isinstance(checkpoint,dict) or checkpoint.get('schema')!='seraph.entity-split-checkpoint/2' or checkpoint.get('scope_id')!=scope or checkpoint.get('fingerprint')!=digest({k:v for k,v in checkpoint.items() if k!='fingerprint'}):fail('MAPPING_INTEGRITY','Invalid preserved-note checkpoint.')
            if type(value.get('notes_preserved')) is not int or value['notes_preserved']!=verify_preserved_notes(self.store,scope,checkpoint.get('mapped_notes')):fail('MAPPING_INTEGRITY','Preserved-note count differs from native checkpoint.')
        if schema == APPLY and payload.get('endpoint_reviews'):
            if not isinstance(revisions, list): fail('MAPPING_INTEGRITY', 'Missing reviewed split revision inventory.')
            from .interpretation_decision import inspect
            for ref in payload['endpoint_reviews']:
                rows = [r for r in revisions if r.get('assertion_id') == ref['assertion_id'] and r.get('before_revision') == ref['assertion_revision']]
                if len(rows) != 1 or not inspect(self.store,session,scope,ref['assertion_id'],rows[0]['after_revision']).get('native_binding_verified'):
                    fail('MAPPING_INTEGRITY', 'Reviewed split lacks an exact native endpoint binding.')
        source = payload['source_entity_id'] if schema == APPLY else original['source_entity_id']
        if not isinstance(revisions, list) or type(value.get('assertions_revised')) is not int or value['assertions_revised'] != len(revisions):
            fail('MAPPING_INTEGRITY', 'Public and native revision counts differ.')
        if schema == APPLY and (value.get('source_entity_id') != source or native.get('source_entity_id') != source):
            fail('MAPPING_INTEGRITY', 'Public and native source identities differ.')
        event = 'entity.split_candidates_revised' if schema == APPLY else 'entity.split_compensated'
        aggregate = 'entity_split' if schema == APPLY else 'entity_split_compensation'
        if not self.store.db.execute('SELECT 1 FROM outbox WHERE scope_id=? AND aggregate_type=? AND aggregate_id=? AND event_type=? AND operation_id=?',
            (scope, aggregate, source, event, child)).fetchone():
            fail('MAPPING_INTEGRITY', 'Split lacks its native execution event.')
        if not self.store.db.execute('SELECT 1 FROM outbox WHERE scope_id=? AND aggregate_type=? AND aggregate_id=? AND event_type=? AND operation_id=?',
            (scope, 'entity_split_command', encode([actor, operation]), EVENTS[schema], operation)).fetchone():
            fail('MAPPING_INTEGRITY', 'Split lacks its public history event.')
        return value

    def get(self, session, scope_id, *, operation_id, original_principal_id=None):
        actor = session.principal_id if original_principal_id is None else exact_id(original_principal_id, 'original_principal_id')
        with self.store.transaction(read_only=True):
            self._authority(session, scope_id)
            value = self._record(session, scope_id, actor, exact_id(operation_id, 'operation_id'), [0])
            return dict(record=value, historical_record_only=True, current_eligibility_checked=False, authorization_granted=False)

    def list(self, session, scope_id, *, after='', limit=25):
        if type(limit) is not int or not 1 <= limit <= 100:
            fail('INPUT_INVALID', 'Use a page size from 1 to 100.')
        if not isinstance(after, str) or after and (not after.isascii() or not after.isdecimal() or len(after) > 19 or not 0 < int(after) < 2**63):
            fail('INPUT_INVALID', 'Use the returned split history cursor.')
        with self.store.transaction(read_only=True):
            self._authority(session, scope_id)
            if after and not self.store.db.execute("SELECT 1 FROM outbox WHERE scope_id=? AND sequence=? AND aggregate_type='entity_split_command'", (scope_id, int(after))).fetchone():
                fail('INPUT_INVALID', 'Use a split history cursor from this scope.')
            rows = self.store.db.execute("SELECT sequence,aggregate_id,event_type,operation_id FROM outbox WHERE scope_id=? AND sequence>? AND aggregate_type='entity_split_command' ORDER BY sequence LIMIT ?", (scope_id, int(after or '0'), limit+1)).fetchall()
            items, budget = [], [0]
            for row in rows[:limit]:
                try:
                    reference = json.loads(row['aggregate_id'])
                except (ValueError, TypeError):
                    fail('MAPPING_INTEGRITY', 'Split history event is invalid.')
                if not isinstance(reference, list) or len(reference) != 2 or any(not isinstance(v, str) for v in reference) or reference[1] != row['operation_id']:
                    fail('MAPPING_INTEGRITY', 'Split history context is invalid.')
                record = self._record(session, scope_id, *reference, budget)
                if row['event_type'] != EVENTS[record['schema']]:
                    fail('MAPPING_INTEGRITY', 'Split history kind differs.')
                items.append(record)
            return dict(items=items, has_more=len(rows) > limit, next_after=str(rows[limit-1]['sequence']) if len(rows) > limit else None,
                        historical_record_only=True, authorization_granted=False)

    def compensation_preview(self, session, scope_id, *, original_operation_id, original_principal_id=None):
        actor = session.principal_id if original_principal_id is None else exact_id(original_principal_id, 'original_principal_id')
        operation = exact_id(original_operation_id, 'original_operation_id')
        with self.store.transaction(read_only=True):
            self._authority(session, scope_id)
            original = self._record(session, scope_id, actor, operation, [0], True)
            result = dict(schema='seraph.entity-split-compensation-plan/1', scope_id=scope_id, principal_id=session.principal_id,
                          original_operation_id=operation, original_principal_id=actor, blockers=[], execution_available=False,
                          full_split_complete=False, authorization_granted=False)
            try:
                prepared = self.core._compensation_preview(session, scope_id, original_operation_id=original['native_operation_id'], original_principal_id=actor)
                result.update(execution_available=True, core_plan_digest=prepared['plan_digest'], assertions_to_revise=len(prepared['assertions']))
            except PlatformError as error:
                result['blockers'] = [error.code]
            result['plan_digest'] = digest(result)
            return result

    def compensate(self, session, scope_id, *, original_operation_id, plan_digest, reason, operation_id,
                   original_principal_id=None, confirm_compensation=False):
        if confirm_compensation is not True:
            fail('REVIEW_CONFIRMATION_REQUIRED', 'Explicitly confirm the fresh guarded compensation.')
        actor = session.principal_id if original_principal_id is None else exact_id(original_principal_id, 'original_principal_id')
        operation_id = exact_id(operation_id, 'operation_id')
        payload = dict(original_operation_id=exact_id(original_operation_id, 'original_operation_id'), original_principal_id=actor,
                       plan_digest=text(plan_digest, 'plan_digest'), reason=text(reason, 'reason', 2000), confirm_compensation=True)
        if credential_like(payload['reason']):
            fail('CREDENTIAL_CONTENT', 'Do not put credentials in identity reasons.')
        with self.store._lock:
            self._context()
            self._authority(session, scope_id, True)
            def action():
                reader = self.store.open_reader()
                try:
                    fresh = EntitySplitCommands(reader).compensation_preview(session, scope_id,
                        original_operation_id=payload['original_operation_id'], original_principal_id=actor)
                finally:
                    reader.close()
                if fresh['plan_digest'] != payload['plan_digest']:
                    fail('REVISION_CONFLICT', 'Read a fresh complete public compensation plan.')
                if not fresh['execution_available']:
                    fail('SPLIT_COMPENSATION_UNSUPPORTED', 'Resolve later changes before compensation.')
                original = self._record(session, scope_id, actor, payload['original_operation_id'], [0], True)
                child = native_id(UNDO, session.principal_id, operation_id)
                native_args = dict(payload, original_operation_id=original['native_operation_id'],
                                   plan_digest=fresh['core_plan_digest'], operation_id=child)
                native = self.core._compensate_local(session, scope_id, **native_args, _within_command=True)
                self.store._event(scope_id, 'entity_split_command', encode([session.principal_id, operation_id]), 1, EVENTS[UNDO], operation_id)
                return dict(schema=UNDO, scope_id=scope_id, principal_id=session.principal_id, operation_id=operation_id,
                            request=payload, native_operation_id=child, core_plan_digest=fresh['core_plan_digest'],
                            compensation_applied=True, assertions_revised=len(native['restored_assertions']),
                            history_retained=True, accepted_revisions_transferred=False, synchronization_resumed=False, full_split_complete=False)
            return self.store._command(session, scope_id, 'admin', operation_id, KINDS[UNDO], payload, action)
