"""Exact immutable native appended-source inventory; never a broad allowlist."""
import hashlib
from .core import digest,encode,fail
from .models import strict_json
from .coalescence_extension_decisions import ExtensionDecisions,_issuer_current
from .coalescence_extension_target import ExtensionEvidenceTarget
from .coalescence_evidence_extensions import source_state
from .split_preparation_checkpoint import receipt_ledger_intact

SCHEMA='seraph.coalescence-extension-registration/1'
KIND='assertion.coalescence_extension_register'
MAX_APPLICATIONS=100

LOOKUP_SQL="""SELECT o.principal_id,o.operation_id,length(CAST(o.result_json AS BLOB)) AS bytes
 FROM outbox e INDEXED BY coalescence_extension_application_events
 CROSS JOIN operations o INDEXED BY coalescence_extension_application_receipts
 ON o.operation_id=e.operation_id AND o.workspace_id=?
 WHERE e.scope_id=? AND e.aggregate_type='coalescence_extension_application'
 AND e.aggregate_id=? AND e.aggregate_revision=?
 AND e.event_type='assertion.coalescence_extension_registered'
 AND CASE WHEN json_valid(o.result_json) THEN json_extract(o.result_json,'$.schema') END='seraph.coalescence-extension-registration/1'
 ORDER BY e.sequence,o.principal_id LIMIT ?"""


def operation(workspace,principal,scope,outer,slot):return 'cea:'+digest([workspace,principal,scope,outer,slot])


class ExtensionInventory:
 def __init__(self,store):self.store=store
 def load(self,session,scope,assertion,version):
  principal=self.store._authorize(session,scope,'read',_fresh=True)
  if not receipt_ledger_intact(self.store):fail('EXTENSION_APPLICATION_UNPROVEN','Native immutable application receipts are required.')
  from .coalescence_extension_lookup import verify_schema
  verify_schema(self.store)
  rows=self.store.db.execute(LOOKUP_SQL,(principal['workspace_id'],scope,assertion,version,MAX_APPLICATIONS+1)).fetchall()
  if len(rows)>MAX_APPLICATIONS or sum(r['bytes'] for r in rows)>8*1024*1024:fail('EXTENSION_APPLICATION_LIMIT','Complete native append history exceeds its budget.')
  values=[];edges=set();contributions=set();used=sum(r['bytes'] for r in rows)
  for stub in rows:
   args=(principal['workspace_id'],stub['principal_id'],stub['operation_id'])
   row=self.store.db.execute('SELECT input_digest,result_json FROM operations WHERE workspace_id=? AND principal_id=? AND operation_id=?',args).fetchone()
   try:
    value=strict_json(row['result_json']);request=value['request'];issuer=request['approval_principal_id'];approved=ExtensionDecisions(self.store)._native(session,scope,issuer,request['approval_operation_id']);prepared=approved['preparation'];binding=prepared['binding'];outer=request['apply_operation_id']
    approval_size=self.store.db.execute('SELECT length(CAST(result_json AS BLOB)) FROM operations WHERE workspace_id=? AND principal_id=? AND operation_id=?',(principal['workspace_id'],issuer,request['approval_operation_id'])).fetchone()
    used+=approval_size[0]
    if used>8*1024*1024:fail('EXTENSION_APPLICATION_LIMIT','Complete approval inventory exceeds its byte budget.')
    expected_request=dict(apply_operation_id=outer,approval_principal_id=issuer,approval_operation_id=approved['operation_id'],approval_digest=digest(approved),preparation_digest=prepared['preparation_digest'])
    attach=operation(args[0],args[1],scope,outer,'attach');cid='ec:'+digest(dict(workspace=args[0],principal=args[1],operation=attach))
    expected=dict(schema=SCHEMA,scope_id=scope,assertion_id=assertion,assertion_revision=version,adoption_id=prepared['adoption_id'],source_id=binding['source_id'],source_revision=binding['source_revision'],contribution_id=cid,attachment_operation_id=attach,request=expected_request,evidence_appended=True,independent_support_created=False)
    if value!=expected or row['input_digest']!=digest(dict(kind=KIND,scope_id=scope,payload=expected_request)) or args[2]!=operation(args[0],args[1],scope,outer,'register') or (binding['assertion_id'],binding['assertion_revision'])!=(assertion,version):raise ValueError()
    if not _issuer_current(self.store,scope,issuer):fail('EXTENSION_APPROVAL_INACTIVE','An appended source approval no longer has current issuer authority.')
    edge=(binding['source_id'],binding['source_revision'])
    if edge in edges or cid in contributions:raise ValueError()
    sizes=self.store.db.execute('SELECT length(CAST(result_json AS BLOB)) FROM operations WHERE workspace_id=? AND principal_id=? AND operation_id=?',(args[0],args[1],attach)).fetchone()
    if sizes is None or sizes[0]>262144:raise ValueError()
    used+=sizes[0]
    if used>8*1024*1024:fail('EXTENSION_APPLICATION_LIMIT','Complete attachment inventory exceeds its byte budget.')
    create=self.store.db.execute('SELECT input_digest,result_json FROM operations WHERE workspace_id=? AND principal_id=? AND operation_id=?',(args[0],args[1],attach)).fetchone();body=self.store.db.execute('SELECT body_json FROM assertion_revisions WHERE scope_id=? AND assertion_id=? AND revision=?',(scope,assertion,version)).fetchone()
    if body is None:raise ValueError()
    target=ExtensionEvidenceTarget(None,approved).binding();payload=dict(body=strict_json(body[0]),source_id=edge[0],source_revision=edge[1],coalescence_extension=target)
    if create['input_digest']!=digest(dict(kind='assertion.create',scope_id=scope,payload=payload)) or strict_json(create['result_json'])!=dict(assertion_id=assertion,revision=version):raise ValueError()
    contribution=self.store.db.execute('SELECT * FROM evidence_contributions WHERE scope_id=? AND id=?',(scope,cid)).fetchone()
    if contribution is None or (contribution['workspace_id'],contribution['principal_id'],contribution['operation_id'],contribution['assertion_id'],contribution['assertion_revision'],contribution['source_id'],contribution['source_revision'],contribution['origin_kind'],contribution['edge_added'])!=(args[0],args[1],attach,assertion,version,*edge,'assertion.create',1):raise ValueError()
    if self.store.db.execute('SELECT 1 FROM evidence_contribution_withdrawals WHERE contribution_id=?',(cid,)).fetchone() or self.store.db.execute('SELECT 1 FROM evidence_identity_derivations WHERE contribution_id=? UNION ALL SELECT 1 FROM evidence_coalescence_derivations WHERE contribution_id=?',(cid,cid)).fetchone():raise ValueError()
    from .coalescence_extension_provenance import snapshot
    lineage,provenance_digest=snapshot(self.store,scope,*edge)
    if provenance_digest!=prepared['source_provenance_digest']:raise ValueError()
    if dict(roots=sorted(lineage['roots']),families=sorted(lineage['families']),derived=lineage['derived'])!=prepared['declared_provenance']:raise ValueError()
    source=self.store.db.execute('SELECT length(CAST(content AS BLOB)),content_hash FROM source_revisions WHERE scope_id=? AND source_id=? AND revision=?',(scope,*edge)).fetchone()
    if source is None or source[0]>16384 or source[1]!=binding['source_content_digest']:raise ValueError()
    content=self.store.db.execute('SELECT content FROM source_revisions WHERE scope_id=? AND source_id=? AND revision=?',(scope,*edge)).fetchone()[0]
    if hashlib.sha256(content.encode()).hexdigest()!=binding['source_content_digest']:raise ValueError()
    if not self.store.db.execute('SELECT 1 FROM assertion_evidence WHERE scope_id=? AND assertion_id=? AND assertion_revision=? AND source_id=? AND source_revision=?',(scope,assertion,version,*edge)).fetchone() or not source_state(self.store,scope,*edge)['usable']:raise ValueError()
   except (ValueError,TypeError,KeyError,RecursionError,UnicodeError):fail('EXTENSION_APPLICATION_UNPROVEN','Append history differs from its exact native approval, attachment or contribution.')
   edges.add(edge);contributions.add(cid);values.append(value)
  return values
