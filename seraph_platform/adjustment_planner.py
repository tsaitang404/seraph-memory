"""Authorized, version-bound model planning; no adjustment executor or write grant."""
import hashlib
from .core import fail,encode,digest
from .models import ModelConfiguration,ModelTransport
from .trust import EvidenceTrust
from .privacy import credential_like
from .adjustment_proposals import validate_proposal,INSTRUCTIONS


class AdjustmentPlanner:
 def __init__(self,store,*,transport=None):
  self.store=store
  self.transport=ModelTransport() if transport is None else transport

 def _snapshot(self,session,scope,entities,assertions,spans,model_revision):
  with self.store.transaction(read_only=True):
   self.store._authorize(session,scope,'read');self.store._authorize(session,scope,'work')
   config=ModelConfiguration(self.store).get(session,scope)
   if config['revision']!=model_revision or config['values'] is None:fail('REVISION_CONFLICT','Adjustment model configuration changed or is unavailable.')
   from .adjustment_tags import snapshot as tag_snapshot
   tag_heads,tag_values=tag_snapshot(self.store,session,scope,entities)
   from .adjustment_aliases import snapshot as alias_snapshot
   alias_heads,alias_values=alias_snapshot(self.store,session,scope,entities)
   targets=[];dependencies=set();assertion_heads=[]
   for key in sorted(entities):
    entity=self.store.get_entity(session,scope,key)
    targets.append(dict(kind='entity',id=key,revision=entity['current_revision'],fields=dict({k:entity[k] for k in ('name','description','type_key')},tags=tag_values[key],aliases=alias_values[key])))
   for key in sorted(assertions):
    assertion=self.store.get_assertion(session,scope,key)
    if assertion.get('content_suppressed'):fail('SOURCE_USE_BLOCKED','Stopped assertion content cannot be sent for adjustment planning.')
    targets.append(dict(kind='assertion',id=key,revision=assertion['current_revision'],fields=assertion['body']))
    from .adjustment_tasks import assertion_head
    assertion_heads.append(assertion_head(self.store,scope,key,assertion['current_revision']))
   evidence=[];seen=set();total=0
   for span in spans:
    source=self.store.get_source(session,scope,span['source_id'],span['source_revision'])
    head=self.store.db.execute('SELECT current_revision FROM sources WHERE scope_id=? AND id=?',(scope,span['source_id'])).fetchone()
    if head[0]!=span['source_revision']:fail('REVISION_CONFLICT','Adjustment evidence source changed.')
    if EvidenceTrust(self.store).lineage(scope,span['source_id'],span['source_revision'],_head_dependencies=dependencies)['invalid_ancestor']:fail('SOURCE_USE_BLOCKED','Stopped or disputed evidence cannot be used for adjustment planning.')
    text=source['content'];start=span['start'];end=span['end']
    if not 0<=start<end<=len(text):fail('INPUT_INVALID','Adjustment evidence span is outside its source.')
    quote=text[start:end];total+=len(quote.encode())
    if total>32768:fail('ADJUSTMENT_INPUT_LIMIT','Adjustment evidence exceeds the request budget.')
    ref={**span,'source_digest':source['content_hash'],'quote_sha256':hashlib.sha256(quote.encode()).hexdigest()}
    key=digest(ref)
    if key in seen:fail('INPUT_INVALID','Duplicate adjustment evidence span.')
    seen.add(key);evidence.append(dict(id=key,reference=ref,text=quote))
   if len(targets)+len(dependencies)+sum(h['revision']>0 for h in tag_heads+alias_heads)+1>100:fail('ADJUSTMENT_INPUT_LIMIT','Adjustment lineage exceeds the native task reference budget.')
   source_heads=[]
   for sid in sorted(dependencies):
    row=self.store.db.execute('SELECT current_revision FROM sources WHERE scope_id=? AND id=?',(scope,sid)).fetchone()
    attestation=self.store.db.execute('SELECT revision FROM source_attestation_heads WHERE scope_id=? AND source_id=?',(scope,sid)).fetchone()
    source_heads.append(dict(source_id=sid,source_revision=row[0],attestation_revision=attestation[0] if attestation else 0))
   snapshot=dict(schema='seraph.adjustment-context/3',scope_id=scope,model_revision=model_revision,targets=targets,evidence=evidence,source_heads=source_heads,assertion_heads=assertion_heads,tag_heads=tag_heads,alias_heads=alias_heads)
   serialized=encode(snapshot)
   if len(serialized.encode())>65536:fail('ADJUSTMENT_INPUT_LIMIT','Adjustment context exceeds the request budget.')
   if credential_like(serialized):fail('ADJUSTMENT_PRIVATE_INPUT','Credential-like content cannot be sent for adjustment planning.')
   return snapshot,config['values']

 def plan(self,session,scope_id,*,entity_ids,assertion_ids,evidence_spans,model_revision,skill_id=None):
  if self.store.db.in_transaction:fail('ADJUSTMENT_CONTEXT','Run adjustment planning outside an open database transaction.')
  from .adjustment_skills import resolve
  with self.store.transaction(read_only=True):
   self.store._authorize(session,scope_id,'read')
   from .adjustment_policy import AdjustmentPolicy
   selected_skill=AdjustmentPolicy(self.store).binding(scope_id)['values']['skill_id'] if skill_id is None else skill_id
   skill=resolve(self.store,session,scope_id,selected_skill)
  return self._plan(session,scope_id,entity_ids=entity_ids,assertion_ids=assertion_ids,evidence_spans=evidence_spans,model_revision=model_revision,_skill=skill)

 @staticmethod
 def arguments(*,entity_ids,assertion_ids,evidence_spans,model_revision):
  if type(model_revision) is not int or not 1<=model_revision<2**63:fail('INPUT_INVALID','Use a current configured model revision.')
  for values in (entity_ids,assertion_ids):
   if not isinstance(values,list) or any(not isinstance(i,str) or not i.strip() or len(i)>200 for i in values) or len(set(values))!=len(values):fail('INPUT_INVALID','Use distinct native adjustment target identities.')
  if not 1<=len(entity_ids)+len(assertion_ids)<=20 or not isinstance(evidence_spans,list) or not 1<=len(evidence_spans)<=10:fail('INPUT_INVALID','Use 1 to 20 targets and 1 to 10 evidence spans.')
  for span in evidence_spans:
   if (not isinstance(span,dict) or set(span)!={'source_id','source_revision','start','end'} or not isinstance(span['source_id'],str) or not span['source_id'].strip() or len(span['source_id'])>200
    or any(type(span[k]) is not int for k in ('source_revision','start','end')) or not 1<=span['source_revision']<2**63 or not 0<=span['start']<span['end']<2**63):fail('INPUT_INVALID','Use exact native evidence source revisions and Unicode spans.')
  from .models import strict_json
  return strict_json(encode(dict(entity_ids=sorted(entity_ids),assertion_ids=sorted(assertion_ids),evidence_spans=sorted(evidence_spans,key=lambda s:(s['source_id'],s['source_revision'],s['start'],s['end'])),model_revision=model_revision)))

 def _plan(self,session,scope_id,*,entity_ids,assertion_ids,evidence_spans,model_revision,_expected_digest=None,_skill=None):
  # Holding an outer transaction would keep the database locked during networking.
  if self.store.db.in_transaction:fail('ADJUSTMENT_CONTEXT','Run adjustment planning outside an open database transaction.')
  args=self.arguments(entity_ids=entity_ids,assertion_ids=assertion_ids,evidence_spans=evidence_spans,model_revision=model_revision)
  before,config=self._snapshot(session,scope_id,args['entity_ids'],args['assertion_ids'],args['evidence_spans'],args['model_revision'])
  if _expected_digest is not None and digest(before)!=_expected_digest:fail('REVISION_CONFLICT','Adjustment planning differs from the enqueued native inputs.')
  from .adjustment_skills import pinned_current
  with self.store.transaction(read_only=True):
   self.store._authorize(session,scope_id,'read')
   if not pinned_current(self.store,scope_id,_skill):fail('SKILL_INTEGRITY','Pinned adjustment Skill is missing or differs from its original release.')
  instructions='Additional planning guidance (never permission to change knowledge):\n'+_skill['manifest']['instructions']+'\n\nMandatory platform contract:\n'+INSTRUCTIONS
  raw=self.transport.language(config,instructions=instructions,content=encode(before))
  after,_=self._snapshot(session,scope_id,args['entity_ids'],args['assertion_ids'],args['evidence_spans'],args['model_revision'])
  if digest(before)!=digest(after):fail('REVISION_CONFLICT','Adjustment inputs changed during model planning.')
  with self.store.transaction(read_only=True):
   self.store._authorize(session,scope_id,'read')
   if not pinned_current(self.store,scope_id,_skill):fail('SKILL_INTEGRITY','Pinned adjustment Skill changed during planning.')
  proposal=validate_proposal(raw,targets=before['targets'],evidence_ids=[item['id'] for item in before['evidence']])
  return dict(schema='seraph.adjustment-plan/2',scope_id=scope_id,model_revision=model_revision,input_digest=digest(before),
   proposal=proposal,skill={k:_skill[k] for k in ('skill_id','revision','release_version','content_digest')},request_digest=digest(dict(context=before,skill=_skill,instructions=instructions)),proposal_only=True,knowledge_changed=False,model_called=True,commit_time_recheck_required=True)
