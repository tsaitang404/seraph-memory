"""Bounded source-head observations, never an incremental eligibility proof.

Only complete snapshots are returned. Comparing them says nothing about other
native tables, source lineage, suppression, time, or permission changes.
"""
from dataclasses import dataclass, field
import hashlib
import json
from .reader_version import ReaderDatabaseVersion


@dataclass(frozen=True, slots=True)
class SourceHeadChanges:
    added: tuple
    removed: tuple
    revised: tuple
    identity_changed: tuple


@dataclass(frozen=True, slots=True)
class SourceHeads:
    version: object = field(repr=False)
    principal_id: str
    scope_id: str
    rows: tuple = field(repr=False)
    accounted_bytes: int

    @classmethod
    def capture(cls, store, session, scope_id, *, max_sources=4096, max_bytes=1024*1024):
        if (type(max_sources) is not int or not 1<=max_sources<=65536
            or type(max_bytes) is not int or not 512<=max_bytes<=16*1024*1024):
            raise ValueError('Use bounded source-head observation budgets.')
        store._authorize(session,scope_id,'read')
        version=ReaderDatabaseVersion.capture(store)
        rows=[];cost=512
        cursor=store.db.execute('SELECT id,current_revision,system,external_id FROM sources WHERE scope_id=? ORDER BY id LIMIT ?',
                                (scope_id,max_sources+1))
        try:
            for source,revision,system,external in cursor:
                if (len(rows)>=max_sources or type(source) is not str or not source
                    or type(revision) is not int or revision<1 or type(system) is not str or type(external) is not str):return None
                encoded=json.dumps([source,system,external],ensure_ascii=False,separators=(',',':'),allow_nan=False).encode('utf-8')
                # Conservative reservation includes the temporary identity encoding;
                # no source text or external identity is retained in the snapshot.
                cost+=len(encoded)+256
                if cost>max_bytes:return None
                rows.append((source,revision,hashlib.sha256(encoded).digest()))
        finally:cursor.close()
        return cls(version,session.principal_id,scope_id,tuple(rows),cost)

    def changes_from(self, prior, session):
        if (type(prior) is not SourceHeads or session.principal_id!=self.principal_id
            or prior.principal_id!=self.principal_id or prior.scope_id!=self.scope_id
            or prior.version.store is not self.version.store or prior.version.connection is not self.version.connection
            or not self.version.active()):
            raise ValueError('Comparable source-head snapshots in an active native reader are required.')
        self.version.store._authorize(session,self.scope_id,'read')
        old={key:(revision,identity) for key,revision,identity in prior.rows}
        current={key:(revision,identity) for key,revision,identity in self.rows}
        common=old.keys() & current.keys()
        return SourceHeadChanges(tuple(sorted(current.keys()-old.keys())),tuple(sorted(old.keys()-current.keys())),
            tuple((key,old[key][0],current[key][0]) for key in sorted(common) if old[key][0]!=current[key][0]),
            tuple(key for key in sorted(common) if old[key][1]!=current[key][1]))


@dataclass(frozen=True, slots=True)
class SourceHeadDependencies:
    """Bounded current lineage dependencies; not a proof about other writes."""
    heads: SourceHeads = field(repr=False)
    rows: tuple = field(repr=False)
    accounted_bytes: int

    @classmethod
    def capture(cls, heads, session, *, max_edges=16384, max_bytes=1024*1024):
        import sys
        from .core import PlatformError
        from .trust import EvidenceTrust
        if type(max_edges) is not int or not 1<=max_edges<=65536 or type(max_bytes) is not int or not 512<=max_bytes<=16*1024*1024:
            raise ValueError('Use bounded source dependency budgets.')
        if type(heads) is not SourceHeads or session.principal_id!=heads.principal_id or not heads.version.active():
            raise ValueError('An owned active source-head snapshot is required.')
        store=heads.version.store;store._authorize(session,heads.scope_id,'read')
        cost=heads.accounted_bytes+512;edges=0;rows=[]
        if cost>max_bytes:return None
        trust=EvidenceTrust(store)
        for source,revision,_ in heads.rows:
            dependencies=set()
            try:trust.lineage(heads.scope_id,source,revision,_head_dependencies=dependencies)
            except PlatformError as error:
                if error.code not in ('PROVENANCE_CYCLE','PROVENANCE_LIMIT','NOT_FOUND'):raise
                return None
            except (ValueError,TypeError,KeyError):return None
            frozen=frozenset(dependencies);edges+=len(frozen)
            cost+=sys.getsizeof((source,frozen))+sys.getsizeof(source)+sys.getsizeof(frozen)+8+sum(sys.getsizeof(key) for key in frozen)
            if edges>max_edges or cost>max_bytes:return None
            rows.append((source,frozen))
        return cls(heads,tuple(rows),cost)

    def affected_by(self, changes, session):
        if session.principal_id!=self.heads.principal_id or not self.heads.version.active():
            raise ValueError('An owned active source dependency snapshot is required.')
        self.heads.version.store._authorize(session,self.heads.scope_id,'read')
        if type(changes) is not SourceHeadChanges:raise ValueError('Use a source-head comparison.')
        if changes.added or changes.removed or changes.identity_changed:return None
        known={source:revision for source,revision,_ in self.heads.rows};changed=set()
        for item in changes.revised:
            if type(item) is not tuple or len(item)!=3:return None
            source,before,after=item
            if type(source) is not str:return None
            if type(before) is not int or type(after) is not int or not 0<before<after or known.get(source)!=after:return None
            changed.add(source)
        return tuple(source for source,dependencies in self.rows if dependencies & changed)
