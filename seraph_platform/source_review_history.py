"""Indexed exact-source event pagination; no source text or full-scope scan."""
from .core import fail
from .coalescence_evidence_extensions import CoalescenceEvidenceExtensions
from .evidence_source_reviews import EvidenceSourceReviews
from .source_review_history_lookup import verify_schema
LOOKUP_SQL="""SELECT sequence,operation_id FROM outbox INDEXED BY evidence_source_review_history_events
 WHERE scope_id=? AND aggregate_id=? AND sequence>? AND sequence<=?
 AND aggregate_type='coalescence_extension'
 AND event_type IN ('assertion.evidence_source_review_requested','assertion.evidence_source_reevaluation_requested')
 ORDER BY sequence LIMIT ?"""
class SourceReviewHistory:
 def __init__(self,store):self.store=store
 def list(self,session,scope_id,*,extension_id,after_sequence=0,through_sequence=None,limit=100):
  if type(after_sequence) is not int or after_sequence<0 or type(limit) is not int or not 1<=limit<=100 or through_sequence is not None and (type(through_sequence) is not int or through_sequence<after_sequence):fail('INPUT_INVALID','Use a bounded source-history event cursor and page size 1..100.')
  with self.store.transaction(read_only=True):
   CoalescenceEvidenceExtensions(self.store)._native(session,scope_id,extension_id)
   verify_schema(self.store)
   latest=self.store.db.execute('SELECT coalesce(max(sequence),0) FROM outbox WHERE scope_id=?',(scope_id,)).fetchone()[0]
   through=latest if through_sequence is None else through_sequence
   if after_sequence>through or through>latest:fail('REVISION_CONFLICT','History cursor exceeds retained scope events.')
   rows=self.store.db.execute(LOOKUP_SQL,(scope_id,extension_id,after_sequence,through,limit+1)).fetchall();page=rows[:limit];items=[];reviews=EvidenceSourceReviews(self.store)
   for row in page:
    job=reviews._job(session,scope_id,row['operation_id'])
    if job['payload']['binding']['source']['extension_id']!=extension_id:fail('SOURCE_REVIEW_UNPROVEN','History event differs from its exact source task.')
    items.append(dict(job_id=job['id'],state=job['state'],sequence=row['sequence']))
   more=len(rows)>limit
   return dict(schema='seraph.source-review-history/1',scope_id=scope_id,extension_id=extension_id,items=items,scanned=len(page),through_sequence=through,next_after=page[-1]['sequence'] if more else None,has_more=more,read_only=True,current_state_checked=False,model_called=False)
