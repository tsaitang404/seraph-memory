"""Private, preserve-only alias partition execution.

No raw public grant. The reviewed public workflow projects this one native
command. Explicit note preservation retains bindings and pauses sync atomically;
key ownership transfer remains closed. Compensation keeps the note pauses.
"""
import json
from .core import fail, digest, encode, text, PlatformError
from .privacy import credential_like
from .entity_split_identity import SplitIdentityPreview
from .entity_split_knowledge_prepare import SplitKnowledgePreparation
from .entity_redirects import EntityRedirects
from .assertion_interpretation import AssertionInterpretation


class AliasPartitionRelease:
    KIND = 'entity.split_alias_release'

    def __init__(self, store):
        self.store = store

    def _get(self, session, scope_id, *, operation_id, principal_id=None, _budget=None):
        from .alias_partition_receipts import release_receipt
        actor = session.principal_id if principal_id is None else text(principal_id, 'principal_id')
        with self.store.transaction(read_only=True):
            return release_receipt(self.store, session, scope_id, actor, text(operation_id, 'operation_id'), _budget)

    def _compensation_preview(self, session, scope_id, **arguments):
        from .alias_partition_compensation import AliasPartitionCompensation
        return AliasPartitionCompensation(self.store).preview(session, scope_id, **arguments)

    def _compensate_local(self, session, scope_id, **arguments):
        from .alias_partition_compensation import AliasPartitionCompensation
        return AliasPartitionCompensation(self.store)._compensate_local(session, scope_id, **arguments)

    def preview(self, session, scope_id, **arguments):
        with self.store.transaction(read_only=True):
            identity = SplitIdentityPreview(self.store).preview(session, scope_id, **arguments)
            preserve_notes=arguments.get('preserve_notes',False)
            preparation = SplitKnowledgePreparation(self.store).preview(session, scope_id, allow_identity_only=True,allow_preserved_notes=preserve_notes, **arguments)
            from .entity_merge_scope import scope_reference_contract
            from .entity_merge_core import RETAINED_TABLES
            from .entity_reference_inventory import EntityReferenceInventory
            contract = scope_reference_contract(self.store, scope_id)
            roots = [('entities', {'id': m['entity_id']}, {'source'}) for m in identity['members']]
            roots += [('assertions', {'id': key}, {'source'})
                for key in sorted({r['assertion_id'] for r in identity['historical_impact']['revisions']})]
            dependencies = EntityReferenceInventory(self.store).census(scope_id, roots)
            unreviewed = sorted(r['table'] for r in dependencies['tables'] if r['table'] not in RETAINED_TABLES)
            # These obligations are fulfilled by the exact reviewed partition,
            # complete per-version preservation choices and atomic capture below.
            fulfilled = {'SPLIT_IDENTITY_EXECUTION_NOT_IMPLEMENTED',
                'SPLIT_HISTORICAL_INTERPRETATION_STORAGE_REQUIRED',
                'SPLIT_KNOWLEDGE_IDENTITY_REVIEW_REQUIRED', 'SPLIT_ACCEPTED_IDENTITY_REVIEW_REQUIRED'}
            blockers = (set(identity['blockers']) - fulfilled) | set(preparation['blockers'])
            from .alias_partition_checkpoint import history_intact
            if not history_intact(self.store):
                blockers.add('ALIAS_REDIRECT_HISTORY_REQUIRED')
            from .scope_mutation_tracking import audit as audit_scope
            if not audit_scope(self.store)['intact'] or not self.store.db.execute('SELECT 1 FROM scope_mutation_epochs WHERE scope_id=?',(scope_id,)).fetchone():
                blockers.add('SCOPE_TRACKING_REQUIRED')
            if not contract['supported'] or unreviewed:
                blockers.add('SPLIT_ALIAS_REFERENCE_REVIEW_REQUIRED')
            plans = preparation['knowledge_disposition']['plans']
            if any(p['action'] != 'preserve_current_interpretation' for p in plans):
                blockers.add('SPLIT_ALIAS_PRESERVATION_REQUIRED')
            releases = [d for d in identity['decisions'] if d['action'] == 'release_alias']
            if not releases:
                blockers.add('SPLIT_ALIAS_RELEASE_REQUIRED')
            from .entity_split_notes import inspect_alias_note_disposition
            notes=inspect_alias_note_disposition(self.store,session,scope_id,identity,preserve_notes=preserve_notes)
            if preserve_notes:
                notes['execution_supported']=True
                notes['fingerprint']=digest({k:v for k,v in notes.items() if k!='fingerprint'})
            result = dict(schema='seraph.alias-partition-release-plan/1', scope_id=scope_id,
                identity_plan_digest=identity['plan_digest'], preparation_plan_digest=preparation['plan_digest'],
                scope_contract=contract, declared_dependencies_digest=digest(dependencies), unreviewed_reference_tables=unreviewed,
                members=identity['members'], decisions=identity['decisions'], projected_groups=identity['projected_groups'],
                canonical_changes=identity['canonical_changes'], historical_impact=identity['historical_impact'],
                note_obligations=notes,
                blockers=sorted(blockers), internal_release_available=not blockers,
                public_write_available=False, compensation_available=False, full_split_complete=False,
                registration_key_ownership='retain_original_entity_id', knowledge_reassigned=False)
            if preparation.get('identity_only'):
                result['identity_only'] = True
            if len(encode(result).encode()) > 800000:
                fail('SPLIT_PLAN_LIMIT', 'Complete alias partition exceeds its verification budget.')
            result['plan_digest'] = digest(result)
            return result

    def _verify_partition(self, session, scope, plan):
        """Verify actual direct edges, all descendants and unchanged key owners."""
        from .entity_merge_preview import EntityMergePreview
        from .trust import EvidenceTrust
        resolver = EntityRedirects(self.store)
        decisions = {d['entity_id']: d for d in plan['decisions']}
        groups = {}
        for member in plan['members']:
            key = member['entity_id']
            entity = self.store.get_entity(session, scope, key)
            keys, _, _ = EntityMergePreview(self.store)._keys(scope, key)
            if (entity['current_revision'] != member['entity_revision']
                    or digest(keys) != member['key_inventory_fingerprint']
                    or EvidenceTrust(self.store)._identity_state(session, scope, key) != member['identity']):
                fail('MAPPING_INTEGRITY', 'Alias release changed entity, registration keys or identity attestation.')
            resolution = resolver._resolve_in_snapshot(scope, key)
            groups.setdefault(resolution['canonical_id'], []).append(key)
            direct = resolution['path'][0] if resolution['path'] else None
            released = decisions[key]['action'] == 'release_alias'
            expected_revision = member['redirect_revision'] + int(released)
            expected_target = None if released else member['direct_target_id']
            if ((direct['revision'] if direct else 0) != expected_revision
                    or (direct['target_id'] if direct else None) != expected_target
                    or (released and direct['state'] != 'released')):
                fail('MAPPING_INTEGRITY', 'Alias release differs from the complete reviewed direct-edge partition.')
        actual = [dict(canonical_entity_id=root, member_ids=sorted(ids)) for root, ids in sorted(groups.items())]
        if actual != plan['projected_groups']:
            fail('MAPPING_INTEGRITY', 'Actual alias partition differs from the reviewed projection.')
        interpreter = AssertionInterpretation(self.store)
        for record in plan['historical_impact']['revisions']:
            meaning = interpreter._read(session, scope, record['assertion_id'], record['revision'])
            if meaning['body_fingerprint'] != record['body_fingerprint']:
                fail('MAPPING_INTEGRITY', 'Alias release changed a historical knowledge body.')
            expected = {e['field']: (e['stored_entity_id'], e['before_canonical_id']) for e in record['endpoints']}
            actual = {field: (e['stored_entity_id'], e['interpreted_entity_id']) for field, e in meaning['endpoints'].items()}
            if actual != expected:
                fail('MAPPING_INTEGRITY', 'Alias release changed an existing knowledge interpretation.')

    def _release_local(self, session, scope_id, *, arguments, plan_digest, reason, operation_id,
                       confirm_release=False):
        if confirm_release is not True:
            fail('REVIEW_CONFIRMATION_REQUIRED', 'Explicitly confirm the complete preserve-only alias partition.')
        reason = text(reason, 'reason', 1500)
        operation_id = text(operation_id, 'operation_id')
        if credential_like(reason):
            fail('CREDENTIAL_CONTENT', 'Do not retain credentials in partition reasons.')
        payload = json.loads(encode(dict(arguments=arguments, plan_digest=text(plan_digest, 'plan_digest'),
            reason=reason, confirm_release=True)))
        with self.store._lock:
            if self.store.db.in_transaction:
                fail('SPLIT_EXECUTION_CONTEXT', 'Run alias release as an independent managed command.')
            SplitKnowledgePreparation(self.store)._authority(session, scope_id, True)

            def effect():
                reader = self.store.open_reader()
                try:
                    with reader.transaction(read_only=True):
                        fresh = AliasPartitionRelease(reader).preview(session, scope_id, **payload['arguments'])
                        frontier = tuple(reader.db.execute('SELECT min(sequence),max(sequence) FROM read_mutation_events').fetchone())
                        schema = reader.db.execute('PRAGMA schema_version').fetchone()[0]
                except PlatformError as error:
                    if error.code == 'SPLIT_IDENTITY_REVIEW_REQUIRED':
                        fail('REVISION_CONFLICT', 'Identity review no longer matches this partition.')
                    raise
                finally:
                    reader.close()
                if (frontier != tuple(self.store.db.execute('SELECT min(sequence),max(sequence) FROM read_mutation_events').fetchone())
                        or schema != self.store.db.execute('PRAGMA schema_version').fetchone()[0]):
                    fail('SPLIT_EXECUTION_CONTEXT', 'Partition execution must begin from the complete committed snapshot.')
                if fresh['plan_digest'] != payload['plan_digest']:
                    fail('REVISION_CONFLICT', 'Knowledge, identity, review or task state changed; inspect a new partition.')
                if fresh['blockers']:
                    fail('SPLIT_REVIEW_REQUIRED', 'Resolve all preserve-only alias release prerequisites.')
                from .promotion_policy_retention import checkpoint as policy_checkpoint
                policy_before=policy_checkpoint(self.store,scope_id)
                child = 'split-alias-knowledge:' + digest([session.principal_id, operation_id])
                workspace = self.store._principal(session)['workspace_id']
                if self.store.db.execute('SELECT 1 FROM operations WHERE workspace_id=? AND principal_id=? AND operation_id=?',
                        (workspace, session.principal_id, child)).fetchone():
                    fail('SPLIT_OPERATION_REUSED', 'Do not adopt a previous preparation as a new alias release.')
                edge_operations = {d['entity_id']: 'split-alias-edge:' + digest([session.principal_id, operation_id, d['entity_id']])
                    for d in fresh['decisions'] if d['action'] == 'release_alias'}
                for edge_operation in edge_operations.values():
                    if self.store.db.execute('SELECT 1 FROM entity_redirect_revisions WHERE scope_id=? AND operation_id=?',
                            (scope_id, edge_operation)).fetchone():
                        fail('SPLIT_OPERATION_REUSED', 'Do not adopt a previous redirect change as a new partition.')
                prepared = SplitKnowledgePreparation(self.store)._prepare_local(session, scope_id,
                    arguments=payload['arguments'], plan_digest=fresh['preparation_plan_digest'], reason=reason,
                    operation_id=child, confirm_prepare=True, _within_command=True, allow_identity_only=fresh.get('identity_only',False),
                    allow_preserved_notes=payload['arguments'].get('preserve_notes',False))
                if payload['arguments'].get('preserve_notes'):
                    from .entity_split_notes import pause_preserved_notes
                    pause_preserved_notes(self.store,session,scope_id,{m['entity_id'] for m in fresh['members']},
                        fresh['note_obligations'],operation_id=operation_id)
                releases = []
                for decision in fresh['decisions']:
                    if decision['action'] != 'release_alias':
                        continue
                    released = EntityRedirects(self.store)._append_in_transaction(session, scope_id,
                        source_id=decision['entity_id'], target_id=None, state='released',
                        expected_redirect_revision=decision['expected_redirect_revision'],
                        expected_source_revision=decision['expected_entity_revision'], expected_target_revision=None,
                        reason=reason, operation_id=edge_operations[decision['entity_id']])
                    releases.append(dict(released, operation_id=edge_operations[decision['entity_id']]))
                self._verify_partition(session, scope_id, fresh)
                self.store._event(scope_id, 'alias_partition_release', encode([session.principal_id, operation_id]),
                    payload['arguments']['expected_source_revision'], 'identity.alias_partition_released', operation_id)
                from .alias_partition_checkpoint import capture
                fields = ('entity_id', 'entity_revision', 'redirect_revision', 'direct_target_id',
                    'current_canonical_id', 'key_inventory_fingerprint', 'identity')
                checkpoint = capture(self.store, session, scope_id, arguments=payload['arguments'],
                    checkpoint_schema='seraph.alias-partition-checkpoint/3' if payload['arguments'].get('preserve_notes') else 'seraph.alias-partition-checkpoint/2',
                    member_ids=[m['entity_id'] for m in fresh['members']],
                    plans=[dict(assertion_id=a['assertion_id'], assertion_revision=a['assertion_revision']) for a in prepared['anchors']])
                result = dict(schema='seraph.alias-partition-release/2', scope_id=scope_id,
                    principal_id=session.principal_id, operation_id=operation_id, request=payload,
                    plan_digest=fresh['plan_digest'], releases=releases, projected_groups=fresh['projected_groups'],
                    knowledge_preparation_operation_id=child, knowledge_preparation_plan_digest=prepared['plan_digest'],
                    preserved_versions=len(prepared['anchors']), aliases_changed=True,
                    historical_meanings_preserved=True, registration_keys_changed=False,
                    identity_attestations_transferred=False, knowledge_reassigned=False,
                    public_write_available=False, compensation_available=False, full_split_complete=False,
                    original_members=[{k:m[k] for k in fields} for m in fresh['members']],
                    compensation_checkpoint=checkpoint, compensation_preview_required=True,
                    receipt_is_historical=True)
                if len(encode(result).encode()) > 2000000:
                    fail('SPLIT_PLAN_LIMIT', 'Complete alias release receipt exceeds its verification budget.')
                if policy_checkpoint(self.store,scope_id)!=policy_before:fail('REVISION_CONFLICT','Promotion policy changed during alias release.')
                return result

            return self.store._command(session, scope_id, 'write', operation_id, self.KIND, payload, effect)
