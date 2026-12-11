"""One opt-in native-reader state, with an aggregate retained-object budget."""
from dataclasses import fields,is_dataclass
from datetime import datetime
import sys
from .reader_version import ReaderDatabaseVersion
from .read_l2_source_refresh import L2SourceRefresh


def retained_bytes(state,*,max_objects=100000):
    """Count owned immutable state once, excluding borrowed API/DB contexts.

    This is retained Python-object accounting, not an RSS or transient-work cap.
    Unknown objects fail admission instead of following application graphs.
    """
    if type(max_objects) is not int or not 1<=max_objects<=1000000:raise ValueError('Use a bounded retained-object scan.')
    from .retrieval_projection import _Projection
    from .read_result_proofs import ResultBlockProofs,_BlockFacts
    from .read_source_impact import SourceEvidenceDependencies
    from .read_source_revision_changes import SourceRevisionObservation
    from .read_source_heads import SourceHeads
    from .read_mutation_checkpoint import OrdinaryMutationCheckpoint
    from .read_fts_snapshot import FtsShadowSnapshot
    from .read_l3_source_refresh import L3SourceRefresh
    borrowed_api=state.api if type(state) is L3SourceRefresh else object()
    allowed=(L2SourceRefresh,L3SourceRefresh,_Projection,ResultBlockProofs,_BlockFacts,SourceEvidenceDependencies,
             SourceRevisionObservation,SourceHeads,OrdinaryMutationCheckpoint,FtsShadowSnapshot)
    seen=set();total=1024;pending=[state]
    while pending:
        value=pending.pop();identity=id(value)
        if identity in seen:continue
        seen.add(identity)
        if len(seen)>max_objects:return None
        total+=sys.getsizeof(value)
        if value is borrowed_api:
            total+=512;continue
        if type(value) in (str,bytes,int,float,bool,type(None),datetime):continue
        if type(value) in (tuple,frozenset):pending.extend(value);continue
        if type(value) is ReaderDatabaseVersion:
            # The connection, store and transaction belong to the managed
            # reader, never to this slot. Reserve the observation's metadata.
            total+=512;continue
        if type(value) in allowed and is_dataclass(value):
            if hasattr(value,'__dict__'):total+=sys.getsizeof(vars(value))
            pending.extend(getattr(value,item.name) for item in fields(value) if not (type(value) in (L2SourceRefresh,L3SourceRefresh) and item.name=='api'))
            continue
        return None
    return total


class SourceRefreshSlot:
    def __init__(self,*,max_bytes=16*1024*1024):
        if type(max_bytes) is not int or not 512<=max_bytes<=64*1024*1024:raise ValueError('Use a bounded aggregate refresh-state budget.')
        self.max_bytes=max_bytes;self._key=None;self._state=None;self._bytes=0
        self._hits=0;self._refreshes=0;self._captures=0;self._fallbacks=0;self._oversized=0

    def discard(self):self._key=None;self._state=None;self._bytes=0

    def statistics(self):
        return dict(entries=int(self._state is not None),accounted_bytes=self._bytes,max_bytes=self.max_bytes,
                    hits=self._hits,refreshes=self._refreshes,captures=self._captures,fallbacks=self._fallbacks,oversized=self._oversized,
                    codec=self._state.projection.codec if self._state is not None else None)

    def get(self,api,session,scope_id,*,query,query_digest,min_confidence):
        api.store._authorize(session,scope_id,'read')
        version=ReaderDatabaseVersion.capture(api.store);key=(session.principal_id,query_digest)
        state=self._state if (key==self._key and self._state is not None and self._state.api is api
                              and self._state.scope_id==scope_id and self._state.options==(api.structural_batch,api.prepared_bodies)
                              and api.candidate_index is None) else None
        if state is not None and version.matches_prior(state.projection.version) and state.projection.time_unchanged(api.store.clock()):
            self._hits+=1;return state.projection
        self.discard()
        current=state.refresh(session) if state is not None else None
        if current is not None:self._refreshes+=1
        else:
            self._captures+=1
            current=L2SourceRefresh.capture(api,session,scope_id,query=query,min_confidence=min_confidence)
        if current is None:self._fallbacks+=1;return None
        cost=retained_bytes(current)
        if cost is None or cost+sys.getsizeof(key)+sum(sys.getsizeof(item) for item in key)>self.max_bytes:
            self._oversized+=1
        else:
            self._key=key;self._state=current;self._bytes=cost+sys.getsizeof(key)+sum(sys.getsizeof(item) for item in key)
        # Even an oversized complete result may answer this request; do not
        # retain it or redo the full scan merely because caching was declined.
        return current.projection
