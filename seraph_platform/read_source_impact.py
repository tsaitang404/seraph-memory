"""Bounded source-only impact candidates, including historical evidence.

These are candidates for native revalidation, never an eligibility result or
permission to advance a cached query's database version.
"""
from dataclasses import dataclass,field
import sys,sqlite3
from .core import PlatformError,encode
from .read_source_revision_changes import SourceRevisionObservation
from .trust import EvidenceTrust


class _ReviewHeads:
    """Temporary bounded approval-head collector; never retained with a result certificate."""
    def __init__(self,store,session,scope,trust,*,max_versions,max_edges,max_bytes):
        from .endpoint_review_dependencies import has_bindings
        self.store=store;self.session=session;self.scope=scope;self.trust=trust
        self.active=has_bindings(store,scope);self.cache={};self.cost=512;self.edges=0
        self.max_versions=max_versions;self.max_edges=max_edges;self.max_bytes=max_bytes

    def add(self,source,revision,dependencies):
        if not self.active:return True
        from .endpoint_review_dependencies import check
        assertions=self.store.db.execute('''SELECT DISTINCT assertion_id,assertion_revision FROM assertion_evidence
            WHERE scope_id=? AND source_id=? AND source_revision=? LIMIT ?''',(self.scope,source,revision,self.max_versions+1)).fetchall()
        if len(assertions)>self.max_versions:return False
        for assertion in assertions:
            key=tuple(assertion)
            if key not in self.cache:
                if len(self.cache)>=self.max_versions:return False
                heads=set();report=check(self.store,self.session,self.scope,*key)
                for ref in report['review_sources']:
                    self.trust.lineage(self.scope,ref['source_id'],ref['source_revision'],_head_dependencies=heads)
                heads=frozenset(heads);self.cache[key]=heads;self.edges+=len(heads)
                self.cost+=sys.getsizeof(key)+sum(sys.getsizeof(k) for k in key)+sys.getsizeof(heads)+sum(sys.getsizeof(k) for k in heads)
                if self.edges>self.max_edges or self.cost>self.max_bytes:return False
            dependencies.update(self.cache[key])
        return True


@dataclass(frozen=True,slots=True)
class SourceEvidenceImpact:
    evidence_versions: tuple
    assertion_ids: tuple
    revision_steps: int


@dataclass(frozen=True,slots=True)
class SourceEvidenceDependencies:
    observation: SourceRevisionObservation = field(repr=False)
    rows: tuple = field(repr=False)
    accounted_bytes: int
    _rows_anchor: object = field(default=None,repr=False)

    def __post_init__(self):
        if self._rows_anchor is None:object.__setattr__(self,'_rows_anchor',self.rows)

    @classmethod
    def capture(cls,store,session,scope_id,*,max_versions=16384,max_edges=65536,max_bytes=4*1024*1024):
        if (type(max_versions) is not int or not 1<=max_versions<=65536
            or type(max_edges) is not int or not 1<=max_edges<=262144
            or type(max_bytes) is not int or not 512<=max_bytes<=16*1024*1024):
            raise ValueError('Use bounded evidence dependency budgets.')
        observation=SourceRevisionObservation.capture(store,session,scope_id)
        if observation is None:return None
        rows=[];cost=512;edges=0;trust=EvidenceTrust(store)
        reviews=_ReviewHeads(store,session,scope_id,trust,max_versions=max_versions,max_edges=max_edges,max_bytes=max_bytes)
        cursor=store.db.execute('SELECT DISTINCT source_id,source_revision FROM assertion_evidence WHERE scope_id=? ORDER BY source_id,source_revision LIMIT ?',
                                (scope_id,max_versions+1))
        try:
            for source,revision in cursor:
                if len(rows)>=max_versions or type(source) is not str or type(revision) is not int or revision<1:return None
                dependencies=set()
                trust.lineage(scope_id,source,revision,_head_dependencies=dependencies)
                # Approval sources never become fact evidence: their head IDs
                # select the original evidence pair for canonical revalidation.
                if not reviews.add(source,revision,dependencies):return None
                frozen=frozenset(dependencies);edges+=len(frozen)
                row=(source,revision,frozen)
                cost+=sys.getsizeof(row)+sys.getsizeof(source)+sys.getsizeof(revision)+sys.getsizeof(frozen)+8+sum(sys.getsizeof(key) for key in frozen)
                if edges>max_edges or cost>max_bytes:return None
                rows.append(row)
        except PlatformError as error:
            if error.code not in ('PROVENANCE_CYCLE','PROVENANCE_LIMIT','NOT_FOUND'):raise
            return None
        except (sqlite3.DatabaseError,ValueError,TypeError,KeyError):return None
        finally:cursor.close()
        return cls(observation,tuple(rows),cost)

    def advance(self,session,*,max_versions=16384,max_edges=65536,max_bytes=4*1024*1024):
        """Reuse immutable dependency rows only after complete source-only proof.

        All evidence/attestation/policy/identity tables must be unchanged. A new
        lineage metadata source is an addition and cannot pass the classifier;
        revisions of existing metadata are themselves collected dependencies.
        """
        if (type(max_versions) is not int or not 1<=max_versions<=65536
            or type(max_edges) is not int or not 1<=max_edges<=262144
            or type(max_bytes) is not int or not 512<=max_bytes<=16*1024*1024):
            raise ValueError('Use bounded evidence dependency budgets.')
        store=self.observation.mutations.version.store;scope=self.observation.mutations.scope_id
        # Capture authorizes the current snapshot before any dependency reuse.
        observation=SourceRevisionObservation.capture(store,session,scope)
        if observation is None:return None
        changes=observation.changes_since(self.observation,session)
        if changes is None or type(self.rows) is not tuple or self.rows is not self._rows_anchor or len(self.rows)>max_versions:return None
        changed={source for source,_,_ in changes.revised};trust=EvidenceTrust(store)
        reviews=_ReviewHeads(store,session,scope,trust,max_versions=max_versions,max_edges=max_edges,max_bytes=max_bytes)
        rows=[];cost=512;edges=0
        try:
            for original in self.rows:
                source,revision,dependencies=original
                if dependencies & changed:
                    current=set();trust.lineage(scope,source,revision,_head_dependencies=current)
                    # Recompute both independent roles exactly: obsolete fact
                    # parents may disappear, while live reviewer heads persist.
                    if not reviews.add(source,revision,current):return None
                    dependencies=frozenset(current);row=(source,revision,dependencies)
                else:row=original
                edges+=len(dependencies)
                cost+=sys.getsizeof(row)+sys.getsizeof(source)+sys.getsizeof(revision)+sys.getsizeof(dependencies)+8+sum(sys.getsizeof(key) for key in dependencies)
                if edges>max_edges or cost>max_bytes:return None
                rows.append(row)
        except PlatformError as error:
            if error.code not in ('PROVENANCE_CYCLE','PROVENANCE_LIMIT','NOT_FOUND'):raise
            return None
        except (sqlite3.DatabaseError,ValueError,TypeError,KeyError):return None
        return type(self)(observation,tuple(rows),cost)

    def affected_since(self,prior,session,*,max_assertions=16384,max_bytes=4*1024*1024):
        if (type(max_assertions) is not int or not 1<=max_assertions<=65536
            or type(max_bytes) is not int or not 512<=max_bytes<=16*1024*1024):
            raise ValueError('Use bounded impact result budgets.')
        if (type(prior) is not SourceEvidenceDependencies or self.rows is not self._rows_anchor
            or prior.rows is not prior._rows_anchor):return None
        changes=self.observation.changes_since(prior.observation,session)
        if changes is None:return None
        old={(source,revision):dependencies for source,revision,dependencies in prior.rows}
        current={(source,revision):dependencies for source,revision,dependencies in self.rows}
        # Source-only intervals cannot change evidence identity. Require complete
        # equal inventories rather than silently accepting missing versions.
        if old.keys()!=current.keys():return None
        changed={source for source,_,_ in changes.revised}
        affected=tuple(sorted(key for key,deps in current.items() if (deps | old[key]) & changed))
        try:payload=encode(affected)
        except PlatformError:return None
        cost=len(payload.encode())+512+sys.getsizeof(affected)+sum(sys.getsizeof(key)+sys.getsizeof(key[0])+sys.getsizeof(key[1]) for key in affected)
        if cost>max_bytes:return None
        if not affected:return SourceEvidenceImpact((),(),changes.revision_steps)
        store=self.observation.mutations.version.store;scope=self.observation.mutations.scope_id
        cursor=store.db.execute('''WITH requested AS (
            SELECT json_extract(value,'$[0]') AS source_id,json_extract(value,'$[1]') AS revision FROM json_each(?)
            ) SELECT DISTINCT CASE WHEN length(CAST(e.assertion_id AS BLOB))<=800 THEN e.assertion_id END FROM requested r CROSS JOIN assertion_evidence e
            WHERE e.scope_id=? AND e.source_id=r.source_id AND e.source_revision=r.revision
            ORDER BY e.assertion_id LIMIT ?''',(payload,scope,max_assertions+1))
        assertions=[]
        try:
            for (assertion,) in cursor:
                if type(assertion) is not str or len(assertions)>=max_assertions:return None
                cost+=sys.getsizeof(assertion)+8
                if cost>max_bytes:return None
                assertions.append(assertion)
        except sqlite3.DatabaseError:return None
        finally:cursor.close()
        return SourceEvidenceImpact(affected,tuple(assertions),changes.revision_steps)
