"""Read-only evidence obligations for splitting identities, never support transfer."""
from .core import fail, digest
from .evidence_inheritance import EvidenceInheritance
from .trust import EvidenceTrust
from .review import KnowledgeReview

MAX_EDGES = 10000
MAX_LINEAGE_VISITS = 10000


def inspect_split_evidence(store, session, scope, records, moved_ids):
    if not store.db.in_transaction or not store.db.execute('PRAGMA query_only').fetchone()[0]:
        fail('SPLIT_PREVIEW_CONTEXT', 'Inspect split support in an authorized read-only snapshot.')
    store._admin(session)
    store._authorize(session, scope, 'read')
    inheritance, trust = EvidenceInheritance(store), EvidenceTrust(store)
    results, blockers, edges_used, visits = [], set(), 0, 0
    for record in records:
        key, version = record['assertion_id'], record['revision']
        plan = inheritance.plan(session, scope, assertion_id=key, from_revision=version)
        edges_used += len(plan['edges'])
        if edges_used > MAX_EDGES:
            fail('SPLIT_PLAN_LIMIT', 'Complete split evidence exceeds its shared edge budget.')
        problems = set(plan['blockers'])
        sources = []
        for edge in plan['edges']:
            dependencies = set()
            lineage = trust.lineage(scope, edge['source_id'], edge['source_revision'], _head_dependencies=dependencies)
            visits += len(dependencies)
            if visits > MAX_LINEAGE_VISITS:
                fail('SPLIT_PLAN_LIMIT', 'Complete split provenance exceeds its shared visit budget.')
            if lineage['invalid_ancestor']:
                problems.add('SPLIT_ORIGINAL_SOURCE_INELIGIBLE')
            if not edge['attribution_known']:
                problems.add('SPLIT_ORIGINAL_ATTRIBUTION_UNKNOWN')
            head = store.db.execute('SELECT current_revision FROM sources WHERE id=? AND scope_id=?',
                                    (edge['source_id'], scope)).fetchone()
            sources.append(dict(source_id=edge['source_id'], source_revision=edge['source_revision'],
                                current_source_revision=head[0] if head is not None else None,
                                original_roots_digest=edge['roots_digest'],
                                eligible=not lineage['invalid_ancestor'], attribution_known=edge['attribution_known'],
                                lineage_digest=digest(dict(roots=sorted(lineage['roots']),
                                    families=sorted(lineage['families']), visited=sorted(lineage['visited']),
                                    derived=lineage['derived'], invalid_ancestor=lineage['invalid_ancestor']))))
        moved = key in moved_ids
        if moved:
            # A source supporting the mixed identity does not, by itself,
            # prove that its statement applies to the selected real object.
            problems.add('SPLIT_TARGET_SUPPORT_REVIEW_REQUIRED')
        review = KnowledgeReview(store).get(session, scope, key, assertion_revision=version)
        acceptance = store.db.execute('SELECT accepted_revision,revision,status FROM acceptances WHERE scope_id=? AND assertion_id=?',
                                      (scope, key)).fetchone()
        results.append(dict(assertion_id=key, assertion_revision=version,
                            original_evidence_plan_digest=plan['plan_digest'], original_sources=sources,
                            review=review, acceptance=None if acceptance is None else dict(acceptance),
                            endpoint_changes_requested=moved, target_support_verified=False,
                            original_support_transferred=False, confidence_transferred=False,
                            accepted_revision_transferred=False, blockers=sorted(problems)))
        blockers.update(problems)
    result = dict(schema='seraph.entity-split-evidence-obligations/1', assertions=results,
                  edges_inspected=edges_used, lineage_visits=visits,
                  blockers=sorted(blockers), target_support_verified=False,
                  independent_support_created=False, authorization_granted=False)
    result['fingerprint'] = digest(result)
    return result
