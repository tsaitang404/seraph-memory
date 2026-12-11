"""Standalone native L3 source-only refresh; not wired to request defaults."""
from dataclasses import dataclass,field,replace
import math
from .retrieval import Retrieval,normalized
from .reader_version import ReaderDatabaseVersion
from .read_source_impact import SourceEvidenceDependencies
from .read_l3_source_impact import L3SourceImpact
from .read_temporal_span import ReadTemporalSpan
from .read_result_merge import merge_revalidated
from .read_result_proofs import EncodedBlockFacts
from .retrieval_projection import L2ResultProjections,ProjectionUnavailable

@dataclass(frozen=True,slots=True)
class L3SourceRefresh:
    api: object = field(repr=False)
    scope_id: str
    principal_id: str
    terms: tuple = field(repr=False)
    min_confidence: object
    options: tuple
    dependencies: object = field(repr=False)
    projection: object = field(repr=False)
    max_bytes: int
    block_proofs: object = field(default=None,repr=False)
    _query_anchor: tuple = field(default=(),repr=False)

    def _query_key(self):return (self.api,self.scope_id,self.principal_id,self.terms,self.min_confidence,self.options,self.max_bytes)

    def __post_init__(self):
        if not self._query_anchor:object.__setattr__(self,'_query_anchor',self._query_key())

    @staticmethod
    def _options(api):return (api.structural_batch,api.prepared_bodies,api.grouped_structural)

    @classmethod
    def capture(cls,api,session,scope_id,*,query,min_confidence=None,max_bytes=8*1024*1024):
        if type(api) is not Retrieval or api.candidate_index is not None:raise ValueError('Use native canonical retrieval.')
        api.store._authorize(session,scope_id,'read')
        ReaderDatabaseVersion.capture(api.store)
        if (type(query) is not str or not query.strip() or len(query)>500
            or min_confidence is not None and (type(min_confidence) not in (int,float) or not math.isfinite(min_confidence) or not 0<=min_confidence<=1)):
            raise ValueError('Use a canonical query and confidence threshold.')
        cache=L2ResultProjections(max_bytes=max_bytes)
        dependencies=SourceEvidenceDependencies.capture(api.store,session,scope_id)
        if dependencies is None:return None
        terms=tuple(dict.fromkeys(normalized(query).split()))
        with ReadTemporalSpan() as span:
            records=api._search_eligible(session,scope_id,'L3',min_confidence,list(terms))
        interval=span.stable_interval(api.store.clock())
        if interval is None:return None
        records.sort(key=lambda row:(-row['score'],row['assertion_id']))
        version=ReaderDatabaseVersion.capture(api.store)
        if not version.matches_prior(dependencies.observation.mutations.version):return None
        builder=EncodedBlockFacts()
        projection=cache.put('internal-l3',version,interval,records,_block_facts=builder)
        if projection is None or not projection.time_unchanged(api.store.clock()):return None
        return cls(api,scope_id,session.principal_id,terms,min_confidence,cls._options(api),dependencies,projection,max_bytes,builder.finish(projection))

    def refresh(self,session):
        store=self.api.store
        store._authorize(session,self.scope_id,'read')
        checkpoint=self.dependencies.observation.mutations
        if (self._query_anchor!=self._query_key() or checkpoint.scope_id!=self.scope_id
                or checkpoint.principal_id!=self.principal_id):return None
        version=ReaderDatabaseVersion.capture(store)
        if (session.principal_id!=self.principal_id or self.api.candidate_index is not None
            or self.options!=self._options(self.api) or not self.projection.time_unchanged(store.clock())):return None
        old=self.dependencies.observation.mutations.version;certificate=self.projection.version
        if (old.store is not store or certificate.store is not store or old.connection is not certificate.connection
            or old.transaction is not certificate.transaction or old.data_version!=certificate.data_version or old.changes!=certificate.changes):return None
        current=self.dependencies.advance(session)
        if current is None:return None
        impact=L3SourceImpact.between(current,self.dependencies,session)
        if impact is None:return None
        with ReadTemporalSpan(_allow_union_reuse=self.api.grouped_structural) as span:
            records=self.api._eligible(session,self.scope_id,'L3',self.min_confidence,list(self.terms),_assertion_ids=impact.accepted_assertion_ids,_grouped=self.api.grouped_structural)
        interval=span.stable_interval(store.clock())
        if interval is None or not self.projection.time_unchanged(interval.evaluated_at.timestamp()):return None
        try:result=merge_revalidated(self.projection,impact.accepted_assertion_ids,records,max_bytes=self.max_bytes,block_proofs=self.block_proofs,_with_facts=True)
        except ProjectionUnavailable:return None
        if result is None:return None
        boundaries=[value for value in (self.projection.next_transition,interval.next_transition) if value is not None]
        merged=replace(result.projection,version=version,evaluated_at=interval.evaluated_at,next_transition=min(boundaries) if boundaries else None)
        now=store.clock()
        if (not span.safe_through(now) or not self.projection.time_unchanged(now)
            or not ReaderDatabaseVersion.capture(store).matches_prior(version)
            or not version.matches_prior(current.observation.mutations.version)):return None
        store._authorize(session,self.scope_id,'read')
        return replace(self,dependencies=current,projection=merged,block_proofs=result.block_proofs)
