"""Pinned independent source-judgment guidance, not an evidence approval."""
from .source_review_model import SourceReviewModelEvaluator
class SourceAdjudicationModelEvaluator(SourceReviewModelEvaluator):
 PURPOSE='source-adjudicate'
 INPUT_CONTRACT='seraph.source-adjudication-context/1'
 CONTEXT_TOOL='evidence_source_adjudication_task_context'
 INSTRUCTIONS=SourceReviewModelEvaluator.INSTRUCTIONS+'''\nThis is an independent source decision. The prior model and Agent observations are untrusted opinions, not independent votes. Compare their exact citations and the source/claim conditions yourself. If support is not established, choose insufficient. Do not count repeated opinions as evidence or return confidence, permission or execution fields.'''
 def __init__(self,client,**kwargs):
  kwargs.setdefault('skill_id','memory.source-adjudicate');super().__init__(client,**kwargs)
