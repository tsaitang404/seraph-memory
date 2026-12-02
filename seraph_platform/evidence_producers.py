"""Bind newly executed canonical contributions to saved extraction evidence."""
from .core import fail


class EvidenceProducers:
    def __init__(self,store):self.store=store

    def require_new_operation(self,session,operation_id):
        if not self.store.db.in_transaction:raise RuntimeError('Producer binding requires the enclosing write transaction')
        p=self.store._principal(session)
        if self.store.db.execute('SELECT 1 FROM operations WHERE workspace_id=? AND principal_id=? AND operation_id=?',
                (p['workspace_id'],session.principal_id,operation_id)).fetchone():
            fail('EVIDENCE_PRODUCER_REUSED','An existing command cannot be adopted as a newly executed producer.')

    def bind(self,session,scope,job_id,ordinal,*,kind,decision_revision,operation_id):
        if not self.store.db.in_transaction:raise RuntimeError('Producer binding requires the enclosing write transaction')
        if type(ordinal) is not int or not 0<=ordinal<100 or type(decision_revision) is not int:
            fail('EVIDENCE_PRODUCER_MISMATCH','Invalid exact producer reference.')
        job=self.store.db.execute("SELECT 1 FROM jobs WHERE id=? AND scope_id=? AND kind='knowledge.extract'",(job_id,scope)).fetchone()
        if kind=='extraction.auto' and decision_revision==0:
            expected=f'extract:{job_id}:{ordinal}'
            proof=self.store.db.execute('''SELECT assertion_id,assertion_revision,source_id,source_revision
                FROM extraction_claims WHERE scope_id=? AND job_id=? AND ordinal=?''',(scope,job_id,ordinal)).fetchone()
        elif kind=='extraction.review_link' and decision_revision>0:
            expected=f'extraction-review:{job_id}:{ordinal}:{decision_revision}'
            table='extraction_review_resolutions' if decision_revision==1 else 'extraction_review_events'
            sql='''SELECT target_assertion_id AS assertion_id,target_revision AS assertion_revision,source_id,source_revision
                FROM '''+table+''' WHERE scope_id=? AND job_id=? AND ordinal=? AND action='link_existing' AND principal_id=?'''
            args=(scope,job_id,ordinal,session.principal_id)
            if decision_revision>1:sql+=' AND revision=?';args+= (decision_revision,)
            proof=self.store.db.execute(sql,args).fetchone()
        else:fail('EVIDENCE_PRODUCER_MISMATCH','Unknown producer context.')
        p=self.store._principal(session)
        contribution=self.store.db.execute('''SELECT id,scope_id,assertion_id,assertion_revision,source_id,source_revision
            FROM evidence_contributions WHERE workspace_id=? AND principal_id=? AND operation_id=? AND origin_kind='assertion.create' ''',
            (p['workspace_id'],session.principal_id,operation_id)).fetchone()
        if not job or operation_id!=expected or proof is None or contribution is None or contribution['scope_id']!=scope or any(contribution[k]!=proof[k] for k in ('assertion_id','assertion_revision','source_id','source_revision')):
            fail('EVIDENCE_PRODUCER_MISMATCH','Saved producer evidence and its exact contribution differ.')
        self.store.db.execute('INSERT INTO evidence_producer_bindings VALUES (?,?,?,?,?,?,?)',
            (contribution['id'],scope,job_id,ordinal,kind,decision_revision,self.store.clock()))

    def link(self,scope,job_id,ordinal,decision_revision):
        row=self.store.db.execute('''SELECT b.contribution_id,b.job_id,b.ordinal,b.kind,b.decision_revision,
            c.assertion_id,c.assertion_revision,c.source_id,c.source_revision,c.edge_added
            FROM evidence_producer_bindings b JOIN evidence_contributions c ON c.id=b.contribution_id AND c.scope_id=b.scope_id
            WHERE b.scope_id=? AND b.job_id=? AND b.ordinal=? AND b.kind='extraction.review_link' AND b.decision_revision=?''',
            (scope,job_id,ordinal,decision_revision)).fetchone()
        return None if row is None else {**dict(row),'edge_added':bool(row['edge_added'])}
