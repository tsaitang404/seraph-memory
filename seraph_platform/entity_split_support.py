"""Exact, independently attested target-support decisions; no writes or transfer."""
import json
from .core import fail, revision, digest, encode
from .entity_split_routes import exact_id
from .trust import EvidenceTrust

SCHEMA = 'seraph.entity-split-support-review/1'
MAX_REVIEW_BYTES = 65536


def _unique_pairs(pairs):
    result = {}
    for key, value in pairs:
        if key in result:
            raise ValueError('Repeated decision field')
        result[key] = value
    return result


def review_document(*, scope_id, source_entity_id, source_revision, identity_inventory_digest,
                    change, original_evidence_plan_digest):
    """Deterministic review template; creating this JSON does not verify it."""
    document = dict(schema=SCHEMA, scope_id=scope_id, source_entity_id=source_entity_id,
                source_revision=source_revision, identity_inventory_digest=identity_inventory_digest,
                assertion_id=change['assertion_id'], assertion_revision=change['expected_revision'],
                before_body_digest=change['before_body_digest'], after_body_digest=change['after_body_digest'],
                original_evidence_plan_digest=original_evidence_plan_digest,
                decision='supports_reassigned_assertion')
    # Old non-fixed receipts keep their exact document contract. Fixed meaning
    # requires explicit binding to both the original meaning and copy plan.
    for key in ('before_meaning_digest', 'proposed_meaning_digest'):
        if key in change:
            document[key] = change[key]
    return document


def inspect_target_support(store, session, scope, *, source, source_revision, member_guards,
                           partition, obligations, reviews):
    if not store.db.in_transaction or not store.db.execute('PRAGMA query_only').fetchone()[0]:
        fail('SPLIT_PREVIEW_CONTEXT', 'Verify target support in an authorized read-only snapshot.')
    store._admin(session)
    store._authorize(session, scope, 'read')
    if type(reviews) is not list or len(reviews) > 1000:
        fail('INPUT_INVALID', 'Use bounded explicit target support review references.')
    encode(reviews)
    changes = {} if partition is None else {c['assertion_id']: c for c in partition['changes']}
    evidence = {c['assertion_id']: c for c in obligations['assertions']}
    inventory = digest(member_guards)
    templates = {key: review_document(scope_id=scope, source_entity_id=source, source_revision=source_revision,
        identity_inventory_digest=inventory, change=change,
        original_evidence_plan_digest=evidence[key]['original_evidence_plan_digest']) for key, change in sorted(changes.items())}
    reviewed, used, references = set(), 0, []
    trust = EvidenceTrust(store)
    for item in reviews:
        if type(item) is not dict or set(item) != {'assertion_id', 'decision_source_id', 'decision_source_revision'}:
            fail('INPUT_INVALID', 'Use exact assertion and decision source references.')
        key = exact_id(item['assertion_id'], 'assertion_id')
        if key not in changes or key in reviewed:
            fail('INPUT_INVALID', 'Review each changed assertion at most once; do not review unrelated assertions.')
        sid = exact_id(item['decision_source_id'], 'decision_source_id')
        version = revision(item['decision_source_revision'])
        size = store.db.execute('SELECT length(CAST(content AS BLOB)) FROM source_revisions WHERE scope_id=? AND source_id=? AND revision=?',
                                (scope, sid, version)).fetchone()
        if size is None:
            fail('NOT_FOUND', 'Decision source revision is unavailable.')
        used += size[0]
        if size[0] > MAX_REVIEW_BYTES or used > 1_000_000:
            fail('SPLIT_PLAN_LIMIT', 'Complete target support decisions exceed their byte budget.')
        snapshot = store.get_source(session, scope, sid, version)
        proof = trust.source_get(session, scope, sid)
        if (proof['status'] != 'verified' or proof.get('source_revision') != version
                or proof['lineage']['model_derived'] or proof['lineage']['invalid_ancestor']):
            fail('SPLIT_SUPPORT_REVIEW_REQUIRED', 'Use current independently verified target support evidence.')
        try:
            document = json.loads(snapshot['content'], object_pairs_hook=_unique_pairs)
        except (ValueError, TypeError, RecursionError):
            fail('SPLIT_SUPPORT_REVIEW_REQUIRED', 'Use an exact structured target support decision.')
        if encode(document) != encode(templates[key]):
            fail('SPLIT_SUPPORT_REVIEW_REQUIRED', 'Decision must bind the exact current identities, evidence and endpoint change.')
        reviewed.add(key)
        references.append(dict(assertion_id=key, decision_source_id=sid, decision_source_revision=version,
                               decision_document_digest=digest(document),
                               attestation_revision=proof['attestation_revision'],
                               attestation_state_digest=digest(proof), target_support_reviewed=True))
    return dict(schema='seraph.entity-split-target-support/1', reviews=sorted(references, key=lambda r: r['assertion_id']),
                reviewed_assertion_ids=sorted(reviewed), pending_assertion_ids=sorted(set(changes)-reviewed),
                review_templates=[templates[key] for key in sorted(set(changes)-reviewed)],
                semantic_review_complete=bool(changes) and reviewed == set(changes),
                evidence_transferred=False, knowledge_accepted=False, authorization_granted=False)
