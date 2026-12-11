"""Read-only alias release projection; keys retain original registration owners."""
import json
from .core import fail, revision, digest, encode
from .entity_redirects import EntityRedirects
from .entity_merge_preview import EntityMergePreview
from .trust import EvidenceTrust
from .assertion_identity import _aliases

MAX_MEMBERS = 1024
MAX_KEYS = 8192


def identity_inventory(store, session, scope, entities, *, decisions=None, include_key_details=False):
    if not store.db.in_transaction or not store.db.execute('PRAGMA query_only').fetchone()[0]:
        fail('SPLIT_PREVIEW_CONTEXT', 'Inspect identity disposition in an authorized read-only snapshot.')
    store._admin(session)
    store._authorize(session, scope, 'read')
    if decisions is not None:
        if type(decisions) is not list:
            fail('INPUT_INVALID', 'Use a list of exact identity disposition records.')
        if len(decisions) > MAX_MEMBERS:
            fail('SPLIT_PLAN_LIMIT', 'Identity choices exceed the complete member budget.')
        decisions = json.loads(encode(decisions))
    members = sorted({key for entity in entities for key in entity['component_members']})
    if not members or len(members) > MAX_MEMBERS:
        fail('SPLIT_PLAN_LIMIT', 'Use a complete bounded identity component inventory.')
    resolver, loader, trust = EntityRedirects(store), EntityMergePreview(store), EvidenceTrust(store)
    rows, edges, types, domains, key_count = {}, {}, {}, {}, 0
    complete_roots = set()
    blockers = set()
    for key in members:
        entity = store.get_entity(session, scope, key)
        resolution = resolver._resolve_in_snapshot(scope, key)
        root = resolution['canonical_id']
        if root not in complete_roots:
            if not set(_aliases(store, scope, root)) <= set(members):
                fail('MAPPING_INTEGRITY', 'Identity disposition requires every component descendant.')
            complete_roots.add(root)
        path = resolution['path']
        head = path[0] if path else None
        target = head['target_id'] if head and head['state'] == 'active' else None
        if target is not None and target not in members:
            fail('MAPPING_INTEGRITY', 'Alias component lacks a direct parent.')
        keys, normalized, invalid = loader._keys(scope, key)
        key_count += len(keys)
        if key_count > MAX_KEYS:
            fail('SPLIT_PLAN_LIMIT', 'Complete identity key inventory exceeds its shared budget.')
        identity = trust._identity_state(session, scope, key)
        if identity['status'] != 'verified':
            blockers.add('SPLIT_ENTITY_IDENTITY_REVIEW_REQUIRED')
        if invalid:
            blockers.add('INVALID_DOMAIN_KEY')
        types[key], domains[key], edges[key] = entity['type_key'], normalized.get('domain', set()), target
        rows[key] = dict(entity_id=key, entity_revision=entity['current_revision'],
                         redirect_revision=head['revision'] if head else 0, direct_target_id=target,
                         current_canonical_id=resolution['canonical_id'], identity=identity,
                         key_inventory_fingerprint=digest(keys), key_count=len(keys))
        if include_key_details:
            rows[key]['registration_keys'] = [dict(namespace_fingerprint=digest(k['namespace']),
                key_fingerprint=k['key_fingerprint'], normalization_valid=k['normalization_valid'],
                registered_entity_id=key) for k in keys]
    proposed = dict(edges)
    choices = {}
    if decisions is not None:
        if type(decisions) is not list or len(decisions) != len(members):
            fail('SPLIT_IDENTITY_DISPOSITION_REQUIRED', 'Explicitly retain or release every component member edge.')
        for item in decisions:
            fields = {'entity_id', 'expected_entity_revision', 'expected_redirect_revision', 'expected_keys_fingerprint', 'action'}
            if type(item) is not dict or set(item) != fields or not isinstance(item['entity_id'], str):
                fail('INPUT_INVALID', 'Use exact versioned identity disposition records.')
            key = item['entity_id']
            if key not in rows or key in choices:
                fail('INPUT_INVALID', 'Use each inventoried identity exactly once.')
            revision(item['expected_entity_revision'])
            revision(item['expected_redirect_revision'], zero=True)
            row = rows[key]
            if (item['expected_entity_revision'] != row['entity_revision']
                    or item['expected_redirect_revision'] != row['redirect_revision']
                    or item['expected_keys_fingerprint'] != row['key_inventory_fingerprint']):
                fail('REVISION_CONFLICT', 'Identity, alias or registration keys changed; read a new inventory.')
            if item['action'] not in ('retain_redirect_edge', 'release_alias'):
                fail('INPUT_INVALID', 'Retain the existing edge or explicitly release an active alias.')
            if item['action'] == 'release_alias':
                if edges[key] is None:
                    fail('INPUT_INVALID', 'Only an active alias can be released.')
                proposed[key] = None
            choices[key] = item['action']
    else:
        blockers.add('SPLIT_IDENTITY_DISPOSITION_REQUIRED')
    def groups(graph):
        result = {}
        for key in members:
            current, seen = key, set()
            while graph[current] is not None:
                if current in seen:
                    fail('MAPPING_INTEGRITY', 'Projected alias graph contains a cycle.')
                seen.add(current)
                current = graph[current]
            result.setdefault(current, []).append(key)
        return [dict(canonical_entity_id=root, member_ids=ids) for root, ids in sorted(result.items())]
    current_groups = groups(edges)
    projected_groups = None if decisions is None else groups(proposed)
    changes = []
    if projected_groups is not None:
        for group in projected_groups:
            ids = group['member_ids']
            if len({types[key] for key in ids}) > 1:
                blockers.add('SPLIT_PROJECTED_TYPE_REVIEW_REQUIRED')
            if len(set().union(*(domains[key] for key in ids))) > 1:
                blockers.add('SPLIT_DOMAIN_IDENTITY_REVIEW_REQUIRED')
            for key in ids:
                if rows[key]['current_canonical_id'] != group['canonical_entity_id']:
                    changes.append(dict(entity_id=key, before_canonical_id=rows[key]['current_canonical_id'],
                        after_canonical_id=group['canonical_entity_id'],
                        retained_edge_changes_canonical=choices[key] == 'retain_redirect_edge'))
        if changes:
            blockers.add('SPLIT_IDENTITY_DECISION_REVIEW_REQUIRED')
    result = dict(schema='seraph.entity-split-identity-disposition/1', scope_id=scope,
                  members=[rows[key] for key in members], current_groups=current_groups,
                  projected_groups=projected_groups, canonical_changes=sorted(changes, key=lambda r:r['entity_id']),
                  decisions_complete=decisions is not None, decisions=[] if decisions is None else sorted(decisions, key=lambda r:r['entity_id']),
                  blockers=sorted(blockers), registration_key_ownership='retain_original_entity_id',
                  key_ownership_transfer_supported=False, execution_available=False, aliases_changed=False,
                  registration_keys_changed=False, independent_identity_review_required=bool(changes), authorization_granted=False)
    result['inventory_digest'] = digest(result)
    return result


class SplitIdentityPreview:
    def __init__(self, store):
        self.store = store

    def preview(self, session, scope_id, *, source_entity_id, expected_source_revision, targets, decisions=None,
                decision_source_id=None, decision_source_revision=None, knowledge_dispositions=None, preserve_notes=False):
        from .entity_split_preview import EntitySplitPreview
        with self.store.transaction(read_only=True):
            base = EntitySplitPreview(self.store).preview(session, scope_id, source_entity_id=source_entity_id,
                expected_source_revision=expected_source_revision, targets=targets,preserve_notes=preserve_notes)
            result = identity_inventory(self.store, session, scope_id, base['entities'], decisions=decisions, include_key_details=True)
            from .entity_split_history import historical_identity_impact
            historical = historical_identity_impact(self.store, session, scope_id, result)
            result['historical_impact'] = historical
            from .entity_split_knowledge_disposition import knowledge_disposition
            knowledge = knowledge_disposition(historical, knowledge_dispositions)
            result['knowledge_disposition'] = knowledge
            from .entity_split_identity_review import inspect_identity_review
            reviewed = inspect_identity_review(self.store, session, scope_id, result, base['plan_digest'],
                source_id=decision_source_id, source_revision=decision_source_revision)
            result['projection_inventory_digest'] = result['inventory_digest']
            result['identity_review'] = reviewed
            if reviewed['reviewed']:
                result['blockers'] = [b for b in result['blockers'] if b != 'SPLIT_IDENTITY_DECISION_REVIEW_REQUIRED']
            result['blockers'] = sorted(set(result['blockers']) | set(historical['blockers']) | set(knowledge['blockers']) | {'SPLIT_IDENTITY_EXECUTION_NOT_IMPLEMENTED'})
            result.update(basis_plan_digest=base['plan_digest'], related_assertion_count=len(base['current_assertions']),
                          mapped_note_count=base['note_obligations']['notes_checked'],
                          synchronization_blocked=base['note_obligations']['sync_interlock']['blocked'])
            result['plan_digest'] = digest(result)
            return result
