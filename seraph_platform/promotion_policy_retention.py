"""Closed, bounded preservation of scope-wide promotion settings during identity edits."""
import math
from .core import fail,digest
from .models import strict_json

TABLES=frozenset(('promotion_policy_heads','promotion_policy_revisions'))
COLUMNS={
 'promotion_policy_heads':[('scope_id','TEXT',0,None,1),('revision','INTEGER',1,None,0)],
 'promotion_policy_revisions':[('scope_id','TEXT',1,None,1),('revision','INTEGER',1,None,2),('policy_json','TEXT',1,None,0),('principal_id','TEXT',1,None,0),('operation_id','TEXT',1,None,0),('reason','TEXT',1,None,0),('created_at','REAL',1,None,0)],
}
FOREIGN={
 'promotion_policy_heads':{('scopes','scope_id','id'),('promotion_policy_revisions','scope_id','scope_id'),('promotion_policy_revisions','revision','revision')},
 'promotion_policy_revisions':{('scopes','scope_id','id'),('principals','principal_id','id')},
}
FOREIGN_GROUPS={
 'promotion_policy_heads':{('scopes',(('scope_id','id'),)),('promotion_policy_revisions',(('scope_id','scope_id'),('revision','revision')))},
 'promotion_policy_revisions':{('scopes',(('scope_id','id'),)),('principals',(('principal_id','id'),))},
}
TRIGGERS={name:"CREATE TRIGGER promotion_policy_no_"+name+" BEFORE "+name.upper()+" ON promotion_policy_revisions BEGIN SELECT RAISE(ABORT,'immutable promotion policy'); END" for name in ('update','delete')}


def inspect(store,scope):
 if not store.db.in_transaction:fail('ENTITY_REDIRECT_CONTEXT','Inspect promotion retention in a managed snapshot.')
 contract=dict(schema='seraph.promotion-policy-retention/1',columns=COLUMNS,foreign={k:sorted(v) for k,v in FOREIGN.items()},foreign_groups={k:sorted(v) for k,v in FOREIGN_GROUPS.items()},triggers=TRIGGERS)
 def unavailable():return dict(supported=False,present=None,fingerprint=digest(dict(contract=contract,supported=False)))
 for table in sorted(TABLES):
  columns=store.db.execute('PRAGMA table_info('+table+')').fetchall();foreign=store.db.execute('PRAGMA foreign_key_list('+table+')').fetchall()
  if [tuple(r)[1:] for r in columns]!=COLUMNS[table]:return unavailable()
  if {(r['table'],r['from'],r['to']) for r in foreign}!=FOREIGN[table] or len(foreign)!=len(FOREIGN[table]):return unavailable()
  if any(r['on_update']!='NO ACTION' or r['on_delete']!='NO ACTION' or r['match']!='NONE' for r in foreign):return unavailable()
  groups={}
  for row in foreign:groups.setdefault(row['id'],[]).append(row)
  grouped=set()
  for rows in groups.values():
   rows=sorted(rows,key=lambda r:r['seq'])
   if [r['seq'] for r in rows]!=list(range(len(rows))) or len({r['table'] for r in rows})!=1:return unavailable()
   grouped.add((rows[0]['table'],tuple((r['from'],r['to']) for r in rows)))
  if grouped!=FOREIGN_GROUPS[table]:return unavailable()
 for suffix,expected in TRIGGERS.items():
  row=store.db.execute("SELECT sql FROM sqlite_master WHERE type='trigger' AND name=?",('promotion_policy_no_'+suffix,)).fetchone()
  if not row or ' '.join(row[0].strip().split()).rstrip(';')!=expected:return unavailable()
 head=store.db.execute('SELECT * FROM promotion_policy_heads WHERE scope_id=?',(scope,)).fetchone()
 # Apply byte bounds before loading free-form audit fields or policy JSON.
 sizes=store.db.execute('SELECT revision,length(CAST(policy_json AS BLOB)) p,length(CAST(reason AS BLOB)) r,length(CAST(operation_id AS BLOB)) o,length(CAST(principal_id AS BLOB)) a FROM promotion_policy_revisions WHERE scope_id=? ORDER BY revision LIMIT 1001',(scope,)).fetchall()
 if len(sizes)>1000:fail('MERGE_PREVIEW_LIMIT','Promotion policy history exceeds its reviewed retention budget.')
 used=0
 for row in sizes:
  if any(type(row[k]) is not int or row[k]<1 for k in ('p','r','o','a')):return unavailable()
  if row['p']>4096 or row['r']>8192 or row['o']>800 or row['a']>800:return unavailable()
  used+=sum(row[k] for k in ('p','r','o','a'))
  if used>1000000:fail('MERGE_PREVIEW_LIMIT','Promotion policy history exceeds its reviewed byte budget.')
 if (head is None)!= (not sizes):return unavailable()
 if head and (type(head['revision']) is not int or head['revision']!=len(sizes)):return unavailable()
 rows=[]
 for expected,row in enumerate(store.db.execute('SELECT * FROM promotion_policy_revisions WHERE scope_id=? ORDER BY revision',(scope,)),1):
  if type(row['revision']) is not int or row['revision']!=expected:return unavailable()
  if not isinstance(row['policy_json'],str) or not isinstance(row['principal_id'],str):return unavailable()
  try:values=strict_json(row['policy_json'])
  except (ValueError,TypeError,RecursionError):return unavailable()
  if not isinstance(values,dict) or set(values)!={'enabled','min_confidence','min_independent_sources','require_structured'}:return unavailable()
  if type(values['enabled']) is not bool or type(values['require_structured']) is not bool or type(values['min_confidence']) not in (int,float) or not 0<=values['min_confidence']<=1 or not math.isfinite(values['min_confidence']) or type(values['min_independent_sources']) is not int or not 1<=values['min_independent_sources']<=10:return unavailable()
  if not isinstance(row['operation_id'],str) or not row['operation_id'].strip() or len(row['operation_id'])>200 or not isinstance(row['reason'],str) or not row['reason'].strip() or len(row['reason'])>2000 or type(row['created_at']) not in (int,float) or not math.isfinite(row['created_at']):return unavailable()
  author=store.db.execute('SELECT 1 FROM principals p JOIN scopes s ON s.workspace_id=p.workspace_id WHERE p.id=? AND s.id=?',(row['principal_id'],scope)).fetchone()
  if not author:return unavailable()
  # Hash exact rows separately: JSON escaping and repeated column names must
  # not turn an in-budget history into a >1 MiB aggregate command envelope.
  rows.append(digest(dict(row)))
 return dict(supported=True,present=bool(rows),fingerprint=digest(dict(contract=contract,head=dict(head) if head else None,history=rows)))


def checkpoint(store,scope):
 value=inspect(store,scope)
 if not value['supported']:fail('MERGE_SCOPE_UNSUPPORTED','Promotion policy history requires an explicit retention review.')
 return value['fingerprint']
