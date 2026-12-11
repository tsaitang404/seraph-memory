"""Version-bound withdrawal of one exact producer contribution, with retained audit."""
import re
from .core import digest,fail,text
from .privacy import credential_like
from .review import KnowledgeReview
from .evidence_contributions import EvidenceContributions


class EvidenceWithdrawals:
    def __init__(self,store):self.store=store

    def preview(self,session,scope_id,*,contribution_id):
        text(contribution_id,'contribution_id')
        with self.store.transaction(read_only=True):
            for permission in ('read','write','accept'):self.store._authorize(session,scope_id,permission)
            c=self.store.db.execute('''SELECT c.id,c.assertion_id,c.assertion_revision,c.source_id,c.source_revision,
                b.job_id,b.ordinal,b.kind,b.decision_revision,w.contribution_id AS withdrawn
                FROM evidence_contributions c LEFT JOIN evidence_producer_bindings b ON b.contribution_id=c.id
                LEFT JOIN evidence_contribution_withdrawals w ON w.contribution_id=c.id
                WHERE c.scope_id=? AND c.id=?''',(scope_id,contribution_id)).fetchone()
            if c is None:fail('NOT_FOUND','Contribution is unavailable in this scope.')
            blockers=[]
            if c['kind'] is None:blockers.append('PRODUCER_UNPROVEN')
            if c['withdrawn'] is not None:blockers.append('CONTRIBUTION_WITHDRAWN')
            target=self.store.get_assertion(session,scope_id,c['assertion_id'],c['assertion_revision'])
            if target['current_revision']!=c['assertion_revision']:blockers.append('TARGET_REVISION_CHANGED')
            if target.get('content_suppressed'):blockers.append('SOURCE_USE_BLOCKED')
            review=KnowledgeReview(self.store).get(session,scope_id,c['assertion_id'],assertion_revision=c['assertion_revision'])
            row=self.store.db.execute('SELECT accepted_revision,revision,status FROM acceptances WHERE scope_id=? AND assertion_id=?',(scope_id,c['assertion_id'])).fetchone()
            acceptance=None if row is None else dict(row)
            if acceptance and acceptance['status']=='retracted':blockers.append('TARGET_WITHDRAWN')
            if acceptance and acceptance['status']=='accepted' and acceptance['accepted_revision']!=c['assertion_revision']:blockers.append('ACCEPTED_VERSION_DIFFERS')
            job=None;decision=None
            if c['job_id'] is not None:
                row=self.store.db.execute('SELECT state,fencing_token FROM jobs WHERE scope_id=? AND id=?',(scope_id,c['job_id'])).fetchone()
                job=None if row is None else dict(row)
                if job is None or job['state']!='succeeded':blockers.append('PRODUCER_NOT_COMPLETED')
                if c['kind']=='extraction.review_link':
                    from .extraction import Extraction
                    d=Extraction(self.store)._decision(scope_id,c['job_id'],c['ordinal'])
                    decision=None if d is None else {k:d[k] for k in ('revision','action','target_assertion_id','target_revision','source_id','source_revision')}
                    if d is None or d['revision']!=c['decision_revision'] or d['action']!='link_existing' or d['target_assertion_id']!=c['assertion_id'] or d['target_revision']!=c['assertion_revision'] or d['source_id']!=c['source_id'] or d['source_revision']!=c['source_revision']:
                        blockers.append('PRODUCER_DECISION_CHANGED')
            impact=EvidenceContributions(self.store).edge_impact(scope_id,contribution_id)
            if not impact['scan_complete']:blockers.append('EVIDENCE_SCAN_LIMIT')
            # Until cross-version reads, task fencing and pause receipts are wired
            # together, never withdraw an original root behind inherited versions.
            # Only scan the new contract when it is actually referenced; preserve
            # the existing bounded ordinary-edge preview for unaffected ledgers.
            inherited=None
            if self.store.db.execute('''SELECT 1 FROM evidence_contributions d JOIN evidence_identity_derivations h
                ON h.contribution_id=d.id AND h.scope_id=d.scope_id WHERE d.scope_id=? AND d.assertion_id=?
                AND d.assertion_revision>? AND d.source_id=? AND d.source_revision=? LIMIT 1''',
                (scope_id,c['assertion_id'],c['assertion_revision'],c['source_id'],c['source_revision'])).fetchone() or self.store.db.execute('SELECT 1 FROM evidence_coalescence_roots WHERE scope_id=? AND root_id=? LIMIT 1',(scope_id,contribution_id)).fetchone():
                from .evidence_inheritance import EvidenceInheritance
                inherited=EvidenceInheritance(self.store)._withdrawal_impact(scope_id,contribution_id)
                if inherited['derived_contributions']:blockers.append('INHERITED_EVIDENCE_RUNTIME_REQUIRED')
            source=self.store.db.execute('SELECT current_revision FROM sources WHERE scope_id=? AND id=?',(scope_id,c['source_id'])).fetchone()
            snapshot={'schema':'seraph.evidence-withdrawal/1','scope_id':scope_id,'contribution':{k:c[k] for k in c.keys()},
                'current_assertion_revision':target['current_revision'],'source_current_revision':None if source is None else source[0],
                'active_evidence':target['evidence'],'review':review,'acceptance':acceptance,'producer_job':job,
                'producer_decision':decision,'edge_impact':impact,'blockers':blockers}
            if inherited is not None:snapshot['inheritance_impact']=inherited
            return {**snapshot,'preview_digest':digest(snapshot),'read_only':True,'executable':not blockers,
                'edge_active_after':None if not impact['scan_complete'] else impact['other_active_contributions']>0,
                'knowledge_will_pause':True,'physical_edges_deleted':0,'model_called':False}

    def apply(self,session,scope_id,*,contribution_id,preview_digest,reason,operation_id,confirm_withdraw=False):
        if confirm_withdraw is not True:fail('REVIEW_CONFIRMATION_REQUIRED','Explicitly confirm withdrawing this contribution and pausing knowledge.')
        reason=text(reason,'reason',1500)
        if credential_like(reason):fail('CREDENTIAL_CONTENT','Do not store credentials in withdrawal reasons.')
        if not isinstance(preview_digest,str) or not re.fullmatch('[0-9a-f]{64}',preview_digest):fail('INPUT_INVALID','Use the exact withdrawal preview digest.')
        payload=dict(contribution_id=contribution_id,preview_digest=preview_digest,reason=reason,confirm_withdraw=True)
        with self.store.transaction():
            for permission in ('read','write','accept'):self.store._authorize(session,scope_id,permission)
            def effect():
                plan=self.preview(session,scope_id,contribution_id=contribution_id)
                if preview_digest!=plan['preview_digest']:fail('REVISION_CONFLICT','Evidence inputs changed; read a fresh withdrawal preview.')
                if plan['blockers']:fail('REVIEW_REQUIRED','Resolve the withdrawal blockers first.')
                p=self.store._principal(session);c=plan['contribution'];operation='evidence-withdraw:'+digest(operation_id)
                for leaf in (operation+':feedback',operation+':pause'):
                    if self.store.db.execute('SELECT 1 FROM operations WHERE workspace_id=? AND principal_id=? AND operation_id=?',(p['workspace_id'],session.principal_id,leaf)).fetchone():
                        fail('EVIDENCE_WITHDRAWAL_REUSED','An existing internal command cannot be adopted as a new withdrawal effect.')
                self.store.db.execute('INSERT INTO evidence_contribution_withdrawals VALUES (?,?,?,?,?,?,?,?)',
                    (contribution_id,p['workspace_id'],scope_id,session.principal_id,operation_id,preview_digest,reason,self.store.clock()))
                self.store._event(scope_id,'assertion',c['assertion_id'],c['assertion_revision'],'evidence.contribution_withdrawn',operation_id)
                feedback=KnowledgeReview(self.store).feedback(session,scope_id,c['assertion_id'],assertion_revision=c['assertion_revision'],
                    kind='uncertain',reason=reason,operation_id=operation+':feedback')
                acceptance=plan['acceptance'];disputed=None
                if acceptance and acceptance['status']=='accepted':
                    disputed=self.store.accept(session,scope_id,c['assertion_id'],assertion_revision=c['assertion_revision'],
                        expected_assertion_revision=plan['current_assertion_revision'],expected_acceptance_revision=acceptance['revision'],
                        status='disputed',reason=reason,operation_id=operation+':pause')
                return {'contribution_id':contribution_id,'assertion_id':c['assertion_id'],'assertion_revision':c['assertion_revision'],
                    'withdrawn':True,'edge_active':plan['edge_active_after'],'physical_edges_deleted':0,'knowledge_paused':True,
                    'feedback':feedback,'acceptance_disputed':disputed,'model_called':False,'requires_refresh_before_reuse':True}
            return self.store._command(session,scope_id,'accept',operation_id,'evidence.withdraw',payload,effect)
