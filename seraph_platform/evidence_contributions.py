"""Append-only command attribution, not exclusive ownership or unlink approval."""
from .core import digest,fail,revision,text,PlatformError


class EvidenceContributions:
    def __init__(self,store):self.store=store

    def _record(self,session,scope,assertion,assertion_revision,source,source_revision,*,operation_id,kind,edge_added):
        if not self.store.db.in_transaction:raise RuntimeError('Contribution requires the enclosing command transaction')
        if kind not in ('assertion.create','assertion.revise') or type(edge_added) is not bool:
            raise ValueError('Use a canonical evidence command and its insertion result')
        principal=self.store._principal(session)
        key='ec:'+digest({'workspace':principal['workspace_id'],'principal':session.principal_id,'operation':operation_id})
        self.store.db.execute('''INSERT INTO evidence_contributions
            (id,workspace_id,scope_id,assertion_id,assertion_revision,source_id,source_revision,
             origin_kind,principal_id,operation_id,edge_added,created_at)
            VALUES (?,?,?,?,?,?,?,?,?,?,?,?)''',
            (key,principal['workspace_id'],scope,assertion,assertion_revision,source,source_revision,
             kind,session.principal_id,operation_id,int(edge_added),self.store.clock()))

    def edge_impact(self,scope_id,contribution_id):
        """Read a bounded exact-edge cohort; this never grants unlink authority."""
        if not self.store.db.in_transaction:raise RuntimeError('Edge impact requires an enclosing snapshot transaction')
        row=self.store.db.execute('''SELECT assertion_id,assertion_revision,source_id,source_revision
            FROM evidence_contributions WHERE scope_id=? AND id=?''',(scope_id,contribution_id)).fetchone()
        if row is None:fail('NOT_FOUND','Contribution is unavailable in this scope.')
        rows=self.store.db.execute('''SELECT c.id,c.sequence,c.origin_kind,w.contribution_id AS withdrawn FROM evidence_contributions c
            LEFT JOIN evidence_contribution_withdrawals w ON w.contribution_id=c.id
            WHERE c.scope_id=? AND c.assertion_id=? AND c.assertion_revision=? AND c.source_id=? AND c.source_revision=?
            ORDER BY c.sequence LIMIT 501''',(scope_id,*tuple(row))).fetchall()
        complete=len(rows)<=500
        cohort=[{'contribution_id':r['id'],'sequence':r['sequence'],'attribution_known':r['origin_kind']!='legacy_unknown','withdrawn':r['withdrawn'] is not None} for r in rows[:500]]
        snapshot={'scope_id':scope_id,**dict(row),'contribution_id':contribution_id,
            'contributors':cohort,'scan_complete':complete,
            'other_contributions':sum(r['id']!=contribution_id for r in rows) if complete else None,
            'other_active_contributions':sum(r['id']!=contribution_id and r['withdrawn'] is None for r in rows) if complete else None,
            'has_unknown_attribution':any(r['origin_kind']=='legacy_unknown' for r in rows) if complete else None,
            'exclusive_ownership_proven':False,'physical_edges_deleted':0,'withdrawal_available':False}
        return {**snapshot,'cohort_digest':digest(snapshot)}

    def get(self,session,scope_id,assertion_id,*,assertion_revision,after_sequence=0,limit=50):
        text(assertion_id,'assertion_id');revision(assertion_revision)
        if assertion_revision>=2**63 or type(after_sequence) is not int or not 0<=after_sequence<2**63 or type(limit) is not int or not 1<=limit<=100:
            fail('INPUT_INVALID','Use a revision, nonnegative sequence and page size 1..100.')
        with self.store.transaction(read_only=True):
            self.store._authorize(session,scope_id,'read')
            exists=self.store.db.execute('''SELECT 1 FROM assertions a JOIN assertion_revisions r
                ON r.assertion_id=a.id WHERE a.scope_id=? AND r.scope_id=? AND a.id=? AND r.revision=?''',
                (scope_id,scope_id,assertion_id,assertion_revision)).fetchone()
            if not exists:fail('NOT_FOUND','Assertion revision is unavailable.')
            args=(scope_id,assertion_id,assertion_revision)
            rows=self.store.db.execute('''SELECT c.sequence,c.id,c.source_id,c.source_revision,c.origin_kind,c.edge_added,c.created_at,
                b.job_id AS producer_job_id,b.ordinal AS producer_ordinal,b.kind AS producer_kind,b.decision_revision AS producer_revision,w.contribution_id AS withdrawn,coalesce(h.contribution_id,x.contribution_id) AS derivation_id
                FROM evidence_contributions c LEFT JOIN evidence_producer_bindings b ON b.contribution_id=c.id AND b.scope_id=c.scope_id
                LEFT JOIN evidence_contribution_withdrawals w ON w.contribution_id=c.id
                LEFT JOIN evidence_identity_derivations h ON h.contribution_id=c.id AND h.scope_id=c.scope_id
                LEFT JOIN evidence_coalescence_derivations x ON x.contribution_id=c.id AND x.scope_id=c.scope_id
                WHERE c.scope_id=? AND c.assertion_id=? AND c.assertion_revision=?
                AND c.sequence>? ORDER BY c.sequence LIMIT ?''',(*args,after_sequence,limit+1)).fetchall()
            unknown=bool(self.store.db.execute('''SELECT 1 FROM evidence_contributions
                WHERE scope_id=? AND assertion_id=? AND assertion_revision=? AND origin_kind='legacy_unknown' LIMIT 1''',args).fetchone())
            missing=bool(self.store.db.execute('''SELECT 1 FROM assertion_evidence e
                WHERE e.scope_id=? AND e.assertion_id=? AND e.assertion_revision=? AND NOT EXISTS(
                    SELECT 1 FROM evidence_contributions c WHERE c.scope_id=e.scope_id
                    AND c.assertion_id=e.assertion_id AND c.assertion_revision=e.assertion_revision
                    AND c.source_id=e.source_id AND c.source_revision=e.source_revision) LIMIT 1''',args).fetchone())
            page=rows[:limit]
            from .evidence_inheritance import _Reader
            reader=_Reader(self.store,scope_id);inheritance={}
            for r in page:
                if r['derivation_id'] is None:inheritance[r['id']]=None;continue
                metadata=dict(schema='seraph.evidence-contribution-inheritance/1',independent_support_proven=False,source_eligibility_checked=False)
                try:
                    state=reader.state(r['id'])
                    metadata.update(status='verified',original_root_count=len(state['roots']),effective_root_count=len(state['active_roots']),
                        original_attribution_known=state['attribution_known'],original_assertion_revisions=state['original_assertion_revisions'])
                    if state.get('derivation_kind')=='coalescence':metadata.update(cross_assertion=True,original_assertion_ids=state['original_assertion_ids'])
                except PlatformError as error:
                    metadata.update(status='unproven',reason_code=error.code,original_root_count=None,effective_root_count=None,
                        original_attribution_known=None,original_assertion_revisions=None)
                inheritance[r['id']]=metadata
            described=[v for v in inheritance.values() if v is not None]
            return {'schema':'seraph.evidence-contributions/1','scope_id':scope_id,'assertion_id':assertion_id,'assertion_revision':assertion_revision,
                'items':[{'sequence':r['sequence'],'contribution_id':r['id'],'source_id':r['source_id'],
                    'source_revision':r['source_revision'],'origin_kind':r['origin_kind'],
                    'attribution_known':r['origin_kind']!='legacy_unknown','withdrawn':r['withdrawn'] is not None,
                    'inheritance':inheritance[r['id']],
                    'edge_added':None if r['edge_added'] is None else bool(r['edge_added']),'created_at':r['created_at'],
                    'producer':None if r['producer_kind'] is None else {'kind':r['producer_kind'],'job_id':r['producer_job_id'],
                        'ordinal':r['producer_ordinal'],'decision_revision':r['producer_revision'] or None}} for r in page],
                'has_more':len(rows)>limit,'next_after_sequence':page[-1]['sequence'] if len(rows)>limit else None,
                'has_unknown_attribution':unknown,'has_unrecorded_evidence':missing,
                'inheritance_summary':{'coverage':'returned_page_only','verified_items':sum(v['status']=='verified' for v in described),
                    'unproven_items':sum(v['status']=='unproven' for v in described),
                    'unknown_original_attribution_on_page':any(v['status']=='verified' and not v['original_attribution_known'] for v in described)},
                'read_only':True,'withdrawal_available':False,'withdrawal_preview_tool':'evidence_withdrawal_preview','exclusive_ownership_proven':False}
