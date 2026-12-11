"""Bounded pure JSON credential facts inside one authorized read traversal.

Retains neither decoded objects nor eligibility, time, grants, evidence or
conflict results. Every caller still decodes the exact JSON and runs all native
qualification gates. No retained fact survives the owning traversal.
"""
from contextlib import contextmanager
from contextvars import ContextVar
from threading import get_ident
import sys
from .core import _authority

_CURRENT=ContextVar('seraph_read_privacy_facts',default=None)


class PrivacyReadFacts:
 ENTRIES=1024
 BYTES=2*1024*1024
 HEADER=4096
 def __init__(self,store,session,scope):
  self.store=store;self.scope=scope;self.principal=session.principal_id
  self.snapshot=store._read_authority;self.token=store._transaction_token
  self.changes=store.db.total_changes;self.thread=get_ident();self.ceiling=_authority.get()
  self.entries={};self.classifier=None;self.accounted=self.HEADER;self.peak=self.accounted
  self.hits=0;self.misses=0;self.rejected=0;self.closed=False
 def valid(self,store,session,scope):
  return (not self.closed and store is self.store and scope==self.scope and session.principal_id==self.principal
   and get_ident()==self.thread and _authority.get()==self.ceiling and self.token is not None
   and store.db.in_transaction and store._transaction_token is self.token and store.db.total_changes==self.changes
   and self.snapshot is not None and store._read_authority is self.snapshot and self.snapshot.valid(store))
 def classify(self,store,session,scope,body,serialized,classifier):
  if not self.valid(store,session,scope) or type(serialized) is not str:return classifier(body,serialized)
  if self.classifier is not classifier:
   self.entries.clear();self.accounted=self.HEADER;self.classifier=classifier
  if serialized in self.entries:self.hits+=1;return self.entries[serialized]
  self.misses+=1;value=classifier(body,serialized)
  # Account the retained Unicode object, result and dictionary growth. The
  # fixed per-entry allowance additionally covers mapping/index overhead.
  cost=sys.getsizeof(serialized)+sys.getsizeof(value)+128
  if type(value) is not bool or len(self.entries)>=self.ENTRIES or self.accounted+cost>self.BYTES:
   self.rejected+=1;return value
  before=sys.getsizeof(self.entries);self.entries[serialized]=value
  growth=max(0,sys.getsizeof(self.entries)-before)
  if self.accounted+cost+growth>self.BYTES:
   # A failed admission must not grow retained metadata beyond its budget.
   del self.entries[serialized];self.entries=dict(self.entries);self.rejected+=1;return value
  self.accounted+=cost+growth;self.peak=max(self.peak,self.accounted);return value
 def close(self):
  self.entries.clear();self.classifier=None;self.accounted=0;self.closed=True


@contextmanager
def privacy_read(store,session,scope,*,enabled=True):
 owner=_CURRENT.get()
 if owner is not None and owner.valid(store,session,scope):yield owner;return
 if not enabled:yield None;return
 snapshot=store._read_authority
 if snapshot is None or not snapshot.valid(store):yield None;return
 owner=PrivacyReadFacts(store,session,scope);marker=_CURRENT.set(owner)
 try:yield owner
 finally:owner.close();_CURRENT.reset(marker)
