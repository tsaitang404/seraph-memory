"""Read-only native verification context, never an impersonated Session.

The caller keeps its actual delegation ceiling. The recorded actor identifies
immutable receipts only; no credentials or work/write authority are borrowed.
"""
from dataclasses import dataclass
from .core import fail
from .coalescence_adoption_schema import verify_schema

@dataclass(frozen=True)
class _ReadProof:
 store:object
 token:object
 scope:str
 caller:str
 actor:str
 adoption:str
 changes:int
 def principal(self,store,session,scope):
  if store is not self.store or store._transaction_token is not self.token or not store.db.in_transaction or scope!=self.scope or session.principal_id!=self.caller or store.db.total_changes!=self.changes or not store.db.execute('PRAGMA query_only').fetchone()[0]:fail('COALESCENCE_READ_CONTEXT','Native proof is limited to its original read-only snapshot and caller.')
  caller=store._authorize(session,scope,'read',_fresh=True)
  row=store.db.execute('SELECT * FROM principals WHERE id=? AND disabled=0 AND admin=1 AND workspace_id=?',(self.actor,caller['workspace_id'])).fetchone()
  if row is None:fail('COALESCENCE_READ_ACTOR_UNAVAILABLE','The adoption author is no longer an active administrator.')
  return row


def issue(store,session,scope,adoption):
 if not store.db.in_transaction or store._transaction_token is None or not store.db.execute('PRAGMA query_only').fetchone()[0]:fail('COALESCENCE_READ_CONTEXT','Issue native proof only inside an independent read-only snapshot.')
 caller=store._authorize(session,scope,'read',_fresh=True);verify_schema(store)
 row=store.db.execute('SELECT principal_id FROM coalescence_adoptions WHERE id=? AND scope_id=? AND workspace_id=?',(adoption,scope,caller['workspace_id'])).fetchone()
 if row is None:fail('NOT_FOUND','Scoped adoption is unavailable.')
 proof=_ReadProof(store,store._transaction_token,scope,session.principal_id,row[0],adoption,store.db.total_changes);proof.principal(store,session,scope)
 return proof


def actor(store,session,scope,proof=None):
 if proof is None:return store._admin(session)
 if type(proof) is not _ReadProof:fail('COALESCENCE_READ_CONTEXT','Use a native snapshot-bound read proof.')
 return proof.principal(store,session,scope)
