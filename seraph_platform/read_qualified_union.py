"""Tentative counterpart unions inside an explicitly certified grouped read.

Completed native scans can be combined across exclusions, or completed by
independent current/accepted self revalidation.
No value may escape as a result unless the owning read verifies its time span.
"""
from threading import get_ident
import sys,weakref
from .core import _authority
from . import read_temporal_span as temporal
from .retrieval_time import TemporalEligibility
from .core import PlatformError
from .relation_rules import context,target
from . import relation_rules as rules

class QualifiedUnion:
    RECORDS=512
    BYTES=2*1024*1024
    HEADER=16384

    def __init__(self,owner,session,scope):
        self.owner=weakref.ref(owner);self.store=owner.store;self.scope=scope;self.principal=session.principal_id
        self.token=self.store._transaction_token;self.changes=self.store.db.total_changes
        self.thread=get_ident();self.ceiling=_authority.get();self.frames=temporal._SPANS.get()
        self.group=None;self._clear()

    def _clear(self):
        self.entries={};self.costs={};self.disabled=set();self.accounted_bytes=self.HEADER

    def valid(self,session,scope,subject):
        owner=self.owner();store=self.store
        if owner is None:self._clear();return False
        if self.group!=owner.group:self._clear();self.group=owner.group
        if type(subject) is not str or not subject:return False
        try:
            if len(subject.encode())>800:return False
        except UnicodeError:return False
        return (bool(self.frames) and self.frames[-1]._allow_union_reuse
            and temporal._SPANS.get()==self.frames
            and all(not frame._closed and not frame._failed and frame.invalid_reason is None for frame in self.frames)
            and scope==self.scope and session.principal_id==self.principal and _authority.get()==self.ceiling
            and get_ident()==self.thread and getattr(store,'_reader',False) and self.token is not None
            and store.db.in_transaction and store._transaction_token is self.token and store.db.total_changes==self.changes
            and owner.signatures and owner.cached is not None and subject in owner.positions
            and owner.positions[subject]//owner.SUBJECTS==owner.group)

    def _read_entry(self,session,scope,subject):
        """One shared fresh gate for every completed-union read adapter."""
        if not self.valid(session,scope,subject):return None
        entry=self.entries.get(subject)
        if entry is None or not entry[2]:return None
        self.store._authorize(session,scope,'read')
        TemporalEligibility(self.store.clock())
        if not self.valid(session,scope,subject):return None
        return entry

    def take(self,session,scope,subject,excluded):
        entry=self._read_entry(session,scope,subject)
        if entry is None:return None
        return {key:record for key,record in entry[1].items() if key[0]!=excluded}

    def _disable(self,subject):
        self.entries.pop(subject,None)
        self.accounted_bytes-=self.costs.pop(subject,0)
        self.disabled.add(subject)

    def remember(self,session,scope,subject,excluded,rows):
        if not rows or not self.valid(session,scope,subject) or subject in self.disabled:return
        prior=self.entries.get(subject)
        if prior is not None and (prior[0]==excluded or prior[2]):return
        combined=dict(prior[1]) if prior is not None else {};combined.update(rows)
        if len(combined)>self.RECORDS:self._disable(subject);return
        entry=(excluded,combined,prior is not None)
        self._retain(subject,entry)

    def _retain(self,subject,entry):
        """Account and retain an already assembled private union entry."""
        if len(entry[1])>self.RECORDS:self._disable(subject);return
        pending=[(subject,*entry)];seen=set();cost=64
        while pending:
            value=pending.pop();identity=id(value)
            if identity in seen:continue
            seen.add(identity);cost+=sys.getsizeof(value)
            if cost>self.BYTES or len(seen)>20000:self._disable(subject);return
            if type(value) is dict:pending.extend(value.keys());pending.extend(value.values())
            elif type(value) in (list,tuple):pending.extend(value)
            elif type(value) not in (str,int,float,bool,type(None)):self._disable(subject);return
        total=self.accounted_bytes-self.costs.get(subject,0)+cost
        if total>self.BYTES:self._disable(subject);return
        self.entries[subject]=entry;self.costs[subject]=cost;self.accounted_bytes=total


class _ComparisonUnion(QualifiedUnion):
 """Retain immutable digests only; every returned mapping is freshly built.

 Native qualification precedes preparation. Failed optional preparation drops
 the memo and leaves the original lazy comparison path in charge of errors.
 """
 def _compact(self,scope,subject,rows):
  compact={}
  try:
   for key,row in rows.items():
    body=row['body'];subject_id=body.get('subject_id');predicate=body.get('predicate');polarity=body.get('polarity')
    if any(type(v) not in (str,type(None)) for v in (subject_id,predicate,polarity)):
     self._disable(subject);return
    shared=self.owner().comparison_hashes(self.store,scope,row)
    first=(shared[0] if shared is not None and shared[0] is not None else rules.digest(context(body)))
    second=(shared[1] if shared is not None and shared[1] is not None else rules.digest(target(body)))
    if shared is not None:shared[:]=[first,second]
    compact[key]=(subject_id,predicate,polarity,first,second)
  except (PlatformError,UnicodeError):
   self._disable(subject);return
  return compact

 def remember(self,session,scope,subject,excluded,rows):
  if not rows or not self.valid(session,scope,subject) or subject in self.disabled:return
  prior=self.entries.get(subject)
  if prior is not None and (prior[0]==excluded or prior[2]):return
  compact=self._compact(scope,subject,rows)
  if compact is not None:super().remember(session,scope,subject,excluded,compact)

 def _complete_self(self,session,scope,subject,excluded,rows,source_checks):
  """After both full scans succeeded, qualify the excluded ID in both layers.

  Each full scan already counted self toward the unchanged raw 500-row cap.
  A historical acceptance may differ from the current head, so neither layer
  can be inferred from the root record. Optional self errors disable this memo
  without adding an error to the current report that excluded self.
  """
  if not rows or not self.valid(session,scope,subject) or subject in self.disabled:return
  from .retrieval import Retrieval
  complete=dict(rows)
  try:
   for layer in ('L2','L3'):
    found=Retrieval(self.store)._eligible(session,scope,layer,None,_promotion_conflicts=True,
     _subject_id=subject,_assertion_id=excluded,_source_checks=source_checks)
    for row in found:complete[(row['assertion_id'],row['revision'])]=row
  except PlatformError:
   self._disable(subject);return
  compact=self._compact(scope,subject,complete)
  if compact is not None and self.valid(session,scope,subject):
   self._retain(subject,(excluded,compact,True))

 def _retain(self,subject,entry):
  plain=entry
  # Heuristic only: small/single-context unions keep their original adapter.
  if entry[2] and 32<=len(entry[1])<=self.RECORDS:
   contexts={};counts={};valid_counts={};valid_total=0
   for key,value in entry[1].items():
    identity=key[0];counts[identity]=counts.get(identity,0)+1
    if value[0] and value[1]:
     valid_total+=1;valid_counts[identity]=valid_counts.get(identity,0)+1
     contexts.setdefault(value[3],{})[key]=value
   if len(contexts)>1:entry=(*entry,(contexts,counts,valid_counts,valid_total))
  super()._retain(subject,entry)
  if len(entry)==4 and subject not in self.entries:
   # Index metadata must not evict an otherwise admissible complete union.
   # The unchanged plain retention gate can still reject records/bytes/work.
   self.disabled.discard(subject)
   super()._retain(subject,plain)

 @staticmethod
 def _mappings(rows,excluded):
  return {key:{'assertion_id':key[0],'revision':key[1],'body':{'subject_id':value[0],'predicate':value[1],'polarity':value[2]},'_comparison_hashes':value[3:]} for key,value in rows.items() if key[0]!=excluded}

 def take(self,session,scope,subject,excluded):
  rows=super().take(session,scope,subject,excluded)
  return None if rows is None else self._mappings(rows,excluded)

 def _take_context(self,session,scope,subject,record):
  entry=self._read_entry(session,scope,subject)
  if entry is None:return None
  excluded=record['assertion_id']
  if len(entry)==3:
   rows=self._mappings(entry[1],excluded)
   return rows,len(rows)
  contexts,counts,valid_counts,valid_total=entry[3]
  checked=len(entry[1])-counts.get(excluded,0)
  # Preserve lazy JSON validation when no non-self counterpart can compare.
  if valid_total==valid_counts.get(excluded,0):return {},checked
  shared=self.owner().comparison_hashes(self.store,scope,record)
  context_hash=rules._FixedLeftConflict._hash(record['body'],0,shared)
  return self._mappings(contexts.get(context_hash,{}),excluded),checked


def memo_for(owner,store,session,scope):
    frames=temporal._SPANS.get()
    if not frames or not frames[-1]._allow_union_reuse:return None
    from .retrieval import _StructuralRows
    if type(owner) is not _StructuralRows or owner.store is not store or owner.scope!=scope:return None
    memo=getattr(owner,'_qualified_union',None)
    if memo is None:owner._qualified_union=_ComparisonUnion(owner,session,scope);memo=owner._qualified_union
    return memo
