"""Versioned, deterministic migration decisions. No database or network writes.

A validated plan is not authorization to apply it. Runtime target IDs are resolved
from the destination's legacy map, never copied from a withdrawn audit database.
"""
import hashlib
import json

SCHEMA = 'seraph.migration-decisions/1'
ACTIONS = {'pending', 'bind_entity', 'supplement', 'independent_entity', 'historical', 'retract'}


def fingerprint(value):
    raw = json.dumps(value, ensure_ascii=False, sort_keys=True, separators=(',', ':'), allow_nan=False)
    return hashlib.sha256(raw.encode()).hexdigest()


def entries(report):
    if report.get('schema') not in (None,'seraph.identity-review/1','seraph.identity-review/2'):
        raise ValueError('UNSUPPORTED_REVIEW_SCHEMA')
    if report.get('schema')=='seraph.identity-review/2' and not isinstance(report.get('note_exceptions'),list):
        raise ValueError('INCOMPLETE_NOTE_EXCEPTION_COVERAGE')
    rows = report['identity_candidates'] + report['invalid_references'] + report.get('note_exceptions',[])
    indexed = {r['review_id']: r for r in rows}
    if len(indexed) != len(rows):
        raise ValueError('DUPLICATE_REVIEW_ID')
    return indexed


def template(report):
    """Bind each pending decision to exact reviewed evidence and source instance."""
    return {'schema': SCHEMA, 'review_sha256': fingerprint(report),
            'instance': report['audit']['instance'],
            'decisions': [{'review_id': key, 'evidence_sha256': fingerprint(row),
                           'action': 'pending', 'reviewer': '', 'reason': '',
                           'evidence_refs': [], 'target': None}
                          for key, row in sorted(entries(report).items())]}


def validate(report, document, resolve_entity=None):
    """Return a stable plan; resolver(instance, legacy_id) must check live scope.

    Missing references cannot be rebound or restored by this contract. A separate
    evidence-backed correction must create a new assertion through the core API.
    """
    if set(document) != {'schema', 'review_sha256', 'instance', 'decisions'}:
        raise ValueError('INVALID_DOCUMENT_FIELDS')
    if document['schema'] != SCHEMA:
        raise ValueError('UNSUPPORTED_SCHEMA')
    if document['review_sha256'] != fingerprint(report):
        raise ValueError('REVIEW_CHANGED')
    if document['instance'] != report['audit']['instance']:
        raise ValueError('SOURCE_INSTANCE_CHANGED')
    known = entries(report)
    if not isinstance(document['decisions'], list):
        raise ValueError('INVALID_DECISIONS')
    seen = set()
    plan = []
    for decision in document['decisions']:
        if not isinstance(decision, dict) or set(decision) != {
                'review_id', 'evidence_sha256', 'action', 'reviewer', 'reason', 'evidence_refs', 'target'}:
            raise ValueError('INVALID_DECISION_FIELDS')
        key = decision['review_id']
        if not isinstance(key, str) or key not in known or key in seen:
            raise ValueError('UNKNOWN_OR_DUPLICATE_DECISION')
        seen.add(key)
        row = known[key]
        if decision['evidence_sha256'] != fingerprint(row):
            raise ValueError('EVIDENCE_CHANGED')
        action = decision['action']
        if not isinstance(action, str) or action not in ACTIONS:
            raise ValueError('UNKNOWN_ACTION')
        if not all(isinstance(decision[k], str) for k in ('reviewer', 'reason')):
            raise ValueError('INVALID_REVIEWER')
        refs = decision['evidence_refs']
        if not isinstance(refs, list) or any(not isinstance(r, str) or not r.strip() for r in refs):
            raise ValueError('INVALID_EVIDENCE_REFS')
        if action != 'pending' and (not decision['reviewer'].strip() or not decision['reason'].strip() or not refs):
            raise ValueError('REVIEW_EVIDENCE_REQUIRED')
        if key.startswith('invalid:') and action not in {'pending', 'historical', 'retract'}:
            raise ValueError('MISSING_REFERENCE_REQUIRES_SEPARATE_CORRECTION')
        target = decision['target']
        resolved = None
        if action in {'bind_entity', 'supplement'}:
            if not isinstance(target, dict) or set(target) != {'legacy_entity_id'}:
                raise ValueError('LEGACY_TARGET_REQUIRED')
            legacy = target['legacy_entity_id']
            if not isinstance(legacy, str) or not legacy.strip():
                raise ValueError('INVALID_LEGACY_TARGET')
            if resolve_entity is None:
                raise ValueError('DESTINATION_RESOLVER_REQUIRED')
            resolved = resolve_entity(document['instance'], legacy)
            if not isinstance(resolved, str) or not resolved:
                raise ValueError('DESTINATION_ENTITY_MISSING')
        elif target is not None:
            raise ValueError('UNEXPECTED_TARGET')
        # Independent entity is an explicit proposal, not implicit creation permission.
        plan.append({'review_id': key, 'action': action, 'target_entity_id': resolved,
                     'decision_sha256': fingerprint(decision),
                     'requires_entity_creation': action == 'independent_entity'})
    if seen != set(known):
        raise ValueError('INCOMPLETE_COVERAGE')
    plan.sort(key=lambda row: row['review_id'])
    return {'schema': SCHEMA, 'decision_sha256': fingerprint(document), 'items': plan,
            'pending': sum(r['action'] == 'pending' for r in plan),
            'applied': False, 'online_calls': False}
