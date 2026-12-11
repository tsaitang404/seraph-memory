"""Single native-reader L3 refresh state with aggregate retained-state limits."""
import sys
from .reader_version import ReaderDatabaseVersion
from .read_l3_source_refresh import L3SourceRefresh
from .read_l2_refresh_slot import retained_bytes

class L3RefreshSlot:
    def __init__(self,*,max_bytes=16*1024*1024):
        if type(max_bytes) is not int or not 512<=max_bytes<=64*1024*1024:raise ValueError('Use a bounded aggregate L3 state budget.')
        self.max_bytes=max_bytes;self._key=None;self._state=None;self._bytes=0
        self._hits=0;self._refreshes=0;self._captures=0;self._fallbacks=0;self._oversized=0
    def discard(self):self._key=None;self._state=None;self._bytes=0
    def statistics(self):
        return dict(entries=int(self._state is not None),accounted_bytes=self._bytes,max_bytes=self.max_bytes,hits=self._hits,refreshes=self._refreshes,captures=self._captures,fallbacks=self._fallbacks,oversized=self._oversized,codec=self._state.projection.codec if self._state is not None else None)
    def get(self,api,session,scope_id,*,query,query_digest,min_confidence):
        api.store._authorize(session,scope_id,'read')
        version=ReaderDatabaseVersion.capture(api.store);key=(session.principal_id,query_digest)
        state=self._state if (key==self._key and self._state is not None and self._state.api is api
            and self._state.scope_id==scope_id and self._state.options==L3SourceRefresh._options(api)
            and self._state._query_anchor==self._state._query_key() and api.candidate_index is None) else None
        if state is not None and version.matches_prior(state.projection.version) and state.projection.time_unchanged(api.store.clock()):
            self._hits+=1;return state.projection
        self.discard()
        current=state.refresh(session) if state is not None else None
        if current is not None:self._refreshes+=1
        else:
            self._captures+=1
            current=L3SourceRefresh.capture(api,session,scope_id,query=query,min_confidence=min_confidence)
        if current is None:self._fallbacks+=1;return None
        cost=retained_bytes(current)
        key_cost=sys.getsizeof(key)+sum(sys.getsizeof(item) for item in key)
        if cost is None or cost+key_cost>self.max_bytes:self._oversized+=1
        else:self._key=key;self._state=current;self._bytes=cost+key_cost
        return current.projection
