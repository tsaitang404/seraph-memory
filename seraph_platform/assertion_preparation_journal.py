"""Bounded queue-only mutation proof, not executor exclusivity or write approval.

The sole allowed operation insert is the exact preparation receipt itself.
Other jobs may change, but no business table, other command or schema may change.
"""
import hashlib,json
from .core import digest,fail
from .read_mutation_tracking import OrdinaryMutationPlan,RETENTION_EVENTS
from .split_preparation_checkpoint import receipt_ledger_intact

MAX_EVENTS=4096
MAX_SCHEMA_BYTES=8*1024*1024


def _schema(store):
 count,amount=store.db.execute("SELECT count(*),coalesce(sum(coalesce(length(CAST(type AS BLOB)),0)+coalesce(length(CAST(name AS BLOB)),0)+coalesce(length(CAST(tbl_name AS BLOB)),0)+coalesce(length(CAST(sql AS BLOB)),0)),0) FROM sqlite_master").fetchone()
 if count>20000 or amount>MAX_SCHEMA_BYTES:fail('ASSERTION_COALESCENCE_LIMIT','Complete preparation schema exceeds its object/byte budget.')
 rows=[tuple(r) for r in store.db.execute('SELECT type,name,tbl_name,sql FROM sqlite_master ORDER BY type,name')]
 raw=json.dumps(rows,ensure_ascii=False,sort_keys=True,separators=(',',':'),allow_nan=False).encode()
 if len(raw)>MAX_SCHEMA_BYTES:fail('ASSERTION_COALESCENCE_LIMIT','Preparation schema observation exceeds its byte budget.')
 return hashlib.sha256(raw).hexdigest()


def capture(store):
 if not store.db.in_transaction or store._transaction_token is None:fail('ASSERTION_IDENTITY_CONTEXT','Observe the journal in a managed snapshot.')
 if not receipt_ledger_intact(store) or not OrdinaryMutationPlan.inspect(store.db).audit(store.db)['ordinary_tracking_intact']:fail('ASSERTION_PREPARATION_INTEGRITY','Complete native history guards and mutation observers are required.')
 first,last,count=store.db.execute('SELECT min(sequence),max(sequence),count(*) FROM read_mutation_events').fetchone()
 if count and (last-first+1!=count or count>RETENTION_EVENTS):fail('ASSERTION_PREPARATION_INTEGRITY','Mutation history is not a complete retained prefix interval.')
 tail=None if not count else list(store.db.execute('SELECT sequence,table_name,operation FROM read_mutation_events WHERE sequence=?',(last,)).fetchone())
 op_count,op_high=store.db.execute('SELECT count(*),coalesce(max(rowid),0) FROM operations').fetchone()
 return dict(schema='seraph.preparation-queue-journal/1',schema_digest=_schema(store),high_water=last or 0,tail=tail,operation_count=op_count,operation_high_water=op_high)


def semantic_digest(plan):
 # Exactly the conservative mutation stamp and its two derived hashes are
 # omitted. Every knowledge/source decision, path, root and hold stays bound.
 value=dict(plan);value.pop('plan_digest');sources=dict(value['source_evaluation']);sources.pop('input_digest');sources.pop('mutation_guard');value['source_evaluation']=sources
 return digest(value)


def queue_only(store,observation,*,workspace,principal,operation):
 if not store.db.in_transaction or store._transaction_token is None:fail('ASSERTION_IDENTITY_CONTEXT','Recheck the journal in a managed snapshot.')
 if type(observation) is not dict or set(observation)!={'schema','schema_digest','high_water','tail','operation_count','operation_high_water'} or observation['schema']!='seraph.preparation-queue-journal/1':return False
 for key in ('high_water','operation_count','operation_high_water'):
  if type(observation[key]) is not int or observation[key]<0:return False
 current=capture(store)
 if current['schema_digest']!=observation['schema_digest'] or current['operation_count']!=observation['operation_count']+1 or current['operation_high_water']<=observation['operation_high_water']:return False
 # Immutable native history plus count/rowid proves that no other operation
 # appeared or replaced an older operation after the recorded preparation.
 own=store.db.execute('SELECT rowid FROM operations WHERE workspace_id=? AND principal_id=? AND operation_id=?',(workspace,principal,operation)).fetchone()
 if own is None or own[0]!=current['operation_high_water']:return False
 start=observation['high_water'];stop=current['high_water']
 if not 0<=stop-start<=MAX_EVENTS:return False
 if start:
  tail=store.db.execute('SELECT sequence,table_name,operation FROM read_mutation_events WHERE sequence=?',(start,)).fetchone()
  if tail is None or list(tail)!=observation['tail']:return False
 elif observation['tail'] is not None:return False
 rows=store.db.execute('SELECT sequence,table_name,operation FROM read_mutation_events WHERE sequence>? AND sequence<=? ORDER BY sequence LIMIT ?',(start,stop,MAX_EVENTS+1)).fetchall()
 if len(rows)!=stop-start:return False
 operations=0
 for expected,row in enumerate(rows,start+1):
  if row['sequence']!=expected:return False
  if (row['table_name'],row['operation'])==('operations','INSERT'):operations+=1
  elif row['table_name']=='jobs' and row['operation'] in ('INSERT','UPDATE'):pass
  elif row['table_name']=='scope_mutation_epochs' and row['operation'] in ('INSERT','UPDATE'):pass
  else:return False
 return operations==1
