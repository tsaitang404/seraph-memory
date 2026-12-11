"""Immutable revision/generation-bound embeddings with shared retrieval guards."""
import json
import math
from dataclasses import dataclass
from .core import fail, text, revision, digest, encode
from .models import ModelConfiguration, ModelTransport
from .retrieval import Retrieval
from .privacy import credential_like

_NUMBER_TYPES=frozenset((int,float))


def _hybrid_options(use_semantic,limit,candidate_limit):
    if type(use_semantic) is not bool or type(limit) is not int or not 1<=limit<=100 or type(candidate_limit) is not int or not 1<=candidate_limit<=100 or (use_semantic and candidate_limit<limit):
        fail('INPUT_INVALID','Use an explicit semantic switch and bounded candidate limit at least as large as result limit.')


@dataclass(frozen=True,repr=False)
class _PreparedSemanticRead:
    """Host-only mathematical input, never an authorization or result cache."""
    principal_id:str
    scope_id:str
    query:str
    layer:str
    limit:int
    min_confidence:float|None
    fusion_candidates:int|None
    model_revision:int
    embedding_generation:int
    dimensions:int
    query_vector:tuple


def unit_vector(values, dimensions):
    try:
        # Exact numeric types still exclude bool and numeric subclasses. The
        # built-in map/set traversal avoids a Python generator per component.
        if not isinstance(values,list) or len(values)!=dimensions or not set(map(type,values)).issubset(_NUMBER_TYPES):
            raise ValueError()
        # hypot is finite only when every numeric component is finite; it
        # also preserves the existing overflow-safe norm and division order.
        norm=math.hypot(*values)
        if not math.isfinite(norm) or norm<=0: raise ValueError()
        return [value/norm for value in values]
    except (TypeError,ValueError,OverflowError):
        fail('VECTOR_INVALID','Vector dimensions and finite nonzero norm must match configuration.')


class VectorIndex:
    def __init__(self, store, *, transport=None, candidate_index=None, numeric_facts=None, numeric_kernel=None):
        from .vector_numeric_facts import VectorNumericFacts
        from .numeric_kernel import NativeNumericKernel
        if numeric_facts is not None and type(numeric_facts) is not VectorNumericFacts:
            raise ValueError('Use an explicit native numeric-fact cache.')
        if numeric_kernel is not None and type(numeric_kernel) is not NativeNumericKernel:
            raise ValueError('Use an explicit native numeric kernel.')
        self.store=store
        self.numeric_facts=numeric_facts
        self.numeric_kernel=numeric_kernel
        self.retrieval=Retrieval(store,candidate_index=candidate_index)
        self.transport=ModelTransport() if transport is None else transport
        self.configuration=ModelConfiguration(store)

    def _vector_rows(self, scope_id, records, generation):
        """Bounded exact-revision lookups inside the caller's authorized snapshot."""
        for start in range(0, len(records), 64):
            batch=records[start:start+64]
            keys=[(record['assertion_id'],record['revision']) for record in batch]
            parameters=[value for key in keys for value in key]
            rows=self.store.db.execute(
                'WITH requested(assertion_id,assertion_revision) AS (VALUES '+
                ','.join('(?,?)' for _ in keys)+') '+
                'SELECT v.* FROM requested q JOIN assertion_vectors v '+
                'ON v.assertion_id=q.assertion_id AND v.assertion_revision=q.assertion_revision '+
                'WHERE v.scope_id=? AND v.embedding_generation=?',
                (*parameters,scope_id,generation)).fetchall()
            indexed={(row['assertion_id'],row['assertion_revision']):row for row in rows}
            for record,key in zip(batch,keys):
                yield record,indexed.get(key)

    def _configuration(self, session, scope, expected=None):
        config=self.configuration.get(session,scope)
        if config['values'] is None: fail('MODEL_UNCONFIGURED','No independent model is configured.')
        if expected is not None and config['revision']!=expected:
            fail('REVISION_CONFLICT','Model configuration changed before vector commit.')
        return config

    def _model_input(self,scope,record):
        # Recall filtering after indexing is too late: check before every egress
        # and recheck before committing the result. Shared valid evidence remains
        # usable when one of several independent sources was withdrawn.
        if record.get('content_suppressed'):fail('SOURCE_USE_BLOCKED','Stopped knowledge cannot be embedded')
        from .knowledge_lifecycle import withdrawn
        if withdrawn(self.store,scope,record['assertion_id']):fail('KNOWLEDGE_RETRACTED','Withdrawn knowledge cannot be sent for embedding')
        if credential_like(encode(record['body'])):
            fail('CREDENTIAL_CONTENT','Credential-marked knowledge cannot be sent for embedding.')
        from .endpoint_review_dependencies import _check_in_snapshot
        if not _check_in_snapshot(self.store,scope,record['assertion_id'],record['revision'])['applicable']:
            fail('ENDPOINT_REVIEW_INACTIVE','Required endpoint approval no longer admits this embedding input.')
        from .trust import EvidenceTrust
        trust=EvidenceTrust(self.store);retrieval=self.retrieval
        for evidence in record['evidence']:
            row=self.store.db.execute('SELECT current_revision FROM sources WHERE scope_id=? AND id=?',(scope,evidence['source_id'])).fetchone()
            if row and retrieval._source_eligible(scope,evidence['source_id'],evidence['source_revision'],row[0],trust):return
        fail('SOURCE_REVIEW_REQUIRED','No current eligible source supports this embedding input.')

    def build(self, session, scope_id, assertion_id, *, expected_assertion_revision, expected_model_revision, operation_id, assertion_revision=None):
        return self._build(session,scope_id,assertion_id,expected_assertion_revision=expected_assertion_revision,expected_model_revision=expected_model_revision,operation_id=operation_id,assertion_revision=assertion_revision)

    def _build(self, session, scope_id, assertion_id, *, expected_assertion_revision, expected_model_revision, operation_id, assertion_revision=None, complete=None):
        revision(expected_assertion_revision);revision(expected_model_revision)
        target_revision=expected_assertion_revision if assertion_revision is None else revision(assertion_revision)
        if not isinstance(operation_id,str) or operation_id != operation_id.strip():
            fail('INPUT_INVALID','Operation ID must not contain surrounding whitespace.')
        operation_id=text(operation_id,'operation_id')
        payload=dict(assertion_id=assertion_id,expected_assertion_revision=expected_assertion_revision,expected_model_revision=expected_model_revision,assertion_revision=assertion_revision)
        fingerprint=digest({'kind':'vector.build','scope_id':scope_id,'payload':payload})
        with self.store.transaction():
            principal=self.store._authorize(session,scope_id,'write')
            self.store._authorize(session,scope_id,'read')
            previous=self.store.db.execute('SELECT * FROM operations WHERE workspace_id=? AND principal_id=? AND operation_id=?',(principal['workspace_id'],principal['id'],operation_id)).fetchone()
            if previous:
                if previous['input_digest']!=fingerprint: fail('OPERATION_REUSED','Vector operation identity was reused.')
                result=json.loads(previous['result_json'])
                return result if complete is None else complete(lambda:result)
            config=self._configuration(session,scope_id,expected_model_revision)
            record=self.store.get_assertion(session,scope_id,assertion_id,target_revision)
            if record['current_revision']!=expected_assertion_revision:
                fail('REVISION_CONFLICT','Knowledge changed before embedding.')
            self._check_target(scope_id,assertion_id,target_revision,expected_assertion_revision)
            self._model_input(scope_id,record)
            content=record['body']['text']
            cached=self.store.db.execute('SELECT input_digest FROM assertion_vectors WHERE scope_id=? AND assertion_id=? AND assertion_revision=? AND embedding_generation=?',
                (scope_id,assertion_id,target_revision,config['embedding_generation'])).fetchone()
        # Network runs outside database locks. Commit rechecks identity, version and grants.
        dimensions=config['values']['embedding']['dimensions']
        vector=None if cached else unit_vector(self.transport.embedding(config['values'],texts=[content])[0],dimensions)
        def action():
            self._configuration(session,scope_id,expected_model_revision)
            fresh=self.store.get_assertion(session,scope_id,assertion_id)
            if fresh['current_revision']!=expected_assertion_revision:
                fail('REVISION_CONFLICT','Knowledge changed while embedding.')
            self._check_target(scope_id,assertion_id,target_revision,expected_assertion_revision)
            self._model_input(scope_id,self.store.get_assertion(session,scope_id,assertion_id,target_revision))
            old=self.store.db.execute('SELECT input_digest FROM assertion_vectors WHERE scope_id=? AND assertion_id=? AND assertion_revision=? AND embedding_generation=?',
                (scope_id,assertion_id,target_revision,config['embedding_generation'])).fetchone()
            content_hash=digest(content)
            if old and old['input_digest']!=content_hash: fail('VECTOR_INTEGRITY','Existing vector input differs.')
            if not old:
                if vector is None: fail('VECTOR_INTEGRITY','Cached vector is unavailable.')
                self.store.db.execute('INSERT INTO assertion_vectors VALUES (?,?,?,?,?,?,?,?,?,?)',
                    (scope_id,assertion_id,target_revision,config['embedding_generation'],expected_model_revision,content_hash,dimensions,encode(vector),self.store.clock(),operation_id))
                self.store._event(scope_id,'assertion',assertion_id,target_revision,'vector.indexed',operation_id)
            return {'assertion_id':assertion_id,'revision':target_revision,'embedding_generation':config['embedding_generation'],'indexed':True}
        commit=lambda:self.store._command(session,scope_id,'write',operation_id,'vector.build',payload,action)
        return commit() if complete is None else complete(commit)

    def _check_target(self, scope, assertion, target, current):
        if target==current: return
        accepted=self.store.db.execute("SELECT 1 FROM acceptances WHERE scope_id=? AND assertion_id=? AND accepted_revision=? AND status='accepted'",(scope,assertion,target)).fetchone()
        if not accepted: fail('REVISION_CONFLICT','Historical vector target is no longer the accepted L3 revision.')

    def hybrid_search(self,session,scope_id,*,query,layer='L2',limit=20,min_confidence=None,use_semantic=False,candidate_limit=50):
        _hybrid_options(use_semantic,limit,candidate_limit)
        if not use_semantic:
            lexical=self.retrieval.search(session,scope_id,query=query,layer=layer,limit=limit,min_confidence=min_confidence)
            return {**lexical,'schema':'seraph.hybrid-search/1','scope_id':scope_id,'model_called':False,'score_type':'lexical_occurrences','score_is_confidence':False,
                'total_kind':'lexical_matches','complete_recall':False,'requires_refresh_before_reuse':True,'read_only':True,'pagination_tool':'memory_search'}
        return self._search(session,scope_id,query=query,layer=layer,limit=limit,min_confidence=min_confidence,fusion_candidates=candidate_limit)

    def search(self, session, scope_id, *, query, layer='L2', limit=20, min_confidence=None):
        return self._search(session,scope_id,query=query,layer=layer,limit=limit,min_confidence=min_confidence)

    def _search(self,session,scope_id,*,query,layer,limit,min_confidence,fusion_candidates=None):
        prepared=self._prepare_search(session,scope_id,query=query,layer=layer,limit=limit,
                                      min_confidence=min_confidence,fusion_candidates=fusion_candidates)
        return self._finish_search(session,prepared)

    def _prepare_search(self,session,scope_id,*,query,layer='L2',limit=20,min_confidence=None,fusion_candidates=None):
        query=text(query,'query',500)
        if credential_like(query):fail('CREDENTIAL_CONTENT','Do not send credential-marked queries to an embedding provider.')
        if layer not in ('L2','L3') or type(limit) is not int or not 1<=limit<=100:
            fail('INPUT_INVALID','Invalid semantic retrieval layer or limit.')
        if min_confidence is not None and (type(min_confidence) not in (int,float) or not math.isfinite(min_confidence) or not 0<=min_confidence<=1):
            fail('INPUT_INVALID','Invalid confidence threshold.')
        with self.store.transaction(read_only=True):
            config=self._configuration(session,scope_id)
            enclosing_transaction=self.store._depth>1
        if enclosing_transaction:fail('MODEL_TRANSACTION','Semantic query embedding requires no enclosing database transaction.')
        dimensions=config['values']['embedding']['dimensions']
        query_vector=unit_vector(self.transport.embedding(config['values'],texts=[query])[0],dimensions)
        return _PreparedSemanticRead(session.principal_id,scope_id,query,layer,limit,min_confidence,
                                     fusion_candidates,config['revision'],config['embedding_generation'],
                                     dimensions,tuple(query_vector))

    def _finish_search(self,session,prepared):
        if type(prepared) is not _PreparedSemanticRead or prepared.principal_id!=session.principal_id:
            fail('INPUT_INVALID','Use a native prepared query for the same calling identity.')
        scope_id=prepared.scope_id;query=prepared.query;layer=prepared.layer;limit=prepared.limit
        min_confidence=prepared.min_confidence;fusion_candidates=prepared.fusion_candidates
        dimensions=prepared.dimensions;query_vector=prepared.query_vector
        with self.store.transaction(read_only=True):
            self.store._authorize(session,scope_id,'read')
            config=self._configuration(session,scope_id,prepared.model_revision)
            if config['embedding_generation']!=prepared.embedding_generation or config['values']['embedding']['dimensions']!=dimensions:
                fail('REVISION_CONFLICT','Embedding space changed before the read snapshot.')
            eligible=self.retrieval._eligible(session,scope_id,layer,min_confidence)
            found=[]
            for record,row in self._vector_rows(scope_id,eligible,config['embedding_generation']):
                if not row: continue
                if row['input_digest']!=digest(record['body']['text']) or row['dimensions']!=dimensions:
                    fail('VECTOR_INTEGRITY','Stored embedding provenance differs from current knowledge.')
                if self.numeric_facts is None:vector=unit_vector(json.loads(row['vector_json']),dimensions)
                else:
                    vector=self.numeric_facts.vector((scope_id,record['assertion_id'],record['revision'],config['embedding_generation']),
                                                     row['vector_json'],dimensions,unit_vector)
                score=(max(-1.,min(1.,math.fsum(a*b for a,b in zip(query_vector,vector))))
                       if self.numeric_kernel is None else self.numeric_kernel.score(query_vector,vector))
                found.append({**record,'score':score})
            found.sort(key=lambda r:(-r['score'],r['assertion_id']))
            from .retrieval_identity import identity_epoch,annotate_page
            has_identity=identity_epoch(self.store,scope_id) is not None
            if fusion_candidates is not None:
                # Both rankings share this post-network transaction and the same eligibility guards.
                lexical=self.retrieval.search(session,scope_id,query=query,layer=layer,limit=fusion_candidates,min_confidence=min_confidence)
                merged={}
                for method,rows in (('lexical',lexical['items']),('semantic',found[:fusion_candidates])):
                    for rank,record in enumerate(rows,1):
                        key=(record['assertion_id'],record['revision'])
                        if key not in merged:merged[key]={**record,'score':0.,'retrieval':{}}
                        candidate=merged[key];candidate['score']+=1./(60+rank)
                        candidate['retrieval'][method]={'rank':rank,'score':record['score'],'score_type':'lexical_occurrences' if method=='lexical' else 'cosine'}
                ranked=sorted(merged.values(),key=lambda r:(-r['score'],r['assertion_id'],r['revision']))
                before_coalescence=len(ranked)
                if layer=='L2':
                    from .coalescence_routing import CoalescenceRouting
                    ranked=CoalescenceRouting(self.store).filter_l2(session,scope_id,ranked)
                coalesced=before_coalescence-len(ranked)
                return {'schema':'seraph.hybrid-search/1','scope_id':scope_id,'items':annotate_page(self.store,scope_id,ranked[:limit],session=session) if has_identity else ranked[:limit],'total':len(ranked),'total_kind':'ranked_candidate_union',
                    'method':'reciprocal_rank_fusion','rrf_k':60,'score_type':'reciprocal_rank','score_is_confidence':False,
                    'model_called':True,'model_revision':config['revision'],'embedding_generation':config['embedding_generation'],'layer':layer,
                    'eligible':len(eligible),'unindexed':len(eligible)-len(found),'lexical_total':lexical['total'],'semantic_total':len(found),
                    'candidate_limit_per_method':fusion_candidates,'candidates_truncated':lexical['next_cursor'] is not None or len(found)>fusion_candidates,
                    'results_truncated':len(ranked)>limit,'complete_recall':False,'requires_refresh_before_reuse':True,'read_only':True,**({'coalesced':coalesced} if coalesced else {})}
            indexed=len(found)
            if layer=='L2':
                from .coalescence_routing import CoalescenceRouting
                found=CoalescenceRouting(self.store).filter_l2(session,scope_id,found)
            coalesced=indexed-len(found)
            return {'items':annotate_page(self.store,scope_id,found[:limit],session=session) if has_identity else found[:limit],'total':len(found),'eligible':len(eligible),'unindexed':len(eligible)-indexed,
                    'method':'cosine','model_revision':config['revision'],'embedding_generation':config['embedding_generation'],'layer':layer,**({'coalesced':coalesced} if coalesced else {})}


    def run_one(self, session, scope_id, *, lease_seconds=600):
        from .queue import JobQueue
        from .core import PlatformError
        queue=JobQueue(self.store)
        with self.store.transaction():
            self.store._authorize(session,scope_id,'read');self.store._authorize(session,scope_id,'write')
            job=queue.claim(session,scope_id,kinds=['knowledge.embed'],lease_seconds=lease_seconds)
            if job is None: return {'state':'idle'}
        payload=job['payload']
        def complete(commit):
            with self.store.transaction():
                self.store._authorize(session,scope_id,'read');self.store._authorize(session,scope_id,'write')
                return queue.complete(session,scope_id,job['id'],job['fencing_token'],result=payload,effect=commit)
        try:
            return self._build(session,scope_id,payload['assertion_id'],
                expected_assertion_revision=payload['expected_assertion_revision'],expected_model_revision=payload['expected_model_revision'],
                assertion_revision=payload.get('assertion_revision'),operation_id=f"embedding:{job['id']}",complete=complete)
        except PlatformError as exc:
            if exc.code=='STALE_LEASE': raise
            with self.store.transaction():
                self.store._authorize(session,scope_id,'read')
                if not queue._versions(scope_id,job['input_versions']): return complete(lambda:None)
                return queue.retry(session,scope_id,job['id'],job['fencing_token'],error_code=exc.code,
                    retryable=exc.code in ('MODEL_RATE_LIMIT','MODEL_UNAVAILABLE'))
