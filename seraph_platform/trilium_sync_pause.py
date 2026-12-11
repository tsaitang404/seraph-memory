"""Native per-existing-mapping suspension; releasing it grants no sync authority.

State is derived from immutable command receipts and their matching outbox event.
No connection, note binding, baseline, remote request or knowledge is changed.
"""
import json
from .core import fail,digest,encode,text,revision
from .privacy import credential_like

KIND='trilium.sync_pause_set'
SCHEMA='seraph.trilium-sync-pause-command/1'
AGGREGATE='trilium_sync_pause'


def _mapping(store,scope,mapping):
 row=store.db.execute('SELECT * FROM trilium_sync_maps WHERE scope_id=? AND id=?',(scope,mapping)).fetchone()
 if row is None:fail('NOT_FOUND','Existing mapped note unavailable in this scope.')
 return row


def _guard(store):
 from .split_preparation_checkpoint import _receipt_guard_definitions
 expected=_receipt_guard_definitions()
 actual={r['name']:r['sql'] for r in store.db.execute("SELECT name,sql FROM sqlite_master WHERE type='trigger' AND name IN ('immutable_outbox_update','immutable_outbox_delete','immutable_operations_update','immutable_operations_delete')")}
 if actual!=expected:fail('MAPPING_INTEGRITY','Sync suspension requires the immutable native receipt and event ledger.')


def _state(store,scope,mapping):
 if not store.db.in_transaction or store._transaction_token is None:fail('ENTITY_REDIRECT_CONTEXT','Inspect sync suspension in a managed snapshot.')
 _guard(store)
 mapped=_mapping(store,scope,mapping)
 if store.db.execute("SELECT 1 FROM outbox WHERE scope_id=? AND aggregate_type=? AND NOT json_valid(aggregate_id) LIMIT 1",(scope,AGGREGATE)).fetchone():
  fail('MAPPING_INTEGRITY','Sync suspension event identity is invalid.')
 row=store.db.execute('''SELECT * FROM outbox WHERE scope_id=? AND aggregate_type=?
  AND json_extract(CASE WHEN json_valid(aggregate_id) THEN aggregate_id ELSE '[]' END,'$[1]')=?
  ORDER BY sequence DESC LIMIT 1''',(scope,AGGREGATE,mapping)).fetchone()
 result=dict(schema='seraph.trilium-sync-pause/1',scope_id=scope,mapping_id=mapping,mapping_revision=mapped['revision'],
  revision=0,paused=False,command=None,synchronization_enabled=False,remote_observation_performed=False,
  remote_attempts_cancelled=False,bindings_changed=False,baselines_changed=False)
 if row is None:return result
 command=_event_command(store,scope,mapping,row)
 result.update(revision=command['revision'],paused=command['paused'],command=command)
 return result


def _event_command(store,scope,mapping,row):
 try:
  identity=json.loads(row['aggregate_id'])
  if type(identity) is not list or len(identity)!=2 or type(identity[0]) is not str or not identity[0] or identity[1]!=mapping:raise ValueError()
  actor=identity[0]
 except (ValueError,TypeError):fail('MAPPING_INTEGRITY','Sync suspension event identity is invalid.')
 size=store.db.execute('''SELECT length(CAST(o.result_json AS BLOB)) FROM operations o JOIN scopes s ON s.workspace_id=o.workspace_id
  WHERE s.id=? AND o.principal_id=? AND o.operation_id=?''',(scope,actor,row['operation_id'])).fetchone()
 if size is None or size[0]>65536:fail('MAPPING_INTEGRITY','Sync suspension requires a bounded native receipt.')
 saved=store.db.execute('''SELECT o.input_digest,o.result_json FROM operations o JOIN scopes s ON s.workspace_id=o.workspace_id
  WHERE s.id=? AND o.principal_id=? AND o.operation_id=?''',(scope,actor,row['operation_id'])).fetchone()
 try:
  command=json.loads(saved['result_json']);request=command['request']
  valid=(command['schema']==SCHEMA and command['scope_id']==scope and command['principal_id']==actor
   and command['mapping_id']==mapping and command['operation_id']==row['operation_id']
   and set(request)=={'mapping_id','expected_mapping_revision','expected_pause_revision','paused','reason','confirm_change'}
   and request['mapping_id']==mapping and type(request['expected_mapping_revision']) is int and request['expected_mapping_revision']>0
   and type(request['expected_pause_revision']) is int and request['expected_pause_revision']>=0
   and type(request['paused']) is bool and request['confirm_change'] is True and type(request['reason']) is str and bool(request['reason'])
   and saved['input_digest']==digest(dict(kind=KIND,scope_id=scope,payload=request))
   and type(command['revision']) is int and command['revision']==request['expected_pause_revision']+1==row['aggregate_revision']
   and command['paused'] is request['paused'] and command['synchronization_enabled'] is False
   and command['bindings_changed'] is False and command['baselines_changed'] is False
   and row['event_type']=='trilium.sync_pause_changed')
 except (ValueError,KeyError,TypeError):valid=False
 if not valid:fail('MAPPING_INTEGRITY','Sync suspension event differs from its native receipt.')
 return command


def verify_command(store,scope,command):
 _guard(store)
 if type(command) is not dict or command.get('scope_id')!=scope:fail('MAPPING_INTEGRITY','A scoped native suspension command is required.')
 mapping=command.get('mapping_id');actor=command.get('principal_id');operation=command.get('operation_id')
 rows=store.db.execute('SELECT * FROM outbox WHERE scope_id=? AND aggregate_type=? AND aggregate_id=? AND operation_id=? LIMIT 2',(scope,AGGREGATE,encode([actor,mapping]),operation)).fetchall()
 if len(rows)!=1 or _event_command(store,scope,mapping,rows[0])!=command:fail('MAPPING_INTEGRITY','Historical suspension proof differs from its exact native receipt.')
 return command


def suspension(store,scope,members,*,instance=None,mapping_id=None):
 """Read admission metadata only; called after the enclosing scope authorization."""
 if len(members)>1024:fail('TRILIUM_IDENTITY_REVIEW_LIMIT','Complete sync suspension component exceeds its budget.')
 params=[scope,encode(sorted(members))];extra=''
 if instance is not None:extra+=' AND instance_id=?';params.append(instance)
 if mapping_id is not None:extra+=' AND id=?';params.append(mapping_id)
 rows=store.db.execute('SELECT id FROM trilium_sync_maps WHERE scope_id=? AND entity_id IN (SELECT value FROM json_each(?))'+extra+' ORDER BY id LIMIT 129',params).fetchall()
 if len(rows)>128:fail('TRILIUM_IDENTITY_REVIEW_LIMIT','Complete sync suspension mapping inventory exceeds its budget.')
 states=[_state(store,scope,r['id']) for r in rows]
 return dict(schema='seraph.trilium-sync-suspension/1',paused=any(s['paused'] for s in states),
  mappings=[{k:s[k] for k in ('mapping_id','mapping_revision','revision','paused')} for s in states if s['revision']],
  synchronization_enabled=False,remote_observation_performed=False)


class TriliumSyncPause:
 def __init__(self,store):self.store=store
 def get(self,session,scope_id,*,mapping_id):
  with self.store.transaction(read_only=True):
   self.store._admin(session);self.store._authorize(session,scope_id,'read')
   return _state(self.store,scope_id,text(mapping_id,'mapping_id'))
 def set(self,session,scope_id,*,mapping_id,expected_mapping_revision,expected_pause_revision,paused,reason,operation_id,confirm_change=False):
  if confirm_change is not True:fail('REVIEW_CONFIRMATION_REQUIRED','Explicitly confirm changing this existing note suspension.')
  raw_mapping,raw_operation=mapping_id,operation_id
  mapping_id=text(mapping_id,'mapping_id');operation_id=text(operation_id,'operation_id');reason=text(reason,'reason',1500)
  if raw_mapping!=mapping_id or raw_operation!=operation_id:fail('INPUT_INVALID','Use exact existing mapping and stable operation identifiers.')
  expected_mapping_revision=revision(expected_mapping_revision);expected_pause_revision=revision(expected_pause_revision,zero=True)
  if type(paused) is not bool:fail('INPUT_INVALID','Choose an explicit boolean suspension state.')
  if credential_like(reason):fail('CREDENTIAL_CONTENT','Do not put credentials in suspension reasons.')
  payload=dict(mapping_id=mapping_id,expected_mapping_revision=expected_mapping_revision,expected_pause_revision=expected_pause_revision,paused=paused,reason=reason,confirm_change=True)
  with self.store.transaction():
   self.store._admin(session)
   for permission in ('read','write','accept'):self.store._authorize(session,scope_id,permission)
   def action():
    mapped=_mapping(self.store,scope_id,mapping_id);state=_state(self.store,scope_id,mapping_id)
    if mapped['revision']!=expected_mapping_revision or state['revision']!=expected_pause_revision:fail('REVISION_CONFLICT','Mapped note baseline or suspension changed; inspect the current state.')
    if state['paused']==paused:fail('REVISION_CONFLICT','Reuse the existing state; do not create another transition.')
    version=state['revision']+1
    self.store._event(scope_id,AGGREGATE,encode([session.principal_id,mapping_id]),version,'trilium.sync_pause_changed',operation_id)
    return dict(schema=SCHEMA,scope_id=scope_id,principal_id=session.principal_id,operation_id=operation_id,
     mapping_id=mapping_id,revision=version,paused=paused,request=payload,synchronization_enabled=False,
     bindings_changed=False,baselines_changed=False,remote_observation_performed=False,remote_attempts_cancelled=False)
   return self.store._command(session,scope_id,'admin',operation_id,KIND,payload,action)
