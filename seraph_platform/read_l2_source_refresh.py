"""Internal opt-in L2 source-only refresh, not wired to service defaults."""
from dataclasses import dataclass,field,replace
import math
from .retrieval import Retrieval,normalized
from .retrieval_projection import L2ResultProjections,ProjectionUnavailable
from .reader_version import ReaderDatabaseVersion
from .read_source_impact import SourceEvidenceDependencies
from .read_result_merge import merge_revalidated
from .read_result_proofs import EncodedBlockFacts
from .read_result_codec import preferred_codec


@dataclass(frozen=True,slots=True)
class L2SourceRefresh:
    api: object = field(repr=False)
    scope_id: str
    principal_id: str
    terms: tuple = field(repr=False)
    min_confidence: object
    options: tuple
    dependencies: SourceEvidenceDependencies = field(repr=False)
    projection: object = field(repr=False)
    max_bytes: int
    block_proofs: object = field(default=None,repr=False)

    @classmethod
    def capture(cls,api,session,scope_id,*,query,min_confidence=None,max_bytes=8*1024*1024):
        if type(api) is not Retrieval or api.candidate_index is not None:raise ValueError('Use native canonical retrieval without an external candidate index.')
        api.store._authorize(session,scope_id,'read')
        ReaderDatabaseVersion.capture(api.store)
        if (type(query) is not str or not query.strip() or len(query)>500
            or min_confidence is not None and (type(min_confidence) not in (int,float) or not math.isfinite(min_confidence) or not 0<=min_confidence<=1)):
            raise ValueError('Use a canonical lexical query and confidence threshold.')
        cache=L2ResultProjections(max_bytes=max_bytes,compression_codec=preferred_codec())
        dependencies=SourceEvidenceDependencies.capture(api.store,session,scope_id)
        if dependencies is None:return None
        terms=tuple(dict.fromkeys(normalized(query).split()));windows=[]
        records=api._eligible(session,scope_id,'L2',min_confidence,list(terms),_time_windows=windows,_defer_prepared_body=api.prepared_bodies)
        records.sort(key=lambda row:(-row['score'],row['assertion_id']))
        if len(windows)!=1 or not windows[0].time_unchanged(api.store.clock()):return None
        version=ReaderDatabaseVersion.capture(api.store)
        if not version.matches_prior(dependencies.observation.mutations.version):return None
        builder=EncodedBlockFacts()
        projection=cache.put('internal',version,windows[0],records,_block_facts=builder)
        if projection is None:return None
        proofs=builder.finish(projection)
        if not windows[0].time_unchanged(api.store.clock()):return None
        return cls(api,scope_id,session.principal_id,terms,min_confidence,(api.structural_batch,api.prepared_bodies),dependencies,projection,max_bytes,proofs)

    def refresh(self,session):
        store=self.api.store
        store._authorize(session,self.scope_id,'read')
        version=ReaderDatabaseVersion.capture(store)
        if (session.principal_id!=self.principal_id or self.api.candidate_index is not None
            or self.options!=(self.api.structural_batch,self.api.prepared_bodies)
            or not self.projection.time_unchanged(store.clock())):return None
        # Bind the old full result to exactly the old dependency observation.
        old=self.dependencies.observation.mutations.version;certificate=self.projection.version
        if (old.store is not store or certificate.store is not store or old.connection is not certificate.connection
            or old.transaction is not certificate.transaction or old.data_version!=certificate.data_version or old.changes!=certificate.changes):return None
        current=self.dependencies.advance(session)
        if current is None:return None
        impact=current.affected_since(self.dependencies,session)
        if impact is None:return None
        windows=[]
        records=self.api._eligible(session,self.scope_id,'L2',self.min_confidence,list(self.terms),
                                   _assertion_ids=impact.assertion_ids,_time_windows=windows,_defer_prepared_body=self.api.prepared_bodies)
        if len(windows)!=1:return None
        window=windows[0]
        if not self.projection.time_unchanged(window.evaluated_at.timestamp()):return None
        try:merged=merge_revalidated(self.projection,impact.assertion_ids,records,max_bytes=self.max_bytes,block_proofs=self.block_proofs,_with_facts=True)
        except ProjectionUnavailable:return None
        if merged is None:return None
        proofs=merged.block_proofs;merged=merged.projection
        boundaries=[value for value in (self.projection.next_transition,window.next_transition) if value is not None]
        merged=replace(merged,version=version,evaluated_at=window.evaluated_at,next_transition=min(boundaries) if boundaries else None)
        now=store.clock()
        if (not self.projection.time_unchanged(now) or not window.time_unchanged(now)
            or not ReaderDatabaseVersion.capture(store).matches_prior(version)
            or not version.matches_prior(current.observation.mutations.version)):return None
        store._authorize(session,self.scope_id,'read')
        return replace(self,dependencies=current,projection=merged,block_proofs=proofs)
