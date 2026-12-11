"""Flattened cross-assertion ancestry reader, not a coalescence command.

Only a complete immutable native registration is evidence of retained lineage.
It proves neither independent support nor permission to merge or accept facts.
"""
import sqlite3,re
from contextlib import closing
from functools import lru_cache
from pathlib import Path
from .core import fail,digest,encode

TABLES=('evidence_coalescence_derivations','evidence_coalescence_roots','evidence_coalescence_seals')
PROTECT=('evidence_coalescence_protect_identity_derivations','evidence_coalescence_protect_identity_roots')
SCHEMA='seraph.evidence-coalescence-registration/1'
KIND='evidence.coalescence_register'
MAX_DEPTH=32


@lru_cache(maxsize=1)
def expected_objects():
 sql=Path(__file__).with_name('migration_v86.sql').read_text().split('-- Install runtime coalescence projection',1)[0]
 with closing(sqlite3.connect(':memory:')) as db:
  db.execute('CREATE TABLE evidence_identity_derivations(contribution_id TEXT)');db.execute('CREATE TABLE evidence_identity_roots(root_id TEXT)');db.executescript(sql)
  return dict(db.execute("SELECT name,sql FROM sqlite_master WHERE tbl_name IN ('evidence_coalescence_derivations','evidence_coalescence_roots','evidence_coalescence_seals') OR name IN ('evidence_coalescence_protect_identity_derivations','evidence_coalescence_protect_identity_roots')"))


def verify_schema(store,*,code='SCHEMA_VERSION'):
 actual=dict(store.db.execute("SELECT name,sql FROM sqlite_master WHERE tbl_name IN ('evidence_coalescence_derivations','evidence_coalescence_roots','evidence_coalescence_seals') OR name IN ('evidence_coalescence_protect_identity_derivations','evidence_coalescence_protect_identity_roots')"))
 if actual!=expected_objects():fail(code,'Cross-assertion evidence schema is missing or incompatible.')


def header(reader,key):
 # Historical migration snapshots before Core86 legitimately have no ledger.
 # Current views and Store startup pin Core86 definitions; this never repairs it.
 version=reader.store.db.execute("SELECT value FROM platform_meta WHERE key='schema_version'").fetchone()
 if version and int(version[0])<86 and not reader.store.db.execute("SELECT 1 FROM sqlite_master WHERE name='evidence_coalescence_derivations'").fetchone():return None
 return reader.store.db.execute('SELECT * FROM evidence_coalescence_derivations WHERE contribution_id=?',(key,)).fetchone()


def _invalid():fail('EVIDENCE_COALESCENCE_UNPROVEN','Complete exact native cross-assertion registration is required.')


def state(reader,child,record):
 store=reader.store;db=store.db;scope=reader.scope;stamp=db.execute('PRAGMA schema_version').fetchone()[0]
 if getattr(reader,'_coalescence_schema',None)!=stamp:verify_schema(store,code='EVIDENCE_COALESCENCE_INTEGRITY');reader._coalescence_schema=stamp
 cache=getattr(reader,'_coalescence_states',None)
 if cache is None:reader._coalescence_states={};cache=reader._coalescence_states
 opkey=(record['workspace_id'],record['principal_id'],record['operation_id'])
 if opkey in cache:return cache[opkey][child['id']]
 active=getattr(reader,'_coalescence_visiting',None)
 if active is None:reader._coalescence_visiting=set();active=reader._coalescence_visiting
 if opkey in active or len(active)>=MAX_DEPTH:fail('EVIDENCE_COALESCENCE_LIMIT','Complete cross-assertion ancestry exceeds its depth budget.')
 active.add(opkey)
 try:
  reader.charge(1)
  size=db.execute('SELECT length(CAST(result_json AS BLOB)) FROM operations WHERE workspace_id=? AND principal_id=? AND operation_id=?',opkey).fetchone()
  if size is None or size[0]>262144:_invalid()
  op=db.execute('SELECT input_digest,result_json FROM operations WHERE workspace_id=? AND principal_id=? AND operation_id=?',opkey).fetchone();value=reader.document(op['result_json'])
  if type(value) is not dict or set(value)!={'schema','scope_id','request','history_retained','knowledge_accepted','independent_support_created'} or value['schema']!=SCHEMA or value['scope_id']!=scope or value['history_retained'] is not True or value['knowledge_accepted'] is not False or value['independent_support_created'] is not False:_invalid()
  request=value['request'];fields={'scope_id','target_assertion_id','from_revision','to_revision','child_body_digest','members','preparation_digest','decision_digest','assessment_digest','registrations','reason'}
  if type(request) is not dict or set(request)!=fields or request['scope_id']!=scope or type(request['from_revision']) is not int or not 1<=request['from_revision']<2**63 or type(request['target_assertion_id']) is not str or type(request['to_revision']) is not int or not 1<=request['to_revision']<2**63 or request['to_revision']!=request['from_revision']+1 or request['reason']!=record['reason']:_invalid()
  if op['input_digest']!=digest(dict(kind=KIND,scope_id=scope,payload=request)):_invalid()
  for field in ('child_body_digest','preparation_digest','decision_digest','assessment_digest'):
   if type(request[field]) is not str or not re.fullmatch('[a-f0-9]{64}',request[field]):_invalid()
  members=request['members'];registrations=request['registrations']
  if type(members) is not list or not 2<=len(members)<=1000 or type(registrations) is not list or not 1<=len(registrations)<=1000:_invalid()
  bodies={};member_map={}
  for member in members:
   if type(member) is not dict or set(member)!={'assertion_id','assertion_revision','body_digest'} or type(member['assertion_id']) is not str or member['assertion_id'] in member_map or type(member['assertion_revision']) is not int or not 1<=member['assertion_revision']<2**63:_invalid()
   aid=member['assertion_id'];ver=member['assertion_revision'];body=reader.body(aid,ver)
   if digest(body)!=member['body_digest']:_invalid()
   member_map[aid]=ver;bodies[aid]=body
  target=request['target_assertion_id'];to=request['to_revision']
  if member_map.get(target)!=request['from_revision'] or digest(reader.body(target,to))!=request['child_body_digest']:_invalid()
  strip=lambda body:{k:v for k,v in body.items() if k not in ('subject_id','object_entity_id')}
  if strip(bodies[target])!=strip(reader.body(target,to)):_invalid()
  count=db.execute('SELECT count(*) FROM evidence_coalescence_derivations WHERE workspace_id=? AND principal_id=? AND operation_id=?',opkey).fetchone()[0]
  if count!=len(registrations):_invalid()
  result={};parent_members=set()
  for registration in registrations:
   required={'contribution_id','source_id','source_revision','parent_ids','root_ids','root_count','roots_digest','attribution_known'}
   if type(registration) is not dict or set(registration)!=required:_invalid()
   key=registration['contribution_id'];parents=registration['parent_ids'];roots=registration['root_ids']
   if type(key) is not str or key in result or type(parents) is not list or not 1<=len(parents)<=1000 or type(roots) is not list or not 1<=len(roots)<=1000 or any(type(k) is not str for k in parents+roots) or len(set(parents))!=len(parents) or roots!=sorted(set(roots)) or type(registration['root_count']) is not int or registration['root_count']!=len(roots) or digest(roots)!=registration['roots_digest'] or type(registration['attribution_known']) is not bool:_invalid()
   c=reader.row(key);reader.charge(2)
   h=db.execute('SELECT * FROM evidence_coalescence_derivations WHERE contribution_id=?',(key,)).fetchone();seal=db.execute('SELECT * FROM evidence_coalescence_seals WHERE contribution_id=?',(key,)).fetchone()
   if h is None or seal is None or (h['workspace_id'],h['principal_id'],h['operation_id'])!=opkey or h['scope_id']!=scope or h['from_revision']!=request['from_revision'] or h['reason']!=request['reason'] or c['workspace_id']!=opkey[0] or c['principal_id']!=opkey[1] or c['assertion_id']!=target or c['assertion_revision']!=to or c['source_id']!=registration['source_id'] or c['source_revision']!=registration['source_revision']:_invalid()
   if seal['scope_id']!=scope or seal['principal_id']!=opkey[1] or seal['operation_id']!=opkey[2] or seal['root_count']!=len(roots) or seal['roots_digest']!=registration['roots_digest']:_invalid()
   reader.charge(1)
   if db.execute('SELECT 1 FROM evidence_identity_derivations WHERE contribution_id=?',(key,)).fetchone():_invalid()
   raw_roots=db.execute('SELECT root_id,scope_id FROM evidence_coalescence_roots WHERE contribution_id=? ORDER BY root_id LIMIT 1001',(key,)).fetchall();reader.charge(len(raw_roots))
   if [r['root_id'] for r in raw_roots]!=roots or any(r['scope_id']!=scope for r in raw_roots):_invalid()
   receipt_size=db.execute('SELECT length(CAST(result_json AS BLOB)) FROM operations WHERE workspace_id=? AND principal_id=? AND operation_id=?',(c['workspace_id'],c['principal_id'],c['operation_id'])).fetchone()
   if receipt_size is None or receipt_size[0]>16384:_invalid()
   native=db.execute('SELECT result_json FROM operations WHERE workspace_id=? AND principal_id=? AND operation_id=?',(c['workspace_id'],c['principal_id'],c['operation_id'])).fetchone()
   if native is None or native[0]!=encode(dict(assertion_id=target,revision=to)):_invalid()
   inherited=set()
   for parent_id in parents:
    p=reader.row(parent_id)
    if p['sequence']>=c['sequence'] or member_map.get(p['assertion_id'])!=p['assertion_revision'] or p['source_id']!=c['source_id'] or p['source_revision']!=c['source_revision']:_invalid()
    parent=reader.state(parent_id)
    if not set(parent['roots'])&set(roots):_invalid()
    inherited.update(parent['roots']);parent_members.add(p['assertion_id'])
   if not set(roots)<=inherited:_invalid()
   known=True;effective=[];ids=set();versions=set()
   for root in roots:
    p=reader.row(root);reader.charge(3)
    if p['sequence']>=c['sequence'] or p['source_id']!=c['source_id'] or p['source_revision']!=c['source_revision'] or db.execute('SELECT 1 FROM evidence_identity_derivations WHERE contribution_id=?',(root,)).fetchone() or db.execute('SELECT 1 FROM evidence_coalescence_derivations WHERE contribution_id=?',(root,)).fetchone():_invalid()
    known &= p['origin_kind']!='legacy_unknown';ids.add(p['assertion_id']);versions.add(p['assertion_revision'])
    if root not in reader.excluded and not db.execute('SELECT 1 FROM evidence_contribution_withdrawals WHERE contribution_id=?',(root,)).fetchone():effective.append(root)
   if known!=registration['attribution_known']:_invalid()
   withdrawn=key in reader.excluded or db.execute('SELECT 1 FROM evidence_contribution_withdrawals WHERE contribution_id=?',(key,)).fetchone()
   result[key]=dict(contribution_id=key,roots=roots,active_roots=[] if withdrawn else effective,attribution_known=known,derived=True,derivation_kind='coalescence',original_assertion_ids=sorted(ids),original_assertion_revisions=sorted(versions))
  if parent_members!=set(member_map) or child['id'] not in result:_invalid()
  cache[opkey]=result;return result[child['id']]
 except (ValueError,TypeError,KeyError,RecursionError,OverflowError):_invalid()
 finally:active.remove(opkey)
