"""Administrative adjustment planning settings; never evidence or write authority."""
import re
import math
from .core import fail,encode,digest,text,revision,PlatformError
from .models import strict_json
from .privacy import credential_like

SYSTEM='platform.adjustment-policy/1'
SCHEMA='seraph.adjustment-policy/1'
DEFAULTS={'enabled':True,'skill_id':'memory.adjust'}
EXECUTION_DEFAULTS={'adjust_at':.85,'auto_description':True,'auto_aliases':True,'auto_tags':True}
HIGH_IMPACT_DEFAULTS={key:False for key in ('rename','retype','knowledge_revision','merge','split')}

def high_impact_values(values):return dict(values.get('high_impact',HIGH_IMPACT_DEFAULTS))


def execution_values(values):
 return dict(values.get('execution',EXECUTION_DEFAULTS))


def threshold_order(store,scope,values):
 from .automation import AutomationPolicy
 from .promotion import Promotion
 low=AutomationPolicy(store)._read(scope)['values']['verify_below']
 high=Promotion(store)._policy(scope)['values']['min_confidence']
 return low<=execution_values(values)['adjust_at']<=high


class AdjustmentPolicy:
 def __init__(self,store):self.store=store

 def _values(self,values):
  if not isinstance(values,dict) or not set(DEFAULTS)<=set(values) or set(values)-set(DEFAULTS)-{'execution','high_impact'} or type(values['enabled']) is not bool:fail('INPUT_INVALID','Supply the complete supported adjustment planning settings.')
  key=text(values['skill_id'],'skill_id',128)
  if not re.fullmatch('[a-z][a-z0-9._-]*',key):fail('INPUT_INVALID','Use an existing stable adjustment Skill identity.')
  result=dict(enabled=values['enabled'],skill_id=key)
  if 'execution' in values:
   execution=values['execution']
   if not isinstance(execution,dict) or set(execution)!=set(EXECUTION_DEFAULTS):fail('INPUT_INVALID','Supply every supported automatic adjustment setting.')
   score=execution['adjust_at']
   if type(score) not in (int,float) or not math.isfinite(score) or not 0<=score<=1 or any(type(execution[k]) is not bool for k in EXECUTION_DEFAULTS if k!='adjust_at'):fail('INPUT_INVALID','Use a finite adjustment threshold and boolean action switches.')
   result['execution']={k:execution[k] for k in EXECUTION_DEFAULTS}
  if 'high_impact' in values:
   high=values['high_impact']
   if not isinstance(high,dict) or set(high)!=set(HIGH_IMPACT_DEFAULTS) or any(type(high[k]) is not bool for k in HIGH_IMPACT_DEFAULTS):fail('INPUT_INVALID','Supply every high-impact action switch as a boolean.')
   result['high_impact']={k:high[k] for k in HIGH_IMPACT_DEFAULTS}
  return result

 def _read(self,scope,selected=None):
  if selected is not None:
   revision(selected,zero=True)
   if selected>=2**63:fail('INPUT_INVALID','Use a native policy revision.')
  row=self.store.db.execute('SELECT id,current_revision FROM sources WHERE scope_id=? AND system=? AND external_id=?',(scope,SYSTEM,scope)).fetchone()
  if selected==0 or row is None:
   if selected not in (None,0):fail('NOT_FOUND','Adjustment policy revision is unavailable.')
   return dict(schema=SCHEMA,revision=0,source_id=None,values=dict(DEFAULTS),reason=None,read_only=True)
  ver=row['current_revision'] if selected is None else selected
  source=self.store._source(scope,row['id'],ver)
  try:
   import hashlib
   if hashlib.sha256(source['content'].encode()).hexdigest()!=source['content_hash']:raise ValueError()
   doc=strict_json(source['content'])
   if not isinstance(doc,dict) or set(doc)!={'schema','scope_id','values','reason','configuration_operation_id','configured_by'} or doc['schema']!=SCHEMA or doc['scope_id']!=scope:raise ValueError()
   values=self._values(doc['values']);reason=text(doc['reason'],'reason',1500)
   if credential_like(reason):raise ValueError()
   operation=text(doc['configuration_operation_id'],'operation_id');principal=text(doc['configured_by'],'configured_by')
   if source['operation_id']!='adjustment-policy-source:'+digest(operation):raise ValueError()
   from .split_preparation_checkpoint import receipt_ledger_intact
   if not receipt_ledger_intact(self.store):raise ValueError()
   receipt=self.store.db.execute('SELECT input_digest,result_json FROM operations WHERE workspace_id=(SELECT workspace_id FROM scopes WHERE id=?) AND principal_id=? AND operation_id=?',(scope,principal,operation)).fetchone()
   expected=digest(dict(kind='adjustment.policy_configure',scope_id=scope,payload=dict(values=values,expected_revision=ver-1,reason=reason)))
   result=dict(schema=SCHEMA,revision=ver,source_id=row['id'],values=values,reason=reason,read_only=False,policy_recorded=True,knowledge_changed=False,model_called=False)
   if not receipt or receipt['input_digest']!=expected or len(receipt['result_json'].encode())>16384 or encode(strict_json(receipt['result_json']))!=encode(result):raise ValueError()
  except (ValueError,TypeError,KeyError,RecursionError,PlatformError):fail('IMPORT_INTEGRITY','Adjustment policy source differs from the supported native configuration.')
  return dict(schema=SCHEMA,revision=ver,source_id=row['id'],values=values,reason=reason,read_only=True)

 def binding(self,scope):
  value=self._read(scope)
  return {k:value[k] for k in ('revision','source_id','values')}

 def get(self,session,scope_id,*,policy_revision=None):
  with self.store.transaction(read_only=True):
   self.store._authorize(session,scope_id,'read')
   return self._read(scope_id,policy_revision)

 def configure(self,session,scope_id,*,values,expected_revision,reason,operation_id):
  values=self._values(values);revision(expected_revision,zero=True);reason=text(reason,'reason',1500)
  if credential_like(reason):fail('CREDENTIAL_CONTENT','Do not put credentials in adjustment planning settings.')
  payload=dict(values=values,expected_revision=expected_revision,reason=reason)
  with self.store.transaction():
   self.store._admin(session)
   self.store._authorize(session,scope_id,'read')
   from .adjustment_skills import resolve
   resolve(self.store,session,scope_id,values['skill_id'])
   def action():
    old=self._read(scope_id)
    if old['revision']!=expected_revision:fail('REVISION_CONFLICT','Adjustment planning settings changed; read the current version.')
    if 'execution' in values and not threshold_order(self.store,scope_id,values):fail('THRESHOLD_ORDER','Adjustment threshold must lie between current verification and promotion thresholds.')
    doc=dict(schema=SCHEMA,scope_id=scope_id,values=values,reason=reason,configuration_operation_id=operation_id,configured_by=session.principal_id)
    source=self.store.record_source(session,scope_id,system=SYSTEM,external_id=scope_id,content=encode(doc),expected_revision=expected_revision,operation_id='adjustment-policy-source:'+digest(operation_id))
    return dict(schema=SCHEMA,revision=source['revision'],source_id=source['source_id'],values=values,reason=reason,read_only=False,policy_recorded=True,knowledge_changed=False,model_called=False)
   return self.store._command(session,scope_id,'write',operation_id,'adjustment.policy_configure',payload,action)
