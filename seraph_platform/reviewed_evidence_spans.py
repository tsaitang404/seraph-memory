"""Freeze reviewed quote coordinates; current eligibility remains a separate check."""
import hashlib
from .core import digest,encode,fail,text
from .models import strict_json
from .evidence_producers import EvidenceProducers

SYSTEM='platform.reviewed-evidence-spans/1'
SCHEMA='seraph.reviewed-evidence-span/1'
FIELDS={'schema','contribution_id','job_id','ordinal','decision_revision','assertion_id','assertion_revision',
    'source_id','source_revision','start','end','quote_sha256','proposal_digest','decision_digest'}


class ReviewedEvidenceSpans:
    def __init__(self,store):self.store=store

    def _context(self,session,scope,job_id,ordinal,decision_revision):
        binding=EvidenceProducers(self.store).link(scope,job_id,ordinal,decision_revision)
        if binding is None:fail('IMPORT_INTEGRITY','Reviewed quote lacks an exact native producer binding.')
        table='extraction_review_resolutions' if decision_revision==1 else 'extraction_review_events'
        query='SELECT * FROM '+table+' WHERE scope_id=? AND job_id=? AND ordinal=?'
        args=(scope,job_id,ordinal)
        if decision_revision!=1:query+=' AND revision=?';args+=(decision_revision,)
        row=self.store.db.execute(query,args).fetchone()
        if row is None:fail('IMPORT_INTEGRITY','Reviewed quote decision is missing.')
        decision=dict(row);decision['revision']=decision_revision
        if decision['action']!='link_existing' or any(decision[key]!=binding[other] for key,other in (
            ('target_assertion_id','assertion_id'),('target_revision','assertion_revision'),('source_id','source_id'),('source_revision','source_revision'))):
            fail('IMPORT_INTEGRITY','Reviewed quote differs from its exact linked target.')
        actor=self.store.db.execute('SELECT principal_id,operation_id,origin_kind FROM evidence_contributions WHERE id=? AND scope_id=?',
            (binding['contribution_id'],scope)).fetchone()
        if actor is None or actor['principal_id']!=decision['principal_id'] or actor['origin_kind']!='assertion.create' or actor['operation_id']!=f'extraction-review:{job_id}:{ordinal}:{decision_revision}':
            fail('IMPORT_INTEGRITY','Reviewed quote producer attribution differs from its native decision.')
        job=self.store.db.execute('''SELECT state,CASE WHEN length(CAST(payload_json AS BLOB))<=1000000 THEN payload_json END payload,
            CASE WHEN length(CAST(result_json AS BLOB))<=1000000 THEN result_json END result FROM jobs
            WHERE id=? AND scope_id=? AND kind='knowledge.extract' ''',(job_id,scope)).fetchone()
        try:
            if job is None or job['state']!='succeeded':raise ValueError()
            payload=strict_json(job['payload']);report=strict_json(job['result'])
            if (payload['source_id'],payload['source_revision'])!=(binding['source_id'],binding['source_revision']):raise ValueError()
            matches=[item for item in report['review'] if item['ordinal']==ordinal]
            if len(matches)!=1:raise ValueError()
            proposal=matches[0];evidence=proposal['proposal']['evidence']
        except (ValueError,TypeError,KeyError,RecursionError):
            fail('IMPORT_INTEGRITY','Reviewed quote report is unavailable or ambiguous.')
        source=self.store.get_source(session,scope,binding['source_id'],binding['source_revision'])
        content=source['content']
        try:
            start,end=evidence['start'],evidence['end'];quote=content[start:end]
            if (type(start) is not int or type(end) is not int or not 0<=start<end<=len(content)
                or quote!=evidence['quote'] or proposal['proposal']['body']['text']!=quote
                or hashlib.sha256(content.encode()).hexdigest()!=source['content_hash'] or source['content_hash']!=payload['source_digest']):raise ValueError()
        except (ValueError,TypeError,KeyError):fail('IMPORT_INTEGRITY','Reviewed quote differs from its immutable source.')
        return dict(schema=SCHEMA,**{key:binding[key] for key in ('contribution_id','job_id','ordinal','decision_revision','assertion_id','assertion_revision','source_id','source_revision')},
            start=start,end=end,quote_sha256=hashlib.sha256(quote.encode()).hexdigest(),proposal_digest=digest(proposal),decision_digest=digest(decision))

    def _record(self,session,scope,*,job_id,ordinal,decision_revision,operation_id):
        if not self.store.db.in_transaction or self.store._transaction_token is None:
            fail('INTERPRETATION_CONTEXT','Record a reviewed quote inside its native resolution transaction.')
        for permission in ('read','write','accept'):self.store._authorize(session,scope,permission)
        EvidenceProducers(self.store).require_new_operation(session,operation_id)
        from .extraction import Extraction
        current=Extraction(self.store)._decision(scope,job_id,ordinal)
        if (current is None or current['revision']!=decision_revision or current['action']!='link_existing'
            or current['principal_id']!=session.principal_id or current['operation_id']!=operation_id):
            fail('IMPORT_INTEGRITY','Record only the current native linked decision.')
        document=self._context(session,scope,job_id,ordinal,decision_revision)
        key=document['contribution_id']
        if self.store.db.execute('SELECT 1 FROM sources WHERE scope_id=? AND system=? AND external_id=?',(scope,SYSTEM,key)).fetchone():
            fail('IMPORT_INTEGRITY','Reviewed quote already exists; replay the resolution receipt.')
        self.store.record_source(session,scope,system=SYSTEM,external_id=key,content=encode(document),
            operation_id='reviewed-span:'+digest(operation_id))
        self.get(session,scope,contribution_id=key)

    def get(self,session,scope_id,*,contribution_id):
        contribution_id=text(contribution_id,'contribution_id')
        with self.store.transaction():
            self.store._authorize(session,scope_id,'read')
            if not self.store.db.execute('SELECT 1 FROM evidence_contributions WHERE id=? AND scope_id=?',(contribution_id,scope_id)).fetchone():
                fail('NOT_FOUND','Contribution is unavailable in this scope.')
            row=self.store.db.execute('SELECT id,current_revision FROM sources WHERE scope_id=? AND system=? AND external_id=?',(scope_id,SYSTEM,contribution_id)).fetchone()
            if row is None:return None
            if row['current_revision']!=1:fail('IMPORT_INTEGRITY','Reviewed quote coordinates cannot be revised.')
            content=self.store.get_source(session,scope_id,row['id'],1)['content']
            try:
                if len(content)>4000:raise ValueError()
                value=strict_json(content)
                if (not isinstance(value,dict) or set(value)!=FIELDS or value['schema']!=SCHEMA or value['contribution_id']!=contribution_id
                    or any(not isinstance(value[key],str) or not value[key] or len(value[key])>200 for key in ('contribution_id','job_id','assertion_id','source_id'))
                    or any(type(value[key]) is not int for key in ('ordinal','decision_revision','assertion_revision','source_revision','start','end'))
                    or not 0<=value['ordinal']<100 or not 0<=value['start']<value['end']
                    or min(value['decision_revision'],value['assertion_revision'],value['source_revision'])<1):raise ValueError()
            except (ValueError,TypeError,KeyError,RecursionError):fail('IMPORT_INTEGRITY','Reviewed quote metadata is invalid.')
            expected=self._context(session,scope_id,value['job_id'],value['ordinal'],value['decision_revision'])
            if value!=expected:fail('IMPORT_INTEGRITY','Reviewed quote metadata differs from its exact historical decision and source.')
            return {**value,'read_only':True,'historical_snapshot':True,'current_applicability_checked':False,'independent_evidence_granted':False}
