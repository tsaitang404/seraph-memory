"""Nonrecursive, bounded structural holds for automatic acceptance only."""
from threading import get_ident
from .core import PlatformError,_authority
from .predicate_policy import PredicatePolicy
from .relation_rules import _FixedLeftConflict

REASON='STRUCTURAL_CONFLICT'


class _StructuralUnion:
    """Already retained versions, never an eligibility or negative-result cache.

    A later layer cannot add another body for the same immutable revision in
    this snapshot. All raw rows still count toward the original scan budget.
    """
    def __init__(self,store,session,scope):
        self.store=store;self.scope=scope;self.principal=session.principal_id
        self.token=store._transaction_token;self.changes=store.db.total_changes
        self.thread=get_ident();self.ceiling=_authority.get();self.keys=None

    def valid(self,store,session,scope):
        return (get_ident()==self.thread and store is self.store and scope==self.scope and session.principal_id==self.principal
            and getattr(store,'_reader',False) and self.token is not None and store.db.in_transaction
            and store._transaction_token is self.token and store.db.total_changes==self.changes
            and _authority.get()==self.ceiling)

    def retain(self,rows):
        if 0<len(rows)<=500:self.keys=frozenset(rows)

    def contains(self,store,session,scope,key):
        return self.keys is not None and self.valid(store,session,scope) and key in self.keys


class PromotionConflicts:
    def __init__(self,store,*,candidate_index=None,native_union=True):
        self.store=store
        if type(native_union) is not bool:raise ValueError('Native union requires an explicit boolean.')
        self.native_union=native_union
        if candidate_index is not None and getattr(candidate_index,'store',None) is not store:
            raise ValueError('Candidate index must use the same store and transaction.')
        self.candidate_index=candidate_index
    def _raw_counterpart_exists(self,scope,subject,assertion):
        # A strict superset of qualified counterparts: no review, status, source
        # or time filter. Any other raw head falls back to the original budget.
        return bool(self.store.db.execute("""SELECT 1 FROM assertion_revisions r
            CROSS JOIN assertions a LEFT JOIN acceptances c ON c.assertion_id=a.id
            WHERE r.scope_id=? AND json_extract(r.body_json,'$.subject_id')=?
              AND r.assertion_id<>? AND a.id=r.assertion_id AND a.scope_id=r.scope_id
              AND (r.revision=a.current_revision OR r.revision=c.accepted_revision)
            LIMIT 1""",(scope,subject,assertion)).fetchone())

    def check(self,session,scope,record,*,_source_checks=None,_policy_snapshot=None,_structural_rows=None):
        key=('predicate',scope)
        if _policy_snapshot is not None and key in _policy_snapshot:policy=_policy_snapshot[key]
        else:
            policy=PredicatePolicy(self.store)._read(scope)
            if _policy_snapshot is not None:_policy_snapshot[key]=policy
        body=record['body']
        cardinality=policy['values']['predicates'].get(body.get('predicate'),'unspecified')
        report={'predicate_policy_revision':policy['revision'],'predicate_cardinality':cardinality,'complete':True,
            'checked_counterparts':0,'conflicting_counterpart_count':0,'conflicts':[],'truncated':False,
            'verified_contradiction':False,'method':'promotion-structural-hold/v1'}
        if not body.get('subject_id') or not body.get('predicate'):return report
        if (self.store.db.execute('SELECT 1 FROM entity_redirect_heads WHERE scope_id=? LIMIT 1',(scope,)).fetchone()
                or self.store.db.execute('SELECT 1 FROM assertion_interpretations WHERE scope_id=? LIMIT 1',(scope,)).fetchone()):
            from .canonical_conflicts import canonical_conflicts
            return canonical_conflicts(self.store,session,scope,record,report,_source_checks)
        snapshot=self.store._read_authority
        if snapshot is not None and snapshot.valid(self.store):
            self.store._authorize(session,scope,'read')
            # No other raw ID implies at most the target's single current/head
            # row per layer, so the unchanged 500-row budget cannot be exceeded.
            if not self._raw_counterpart_exists(scope,body['subject_id'],record['assertion_id']):return report
        from .retrieval import Retrieval,_StructuralRows
        memo=None
        if _structural_rows is not None:
            from .read_qualified_union import memo_for
            memo=memo_for(_structural_rows,self.store,session,scope)
        subject=body['subject_id'];excluded=record['assertion_id']
        cached=None if memo is None else memo._take_context(session,scope,subject,record)
        if cached is not None:rows,checked=cached
        else:
            rows={}
            seen=(_StructuralUnion(self.store,session,scope) if self.native_union and getattr(self.store,'_reader',False) and self.store.db.in_transaction else None)
            try:
                for layer in ('L2','L3'):
                    found=Retrieval(self.store,candidate_index=self.candidate_index)._eligible(session,scope,layer,None,_promotion_conflicts=True,_subject_id=body['subject_id'],_source_checks=_source_checks,_exclude_assertion_id=record['assertion_id'],_structural_rows=_structural_rows,_structural_union=seen if layer=='L3' and seen is not None and seen.keys else None)
                    for row in found:
                        if row['assertion_id']==record['assertion_id']:continue
                        key=(row['assertion_id'],row['revision']);rows[key]=row
                    if layer=='L2' and seen is not None and seen.valid(self.store,session,scope):seen.retain(rows)
            except PlatformError as error:
                if error.code!='PROMOTION_CONFLICT_SCAN_LIMIT':raise
                return {**report,'complete':False,'blocker':error.code}
            if memo is not None:
                # Both layers completed with the original raw budget. Only
                # independently qualified self versions can complete the union.
                memo._complete_self(session,scope,subject,excluded,rows,_source_checks)
        report['checked_counterparts']=checked if cached is not None else len(rows);conflicts=[]
        signature_rows=_structural_rows if isinstance(_structural_rows,_StructuralRows) else None
        def hashes(claim):
            # Only the private memo creates immutable, prequalified comparison
            # signatures. Native rows still use the bounded raw-batch hashes.
            if '_comparison_hashes' in claim:return claim['_comparison_hashes']
            return signature_rows.comparison_hashes(self.store,scope,claim) if signature_rows is not None else None
        comparator=_FixedLeftConflict(body,cardinality,_hashes=hashes(record))
        for key,row in sorted(rows.items()):
            reason=comparator.compare(row['body'],_hashes=hashes(row))
            if reason:conflicts.append({'assertion_id':key[0],'assertion_revision':key[1],'reason':reason})
        report.update(conflicting_counterpart_count=len(conflicts),conflicts=conflicts[:20],truncated=len(conflicts)>20)
        return report
