"""Connection-local evidence verifier; no memo survives a SQLite callback.

Only inherited contributions pay this cost. Unproven, malformed or over-budget
lineage is ineligible; it must never fall back to independent support. All
source, scope, review and time eligibility checks remain with native callers.
"""
from .core import PlatformError


def install(store):
    def active(scope,contribution):
        from .evidence_inheritance import _Reader
        try:
            state=_Reader(store,scope).state(contribution)
            return int(state['derived'] and bool(state['active_roots']))
        except PlatformError:
            return 0
    # Dependencies can change inside the same transaction. Never deterministic
    # and never cache across callbacks, pooled snapshots or rollback boundaries.
    store.db.create_function('seraph_identity_evidence_active',2,active)

    def reopen_proven(scope,job,ordinal):
        from .extraction import Extraction
        from .extraction_reopen_proof import linked_withdrawal_proof
        try:
            current=Extraction(store)._decision(scope,job,ordinal)
            if current is None or current['action']!='link_existing':return 0
            return int(linked_withdrawal_proof(store,scope,job,ordinal,current)['status']=='verified')
        except PlatformError:return 0
    store.db.create_function('seraph_linked_reopen_proven',3,reopen_proven)
