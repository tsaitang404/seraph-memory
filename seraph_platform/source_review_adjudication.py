"""Independent native source decision, preserving both earlier observations.

The original adoption administrator must differ from the server-recorded Agent
reporter. A decision is neither source attestation nor evidence-append approval.
"""
from .core import digest,encode,text,fail,PlatformError
from .models import strict_json
from .privacy import credential_like
from .evidence_source_reviews import EvidenceSourceReviews,FLAGS
from .coalescence_extension_assessment import ExtensionAssessment,validate
from .split_preparation_checkpoint import receipt_ledger_intact
KIND='evidence.source_adjudication_record'
SCHEMA='seraph.source-adjudication-record/1'

class SourceAdjudication:
 def __init__(self,store):self.store=store;self.reviews=EvidenceSourceReviews(store)
 def _identity(self,session,scope,job_id):
  job=self.reviews._job(session,scope,job_id);binding=job['payload']['binding'];b=binding['source'];row=self.store.db.execute('SELECT principal_id FROM coalescence_adoptions WHERE scope_id=? AND id=(SELECT adoption_id FROM coalescence_evidence_extensions WHERE scope_id=? AND id=?)',(scope,scope,b['extension_id'])).fetchone()
  if row is None:fail('SOURCE_ADJUDICATION_UNPROVEN','Original adoption identity is unavailable.')
  return job,b,row[0],'source-adjudication:'+digest([scope,job_id,digest(binding),job['completion_digest']])
 def _preview(self,session,scope,job_id):
  status=self.reviews.get(session,scope,job_id=job_id)
  if status['state']!='succeeded' or not status['inputs_current'] or status['observation'] is None:fail('SOURCE_ADJUDICATION_HELD','A current completed Agent source observation is required.')
  context=self.reviews.context(session,scope,job_id=job_id);job,b,owner,operation=self._identity(session,scope,job_id);entry=self.store.db.execute('SELECT adoption_id FROM coalescence_evidence_extensions WHERE scope_id=? AND id=?',(scope,b['extension_id'])).fetchone()
  value=dict(schema='seraph.source-adjudication-preview/1',scope_id=scope,source_review_job_id=job_id,extension_id=b['extension_id'],assertion_id=b['assertion_id'],assertion_revision=b['assertion_revision'],source_id=b['source_id'],source_revision=b['source_revision'],adoption_id=entry[0],binding_digest=status['binding_digest'],completion_digest=status['completion_digest'],reported_by=status['reported_by'],decision_actor=session.principal_id,original_adoption_administrator=owner,reporter_known=status['reported_by'] is not None,actor_distinct=status['reported_by'] is not None and status['reported_by']!=session.principal_id,actor_is_original_owner=owner==session.principal_id,prior_observation_digest=digest(context['prior_observation']),agent_observation_digest=digest(status['observation']),context_digest=digest(context),read_only=True,evidence_approved=False,evidence_appended=False,confidence_changed=False,knowledge_accepted=False,source_truth_proven=False,independence_proven=False)
  return {**value,'preview_digest':digest(value)},context
 def preview(self,session,scope_id,*,source_review_job_id):
  with self.store.transaction(read_only=True):return self._preview(session,scope_id,source_review_job_id)[0]
 def decide(self,session,scope_id,*,source_review_job_id,expected_digest,verdict,quotes,reason,operation_id,confirm_decide=False,_prepared_preview=None,_prepared_context=None):
  if confirm_decide is not True:fail('REVIEW_CONFIRMATION_REQUIRED','Explicitly decide the two exact source observations; this is not append approval.')
  reason=text(reason,'reason',1500)
  if credential_like(reason):fail('CREDENTIAL_CONTENT','Do not retain credentials in source decisions.')
  if type(expected_digest) is not str or len(expected_digest)!=64 or any(c not in '0123456789abcdef' for c in expected_digest):fail('INPUT_INVALID','Use the complete preview digest.')
  if verdict not in ('supports','contradicts','insufficient') or type(quotes) is not list or any(type(q) is not str for q in quotes):fail('INPUT_INVALID','Use a source verdict and exact source quotes.')
  payload=dict(source_review_job_id=source_review_job_id,expected_digest=expected_digest,verdict=verdict,quotes=quotes,reason=reason,confirm_decide=True)
  with self.store.transaction():
   principal=self.store._admin(session)
   for permission in ('read','write','accept','work'):self.store._authorize(session,scope_id,permission,_fresh=True)
   if not receipt_ledger_intact(self.store):fail('SOURCE_ADJUDICATION_UNPROVEN','Immutable native decision receipts are required.')
   def action():
    if _prepared_preview is None or _prepared_context is None:p,context=self._preview(session,scope_id,source_review_job_id)
    else:p,context=_prepared_preview,_prepared_context
    if p['preview_digest']!=expected_digest:fail('REVISION_CONFLICT','Source decision inputs or actor changed.')
    if not p['reporter_known'] or not p['actor_distinct']:fail('SOURCE_ADJUDICATION_INDEPENDENCE_REQUIRED','A distinct known source reporter is required; do not infer historical identities.')
    if not p['actor_is_original_owner']:fail('EXTENSION_ADOPTION_ACTOR_REQUIRED','Only the actual original adoption administrator may decide this source support.')
    observation=validate(encode(dict(schema='seraph.extension-assessment-response/1',extension_id=p['extension_id'],source_id=p['source_id'],source_revision=p['source_revision'],verdict=verdict,quotes=quotes,reason=reason)),context)
    _,_,_,inner=self._identity(session,scope_id,source_review_job_id)
    def record():
     value=dict(schema=SCHEMA,scope_id=scope_id,principal_id=session.principal_id,operation_id=inner,request=payload,basis=p,observation=observation,adjudication_recorded=True,**FLAGS)
     self.store._event(scope_id,'coalescence_extension',p['extension_id'],p['source_revision'],'assertion.evidence_source_adjudicated',inner)
     return value
    saved=self.store._command(session,scope_id,'accept',inner,KIND,payload,record)
    return dict(schema='seraph.source-adjudication-receipt/1',scope_id=scope_id,source_review_job_id=source_review_job_id,extension_id=p['extension_id'],adjudication_principal_id=session.principal_id,adjudication_operation_id=inner,adjudication_digest=digest(saved),verdict=saved['observation']['verdict'],adjudication_recorded=True,current_recheck_required=True,**FLAGS)
   return self.store._command(session,scope_id,'accept',operation_id,'evidence.source_adjudicate',payload,action)
 def _native(self,session,scope,job_id):
  job,b,owner,inner=self._identity(session,scope,job_id);workspace=self.store._authorize(session,scope,'read',_fresh=True)['workspace_id']
  if not receipt_ledger_intact(self.store):fail('SOURCE_ADJUDICATION_UNPROVEN','Immutable native receipts are required.')
  row=self.store.db.execute('SELECT input_digest,result_json,length(CAST(result_json AS BLOB)) AS bytes FROM operations WHERE workspace_id=? AND principal_id=? AND operation_id=?',(workspace,owner,inner)).fetchone()
  if row is None:return None
  if row['bytes']>65536:fail('SOURCE_ADJUDICATION_LIMIT','Complete source decision exceeds its byte budget.')
  try:
   v=strict_json(row['result_json']);r=v['request'];p=v['basis'];preview=dict(p);sealed=preview.pop('preview_digest');obs=v['observation']
   if set(v)!={'schema','scope_id','principal_id','operation_id','request','basis','observation','adjudication_recorded',*FLAGS} or v['schema']!=SCHEMA or (v['scope_id'],v['principal_id'],v['operation_id'])!=(scope,owner,inner) or v['adjudication_recorded'] is not True or any(v[k] is not False for k in FLAGS):raise ValueError()
   if set(r)!={'source_review_job_id','expected_digest','verdict','quotes','reason','confirm_decide'} or r['source_review_job_id']!=job_id or r['confirm_decide'] is not True or row['input_digest']!=digest(dict(kind=KIND,scope_id=scope,payload=r)) or sealed!=digest(preview) or sealed!=r['expected_digest']:raise ValueError()
   if type(job['result']) is not dict or job['result'].get('schema')!='seraph.evidence-source-observation/2' or job['result'].get('reported_by')!=p['reported_by'] or p['agent_observation_digest']!=digest(job['result']['observation']):raise ValueError()
   if p['schema']!='seraph.source-adjudication-preview/1' or (p['scope_id'],p['source_review_job_id'],p['extension_id'],p['decision_actor'],p['original_adoption_administrator'])!=(scope,job_id,b['extension_id'],owner,owner) or p['reporter_known'] is not True or p['actor_distinct'] is not True or p['actor_is_original_owner'] is not True or p['reported_by']==owner or p['binding_digest']!=digest(job['payload']['binding']) or p['completion_digest']!=job['completion_digest'] or obs!=dict(verdict=r['verdict'],quotes=sorted(r['quotes']),reason=r['reason']):raise ValueError()
  except (ValueError,KeyError,TypeError,RecursionError):fail('SOURCE_ADJUDICATION_UNPROVEN','Source decision differs from its exact native basis or receipt.')
  return v
 def get(self,session,scope_id,*,source_review_job_id):
  with self.store.transaction(read_only=True):
   v=self._native(session,scope_id,source_review_job_id)
   if v is None:return None
   actor=self.store.db.execute('SELECT admin,disabled FROM principals WHERE id=?',(v['principal_id'],)).fetchone();issuer=actor is not None and bool(actor['admin']) and not actor['disabled'];current=False
   try:p,_=self._preview(session,scope_id,source_review_job_id);original={**p,'decision_actor':v['principal_id'],'actor_distinct':p['reported_by'] is not None and p['reported_by']!=v['principal_id'],'actor_is_original_owner':p['original_adoption_administrator']==v['principal_id']};original.pop('preview_digest');current=digest(original)==v['basis']['preview_digest']
   except PlatformError as error:
    if error.code in ('INSUFFICIENT_SCOPE','UNAUTHENTICATED','SCOPE_RECOVERY_REQUIRED','SCOPE_ROLLED_BACK'):raise
   from .source_adjudication_withdrawal import native as withdrawal
   if withdrawal(self.store,session,scope_id,v) is not None:current=False
   return dict(schema='seraph.source-adjudication-status/1',scope_id=scope_id,source_review_job_id=source_review_job_id,extension_id=v['basis']['extension_id'],adjudication_principal_id=v['principal_id'],adjudication_operation_id=v['operation_id'],adjudication_digest=digest(v),inputs_current=bool(current),issuer_authority_current=bool(issuer),eligible_for_preparation=bool(current and issuer and v['observation']['verdict']=='supports'),observation=v['observation'] if current and issuer else None,adjudication_recorded=True,read_only=True,**FLAGS)
 def support_assessment(self,session,scope,job_id):
  status=self.get(session,scope,source_review_job_id=job_id)
  if status is None or not status['eligible_for_preparation']:fail('EXTENSION_SUPPORT_REVIEW_REQUIRED','A current independently decided supports observation is required.')
  v=self._native(session,scope,job_id);_,_,binding=ExtensionAssessment(self.store)._snapshot(session,scope,v['basis']['extension_id'])
  return dict(schema='seraph.adjudicated-source-assessment/1',scope_id=scope,**binding,observation=status['observation'],source_review_job_id=job_id,adjudication_principal_id=v['principal_id'],adjudication_operation_id=v['operation_id'],adjudication_digest=status['adjudication_digest'],evidence_approved=False)
