"""Read-only routing from live native adoptions without impersonating authors."""
from .core import fail,text,revision,PlatformError
from .coalescence_read_proof import issue
from .coalescence_adoptions import CoalescenceAdoptions
from .coalescence_candidate_semantics import CoalescenceCandidateSemantics

MAX_ADOPTIONS=100


class CoalescenceRouting:
 def __init__(self,store):self.store=store
 def _validated(self,session,scope,key,cache):
  if key in cache:
   if isinstance(cache[key],PlatformError):raise cache[key]
   return cache[key]
  if len(cache)>=MAX_ADOPTIONS:fail('COALESCENCE_ROUTE_LIMIT','Complete native routing validation exceeds its per-query budget.')
  proof=issue(self.store,session,scope,key)
  value=CoalescenceAdoptions(self.store)._native(session,scope,key,_read_proof=proof)
  from .coalescence_adoption_states import effective
  lifecycle=effective(self.store,session,scope,value,_read_proof=proof)
  if lifecycle['state']!='active':fail('COALESCENCE_ADOPTION_PAUSED','This native adoption is explicitly paused.')
  current=CoalescenceCandidateSemantics(self.store)._check(session,scope,value['request']['candidate_operation_id'],_read_proof=proof)
  if current['semantic_digest']!=lifecycle['semantic_digest']:fail('COALESCENCE_ROUTE_STALE','Current adoption inputs differ from the retained routing intent.')
  cache[key]=value;return value
 def _resolve(self,session,scope,assertion,version,cache):
  self.store._authorize(session,scope,'read',_fresh=True)
  rows=self.store.db.execute('''SELECT a.id FROM coalescence_adoption_members m JOIN coalescence_adoptions a ON a.id=m.adoption_id AND a.scope_id=m.scope_id JOIN assertions c ON c.id=a.canonical_id AND c.scope_id=a.scope_id AND c.current_revision=a.canonical_revision WHERE m.scope_id=? AND m.assertion_id=? AND m.assertion_revision=? ORDER BY a.id LIMIT ?''',(scope,assertion,version,MAX_ADOPTIONS+1)).fetchall()
  if len(rows)>MAX_ADOPTIONS:fail('COALESCENCE_ROUTE_LIMIT','Complete native routing inventory exceeds its history budget.')
  valid=[];reasons=[]
  for row in rows:
   try:valid.append(self._validated(session,scope,row[0],cache))
   except PlatformError as error:
    reasons.append(error.code)
    if len(cache)<MAX_ADOPTIONS:cache[row[0]]=error
  if len(valid)>1:fail('COALESCENCE_ROUTE_AMBIGUOUS','Several current native adoptions claim the same knowledge version.')
  selected=valid[0] if valid else None
  return dict(assertion_id=assertion,assertion_revision=version,canonical_id=selected['canonical_id'] if selected else assertion,canonical_revision=selected['canonical_revision'] if selected else version,adoption_id=selected['id'] if selected else None,routing_verified=selected is not None,reason_codes=sorted(set(reasons)),confidence_transferred=False,acceptance_transferred=False)
 def resolve(self,session,scope_id,*,assertion_id,assertion_revision=None):
  exact=text(assertion_id,'assertion_id')
  if exact!=assertion_id:fail('INPUT_INVALID','Use the exact existing knowledge identifier.')
  with self.store.transaction(read_only=True):
   if not self.store.db.execute('PRAGMA query_only').fetchone()[0]:fail('COALESCENCE_READ_CONTEXT','Resolve native routing in an independent read-only snapshot.')
   self.store._authorize(session,scope_id,'read',_fresh=True)
   head=self.store.db.execute('SELECT current_revision FROM assertions WHERE scope_id=? AND id=?',(scope_id,exact)).fetchone()
   if head is None:fail('NOT_FOUND','Knowledge is unavailable.')
   version=head[0] if assertion_revision is None else revision(assertion_revision)
   if version>=2**63 or not self.store.db.execute('SELECT 1 FROM assertion_revisions WHERE scope_id=? AND assertion_id=? AND revision=?',(scope_id,exact,version)).fetchone():fail('NOT_FOUND','Knowledge revision is unavailable.')
   return self._resolve(session,scope_id,exact,version,{})
 def filter_l2(self,session,scope,items):
  # Only deduplicate against an independently eligible returned representative.
  # Never copy an alias's confidence, textual match or L3 acceptance to it.
  if not items or not self.store.db.execute('PRAGMA query_only').fetchone()[0] or not self.store.db.execute('SELECT 1 FROM coalescence_adoptions WHERE scope_id=? LIMIT 1',(scope,)).fetchone():return items
  eligible={(item['assertion_id'],item['revision']) for item in items};cache={};kept=[];removed={}
  for item in items:
   route=self._resolve(session,scope,item['assertion_id'],item['revision'],cache)
   destination=(route['canonical_id'],route['canonical_revision'])
   if route['routing_verified'] and destination in eligible and destination!=(item['assertion_id'],item['revision']):removed.setdefault(destination,[]).append(item['assertion_id'])
   else:kept.append(item)
  return [dict(item,coalescence=dict(omitted_alias_ids=sorted(removed[(item['assertion_id'],item['revision'])]),independent_support_created=False)) if (item['assertion_id'],item['revision']) in removed else item for item in kept]
