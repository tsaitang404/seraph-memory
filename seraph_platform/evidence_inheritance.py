"""Private, atomic identity-evidence registration. Runtime evidence reads validate registered inheritance.

Only endpoint spelling may change; an identical canonical projection may retain
support without creating independence. Original contributions keep their owners;
registration proves lineage, never independent support or entity identity.
"""
import json
from contextlib import contextmanager
from .core import fail,text,revision,digest
from .privacy import credential_like

PLAN='seraph.evidence-identity-plan/1'
RECEIPT='seraph.evidence-identity-registration/1'
MAX_ROOTS=1000
MAX_ROWS=10000


class _Reader:
 def __init__(self,store,scope,excluded=()):self.store=store;self.scope=scope;self.used=0;self.bytes=0;self.memo={};self.receipts={};self.excluded=frozenset(excluded)
 def charge(self,n):
  self.used+=n
  if self.used>MAX_ROWS:fail('EVIDENCE_INHERITANCE_LIMIT','Complete inheritance inventory exceeds its row budget.')
 def document(self,raw):
  if not isinstance(raw,str):fail('EVIDENCE_INHERITANCE_INTEGRITY','Native metadata is missing.')
  self.bytes+=len(raw.encode())
  if self.bytes>8*1024*1024 or len(raw.encode())>1_000_000:fail('EVIDENCE_INHERITANCE_LIMIT','Native metadata exceeds the complete byte budget.')
  try:return json.loads(raw)
  except (ValueError,TypeError):fail('EVIDENCE_INHERITANCE_INTEGRITY','Native metadata is invalid.')
 def row(self,key):
  self.charge(1)
  cache=getattr(self,'_validation_rows',None)
  row=cache.get(key) if cache is not None else None
  if row is None:
   row=self.store.db.execute('SELECT * FROM evidence_contributions WHERE id=? AND scope_id=?',(key,self.scope)).fetchone()
  if row is None:fail('NOT_FOUND','Contribution is unavailable in this scope.')
  if cache is not None:cache[key]=row
  return row
 def body(self,assertion,version):
  self.charge(1)
  cache=getattr(self,'_validation_bodies',None);key=(assertion,version)
  row=cache.get(key) if cache is not None else None
  if row is None:
   row=self.store.db.execute('SELECT body_json FROM assertion_revisions WHERE assertion_id=? AND revision=? AND scope_id=?',(assertion,version,self.scope)).fetchone()
  if row is None:fail('EVIDENCE_INHERITANCE_INTEGRITY','Parent knowledge version is missing.')
  if cache is not None:cache[key]=row
  body=self.document(row[0])
  if not isinstance(body,dict):fail('EVIDENCE_INHERITANCE_INTEGRITY','Knowledge body is invalid.')
  return body
 def state(self,key):
  # Reuse immutable raw rows only inside one complete recursive validation.
  # Keep every logical charge/document parse, so hits cannot bypass budgets.
  # Nothing survives this call into a later callback, write or savepoint undo.
  outer=getattr(self,'_validation_rows',None) is None
  if outer:self._validation_rows={};self._validation_bodies={}
  try:return self._state(key)
  finally:
   if outer:self._validation_rows=None;self._validation_bodies=None
 def _state(self,key):
  if key in self.memo:return self.memo[key]
  child=self.row(key);self.charge(2)
  header=self.store.db.execute('SELECT * FROM evidence_identity_derivations WHERE contribution_id=?',(key,)).fetchone()
  withdrawn=key in self.excluded or bool(self.store.db.execute('SELECT 1 FROM evidence_contribution_withdrawals WHERE contribution_id=?',(key,)).fetchone())
  from .evidence_coalescence import header as coalescence_header,state as coalescence_state
  self.charge(3);cross=coalescence_header(self,key)
  if cross is not None:
   if header is not None:fail('EVIDENCE_COALESCENCE_INTEGRITY','Evidence cannot have two derivation kinds.')
   result=coalescence_state(self,child,cross)
  elif header is None:
   result=dict(contribution_id=key,roots=[key],active_roots=[] if withdrawn else [key],attribution_known=child['origin_kind']!='legacy_unknown',derived=False,original_assertion_revisions=[child['assertion_revision']])
  else:
   self.charge(1)
   seal=self.store.db.execute('SELECT * FROM evidence_identity_seals WHERE contribution_id=?',(key,)).fetchone()
   if seal is None:fail('EVIDENCE_INHERITANCE_INCOMPLETE','Derived evidence has no complete seal.')
   if (header['scope_id']!=self.scope or seal['scope_id']!=self.scope or header['principal_id']!=child['principal_id']
       or seal['principal_id']!=header['principal_id'] or seal['operation_id']!=header['operation_id']
       or child['assertion_revision']!=header['from_revision']+1):fail('EVIDENCE_INHERITANCE_INTEGRITY','Derived evidence context differs.')
   roots=self.store.db.execute('SELECT root_id,scope_id FROM evidence_identity_roots WHERE contribution_id=? ORDER BY root_id LIMIT ?',
    (key,min(MAX_ROOTS+1,MAX_ROWS-self.used+1))).fetchall();self.charge(len(roots))
   if not roots or len(roots)>MAX_ROOTS or len(roots)!=seal['root_count'] or digest([r['root_id'] for r in roots])!=seal['roots_digest']:
    fail('EVIDENCE_INHERITANCE_INTEGRITY','Derived evidence root inventory or digest differs.')
   active=[];known=True;versions=set()
   for link in roots:
    if link['scope_id']!=self.scope:fail('EVIDENCE_INHERITANCE_INTEGRITY','Root scope differs.')
    parent=self.row(link['root_id']);self.charge(2)
    if (parent['assertion_id']!=child['assertion_id'] or parent['assertion_revision']>header['from_revision']
        or parent['source_id']!=child['source_id'] or parent['source_revision']!=child['source_revision']
        or parent['sequence']>=child['sequence'] or self.store.db.execute('SELECT 1 FROM evidence_identity_derivations WHERE contribution_id=?',(parent['id'],)).fetchone() or coalescence_header(self,parent['id']) is not None):
     fail('EVIDENCE_INHERITANCE_INTEGRITY','An inheritance root is not original matching evidence.')
    versions.add(parent['assertion_revision'])
    known=known and parent['origin_kind']!='legacy_unknown'
    if parent['id'] not in self.excluded and not self.store.db.execute('SELECT 1 FROM evidence_contribution_withdrawals WHERE contribution_id=?',(parent['id'],)).fetchone():active.append(parent['id'])
   self.charge(1)
   receipt_key=(child['workspace_id'],header['principal_id'],header['operation_id'])
   if receipt_key not in self.receipts:
    receipt=self.store.db.execute('SELECT input_digest,result_json FROM operations WHERE workspace_id=? AND principal_id=? AND operation_id=?',receipt_key).fetchone()
    self.receipts[receipt_key]=None if receipt is None else (receipt['input_digest'],self.document(receipt['result_json']))
   receipt=self.receipts[receipt_key]
   try:
    value=receipt[1] if receipt else None
    request=value['request'];entries=request['registrations']
    if not isinstance(entries,list) or not 1<=len(entries)<=MAX_ROOTS:raise ValueError()
    matches=[r for r in entries if r['contribution_id']==key]
    valid=(value['schema']==RECEIPT and value['scope_id']==self.scope and len(matches)==1
     and receipt[0]==digest(dict(kind='evidence.identity_inherit',scope_id=self.scope,payload=request))
     and request['reason']==header['reason'] and matches[0]['from_revision']==header['from_revision']
     and matches[0]['to_revision']==child['assertion_revision'] and matches[0]['root_count']==len(roots)
     and matches[0]['roots_digest']==seal['roots_digest'] and matches[0]['attribution_known']==known
     and matches[0]['child_body_digest']==digest(self.body(child['assertion_id'],child['assertion_revision']))
     and matches[0]['parent_body_digest']==digest(self.body(child['assertion_id'],header['from_revision'])))
   except (KeyError,TypeError,ValueError):valid=False
   if not valid:fail('EVIDENCE_INHERITANCE_UNPROVEN','A native inheritance receipt is required.')
   result=dict(contribution_id=key,roots=[r['root_id'] for r in roots],active_roots=[] if withdrawn else active,attribution_known=known,derived=True,original_assertion_revisions=sorted(versions))
  self.memo[key]=result;return result


class EvidenceInheritance:
 def __init__(self,store):self.store=store
 def _authority(self,session,scope,write=False):
  principal=self.store._admin(session);self.store._authorize(session,scope,'read')
  if write:
   self.store._authorize(session,scope,'write');self.store._authorize(session,scope,'accept')
  return principal
 def _plan(self,scope,assertion,version):
  reader=_Reader(self.store,scope);body=reader.body(assertion,version)
  rows=self.store.db.execute('''SELECT id,source_id,source_revision FROM evidence_contributions
   WHERE scope_id=? AND assertion_id=? AND assertion_revision=? ORDER BY source_id,source_revision,id LIMIT ?''',(scope,assertion,version,MAX_ROOTS+1)).fetchall()
  if len(rows)>MAX_ROOTS:fail('EVIDENCE_INHERITANCE_LIMIT','Parent contributions exceed the complete inventory budget.')
  physical=[tuple(r) for r in self.store.db.execute('SELECT source_id,source_revision FROM assertion_evidence WHERE scope_id=? AND assertion_id=? AND assertion_revision=? ORDER BY source_id,source_revision LIMIT ?',(scope,assertion,version,MAX_ROOTS+1))]
  if len(physical)>MAX_ROOTS:fail('EVIDENCE_INHERITANCE_LIMIT','Physical edges exceed the complete inventory budget.')
  reader.charge(len(physical));cohorts={(r['source_id'],r['source_revision']) for r in rows}
  groups={edge:dict(source_id=edge[0],source_revision=edge[1],roots=set(),parents=[],attribution_known=True) for edge in physical}
  for row in rows:
   state=reader.state(row['id']);edge=(row['source_id'],row['source_revision'])
   if edge not in groups:fail('EVIDENCE_INHERITANCE_INTEGRITY','Contribution lacks its retained physical edge.')
   if state.get('derivation_kind')=='coalescence':fail('EVIDENCE_COALESCENCE_REVIEW_REQUIRED','Cross-assertion support requires its native composition protocol.')
   if state['active_roots']:
    group=groups[edge];group['roots'].update(state['active_roots']);group['parents'].append(row['id']);group['attribution_known'] &= state['attribution_known']
  edges=[];blockers=[]
  for group in groups.values():
   if (group['source_id'],group['source_revision']) not in cohorts:
    blockers.append('EVIDENCE_ATTRIBUTION_MISSING');continue
   if not group['roots']:continue
   group['roots']=sorted(group['roots']);group['roots_digest']=digest(group['roots']);edges.append(group)
  if not edges:blockers.append('NO_ACTIVE_ORIGINAL_SUPPORT')
  plan=dict(schema=PLAN,scope_id=scope,assertion_id=assertion,from_revision=version,parent_body_digest=digest(body),edges=edges,
   blockers=sorted(set(blockers)),source_eligibility_checked=False,identity_verified=False,independent_support_created=False)
  return {**plan,'plan_digest':digest(plan)}
 def plan(self,session,scope_id,*,assertion_id,from_revision):
  assertion_id=text(assertion_id,'assertion_id');revision(from_revision)
  with self.store.transaction(read_only=True):
   self._authority(session,scope_id);return self._plan(scope_id,assertion_id,from_revision)
 def inspect(self,session,scope_id,*,contribution_id):
  contribution_id=text(contribution_id,'contribution_id')
  with self.store.transaction(read_only=True):
   self._authority(session,scope_id);state=_Reader(self.store,scope_id).state(contribution_id)
   return {**state,'active_under_inheritance_rules':bool(state['active_roots']),'metadata_only':True,'runtime_reads_activated':True}
 def _withdrawal_impact(self,scope,contribution_id):
  """Complete bounded counterfactual, inside the caller's authorized snapshot.

  Independent reassertions remain independent. This is not source eligibility,
  withdrawal authority, runtime activation or a grant to pause every version.
  """
  if not self.store.db.in_transaction or self.store._transaction_token is None:
   fail('EVIDENCE_INHERITANCE_CONTEXT','Impact requires a managed snapshot.')
  before=_Reader(self.store,scope);after=_Reader(self.store,scope,(contribution_id,))
  root=before.row(contribution_id)
  candidates=self.store.db.execute('''SELECT c.id,c.assertion_id,c.assertion_revision,c.source_id,c.source_revision
   FROM evidence_contributions c
   WHERE c.scope_id=? AND c.source_id=? AND c.source_revision=? AND c.sequence>?
   AND ((c.assertion_id=? AND c.assertion_revision>? AND EXISTS(SELECT 1 FROM evidence_identity_derivations h WHERE h.contribution_id=c.id AND h.scope_id=c.scope_id))
    OR EXISTS(SELECT 1 FROM evidence_coalescence_derivations h WHERE h.contribution_id=c.id AND h.scope_id=c.scope_id))
   ORDER BY c.assertion_id,c.assertion_revision,c.id LIMIT ?''',(scope,root['source_id'],root['source_revision'],root['sequence'],root['assertion_id'],root['assertion_revision'],MAX_ROOTS+1)).fetchall()
  if len(candidates)>MAX_ROOTS:fail('EVIDENCE_INHERITANCE_LIMIT','Potential descendants exceed the complete impact budget.')
  before.charge(len(candidates));after.charge(len(candidates));descendants=[];cross_children=set()
  targets={(root['assertion_id'],root['assertion_revision'],root['source_id'],root['source_revision'])}
  for child in candidates:
   # A missing root link must not hide an unsealed/unproven descendant. First
   # validate all potentially matching headers, then select exact root ancestry.
   state=before.state(child['id']);after.state(child['id'])
   if contribution_id not in state['roots']:continue
   descendants.append(child)
   if state.get('derivation_kind')=='coalescence':cross_children.add(child['id'])
   targets.add(tuple(child[k] for k in ('assertion_id','assertion_revision','source_id','source_revision')))
  edges=[]
  for target in sorted(targets):
   rows=self.store.db.execute('''SELECT id FROM evidence_contributions WHERE scope_id=? AND assertion_id=?
    AND assertion_revision=? AND source_id=? AND source_revision=? ORDER BY id LIMIT ?''',(scope,*target,MAX_ROOTS+1)).fetchall()
   if len(rows)>MAX_ROOTS:fail('EVIDENCE_INHERITANCE_LIMIT','Edge cohort exceeds the complete impact budget.')
   before.charge(len(rows));after.charge(len(rows));old=set();new=set();known=True
   for row in rows:
    b=before.state(row['id']);a=after.state(row['id']);old.update(b['active_roots']);new.update(a['active_roots'])
    if a['active_roots']:known=known and a['attribution_known']
   edges.append(dict(assertion_id=target[0],assertion_revision=target[1],source_id=target[2],source_revision=target[3],
    active_original_roots_before=len(old),active_original_roots_after=len(new),edge_active_before=bool(old),edge_active_after=bool(new),
    remaining_attribution_known=known if new else None))
  value=dict(schema='seraph.evidence-inheritance-impact/1',scope_id=scope,contribution_id=contribution_id,
   derived_contributions=len(descendants),edges=edges,scan_complete=True,source_eligibility_checked=False,
   runtime_reads_activated=True,read_only=True,physical_edges_deleted=0)
  cross=len(cross_children)
  if cross:value['cross_assertion_descendants']=cross
  return {**value,'impact_digest':digest(value)}
 def withdrawal_impact(self,session,scope_id,*,contribution_id):
  contribution_id=text(contribution_id,'contribution_id')
  with self.store.transaction(read_only=True):
   self._authority(session,scope_id);return self._withdrawal_impact(scope_id,contribution_id)
 @contextmanager
 def capture(self,session,scope_id,*,operation_id,reason):
  if not self.store.db.in_transaction or self.store._transaction_token is None or self.store.db.execute('PRAGMA query_only').fetchone()[0]:
   fail('EVIDENCE_INHERITANCE_CONTEXT','Capture requires an enclosing managed writable transaction.')
  principal=self._authority(session,scope_id,True);operation_id=text(operation_id,'operation_id');reason=text(reason,'reason',2000)
  if credential_like(reason):fail('CREDENTIAL_CONTENT','Do not retain credentials in inheritance reasons.')
  with self.store.transaction():
   frame=_Capture(self,session,scope_id,principal,operation_id,reason)
   try:yield frame;frame.finish()
   finally:frame.active=False


class _Capture:
 def __init__(self,api,session,scope,principal,operation,reason):
  self.api=api;self.store=api.store;self.session=session;self.scope=scope;self.principal=principal;self.operation=operation;self.reason=reason
  self.token=self.store._transaction_token;self.active=True;self.registered={};self.parents={};self.result=None
  self.watermark=self.store.db.execute('SELECT coalesce(max(sequence),0) FROM evidence_contributions').fetchone()[0]
  self.check()
 def check(self):
  if not self.active or not self.store.db.in_transaction or self.store._transaction_token is not self.token:fail('EVIDENCE_INHERITANCE_CONTEXT','Inheritance capture is no longer current.')
  self.api._authority(self.session,self.scope,True)
  if self.store.db.execute('SELECT 1 FROM operations WHERE workspace_id=? AND principal_id=? AND operation_id=?',(self.principal['workspace_id'],self.session.principal_id,self.operation)).fetchone():
   fail('EVIDENCE_INHERITANCE_REUSED','Use a new native registration operation within this transaction.')
 def register(self,plan,*,contribution_id):
  self.check();contribution_id=text(contribution_id,'contribution_id')
  if not isinstance(plan,dict) or plan.get('schema')!=PLAN or plan.get('scope_id')!=self.scope:fail('INPUT_INVALID','Use an original plan for this scope.')
  original=dict(plan);supplied=original.pop('plan_digest',None)
  if digest(original)!=supplied:fail('REVISION_CONFLICT','The original complete parent plan was changed.')
  key=(text(plan.get('assertion_id'),'assertion_id'),revision(plan.get('from_revision')))
  fresh=self.api._plan(self.scope,*key)
  if fresh['plan_digest']!=plan.get('plan_digest'):fail('REVISION_CONFLICT','Parent evidence changed; review a fresh complete plan.')
  if fresh['blockers']:fail('EVIDENCE_INHERITANCE_INCOMPLETE','Original evidence attribution is incomplete or inactive.')
  reader=_Reader(self.store,self.scope);child=reader.row(contribution_id)
  if child['sequence']<=self.watermark or child['principal_id']!=self.session.principal_id or child['assertion_id']!=key[0] or child['assertion_revision']!=key[1]+1:
   fail('EVIDENCE_INHERITANCE_CONTEXT','Only newly executed adjacent candidate contributions may be inherited.')
  head=self.store.db.execute('SELECT current_revision FROM assertions WHERE id=? AND scope_id=?',(key[0],self.scope)).fetchone()
  if head is None or head[0]!=child['assertion_revision']:fail('REVISION_CONFLICT','The new candidate is no longer current.')
  if contribution_id in self.registered:fail('EVIDENCE_INHERITANCE_REUSED','This contribution is already registered.')
  receipt=self.store.db.execute('SELECT result_json FROM operations WHERE workspace_id=? AND principal_id=? AND operation_id=?',(child['workspace_id'],child['principal_id'],child['operation_id'])).fetchone()
  try:leaf=json.loads(receipt[0]) if receipt else None
  except (ValueError,TypeError):leaf=None
  if not isinstance(leaf,dict) or leaf.get('assertion_id')!=key[0] or leaf.get('revision')!=child['assertion_revision']:
   fail('EVIDENCE_INHERITANCE_UNPROVEN','A newly executed native candidate receipt is required.')
  parent_body=reader.body(key[0],key[1]);child_body=reader.body(key[0],child['assertion_revision'])
  strip=lambda b:{k:v for k,v in b.items() if k not in ('subject_id','object_entity_id')}
  if digest(strip(parent_body))!=digest(strip(child_body)):
   fail('EVIDENCE_INHERITANCE_NOT_IDENTITY_ONLY','Inheritance may change only an existing entity endpoint spelling.')
  match=[e for e in fresh['edges'] if (e['source_id'],e['source_revision'])==(child['source_id'],child['source_revision'])]
  if len(match)!=1:fail('EVIDENCE_INHERITANCE_EDGE_MISMATCH','The new contribution must retain an active original source revision.')
  edge=match[0]
  self.store.db.execute('INSERT INTO evidence_identity_derivations VALUES (?,?,?,?,?,?,?)',(contribution_id,self.scope,key[1],self.session.principal_id,self.operation,self.reason,self.store.clock()))
  self.store.db.executemany('INSERT INTO evidence_identity_roots VALUES (?,?,?)',[(contribution_id,self.scope,r) for r in edge['roots']])
  self.store.db.execute('INSERT INTO evidence_identity_seals VALUES (?,?,?,?,?,?,?)',(contribution_id,self.scope,len(edge['roots']),edge['roots_digest'],self.session.principal_id,self.operation,self.store.clock()))
  result=dict(contribution_id=contribution_id,from_revision=key[1],to_revision=child['assertion_revision'],parent_plan_digest=fresh['plan_digest'],
   parent_body_digest=digest(parent_body),child_body_digest=digest(child_body),root_count=len(edge['roots']),roots_digest=edge['roots_digest'],attribution_known=edge['attribution_known'])
  self.registered[contribution_id]=result;self.parents[key]=fresh['plan_digest'];return dict(result)
 def finish(self):
  self.check()
  if not self.registered:fail('EVIDENCE_INHERITANCE_INCOMPLETE','An inheritance capture must register at least one new contribution.')
  created=self.store.db.execute('SELECT id FROM evidence_contributions WHERE sequence>? ORDER BY sequence LIMIT ?',(self.watermark,MAX_ROOTS+1)).fetchall()
  if len(created)>MAX_ROOTS:fail('EVIDENCE_INHERITANCE_LIMIT','Captured contributions exceed the complete transaction budget.')
  if {r[0] for r in created}!=set(self.registered):fail('EVIDENCE_INHERITANCE_INCOMPLETE','Every captured new contribution must be registered atomically.')
  for key,expected in self.parents.items():
   if self.api._plan(self.scope,*key)['plan_digest']!=expected:fail('REVISION_CONFLICT','Parent evidence changed inside the capture.')
  request=dict(reason=self.reason,registrations=[self.registered[k] for k in sorted(self.registered)])
  result=dict(schema=RECEIPT,scope_id=self.scope,request=request,metadata_only=True,independent_support_created=False,entity_identity_verified=False,knowledge_accepted=False)
  self.result=self.store._command(self.session,self.scope,'accept',self.operation,'evidence.identity_inherit',request,lambda:result)
