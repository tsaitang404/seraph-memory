"""Trusted, read-only preparation of active evidence identities, not eligibility.

Never registered as an Agent tool. This neither certifies a persisted index nor
serves recall. Source heads, ancestry, suppression, reviews, time and scope
permissions still need independent current checks. A future derived store must
track all canonical/evidence mutations before using these as read hints.
"""
from dataclasses import dataclass


@dataclass(frozen=True, slots=True)
class EvidenceMetadata:
    scope_id: str
    assertion_id: str
    assertion_revision: int
    edge_count: int
    source_id: str | None
    source_revision: int | None

    def __post_init__(self):
        valid=(type(self.scope_id) is str and bool(self.scope_id)
               and type(self.assertion_id) is str and bool(self.assertion_id)
               and type(self.assertion_revision) is int and self.assertion_revision>0
               and type(self.edge_count) is int and self.edge_count>=0)
        if self.edge_count==1:
            valid=valid and type(self.source_id) is str and bool(self.source_id) and type(self.source_revision) is int and self.source_revision>0
        else:valid=valid and self.source_id is None and self.source_revision is None
        if not valid:raise ValueError('Invalid prepared evidence identity.')


_PREPARE_SQL='''SELECT r.scope_id,r.assertion_id,r.revision,COUNT(e.source_id),
    CASE WHEN COUNT(e.source_id)=1 THEN MIN(e.source_id) END,
    CASE WHEN COUNT(e.source_id)=1 THEN MIN(e.source_revision) END
    FROM assertion_revisions r LEFT JOIN active_assertion_evidence e
      ON e.scope_id=r.scope_id AND e.assertion_id=r.assertion_id AND e.assertion_revision=r.revision
    GROUP BY r.scope_id,r.assertion_id,r.revision
    ORDER BY r.scope_id,r.assertion_id,r.revision'''


def prepare_evidence_metadata(store):
    """Stream all revision identities in an existing managed transaction.

    The trusted caller owns that snapshot and must not mutate canonical evidence
    during iteration. Derived maintenance writes are separate from this helper;
    this function performs only SELECT and is not an authority certificate.
    """
    token=store._transaction_token
    def active():return token is not None and store._transaction_token is token and store.db.in_transaction and store._depth>0
    if not active():raise ValueError('A managed evidence snapshot is required.')
    cursor=store.db.execute(_PREPARE_SQL)
    try:
        while True:
            if not active():raise ValueError('Evidence snapshot ended before preparation completed.')
            row=cursor.fetchone()
            if row is None:break
            yield EvidenceMetadata(*row)
    finally:cursor.close()
