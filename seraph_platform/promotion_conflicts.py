"""Nonrecursive, bounded structural holds for automatic acceptance only."""
from .core import PlatformError
from .predicate_policy import PredicatePolicy
from .relation_rules import conflict_reason

REASON='STRUCTURAL_CONFLICT'


class PromotionConflicts:
    def __init__(self,store,*,candidate_index=None):
        self.store=store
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
        snapshot=self.store._read_authority
        if snapshot is not None and snapshot.valid(self.store):
            self.store._authorize(session,scope,'read')
            # No other raw ID implies at most the target's single current/head
            # row per layer, so the unchanged 500-row budget cannot be exceeded.
            if not self._raw_counterpart_exists(scope,body['subject_id'],record['assertion_id']):return report
        from .retrieval import Retrieval
        rows={}
        try:
            for layer in ('L2','L3'):
                found=Retrieval(self.store,candidate_index=self.candidate_index)._eligible(session,scope,layer,None,_promotion_conflicts=True,_subject_id=body['subject_id'],_source_checks=_source_checks,_exclude_assertion_id=record['assertion_id'],_structural_rows=_structural_rows)
                for row in found:
                    if row['assertion_id']==record['assertion_id']:continue
                    key=(row['assertion_id'],row['revision']);rows[key]=row
        except PlatformError as error:
            if error.code!='PROMOTION_CONFLICT_SCAN_LIMIT':raise
            return {**report,'complete':False,'blocker':error.code}
        report['checked_counterparts']=len(rows);conflicts=[]
        for key,row in sorted(rows.items()):
            reason=conflict_reason(body,row['body'],cardinality)
            if reason:conflicts.append({'assertion_id':key[0],'assertion_revision':key[1],'reason':reason})
        report.update(conflicting_counterpart_count=len(conflicts),conflicts=conflicts[:20],truncated=len(conflicts)>20)
        return report
