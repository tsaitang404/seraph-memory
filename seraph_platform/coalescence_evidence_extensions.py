"""Durable pending sources on an existing canonical ID; no support adoption."""
from .core import digest,encode,fail,text
from .models import strict_json
from .privacy import credential_like
from .source_blocks import blocked,assertion_blocked
from .trust import EvidenceTrust
from .core import PlatformError
from .migration_quarantine import source_held
from .split_preparation_checkpoint import receipt_ledger_intact
from .coalescence_extension_schema import verify_schema
from .coalescence_ingestion_plan import CoalescenceIngestionPlan
from .coalescence_candidate_inspection import CoalescenceCandidateInspection

KIND='assertion.coalescence_evidence_propose'
SCHEMA='seraph.coalescence-evidence-extension/1'
MAX_BYTES=262144


def source_state(store,scope,source,version):
 dependencies=set();lineage=EvidenceTrust(store).lineage(scope,source,version,_version_dependencies=dependencies)
 stopped=any(blocked(store,scope,sid,ver) for sid,ver in dependencies)
 return dict(stopped=stopped,usable=not stopped and not lineage['invalid_ancestor'])


def extension_id(scope,plan):
 return 'ce:'+digest([scope,plan['adoption_id'],plan['canonical_id'],plan['canonical_revision'],plan['source_id'],plan['source_revision']])

def receipt(row,request,plan):
 return dict(schema=SCHEMA,extension_id=row['id'],scope_id=row['scope_id'],adoption_id=row['adoption_id'],assertion_id=row['assertion_id'],assertion_revision=row['assertion_revision'],source_id=row['source_id'],source_revision=row['source_revision'],original_request=request,routing_plan=plan,recorded_at=row['created_at'],creation_principal_id=row['principal_id'],creation_operation_id=row['operation_id'],state='pending',review_required=True,evidence_appended=False,knowledge_accepted=False,confidence_transferred=False,acceptance_transferred=False,independent_support_created=False)


class CoalescenceEvidenceExtensions:
 def __init__(self,store):self.store=store
 def _native(self,session,scope,key):
  if not self.store.db.in_transaction or self.store._transaction_token is None:fail('COALESCENCE_EXTENSION_CONTEXT','Read extension inside an owning managed snapshot.')
  principal=self.store._authorize(session,scope,'read',_fresh=True);verify_schema(self.store)
  if not receipt_ledger_intact(self.store):fail('COALESCENCE_EXTENSION_UNPROVEN','Immutable extension receipts are required.')
  size=self.store.db.execute('SELECT length(CAST(request_json AS BLOB)),length(CAST(plan_json AS BLOB)) FROM coalescence_evidence_extensions WHERE scope_id=? AND id=?',(scope,key)).fetchone()
  if size is None:fail('NOT_FOUND','Pending evidence extension is unavailable.')
  if any(n>MAX_BYTES for n in size):fail('COALESCENCE_EXTENSION_LIMIT','Complete extension metadata exceeds its byte budget.')
  row=self.store.db.execute('SELECT * FROM coalescence_evidence_extensions WHERE scope_id=? AND id=?',(scope,key)).fetchone()
  if row['workspace_id']!=principal['workspace_id']:fail('NOT_FOUND','Pending evidence extension is unavailable.')
  try:
   request=strict_json(row['request_json']);plan=strict_json(row['plan_json']);unsealed=dict(plan);sealed=unsealed.pop('plan_digest')
   if type(request) is not dict or set(request)!={'body','source_id','source_revision','reason'} or request['source_id']!=row['source_id'] or request['source_revision']!=row['source_revision'] or request['reason']!=row['reason'] or sealed!=digest(unsealed):raise ValueError()
   expected_fields=dict(scope_id=scope,adoption_id=row['adoption_id'],canonical_id=row['assertion_id'],canonical_revision=row['assertion_revision'],source_id=row['source_id'],source_revision=row['source_revision'],body_digest=row['body_digest'])
   if any(plan[k]!=v for k,v in expected_fields.items()) or plan['schema']!='seraph.coalescence-ingestion-plan/1' or plan['evidence_mode']!='new_support_requires_extension' or plan['executable'] is not False or plan['evidence_appended'] is not False or extension_id(scope,plan)!=key:raise ValueError()
   fingerprint,value=CoalescenceCandidateInspection(self.store)._operation(row['workspace_id'],row['principal_id'],row['operation_id'])
   if fingerprint!=digest(dict(kind=KIND,scope_id=scope,payload=request)) or value!=receipt(row,request,plan):raise ValueError()
  except (ValueError,TypeError,KeyError,RecursionError,UnicodeError):fail('COALESCENCE_EXTENSION_UNPROVEN','Pending extension differs from its complete native receipt.')
  return value
 def record(self,session,scope_id,*,body,source_id,source_revision,reason,operation_id):
  source,version=CoalescenceIngestionPlan(self.store)._inputs(source_id,source_revision);reason=text(reason,'reason',2000)
  if credential_like(reason):fail('CREDENTIAL_CONTENT','Do not retain credentials in extension reasons.')
  payload=dict(body=body,source_id=source,source_revision=version,reason=reason)
  if len(encode(payload).encode())>MAX_BYTES:fail('COALESCENCE_EXTENSION_LIMIT','Complete extension request exceeds its byte budget.')
  with self.store.transaction():
   principal=self.store._authorize(session,scope_id,'write',_fresh=True);self.store._authorize(session,scope_id,'read',_fresh=True);verify_schema(self.store)
   if not receipt_ledger_intact(self.store):fail('COALESCENCE_EXTENSION_UNPROVEN','Immutable extension receipts are required before replay.')
   created=[False]
   def action():
    if blocked(self.store,scope_id,source,version):fail('SOURCE_USE_BLOCKED','Stopped source cannot produce another pending extension.')
    visibility=source_state(self.store,scope_id,source,version)
    if visibility['stopped']:fail('SOURCE_USE_BLOCKED','Stopped source ancestry cannot produce another pending extension.')
    if not visibility['usable']:fail('SOURCE_REVIEW_REQUIRED','Stale, disputed or invalid source ancestry requires source review first.')
    if source_held(self.store,scope_id,source):fail('SOURCE_REVIEW_REQUIRED','Quarantined source requires its original review path before canonical association.')
    guard=CoalescenceIngestionPlan(self.store).capture(session,scope_id,body=body,source_id=source,source_revision=version);plan=guard.check(self.store,session,scope_id)
    if plan['evidence_mode']=='existing_support':fail('COALESCENCE_EXTENSION_NOT_REQUIRED','This exact source version already supports the canonical revision.')
    key=extension_id(scope_id,plan)
    existing=self.store.db.execute('SELECT id FROM coalescence_evidence_extensions WHERE scope_id=? AND assertion_id=? AND assertion_revision=? AND source_id=? AND source_revision=?',(scope_id,plan['canonical_id'],plan['canonical_revision'],source,version)).fetchone()
    if existing:return self._native(session,scope_id,existing[0])
    row=dict(id=key,scope_id=scope_id,adoption_id=plan['adoption_id'],assertion_id=plan['canonical_id'],assertion_revision=plan['canonical_revision'],source_id=source,source_revision=version,body_digest=plan['body_digest'],request_json=encode(payload),plan_json=encode(plan),workspace_id=principal['workspace_id'],principal_id=session.principal_id,operation_id=operation_id,reason=reason,created_at=float(self.store.clock()))
    value=receipt(row,payload,plan)
    if len(encode(value).encode())>MAX_BYTES:fail('COALESCENCE_EXTENSION_LIMIT','Complete extension receipt exceeds its byte budget.')
    # No writes precede this final volatile-context check.
    guard.check(self.store,session,scope_id)
    self.store.db.execute('INSERT INTO coalescence_evidence_extensions VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)',tuple(row.values()))
    created[0]=True
    self.store._event(scope_id,'coalescence_extension',key,1,'assertion.coalescence_evidence_pending',operation_id)
    return value
   value=self.store._command(session,scope_id,'write',operation_id,KIND,payload,action)
   self._native(session,scope_id,value['extension_id'])
   if created[0]:
    from .coalescence_extension_tasks import ExtensionAssessmentTasks
    try:ExtensionAssessmentTasks(self.store).enqueue(session,scope_id,extension_id=value['extension_id'])
    except PlatformError as error:
     if error.code not in ('EXTENSION_ASSESSMENT_PRIVATE_INPUT','EXTENSION_ASSESSMENT_INPUT_LIMIT'):raise
   return value
 def get(self,session,scope_id,*,extension_id):
  key=text(extension_id,'extension_id')
  if key!=extension_id:fail('INPUT_INVALID','Use the exact pending extension ID.')
  with self.store.transaction(read_only=True):
   if not self.store.db.execute('PRAGMA query_only').fetchone()[0]:fail('COALESCENCE_EXTENSION_CONTEXT','Use an independent read-only extension inspection.')
   value=self._native(session,scope_id,key)
   head=self.store.db.execute('SELECT current_revision FROM sources WHERE scope_id=? AND id=?',(scope_id,value['source_id'])).fetchone()
   unproven=False
   try:
    visibility=source_state(self.store,scope_id,value['source_id'],value['source_revision']);suppressed=visibility['stopped'] or assertion_blocked(self.store,scope_id,value['assertion_id'],value['assertion_revision'])
   except (PlatformError,ValueError,TypeError,RecursionError):
    visibility=dict(stopped=False,usable=False);suppressed=True;unproven=True
   if suppressed:
    placeholder='[来源暂不可用]' if unproven else '[来源已停止使用]';original=value['original_request'];value={**value,'original_request':{**original,'body':dict(kind=original['body'].get('kind','fact'),text=placeholder),'reason':placeholder}}
   return dict(extension=value,source_current=head is not None and head[0]==value['source_revision'],source_lineage_usable=visibility['usable'],routing_inputs_rechecked=False,content_suppressed=bool(suppressed),accepted_support=False,read_only=True)

 def list(self,session,scope_id,*,limit=50,after_id=None):
  if type(limit) is not int or not 1<=limit<=100:fail('INPUT_INVALID','Use a pending-extension page size of 1..100.')
  after='' if after_id is None else text(after_id,'after_id')
  if after_id is not None and after!=after_id:fail('INPUT_INVALID','Use the exact extension cursor.')
  with self.store.transaction(read_only=True):
   if not self.store.db.execute('PRAGMA query_only').fetchone()[0]:fail('COALESCENCE_EXTENSION_CONTEXT','Use an independent read-only extension list.')
   self.store._authorize(session,scope_id,'read',_fresh=True);verify_schema(self.store)
   rows=self.store.db.execute("""SELECT e.id,length(CAST(e.request_json AS BLOB))+length(CAST(e.plan_json AS BLOB))+coalesce(length(CAST(o.result_json AS BLOB)),0) AS bytes,o.operation_id AS native_operation FROM coalescence_evidence_extensions e LEFT JOIN operations o ON o.workspace_id=e.workspace_id AND o.principal_id=e.principal_id AND o.operation_id=e.operation_id WHERE e.scope_id=? AND e.id>? ORDER BY e.id LIMIT ?""",(scope_id,after,limit+1)).fetchall();page=rows[:limit]
   if sum(row['bytes'] for row in page)>8*1024*1024:fail('COALESCENCE_EXTENSION_LIMIT','Complete extension page exceeds its byte budget; use a smaller page.')
   if any(row['native_operation'] is None for row in page):fail('COALESCENCE_EXTENSION_UNPROVEN','A listed extension lacks its native receipt.')
   items=[]
   for row in page:
    value=self._native(session,scope_id,row['id']);head=self.store.db.execute('SELECT current_revision FROM sources WHERE scope_id=? AND id=?',(scope_id,value['source_id'])).fetchone()
    items.append({**{k:value[k] for k in ('extension_id','assertion_id','assertion_revision','source_id','source_revision','state')},'source_current':head is not None and head[0]==value['source_revision'],'accepted_support':False})
   return dict(items=items,has_more=len(rows)>limit,next_after=page[-1]['id'] if len(rows)>limit else None,read_only=True)
