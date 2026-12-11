"""Exact independent review of a full projected identity partition; no writes."""
import json
from .core import fail, revision, encode, digest
from .entity_split_routes import exact_id
from .entity_split_support import _unique_pairs
from .trust import EvidenceTrust


def inspect_identity_review(store, session, scope, projection, basis_plan_digest, *, source_id=None, source_revision=None):
    if not store.db.in_transaction or not store.db.execute('PRAGMA query_only').fetchone()[0]:
        fail('SPLIT_PREVIEW_CONTEXT', 'Inspect independent identity review in a read-only snapshot.')
    store._admin(session)
    store._authorize(session, scope, 'read')
    template = None
    if projection['decisions_complete']:
        template = dict(schema='seraph.entity-split-identity-review/2', scope_id=scope,
            basis_plan_digest=basis_plan_digest, projection_inventory_digest=projection['inventory_digest'],
            projected_groups_digest=digest(projection['projected_groups']),
            canonical_changes_digest=digest(projection['canonical_changes']),
            historical_impact_digest=projection['historical_impact']['impact_digest'],
            registration_key_ownership='retain_original_entity_id', decision='confirmed_identity_partition')
    result = dict(schema='seraph.entity-split-identity-review-status/1', reviewed=False, review_template=template,
                  projection_inventory_digest=projection['inventory_digest'],
                  identity_attestations_transferred=False, independent_support_created=False,
                  aliases_changed=False, registration_keys_changed=False, authorization_granted=False)
    if source_id is None and source_revision is None:
        return result
    if source_id is None or source_revision is None:
        fail('INPUT_INVALID', 'Supply both the independent decision source ID and exact revision.')
    source_id = exact_id(source_id, 'decision_source_id')
    source_revision = revision(source_revision)
    if template is None:
        fail('SPLIT_IDENTITY_DISPOSITION_REQUIRED', 'Review a complete explicit partition before supplying a decision source.')
    size = store.db.execute('SELECT length(CAST(content AS BLOB)) FROM source_revisions WHERE scope_id=? AND source_id=? AND revision=?',
                            (scope, source_id, source_revision)).fetchone()
    if size is None:
        fail('NOT_FOUND', 'Independent identity decision source is unavailable.')
    if size[0] > 65536:
        fail('SPLIT_PLAN_LIMIT', 'Identity decision exceeds its complete review byte budget.')
    snapshot = store.get_source(session, scope, source_id, source_revision)
    proof = EvidenceTrust(store).source_get(session, scope, source_id)
    if (proof['status'] != 'verified' or proof.get('source_revision') != source_revision
            or proof['lineage']['model_derived'] or proof['lineage']['invalid_ancestor']):
        fail('SPLIT_IDENTITY_REVIEW_REQUIRED', 'Use a current independently verified identity decision source.')
    try:
        document = json.loads(snapshot['content'], object_pairs_hook=_unique_pairs)
    except (ValueError, TypeError, RecursionError):
        fail('SPLIT_IDENTITY_REVIEW_REQUIRED', 'Use an exact structured identity partition decision.')
    if encode(document) != encode(template):
        fail('SPLIT_IDENTITY_REVIEW_REQUIRED', 'Identity decision must bind the entire current partition, keys and induced changes.')
    result.update(reviewed=True, decision_source_id=source_id, decision_source_revision=source_revision,
                  attestation_revision=proof['attestation_revision'], source_state_digest=digest(proof),
                  decision_document_digest=digest(document))
    return result
