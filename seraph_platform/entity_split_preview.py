"""Snapshot-bound split inventory, without authorization to execute a split."""
import json

from .core import fail, revision, digest, encode, PlatformError
from .entity_split_routes import exact_id, partition_routes, MAX_ASSERTIONS
from .entity_redirects import EntityRedirects
from .assertion_identity import _aliases, identity_owners
from .entity_reference_inventory import EntityReferenceInventory
from .privacy import credential_like_json


class EntitySplitPreview:
    def __init__(self, store):
        self.store = store

    def preview(self, session, scope_id, *, source_entity_id, expected_source_revision,
                targets, routes=None, support_reviews=None, endpoint_reviews=None, preserve_notes=False):
        """Discover required choices when routes=None; validate all when supplied.

        Targets are exact {entity_id, expected_revision} records. All returned
        assertion content is fingerprints/endpoint metadata, never note text.
        """
        with self.store.transaction(read_only=True):
            store = self.store
            store._admin(session)
            store._authorize(session, scope_id, 'read')
            from .entity_split_endpoint_reviews import SplitEndpointReviews
            endpoint_decisions = SplitEndpointReviews(store, session, scope_id, endpoint_reviews)
            if not store.db.execute('PRAGMA query_only').fetchone()[0]:
                fail('SPLIT_PREVIEW_CONTEXT', 'Use an independent read-only split preview.')
            source = exact_id(source_entity_id, 'source_entity_id')
            expected = revision(expected_source_revision)
            if type(targets) is not list or not 1 <= len(targets) <= 64:
                fail('INPUT_INVALID', 'Choose from 1 to 64 existing targets with exact versions.')
            versions = {source: expected}
            for target in targets:
                if type(target) is not dict or set(target) != {'entity_id', 'expected_revision'}:
                    fail('INPUT_INVALID', 'Use exact versioned target records.')
                key = exact_id(target['entity_id'], 'entity_id')
                if key in versions:
                    fail('INPUT_INVALID', 'Source and destinations must be distinct.')
                versions[key] = revision(target['expected_revision'])
            resolver = EntityRedirects(store)
            from .trust import EvidenceTrust
            trust = EvidenceTrust(store)
            entities, blockers = [], {'SPLIT_EXECUTOR_NOT_IMPLEMENTED', 'SPLIT_REFERENCE_HANDLING_INCOMPLETE'}
            for key, version in sorted(versions.items()):
                entity = store.get_entity(session, scope_id, key)
                if entity['current_revision'] != version:
                    fail('REVISION_CONFLICT', 'An entity changed; read its current version.')
                resolution = resolver._resolve_in_snapshot(scope_id, key)
                members = sorted(_aliases(store, scope_id, resolution['canonical_id']))
                if members != [key]:
                    blockers.add('SPLIT_COMPONENT_ASSIGNMENT_REQUIRED')
                entities.append(dict(entity_id=key, revision=version, canonical_id=resolution['canonical_id'],
                                     component_members=members, redirect_digest=digest(resolution['path']),
                                     identity=trust._identity_state(session, scope_id, key)))
                if entities[-1]['identity']['status'] != 'verified':
                    blockers.add('SPLIT_ENTITY_IDENTITY_REVIEW_REQUIRED')
            source_members = set(next(e['component_members'] for e in entities if e['entity_id'] == source))
            if any(e['entity_id'] != source and source_members.intersection(e['component_members']) for e in entities):
                blockers.add('SPLIT_DESTINATION_COMPONENT_OVERLAP')
            all_members = {member for e in entities for member in e['component_members']}
            if len(all_members) > 1024:
                fail('SPLIT_PLAN_LIMIT', 'Complete split components exceed their member budget.')
            from .entity_merge_preview import EntityMergePreview
            key_reader = EntityMergePreview(store)
            member_guards = []
            for member in sorted(all_members):
                entity = store.get_entity(session, scope_id, member)
                identity = trust._identity_state(session, scope_id, member)
                keys, _, invalid = key_reader._keys(scope_id, member)
                member_guards.append(dict(entity_id=member, revision=entity['current_revision'], identity=identity,
                                          key_inventory_fingerprint=digest(keys), key_count=len(keys)))
                if identity['status'] != 'verified':
                    blockers.add('SPLIT_ENTITY_IDENTITY_REVIEW_REQUIRED')
                if invalid:
                    blockers.add('INVALID_DOMAIN_KEY')
            source_json = json.dumps(sorted(source_members))
            # Reject malformed scoped revisions instead of treating failed JSON
            # extraction or missing current rows as an empty relationship set.
            if store.db.execute("""SELECT 1 FROM assertions a LEFT JOIN assertion_revisions r
                ON r.assertion_id=a.id AND r.revision=a.current_revision AND r.scope_id=a.scope_id
                WHERE a.scope_id=? AND (r.assertion_id IS NULL OR NOT json_valid(r.body_json)
                OR json_type(CASE WHEN json_valid(r.body_json) THEN r.body_json ELSE '{}' END)!='object') LIMIT 1""",
                                (scope_id,)).fetchone():
                fail('MAPPING_INTEGRITY', 'Current assertion inventory is incomplete or malformed.')
            rows = store.db.execute("""SELECT a.id,a.current_revision,length(CAST(r.body_json AS BLOB)) AS bytes
                FROM assertions a JOIN assertion_revisions r
                ON r.assertion_id=a.id AND r.revision=a.current_revision AND r.scope_id=a.scope_id
                WHERE a.scope_id=? AND (json_extract(r.body_json,'$.subject_id') IN (SELECT value FROM json_each(?))
                OR json_extract(r.body_json,'$.object_entity_id') IN (SELECT value FROM json_each(?))
                OR EXISTS(SELECT 1 FROM assertion_interpretations i WHERE i.scope_id=a.scope_id AND i.assertion_id=a.id
                AND i.assertion_revision=a.current_revision AND i.retained_entity_id IN (SELECT value FROM json_each(?)))) ORDER BY a.id LIMIT ?""",
                                    (scope_id, source_json, source_json, source_json, MAX_ASSERTIONS + 1)).fetchall()
            if len(rows) > MAX_ASSERTIONS or sum(row['bytes'] for row in rows) > 800_000:
                fail('SPLIT_PLAN_LIMIT', 'Complete current assertion inventory exceeds its budget.')
            from .entity_split_interpretations import retained_source_obligations
            fixed_source = retained_source_obligations(store, session, scope_id, source_members)
            from .source_blocks import assertion_blocked
            records, metadata = [], []
            meanings = {}
            from .assertion_interpretation import AssertionInterpretation
            interpretation = AssertionInterpretation(store)
            for row in rows:
                key, version = row['id'], row['current_revision']
                if assertion_blocked(store, scope_id, key, version):
                    fail('SOURCE_USE_BLOCKED', 'Stopped assertion evidence requires separate review.')
                raw = store.db.execute('SELECT body_json FROM assertion_revisions WHERE assertion_id=? AND revision=? AND scope_id=?',
                                       (key, version, scope_id)).fetchone()[0]
                body = json.loads(raw)
                if credential_like_json(body, raw):
                    fail('CREDENTIAL_CONTENT', 'Protected assertion content requires separate review.')
                records.append(dict(assertion_id=key, revision=version, body=body))
                endpoint_ids = {field: body[field] for field in ('subject_id', 'object_entity_id')
                                if isinstance(body.get(field), str) and body[field] in source_members}
                meaning = interpretation._interpret_in_snapshot(scope_id, key, version)
                meanings[key] = meaning
                endpoint_ids.update({field:body[field] for field,endpoint in meaning['endpoints'].items()
                    if endpoint['pinned'] and endpoint['interpreted_entity_id'] in source_members})
                item = dict(assertion_id=key, revision=version, body_digest=digest(body),
                            source_fields=sorted(endpoint_ids), original_endpoint_ids=endpoint_ids)
                fixed = {f: endpoint for f, endpoint in meaning['endpoints'].items() if endpoint['pinned']}
                if fixed:
                    item.update(retained_endpoints=fixed, before_meaning_digest=digest(meaning))
                metadata.append(item)
            if len(encode(metadata).encode()) > 524288:
                fail('SPLIT_PLAN_LIMIT', 'Complete current endpoint metadata exceeds its shared byte budget.')
            roots = [('entities', {'id': key}, {'source'} if key in source_members else {'target'}) for key in sorted(all_members)]
            roots += [('assertions', {'id': row['id']}, {'source'}) for row in rows]
            literal_ids = {r['id'] for r in rows}
            roots += [('assertions', {'id': row['assertion_id']}, {'source'}) for row in fixed_source['items'] if row['assertion_id'] not in literal_ids]
            dependencies = EntityReferenceInventory(store).census(scope_id, roots)
            partition, collisions = None, []
            if routes is not None:
                partition = partition_routes(source_entity_id=source, target_entity_ids=sorted(set(versions)-{source}),
                                             assertions=records, routes=routes, source_component_ids=sorted(source_members),
                                             retained_source_endpoints={r['assertion_id']:{f:v['stored_entity_id'] for f,v in r['retained_endpoints'].items()} for r in fixed_source['items']})
                fixed_source['assignment_complete'] = True
                projected = {}
                originals = {r['assertion_id']: r['body'] for r in records}
                for change in partition['changes']:
                    meaning = meanings[change['assertion_id']]
                    original = originals[change['assertion_id']]
                    fixed = {f: endpoint for f, endpoint in meaning['endpoints'].items() if endpoint['pinned']}
                    # A split support document alone does not authorize rewriting
                    # a fixed endpoint. Unchanged counterparts use native carry.
                    changed_fixed = sorted({f for f in fixed if change['body'].get(f) != original.get(f)} | set(change.get('semantic_reinterpretation_fields', [])))
                    endpoint_ref, endpoint_proof = endpoint_decisions.inspect(change['assertion_id'],
                        change['expected_revision'], change['body'], changed_fixed)
                    if changed_fixed and endpoint_ref is None:
                        blockers.add('SPLIT_FIXED_ENDPOINT_REVIEW_REQUIRED')
                    from .interpretation_revision import prepare_for_preview
                    try:
                        prepared = prepare_for_preview(store, session, scope_id, change['assertion_id'],
                                           change['expected_revision'], change['body'], endpoint_review=endpoint_ref)
                    except PlatformError as error:
                        if error.code != 'IDENTITY_REVIEW_REQUIRED':
                            raise
                        blockers.add('SPLIT_SELF_RELATION_REVIEW_REQUIRED')
                        continue
                    body, identity = prepared.body, prepared.key
                    prior_endpoints = meaning['endpoints']
                    if ('object_entity_id' in prepared.identity_body
                            and prepared.identity_body['subject_id'] == prepared.identity_body['object_entity_id']
                            and prior_endpoints['subject_id']['interpreted_entity_id'] != prior_endpoints['object_entity_id']['interpreted_entity_id']):
                        blockers.add('SPLIT_SELF_RELATION_REVIEW_REQUIRED')
                    if body != change['body']:
                        blockers.add('SPLIT_ENDPOINT_NORMALIZATION_REQUIRED')
                    if fixed:
                        change.update(before_meaning_digest=digest(meaning),
                                      proposed_meaning_digest=digest(dict(prepared.document, endpoint_review=endpoint_proof)))
                    owners = identity_owners(store, scope_id, prepared.identity_body, identity) - {change['assertion_id']}
                    owners |= projected.get(identity, set())
                    if owners:
                        collisions.append(dict(assertion_id=change['assertion_id'], other_assertion_ids=sorted(owners)))
                    projected.setdefault(identity, set()).add(change['assertion_id'])
                if collisions:
                    blockers.add('SPLIT_ASSERTION_IDENTITY_COLLISION')
                # Never expose proposed or original bodies in this inventory API.
                partition = dict(assignments=partition['assignments'], changes=[
                    dict(assertion_id=c['assertion_id'], expected_revision=c['expected_revision'],
                         before_body_digest=c['before_body_digest'], after_body_digest=digest(c['body']),
                         **{k: c[k] for k in ('before_meaning_digest', 'proposed_meaning_digest') if k in c})
                    for c in partition['changes']])
            else:
                blockers.add('SPLIT_ASSIGNMENT_REQUIRED')
            fixed_endpoint_reviews = endpoint_decisions.result()
            from .entity_split_evidence import inspect_split_evidence
            support = inspect_split_evidence(store, session, scope_id, records,
                set() if partition is None else {c['assertion_id'] for c in partition['changes']})
            from .entity_split_support import inspect_target_support
            reviewed = inspect_target_support(store, session, scope_id, source=source,
                source_revision=expected, member_guards=member_guards, partition=partition,
                obligations=support, reviews=[] if support_reviews is None else support_reviews)
            reviewed_ids = set(reviewed['reviewed_assertion_ids'])
            for item in support['assertions']:
                item['target_support_reviewed'] = item['assertion_id'] in reviewed_ids
                if item['target_support_reviewed']:
                    item['blockers'] = [b for b in item['blockers'] if b != 'SPLIT_TARGET_SUPPORT_REVIEW_REQUIRED']
            support['blockers'] = sorted({b for item in support['assertions'] for b in item['blockers']})
            support.pop('fingerprint')
            support['fingerprint'] = digest(support)
            blockers.update(support['blockers'])
            from .entity_split_notes import inspect_split_notes
            notes = inspect_split_notes(store, session, scope_id, entities, preserve_notes=preserve_notes)
            blockers.update(notes['blockers'])
            from .entity_split_identity import identity_inventory
            identity_disposition = identity_inventory(store, session, scope_id, entities)
            result = dict(schema='seraph.entity-split-preview/1', scope_id=scope_id, principal_id=session.principal_id,
                          source_entity_id=source, entities=entities, component_entity_guards=member_guards,
                          current_assertions=metadata, retained_source_obligations=fixed_source,
                          fixed_endpoint_reviews=fixed_endpoint_reviews,
                          declared_dependencies=dependencies, partition=partition, identity_collisions=collisions,
                          evidence_obligations=support, target_support_reviews=reviewed, note_obligations=notes,
                          identity_disposition_inventory=identity_disposition,
                          coverage=dict(exact_source_current_assertions=True, declared_fk_descendants=True,
                                        alias_endpoint_inventory=True, alias_endpoint_assignment=routes is not None,
                                        retained_source_inventory=True, retained_source_assignment_complete=fixed_source['assignment_complete'],
                                        alias_identity_disposition=False, historical_semantics=False,
                                        opaque_references=False, identity_evidence=False, note_disposition=preserve_notes,
                                        original_evidence_inspected=True, target_support_verified=False,
                                        mapped_notes_inspected=True, sync_attempts_inspected=True),
                          blockers=sorted(blockers), execution_available=False, authorization_granted=False,
                          fresh_revalidation_required=True)
            result['plan_digest'] = digest(result)
            return result
