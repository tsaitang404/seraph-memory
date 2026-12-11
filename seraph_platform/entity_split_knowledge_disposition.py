"""Explicit per-revision historical disposition intents; never an execution grant."""
import json
from .core import fail, revision, digest, encode


def knowledge_disposition(history, choices=None):
    if not history['projection_complete']:
        if choices is not None:
            fail('SPLIT_IDENTITY_DISPOSITION_REQUIRED', 'Choose the full identity partition before assigning knowledge dispositions.')
        result = dict(projection_complete=False, decisions_complete=False, pending_revision_count=None,
                      pending_versions=[], plans=[], blockers=['SPLIT_IDENTITY_DISPOSITION_REQUIRED'])
    else:
        affected = {(r['assertion_id'], r['revision']): r for r in history['revisions'] if r['canonical_interpretation_changes']}
        selected = {}
        if choices is not None:
            if type(choices) is not list or len(choices) > 1000:
                fail('INPUT_INVALID', 'Use bounded explicit knowledge revision dispositions.')
            choices = json.loads(encode(choices))
            for choice in choices:
                fields = {'assertion_id', 'assertion_revision', 'expected_body_fingerprint', 'expected_acceptance_revision', 'action'}
                if type(choice) is not dict or set(choice) != fields or not isinstance(choice['assertion_id'], str):
                    fail('INPUT_INVALID', 'Use exact version-bound knowledge disposition records.')
                version = revision(choice['assertion_revision'])
                accepted = revision(choice['expected_acceptance_revision'], zero=True)
                key = (choice['assertion_id'], version)
                if key not in affected or key in selected:
                    fail('INPUT_INVALID', 'Choose each affected revision exactly once; do not include unrelated revisions.')
                old = affected[key]
                if old['body_fingerprint'] != choice['expected_body_fingerprint'] or (old['acceptance_head_revision'] or 0) != accepted:
                    fail('REVISION_CONFLICT', 'Historical body or acceptance changed; inspect the complete impact again.')
                if choice['action'] not in ('preserve_current_interpretation', 'require_reverification'):
                    fail('INPUT_INVALID', 'Explicitly preserve the previous interpretation or require reverification.')
                selected[key] = choice
            if set(selected) != set(affected):
                fail('SPLIT_KNOWLEDGE_DISPOSITION_REQUIRED', 'No affected knowledge version may be omitted or implicitly reassigned.')
        plans = []
        for key, choice in sorted(selected.items()):
            old = affected[key]
            preserve = choice['action'] == 'preserve_current_interpretation'
            endpoints = [dict(field=e['field'], stored_entity_id=e['stored_entity_id'],
                retained_canonical_entity_id=e['before_canonical_id'], projected_canonical_entity_id=e['after_canonical_id'])
                for e in old['endpoints'] if e['canonical_changes']]
            plans.append(dict(assertion_id=key[0], assertion_revision=key[1],
                expected_body_fingerprint=old['body_fingerprint'], expected_acceptance_revision=old['acceptance_head_revision'] or 0,
                action=choice['action'], current=old['current'], currently_accepted=old['currently_accepted'],
                ever_accepted=old['ever_accepted'], preserved_endpoint_interpretations=endpoints if preserve else [],
                requires_acceptance_pause=not preserve and old['currently_accepted'],
                requires_verification_task=not preserve, historical_interpretation_must_remain_explicit=True,
                immutable_revision_retained=True))
        pending = [dict(assertion_id=key[0], assertion_revision=key[1], body_fingerprint=row['body_fingerprint'],
                       acceptance_head_revision=row['acceptance_head_revision'] or 0)
                   for key, row in sorted(affected.items()) if key not in selected]
        blockers = []
        if pending:
            blockers.append('SPLIT_KNOWLEDGE_DISPOSITION_REQUIRED')
        if plans:
            blockers.append('SPLIT_HISTORICAL_INTERPRETATION_STORAGE_REQUIRED')
        result = dict(projection_complete=True, decisions_complete=choices is not None or not affected,
                      pending_revision_count=len(pending), pending_versions=pending, plans=plans, blockers=blockers)
    result.update(schema='seraph.entity-split-knowledge-disposition/1', history_impact_digest=history['impact_digest'],
                  execution_available=False, knowledge_semantics_reviewed=False, source_eligibility_checked=False,
                  original_bodies_changed=False, acceptances_changed=False, verification_jobs_created=False,
                  independent_support_created=False, authorization_granted=False)
    result['disposition_digest'] = digest(result)
    return result
