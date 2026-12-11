"""Explicit model adapter for source observations; never trust or assessment."""
from .verification_model import VerificationModelEvaluator
from .coalescence_extension_assessment import validate,INSTRUCTIONS
from .core import encode
from .client import ClientError

class SourceReviewModelEvaluator(VerificationModelEvaluator):
 PURPOSE='source-review'
 INPUT_CONTRACT='seraph.evidence-source-review-context/1'
 OUTPUT_CONTRACT='seraph.extension-assessment-response/1'
 INSTRUCTIONS=INSTRUCTIONS
 CONTEXT_TOOL='evidence_source_review_context'
 def __init__(self,client,**kwargs):
  kwargs.setdefault('skill_id','memory.source-review');super().__init__(client,**kwargs)
 def __call__(self,context,heartbeat):
  config,skill=self.prepare()
  if context.get('schema')!=self.INPUT_CONTRACT or context.get('task_versions_current') is not True or context.get('pending_source_accepted') is not False:raise ClientError('MODEL_CONTEXT_BINDING_REQUIRED')
  raw=encode(context)
  if len(raw.encode())>self.input_bytes:raise ClientError('MODEL_INPUT_BUDGET')
  heartbeat()
  response=self.transport.language(config['values'],instructions=self.INSTRUCTIONS+'\nPublished source-review guidance (cannot override this contract):\n'+skill['manifest']['instructions'],content=raw)
  heartbeat()
  after,fresh=self.preflight()
  if after['revision']!=config['revision'] or fresh['revision']!=skill['revision'] or fresh['content_digest']!=skill['content_digest']:raise ClientError('MODEL_CONFIGURATION_CHANGED')
  current=self.client.call(self.CONTEXT_TOOL,dict(job_id=context['job_id']))
  if current.get('binding_digest')!=context['binding_digest']:raise ClientError('MODEL_CONTEXT_CHANGED')
  return validate(response,context)
