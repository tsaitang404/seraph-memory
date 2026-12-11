"""Native CAS settings for delegated source append; metadata is never evidence."""
import hashlib,math
from .core import digest,encode,fail,text,revision,PlatformError
from .models import strict_json
from .privacy import credential_like
from .split_preparation_checkpoint import receipt_ledger_intact
SYSTEM='platform.evidence-append-policy/1'
SCHEMA='seraph.evidence-append-policy/1'
DEFAULTS=dict(enabled=False,append_at=.9,confirm_below=.65)

class EvidenceAppendPolicy:
 def __init__(self,store):self.store=store
 def _values(self,values):
  if type(values) is not dict or set(values)!=set(DEFAULTS) or type(values['enabled']) is not bool:fail('INPUT_INVALID','Supply enabled, append_at and confirm_below.')
  for key in ('append_at','confirm_below'):
   if type(values[key]) not in (int,float) or not math.isfinite(values[key]) or not 0<=values[key]<=1:fail('INPUT_INVALID','Use finite confidence thresholds from zero to one.')
  if values['confirm_below']>values['append_at']:fail('THRESHOLD_ORDER','Agent confirmation threshold cannot exceed automatic append threshold.')
  return dict(enabled=values['enabled'],append_at=float(values['append_at']),confirm_below=float(values['confirm_below']))
 def _read(self,scope,selected=None):
  if selected is not None:
   revision(selected,zero=True)
   if selected>=2**63:fail('INPUT_INVALID','Use a native policy revision.')
  row=self.store.db.execute('SELECT id,current_revision FROM sources WHERE scope_id=? AND system=? AND external_id=?',(scope,SYSTEM,scope)).fetchone()
  if selected==0 or row is None:
   if selected not in (None,0):fail('NOT_FOUND','Evidence append policy revision is unavailable.')
   return dict(schema=SCHEMA,revision=0,source_id=None,values=dict(DEFAULTS),reason=None,read_only=True)
  ver=row['current_revision'] if selected is None else selected
  size=self.store.db.execute('SELECT length(CAST(content AS BLOB)) FROM source_revisions WHERE scope_id=? AND source_id=? AND revision=?',(scope,row['id'],ver)).fetchone()
  if size is None:fail('NOT_FOUND','Evidence append policy revision is unavailable.')
  if size[0]>16384:fail('IMPORT_INTEGRITY','Complete policy exceeds its byte budget.')
  source=self.store._source(scope,row['id'],ver)
  try:
   doc=strict_json(source['content'])
   if hashlib.sha256(source['content'].encode()).hexdigest()!=source['content_hash'] or type(doc) is not dict or set(doc)!={'schema','scope_id','values','reason','operation_id','configured_by'} or doc['schema']!=SCHEMA or doc['scope_id']!=scope or not receipt_ledger_intact(self.store):raise ValueError()
   values=self._values(doc['values']);reason=text(doc['reason'],'reason',1500);operation=text(doc['operation_id'],'operation_id')
   if credential_like(reason) or source['operation_id']!='evidence-append-policy-source:'+digest(operation):raise ValueError()
   native=self.store.db.execute('SELECT input_digest,result_json,length(CAST(result_json AS BLOB)) AS bytes FROM operations WHERE workspace_id=(SELECT workspace_id FROM scopes WHERE id=?) AND principal_id=? AND operation_id=?',(scope,doc['configured_by'],operation)).fetchone()
   payload=dict(values=values,expected_revision=ver-1,reason=reason);expected=dict(schema=SCHEMA,revision=ver,source_id=row['id'],values=values,reason=reason,read_only=False,policy_recorded=True,knowledge_changed=False,model_called=False)
   if native is None or native['bytes']>16384 or native['input_digest']!=digest(dict(kind='evidence_append.policy_configure',scope_id=scope,payload=payload)) or strict_json(native['result_json'])!=expected:raise ValueError()
  except (ValueError,TypeError,KeyError,RecursionError,UnicodeError,PlatformError):fail('IMPORT_INTEGRITY','Evidence append policy differs from its complete native authorization receipt.')
  return dict(schema=SCHEMA,revision=ver,source_id=row['id'],values=values,reason=reason,read_only=True)
 def get(self,session,scope_id,*,policy_revision=None):
  with self.store.transaction(read_only=True):self.store._authorize(session,scope_id,'read',_fresh=True);return self._read(scope_id,policy_revision)
 def configure(self,session,scope_id,*,values,expected_revision,reason,operation_id):
  values=self._values(values);revision(expected_revision,zero=True)
  if expected_revision>=2**63-1:fail('INPUT_INVALID','Use a native policy baseline.')
  reason=text(reason,'reason',1500)
  if credential_like(reason):fail('CREDENTIAL_CONTENT','Do not retain credentials in policy settings.')
  payload=dict(values=values,expected_revision=expected_revision,reason=reason)
  with self.store.transaction():
   self.store._admin(session)
   for permission in ('read','write','accept'):self.store._authorize(session,scope_id,permission,_fresh=True)
   if not receipt_ledger_intact(self.store):fail('IMPORT_INTEGRITY','Native immutable policy receipts are required before replay.')
   def action():
    if self._read(scope_id)['revision']!=expected_revision:fail('REVISION_CONFLICT','Policy changed; read the current revision.')
    doc=dict(schema=SCHEMA,scope_id=scope_id,values=values,reason=reason,operation_id=operation_id,configured_by=session.principal_id)
    source=self.store.record_source(session,scope_id,system=SYSTEM,external_id=scope_id,content=encode(doc),expected_revision=expected_revision,operation_id='evidence-append-policy-source:'+digest(operation_id))
    return dict(schema=SCHEMA,revision=source['revision'],source_id=source['source_id'],values=values,reason=reason,read_only=False,policy_recorded=True,knowledge_changed=False,model_called=False)
   return self.store._command(session,scope_id,'write',operation_id,'evidence_append.policy_configure',payload,action)
