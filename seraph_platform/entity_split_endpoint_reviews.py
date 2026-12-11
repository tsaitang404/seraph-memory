"""Explicit current fixed endpoint decisions for candidate partitioning."""
from .core import fail,encode
from .entity_merge_reviewed_plan import normalize
from .interpretation_decision import template_for_preview,verify_for_preview

class SplitEndpointReviews:
 def __init__(self,store,session,scope,reviews):
  self.store,self.session,self.scope=store,session,scope
  self.refs=normalize(reviews);self.pending={(r['assertion_id'],r['assertion_revision']):r for r in self.refs or []}
  self.items=[];self.verified=[];self.metadata_bytes=0;self.review_bytes=0
 def inspect(self,assertion,version,body,fields):
  if not fields:return None,None
  fields=sorted(fields);key=(assertion,version)
  template=template_for_preview(self.store,self.session,self.scope,assertion,version,body,fields)
  row=dict(assertion_id=assertion,assertion_revision=version,fields=fields,review_template=template)
  self.metadata_bytes+=len(encode(row).encode())
  if self.metadata_bytes>524288:fail('SPLIT_PLAN_LIMIT','Complete fixed endpoint templates exceed the shared budget.')
  self.items.append(row);ref=self.pending.pop(key,None)
  if ref is None:return None,None
  if ref['fields']!=fields:fail('INTERPRETATION_REVIEW_REQUIRED','Review the exact fixed endpoint fields being reassigned.')
  reference={k:ref[k] for k in ('source_id','source_revision','fields')}
  proof=verify_for_preview(self.store,self.session,self.scope,assertion,version,body,reference)
  self.review_bytes+=proof['review_bytes']
  if self.review_bytes>524288:fail('SPLIT_PLAN_LIMIT','Complete fixed endpoint decisions exceed the shared budget.')
  self.verified.append(dict(assertion_id=assertion,assertion_revision=version,reference=reference,proof=proof))
  return reference,proof
 def result(self):
  if self.pending:fail('INTERPRETATION_REVIEW_REQUIRED','Do not provide unrelated or duplicate fixed endpoint decisions.')
  return dict(schema='seraph.split-fixed-endpoint-reviews/1',items=sorted(self.items,key=lambda r:(r['assertion_id'],r['assertion_revision'])),
   references=self.refs,verified=sorted(self.verified,key=lambda r:(r['assertion_id'],r['assertion_revision'])),
   complete=True,all_required_verified=len(self.verified)==len(self.items),historical_meaning_rewritten=False,
   sources_created=False,knowledge_accepted=False,authorization_granted=False)
