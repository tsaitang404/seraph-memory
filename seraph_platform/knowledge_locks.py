"""Privileged sticky automatic-edit holds, separate from facts and access grants."""
import hashlib
from .core import fail,text,revision,digest,encode,PlatformError
from .models import strict_json
from .privacy import credential_like

SYSTEM='platform.knowledge-lock/1'
SCHEMA='seraph.knowledge-lock/1'


class KnowledgeLocks:
 def __init__(self,store):self.store=store

 def _target(self,session,scope,kind,key):
  if kind not in ('entity','assertion'):fail('INPUT_INVALID','Lock an existing entity or assertion.')
  key=text(key,'target_id')
  if kind=='entity':self.store.get_entity(session,scope,key)
  else:self.store.get_assertion(session,scope,key)
  return key

 def _read(self,scope,kind,key,selected=None):
  if selected is not None:
   revision(selected,zero=True)
   if selected>=2**63:fail('INPUT_INVALID','Use a native lock revision.')
  external=digest(dict(target_kind=kind,target_id=key))
  row=self.store.db.execute('SELECT id,current_revision FROM sources WHERE scope_id=? AND system=? AND external_id=?',(scope,SYSTEM,external)).fetchone()
  base=dict(schema=SCHEMA,scope_id=scope,target_kind=kind,target_id=key)
  if selected==0 or row is None:
   if selected not in (None,0):fail('NOT_FOUND','Knowledge lock revision is unavailable.')
   return dict(base,revision=0,source_id=None,locked=False,reason=None,read_only=True)
  ver=row['current_revision'] if selected is None else selected
  source=self.store._source(scope,row['id'],ver)
  try:
   if len(source['content'].encode())>16384 or hashlib.sha256(source['content'].encode()).hexdigest()!=source['content_hash']:raise ValueError()
   doc=strict_json(source['content'])
   if not isinstance(doc,dict) or set(doc)!={'schema','scope_id','target_kind','target_id','locked','reason','operation_id','configured_by'} or any(doc[k]!=v for k,v in base.items()) or type(doc['locked']) is not bool:raise ValueError()
   reason=text(doc['reason'],'reason',1500)
   if credential_like(reason):raise ValueError()
   operation=text(doc['operation_id'],'operation_id');principal=text(doc['configured_by'],'configured_by')
   if source['operation_id']!='knowledge-lock-source:'+digest(operation):raise ValueError()
   from .split_preparation_checkpoint import receipt_ledger_intact
   if not receipt_ledger_intact(self.store):raise ValueError()
   receipt=self.store.db.execute('SELECT input_digest,result_json FROM operations WHERE workspace_id=(SELECT workspace_id FROM scopes WHERE id=?) AND principal_id=? AND operation_id=?',(scope,principal,operation)).fetchone()
   payload=dict(target_kind=kind,target_id=key,locked=doc['locked'],expected_revision=ver-1,reason=reason)
   expected=dict(base,revision=ver,source_id=row['id'],locked=doc['locked'],reason=reason,read_only=False,lock_recorded=True,knowledge_changed=False,model_called=False)
   if not receipt or receipt['input_digest']!=digest(dict(kind='knowledge.lock_set',scope_id=scope,payload=payload)) or len(receipt['result_json'].encode())>16384 or encode(strict_json(receipt['result_json']))!=encode(expected):raise ValueError()
  except (ValueError,TypeError,KeyError,RecursionError,UnicodeError,PlatformError):fail('IMPORT_INTEGRITY','Knowledge lock differs from its native authorization receipt; do not assume unlocked.')
  return dict(base,revision=ver,source_id=row['id'],locked=doc['locked'],reason=reason,read_only=True)

 def get(self,session,scope_id,*,target_kind,target_id,lock_revision=None):
  with self.store.transaction(read_only=True):
   self.store._authorize(session,scope_id,'read')
   key=self._target(session,scope_id,target_kind,target_id)
   return self._read(scope_id,target_kind,key,lock_revision)

 def set(self,session,scope_id,*,target_kind,target_id,locked,expected_revision,reason,operation_id):
  if type(locked) is not bool:fail('INPUT_INVALID','Use a boolean lock state.')
  revision(expected_revision,zero=True);reason=text(reason,'reason',1500)
  if credential_like(reason):fail('CREDENTIAL_CONTENT','Do not put credentials in lock reasons.')
  with self.store.transaction():
   self.store._admin(session);self.store._authorize(session,scope_id,'read')
   key=self._target(session,scope_id,target_kind,target_id)
   payload=dict(target_kind=target_kind,target_id=key,locked=locked,expected_revision=expected_revision,reason=reason)
   def action():
    old=self._read(scope_id,target_kind,key)
    if old['revision']!=expected_revision:fail('REVISION_CONFLICT','Knowledge lock changed; read the current lock.')
    doc=dict(schema=SCHEMA,scope_id=scope_id,target_kind=target_kind,target_id=key,locked=locked,reason=reason,operation_id=operation_id,configured_by=session.principal_id)
    source=self.store.record_source(session,scope_id,system=SYSTEM,external_id=digest(dict(target_kind=target_kind,target_id=key)),content=encode(doc),expected_revision=expected_revision,operation_id='knowledge-lock-source:'+digest(operation_id))
    return dict(schema=SCHEMA,scope_id=scope_id,target_kind=target_kind,target_id=key,revision=source['revision'],source_id=source['source_id'],locked=locked,reason=reason,read_only=False,lock_recorded=True,knowledge_changed=False,model_called=False)
   return self.store._command(session,scope_id,'write',operation_id,'knowledge.lock_set',payload,action)
