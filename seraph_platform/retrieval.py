"""Deterministic lexical retrieval over authorized current database revisions.

This baseline does not claim semantic/vector search. Results retain evidence and
L3 acceptance revision separately from the current L2 candidate revision.
"""
import base64
import hashlib
from itertools import islice
from functools import lru_cache
import json
import unicodedata
from .core import fail, digest
from .privacy import credential_like_json
from .retrieval_time import TemporalEligibility


def normalized(value):
    return ' '.join(unicodedata.normalize('NFKC', value).casefold().split())


def results_digest(records):
    """Hash canonical read results without applying the command payload limit.

    Encode bounded batches, preserving canonical array bytes and existing
    cursors without allocating a second serialization of the full result set.
    """
    result = hashlib.sha256()
    encoder = json.JSONEncoder(ensure_ascii=False, sort_keys=True,
                               separators=(',', ':'), allow_nan=False)
    result.update(b'[')
    iterator = iter(records)
    first = True
    while batch := list(islice(iterator, 64)):
        if not first:result.update(b',')
        first = False
        # Strip only the outer array delimiters; nested values and escaped
        # strings retain exactly the canonical JSON representation.
        from .read_result_encoding import encode_result_batch
        result.update(encode_result_batch(batch,encoder)[1:-1].encode('utf-8'))
    result.update(b']')
    return result.hexdigest()


@lru_cache(maxsize=16)
def _canonical_query(layer, *, structural=False, prepared=False, evidence_hints=False,subject_first=False):
    if type(subject_first) is not bool or subject_first and not structural:
        raise ValueError('Subject-first lookup requires a structural query.')
    managed_sql = ('''EXISTS(SELECT 1 FROM promotion_records p WHERE p.scope_id=a.scope_id
                       AND p.assertion_id=a.id AND p.acceptance_revision=c.revision)'''
                   if layer=='L3' and not structural else '0')
    review_sql = ',v.evidence_json AS review_evidence_json' if layer=='L3' and not structural else ''
    if evidence_hints and (layer!='L2' or structural or not prepared):
        raise ValueError('Evidence hints require ordinary prepared L2 reads.')
    evidence_sql=evidence_join=''
    if evidence_hints:
        evidence_sql=',em.edge_count AS evidence_count,em.source_id AS evidence_source_id,em.source_revision AS evidence_source_revision,es.current_revision AS evidence_current_revision'
        evidence_join=' LEFT JOIN read_evidence_payloads em ON em.scope_id=r.scope_id AND em.assertion_id=r.assertion_id AND em.assertion_revision=r.revision LEFT JOIN sources es ON es.id=em.source_id AND es.scope_id=em.scope_id'
    prepared_sql=prepared_join=''
    if prepared:
        fields=('credential_content','body_lexical_text','subject_id','object_entity_id','valid_from','valid_until')
        prepared_sql=','+','.join('pb.'+field+' AS prepared_'+field for field in fields)
        prepared_join=' LEFT JOIN read_body_payloads pb ON pb.scope_id=r.scope_id AND pb.assertion_id=r.assertion_id AND pb.assertion_revision=r.revision'
    body_sql="CASE WHEN pb.credential_content=1 THEN NULL ELSE COALESCE(pb.canonical_json,r.body_json) END" if prepared else 'r.body_json'
    slim=prepared and layer=='L2' and not structural
    accepted_sql='' if slim else ',c.accepted_revision'
    review_version_sql='' if slim else ',v.revision AS review_revision'
    managed_select_sql='' if slim else ','+managed_sql+' AS managed'
    sql = f'''SELECT a.id,a.current_revision{accepted_sql},c.revision AS acceptance_revision,c.status,
                    r.revision,{body_sql} AS body_json,v.assertion_revision AS reviewed_revision,v.status AS review_status,v.confidence{review_version_sql}{review_sql}{managed_select_sql}{prepared_sql}{evidence_sql}'''
    head='c.accepted_revision' if layer == 'L3' else 'a.current_revision'
    if subject_first:
        # These callers add scope and subject predicates on r. Keep that
        # selective canonical revision lookup outermost: a scope-wide head
        # covering index must not turn it into one lookup per unrelated head.
        sql+=' FROM assertion_revisions r INDEXED BY assertion_subject_revisions CROSS JOIN assertions a LEFT JOIN acceptances c ON c.assertion_id=a.id'
    else:
        sql+=' FROM assertions a LEFT JOIN acceptances c ON c.assertion_id=a.id JOIN assertion_revisions r ON r.assertion_id=a.id AND r.revision='+head
    sql += ' LEFT JOIN review_revisions v ON v.assertion_id=a.id AND v.assertion_revision=r.revision AND v.revision=(SELECT MAX(rv.revision) FROM review_revisions rv WHERE rv.assertion_id=a.id AND rv.assertion_revision=r.revision)'+prepared_join+evidence_join+' WHERE a.scope_id=?'
    if subject_first:sql+=' AND a.id=r.assertion_id AND r.revision='+head
    return sql


@lru_cache(maxsize=8)
def _structural_query(subject_count):
    """Cache immutable SQL templates only, never scope/data/authorization."""
    parts=[]
    for _ in range(subject_count):
        for layer in ('L2','L3'):
            base=_canonical_query(layer,structural=True,subject_first=True)
            parts.append("SELECT * FROM (SELECT ? AS batch_subject,? AS batch_layer,"+base[len('SELECT '):]+" AND r.scope_id=? AND json_extract(r.body_json,'$.subject_id')=? LIMIT 501)")
    return ' UNION ALL '.join(parts)


def _prepared_term_filter(terms, names, *, _normalized_names=None):
    """Conservative SQL rejection only; native matching and all gates still run.

    Use complete normalized names from this read snapshot, never persisted name
    eligibility. If name bindings exceed the budget, skip filtering entirely.
    Missing derived rows pass through to canonical decoding.
    """
    normalized_names={key:normalized(name) for key,name in names.items()} if _normalized_names is None else _normalized_names
    clauses=[];params=[];binding_bytes=0
    for term in terms:
        ids=[key for key,name in normalized_names.items() if term in name]
        clause='instr(pb.body_lexical_text,?)>0';params.append(term)
        if ids:
            if len(ids)>4096:return '',()
            encoded=json.dumps(ids,ensure_ascii=False,separators=(',',':'))
            binding_bytes+=2*len(encoded.encode('utf-8'))
            if binding_bytes>1024*1024:return '',()
            clause+=' OR pb.subject_id IN (SELECT value FROM json_each(?)) OR pb.object_entity_id IN (SELECT value FROM json_each(?))'
            params.extend((encoded,encoded))
        clauses.append('('+clause+')')
    if not clauses:return '',()
    return ' AND (pb.credential_content IS NULL OR (pb.credential_content=0 AND '+' AND '.join(clauses)+'))',tuple(params)


class _StructuralRows:
    """Bounded native row batches, owned by one parent read iterator/snapshot."""
    SUBJECTS = 8
    BODY_BYTES = 2 * 1024 * 1024
    HASH_ENTRIES = 512

    def __init__(self,store,scope,rows,*,signatures=False):
        self.store=store;self.scope=scope;self.subjects=[];self.positions={};self.group=None;self.cached=None;self.failed=set()
        self.signatures=signatures;self.hashes={}
        self.token=store._transaction_token;self.changes=store.db.total_changes
        for row in rows:
            try:subject=json.loads(row['body_json']).get('subject_id')
            except (ValueError,AttributeError):continue
            if isinstance(subject,str) and subject not in self.positions:
                self.positions[subject]=len(self.subjects);self.subjects.append(subject)

    def rows(self,layer,subject):
        if (self.token is None or self.store._transaction_token is not self.token
            or self.store.db.total_changes!=self.changes or not self.store.db.in_transaction
            or subject not in self.positions):return None
        group=self.positions[subject]//self.SUBJECTS
        if group in self.failed:return None
        if group!=self.group:
            self.group=group;self.cached=None;self.hashes={}
            subjects=self.subjects[group*self.SUBJECTS:(group+1)*self.SUBJECTS]
            arguments=[]
            for current in subjects:
                for level in ('L2','L3'):
                    arguments.extend((current,level,self.scope,self.scope,current))
            cached={(level,key):[] for key in subjects for level in ('L2','L3')};size=0
            cursor=self.store.db.execute(_structural_query(len(subjects)),arguments)
            try:
                for row in cursor:
                    size+=len(row['body_json'].encode('utf-8'))
                    if size>self.BODY_BYTES:
                        self.failed.add(group);break
                    cached[(row['batch_layer'],row['batch_subject'])].append(row)
                    if self.signatures and len(self.hashes)<self.HASH_ENTRIES:
                        self.hashes.setdefault((row['id'],row['revision']),[None,None])
                else:self.cached=cached
            finally:cursor.close()
        return None if self.cached is None else self.cached[(layer,subject)]

    def comparison_hashes(self,store,scope,record):
        # Pure digests of immutable revisions only, never qualification. The
        # key must actually occur in this bounded raw batch in this snapshot.
        if (not self.signatures or self.cached is None or store is not self.store or scope!=self.scope
                or not getattr(store,'_reader',False) or self.token is None
                or store._transaction_token is not self.token or not store.db.in_transaction
                or store.db.total_changes!=self.changes):return None
        return self.hashes.get((record['assertion_id'],record['revision']))


class Retrieval:
    def __init__(self, store, *, candidate_index=None, structural_batch=False, result_projection=False, prepared_bodies=False, source_refresh=False, grouped_structural=False,l3_projection=False,l3_source_refresh=False):
        self.store = store
        if type(grouped_structural) is not bool or (grouped_structural and (not getattr(store,'_reader',False) or candidate_index is not None)):
            raise ValueError('Grouped structural reads require an explicit native reader opt-in without a candidate index.')
        self.grouped_structural=grouped_structural
        if (type(source_refresh) is not bool or source_refresh and (not getattr(store,'_reader',False) or result_projection or candidate_index is not None)):
            raise ValueError('Source refresh requires an exclusive native reader opt-in without another projection or candidate index.')
        self._source_refresh=None
        if source_refresh:
            from .read_l2_refresh_slot import SourceRefreshSlot
            self._source_refresh=SourceRefreshSlot()
        if type(prepared_bodies) is not bool or (prepared_bodies and not getattr(store,'_reader',False)):
            raise ValueError('Prepared body reads require an explicit native read-only reader opt-in.')
        self.prepared_bodies=prepared_bodies
        if type(result_projection) is not bool or (result_projection and not getattr(store,'_reader',False)):
            raise ValueError('Result projections require an explicit native read-only reader opt-in.')
        from .retrieval_projection import L2ResultProjections
        self._projection = L2ResultProjections() if result_projection else None
        if type(l3_projection) is not bool or (l3_projection and (not getattr(store,'_reader',False) or candidate_index is not None)):
            raise ValueError('L3 projections require an explicit native reader opt-in without a candidate index.')
        self._l3_projection=L2ResultProjections() if l3_projection else None
        if type(l3_source_refresh) is not bool or (l3_source_refresh and (not getattr(store,'_reader',False) or candidate_index is not None or l3_projection)):
            raise ValueError('L3 refresh requires an exclusive native reader opt-in without another L3 projection or candidate index.')
        self._l3_source_refresh=None
        if l3_source_refresh:
            from .read_l3_refresh_slot import L3RefreshSlot
            self._l3_source_refresh=L3RefreshSlot()
        if type(structural_batch) is not bool:raise ValueError('Structural batch opt-in must be boolean.')
        self.structural_batch=structural_batch
        if candidate_index is not None and getattr(candidate_index,'store',None) is not store:
            raise ValueError('Candidate index must use the same store and transaction.')
        # Trusted host opt-in only. Authorization and canonical gates remain
        # inside the read transaction; unsuitable candidates require full scan.
        self.candidate_index = candidate_index

    def search(self, session, scope_id, *, query, layer='L2', limit=20, cursor=None, min_confidence=None):
        if not isinstance(query, str) or not query.strip() or len(query) > 500:
            fail('INPUT_INVALID', 'A query of 1 to 500 characters is required.')
        if layer not in ('L2', 'L3') or type(limit) is not int or not 1 <= limit <= 100:
            fail('INPUT_INVALID', 'Invalid retrieval layer or page size.')
        import math
        if min_confidence is not None and (type(min_confidence) not in (int,float) or not math.isfinite(min_confidence) or not 0 <= min_confidence <= 1):
            fail('INPUT_INVALID', 'Confidence threshold must be between zero and one.')
        terms = list(dict.fromkeys(normalized(query).split()))
        query_digest = digest({'scope': scope_id, 'query': normalized(query), 'layer': layer, 'limit': limit, 'min_confidence': min_confidence})
        with self.store.transaction(read_only=True):
            self.store._authorize(session, scope_id, 'read')
            watermark = self.store.db.execute("SELECT COALESCE(MAX(sequence),0) FROM outbox WHERE scope_id=? AND aggregate_type NOT IN ('profile_preset','profile_file','profile_selection','profile_delivery','skill_git','forgetting_request','context_pins','resident_summary','resident_policy')", (scope_id,)).fetchone()[0]
            offset = 0
            page = None
            if cursor is not None:
                try:
                    if not isinstance(cursor, str) or len(cursor) > 2000: raise ValueError()
                    page = json.loads(base64.b64decode(cursor.encode('ascii'), altchars=b'-_', validate=True))
                    if set(page) != {'offset', 'watermark', 'query_digest', 'results_digest'} or type(page['offset']) is not int or page['offset'] < 0: raise ValueError()
                except (ValueError, TypeError, UnicodeError):
                    fail('INPUT_INVALID', 'Invalid retrieval cursor.')
                if page['query_digest'] != query_digest or page['watermark'] != watermark:
                    fail('CURSOR_STALE', 'Query or knowledge changed; restart pagination.')
                offset = page['offset']
            projection=None;version=None;windows=[]
            identity_heads=(self.store.db.execute('SELECT 1 FROM entity_redirect_heads WHERE scope_id=? LIMIT 1',(scope_id,)).fetchone() is not None
                or self.store.db.execute('SELECT 1 FROM assertion_interpretations WHERE scope_id=? LIMIT 1',(scope_id,)).fetchone() is not None)
            result_cache=self._l3_projection if layer=='L3' else self._projection
            if self._source_refresh is not None and layer=='L2' and not identity_heads:
                projection=self._source_refresh.get(self,session,scope_id,query=query,query_digest=query_digest,min_confidence=min_confidence)
            if self._l3_source_refresh is not None and layer=='L3' and not identity_heads:
                projection=self._l3_source_refresh.get(self,session,scope_id,query=query,query_digest=query_digest,min_confidence=min_confidence)
            if result_cache is not None:
                from .reader_version import ReaderDatabaseVersion
                version=ReaderDatabaseVersion.capture(self.store)
                projection=result_cache.get((session.principal_id,query_digest),version,self.store.clock())
            if projection is not None:
                from .retrieval_projection import ProjectionUnavailable
                try:
                    items=projection.page(offset,limit);total=projection.record_count;result_hash=projection.result_hash
                except ProjectionUnavailable:
                    if self._source_refresh is not None and layer=='L2':self._source_refresh.discard()
                    elif self._l3_source_refresh is not None and layer=='L3':self._l3_source_refresh.discard()
                    else:result_cache.decode_failed((session.principal_id,query_digest))
                    projection=None
            if projection is None:
                if version is not None and layer=='L3':
                    from .read_temporal_span import ReadTemporalSpan
                    with ReadTemporalSpan() as span:
                        found=self._search_eligible(session,scope_id,layer,min_confidence,terms)
                    interval=span.stable_interval(self.store.clock())
                    if interval is not None:windows.append(interval)
                elif version is None:found=self._search_eligible(session,scope_id,layer,min_confidence,terms)
                else:found=self._eligible(session,scope_id,layer,min_confidence,terms,_time_windows=windows,_defer_prepared_body=self.prepared_bodies)
                if layer=='L2':
                    from .coalescence_routing import CoalescenceRouting
                    found=CoalescenceRouting(self.store).filter_l2(session,scope_id,found)
                found.sort(key=lambda r: (-r['score'], r['assertion_id']))
                total=len(found);items=found[offset:offset+limit]
                if version is not None and len(windows)==1:
                    projection=result_cache.put((session.principal_id,query_digest),version,windows[0],found)
                result_hash=projection.result_hash if projection is not None else results_digest(found)
            from .retrieval_identity import identity_epoch,annotate_page
            identity_version=identity_epoch(self.store,scope_id)
            if identity_version is not None:result_hash=digest([result_hash,identity_version])
            if page is not None and page['results_digest'] != result_hash:
                fail('CURSOR_STALE', 'Eligible knowledge changed; restart pagination.')
            next_cursor = None
            if offset + limit < total:
                next_cursor = base64.urlsafe_b64encode(json.dumps({'offset': offset+limit, 'watermark': watermark, 'query_digest': query_digest, 'results_digest': result_hash}, sort_keys=True).encode()).decode()
            from .read_result_encoding import materialize_record
            items=[materialize_record(record) for record in items]
            if identity_version is not None:items=annotate_page(self.store,scope_id,items,session=session)
            return {'items': items, 'total': total, 'next_cursor': next_cursor,
                    'watermark': watermark, 'method': 'lexical', 'layer': layer}


    def _search_eligible(self,session,scope_id,layer,min_confidence,terms):
        options={'_defer_prepared_body':self.prepared_bodies}
        token=self.store._transaction_token
        if not (self.grouped_structural and layer=='L3' and token is not None
                and self.store.db.in_transaction):
            return self._eligible(session,scope_id,layer,min_confidence,terms,**options)
        from .core import _authority
        from .read_temporal_span import ReadTemporalSpan
        from threading import get_ident
        changes=self.store.db.total_changes;ceiling=_authority.get();thread=get_ident()
        with ReadTemporalSpan(_allow_union_reuse=True) as span:
            found=self._eligible(session,scope_id,layer,min_confidence,terms,_grouped=True,**options)
        stable=span.safe_through(self.store.clock())
        # No retained proof or candidate result crosses this search/snapshot.
        # Errors propagate normally; only an uncertified successful traversal
        # falls back once to a fresh complete native evaluation.
        if (stable and self.store._transaction_token is token and self.store.db.in_transaction
                and self.store.db.total_changes==changes and _authority.get()==ceiling
                and get_ident()==thread):return found
        return self._eligible(session,scope_id,layer,min_confidence,terms,**options)

    def _source_eligible(self,scope_id,source_id,source_revision,current_revision,trust=None):
        from .trust import EvidenceTrust
        trust=EvidenceTrust(self.store) if trust is None else trust
        if source_revision!=current_revision or trust.lineage(scope_id,source_id,source_revision)['invalid_ancestor']:
            return False
        suppressed = self.store.db.execute('''SELECT 1 FROM trilium_notes n
            JOIN migration_decision_heads h ON h.batch_id=n.batch_id AND (h.review_id='note:'||n.note_id OR h.review_id='invalid:note:'||n.note_id)
            JOIN migration_decision_events e ON e.id=h.event_id
            WHERE n.scope_id=? AND n.source_id=? AND e.action IN ('historical','retract') LIMIT 1''', (scope_id, source_id)).fetchone()
        return not bool(suppressed)

    def _candidate_evidence(self, sql, params, scope_id, *, _rows=None):
        """Lazily prefetch edges for at most 128 candidate revisions per batch.

        No matched row means no edge query. Cache is local to one batch/snapshot;
        callers without a transaction retain single-row reads.
        """
        cursor = self.store.db.execute(sql, params) if _rows is None else None
        iterator = iter(_rows) if _rows is not None else None
        size = 128 if self.store.db.in_transaction else 1
        try:
            while batch := (cursor.fetchmany(size) if cursor is not None else list(islice(iterator,size))):
                edges = None;structural = None
                def structural_rows(*,signatures=False):
                    nonlocal structural
                    if not self.store.db.in_transaction:return None
                    if structural is None:structural=_StructuralRows(self.store,scope_id,batch,signatures=signatures)
                    return structural
                def sources(key):
                    nonlocal edges
                    if edges is None:
                        edges = {}
                        values = ','.join('(?,?)' for _ in batch)
                        arguments = [value for row in batch for value in (row['id'],row['revision'])]
                        # Keep requested revisions outermost: the scope index
                        # otherwise invites scanning every edge once per batch.
                        query = f'''WITH requested(assertion_id,assertion_revision) AS (VALUES {values})
                            SELECT v.assertion_id,v.assertion_revision,v.source_id,v.source_revision,s.current_revision
                            FROM requested r CROSS JOIN active_assertion_evidence v
                            JOIN sources s ON s.id=v.source_id AND s.scope_id=v.scope_id
                            WHERE v.assertion_id=r.assertion_id AND v.assertion_revision=r.assertion_revision
                              AND v.scope_id=?'''
                        for edge in self.store.db.execute(query, (*arguments,scope_id)):
                            edges.setdefault((edge['assertion_id'],edge['assertion_revision']),[]).append(edge)
                    return edges.get(key, ())
                sources.structural_rows=structural_rows
                for row in batch:
                    yield row, sources
        finally:
            if cursor is not None:cursor.close()

    def _entity_names(self,scope_id,candidates_json=None,*,_assertion_ids_json=None,_prepared_body=False):
        if candidates_json is None and _assertion_ids_json is None:
            sql='SELECT e.id,r.name FROM entities e JOIN entity_revisions r ON r.entity_id=e.id AND r.revision=e.current_revision WHERE e.scope_id=?'
            params=(scope_id,)
        else:
            # References come from exact canonical revisions, not derived index
            # fields. Keep requested IDs outermost to avoid a scope-wide scan.
            if candidates_json is None:
                # Only the native L2 current-revision selector uses this path.
                # Do not parse dormant malformed bodies merely to obtain names:
                # the unchanged eligibility loop still rejects/decodes them in
                # its original order. Names never certify eligible assertions.
                body="CASE WHEN json_valid(r.body_json) THEN r.body_json ELSE '{}' END"
                payload_join=''
                if _prepared_body:
                    # The caller certified this snapshot's body metadata.
                    # Avoid scanning large bodies just to recover two IDs;
                    # missing per-row metadata still uses canonical references.
                    body="CASE WHEN pb.credential_content IS NOT NULL THEN json_object('subject_id',pb.subject_id,'object_entity_id',pb.object_entity_id) ELSE "+body+' END'
                    payload_join=' LEFT JOIN read_body_payloads pb ON pb.scope_id=r.scope_id AND pb.assertion_id=r.assertion_id AND pb.assertion_revision=r.revision'
                selected='SELECT '+body+''' AS body_json FROM json_each(?) q CROSS JOIN assertions a
                    JOIN assertion_revisions r ON r.assertion_id=a.id AND r.revision=a.current_revision
                    '''+payload_join+' WHERE a.id=q.value AND a.scope_id=?'
                selection_params=(_assertion_ids_json,scope_id)
            else:
                selected='''SELECT r.body_json FROM json_each(?) q CROSS JOIN assertion_revisions r
                    WHERE r.assertion_id=json_extract(q.value,'$[0]')
                        AND r.revision=json_extract(q.value,'$[1]') AND r.scope_id=?'''
                selection_params=(candidates_json,scope_id)
            sql='WITH selected AS ('+selected+'''), refs AS (
                SELECT json_extract(body_json,'$.subject_id') AS id FROM selected
                UNION SELECT json_extract(body_json,'$.object_entity_id') FROM selected
                )
                SELECT e.id,r.name FROM refs q CROSS JOIN entities e
                JOIN entity_revisions r ON r.entity_id=e.id AND r.revision=e.current_revision
                WHERE e.id=q.id AND e.scope_id=?'''
            params=(*selection_params,scope_id)
        return {r['id']:r['name'] for r in self.store.db.execute(sql,params)}

    def _eligible(self, session, scope_id, layer, min_confidence, terms=None, *, _promotion_conflicts=False, _subject_id=None, _assertion_id=None, _source_checks=None, _exclude_assertion_id=None, _structural_rows=None, _time_windows=None, _defer_prepared_body=False, _assertion_ids=None,_structural_union=None,_grouped=False,_canonical_subject_ids=None):
        if _canonical_subject_ids is not None and (not _promotion_conflicts or type(_canonical_subject_ids) is not tuple or not 1<=len(_canonical_subject_ids)<=512 or any(type(v) is not str or not v for v in _canonical_subject_ids) or len(set(_canonical_subject_ids))!=len(_canonical_subject_ids) or _structural_rows is not None or _structural_union is not None or self.candidate_index is not None or _assertion_id is not None or _assertion_ids is not None or terms is not None or _grouped):
            raise ValueError('Use a bounded native structural alias scan.')
        self.store._authorize(session,scope_id,'read')
        anchored_scope=self.store.db.execute('SELECT 1 FROM assertion_interpretations WHERE scope_id=? LIMIT 1',(scope_id,)).fetchone() is not None
        from .endpoint_review_dependencies import has_bindings,check as check_endpoint_reviews
        endpoint_reviews=has_bindings(self.store,scope_id) if not _promotion_conflicts else False
        skip_structural=None
        if _promotion_conflicts and _structural_union is not None:
            from .promotion_conflicts import _StructuralUnion
            if isinstance(_structural_union,_StructuralUnion) and _structural_union.valid(self.store,session,scope_id):skip_structural=_structural_union
        selected_json=None
        if _assertion_ids is not None:
            # Internal revalidation selector, never a source of candidates or
            # a completeness claim for the whole query. Keep every native gate.
            if (layer not in ('L2','L3') or _promotion_conflicts or _assertion_id is not None
                or not getattr(self.store,'_reader',False) or not self.store.db.in_transaction
                or self.store._transaction_token is None
                or layer=='L3' and self.candidate_index is not None
                or type(_assertion_ids) is not tuple or len(_assertion_ids)>65536
                or any(type(key) is not str or not key or len(key.encode())>800 for key in _assertion_ids)
                or len(set(_assertion_ids))!=len(_assertion_ids)):
                raise ValueError('Use bounded unique assertion IDs in an active native reader.')
            selected_json=json.dumps(_assertion_ids,ensure_ascii=False,separators=(',',':'),allow_nan=False)
            if len(selected_json.encode())>1024*1024:
                raise ValueError('Assertion selection exceeds its byte budget.')
        from .trust import EvidenceTrust
        trust=EvidenceTrust(self.store)
        prepared=False
        if self.prepared_bodies and layer=='L2' and terms is not None and not _promotion_conflicts and not anchored_scope:
            from .read_payload_index import ReadPayloadIndex
            prepared=ReadPayloadIndex(self.store).ready_in_snapshot()
        prepared_evidence=False
        if prepared:
            from .read_evidence_index import ReadEvidenceIndex
            prepared_evidence=ReadEvidenceIndex(self.store).ready_in_snapshot()
        # Interpretation OR predicates may match a different retained endpoint;
        # they do not certify an exact raw-subject lookup. Keep their ordinary
        # current-head plan instead of scanning every historical revision.
        subject_first=bool(_promotion_conflicts and (_canonical_subject_ids is None or not anchored_scope))
        sql = _canonical_query(layer, structural=_promotion_conflicts,prepared=prepared,evidence_hints=prepared_evidence,subject_first=subject_first)
        params=(scope_id,)
        prefetched=None
        if (_promotion_conflicts and _assertion_id is None and isinstance(_structural_rows,_StructuralRows)
            and _structural_rows.store is self.store and _structural_rows.scope==scope_id):
            prefetched=_structural_rows.rows(layer,_subject_id)
        candidates=None
        if prefetched is None and self.candidate_index is not None and _promotion_conflicts and _subject_id is not None and not anchored_scope:
            candidates=self.candidate_index.subject_candidates(scope_id,_subject_id)
        elif self.candidate_index is not None and terms is not None and not _promotion_conflicts and not anchored_scope:
            query=' '.join(terms)
            # NFKC/casefold may expand a valid 500-character input. Such queries
            # remain valid canonical searches, without a candidate fast path.
            candidates=self.candidate_index.candidates(scope_id,query) if len(query)<=500 else None
        candidates_json=None
        if candidates is not None:
            # One bound JSON argument preserves all candidates, avoiding
            # SQLite's variable limit without silently applying a top-k.
            sql+=' AND (a.id,r.revision) IN (SELECT json_extract(value,\'$[0]\'),json_extract(value,\'$[1]\') FROM json_each(?))'
            candidates_json=json.dumps(sorted(candidates),ensure_ascii=False,separators=(',',':'),allow_nan=False)
            params+=(candidates_json,)
        if selected_json is not None:
            sql+=' AND a.id IN (SELECT value FROM json_each(?))';params+=(selected_json,)
        if _assertion_id is not None:
            sql+=' AND a.id=?';params+=( _assertion_id,)
        if _promotion_conflicts:
            if _canonical_subject_ids is None:
                sql+=" AND r.scope_id=? AND json_extract(r.body_json,'$.subject_id')=? LIMIT 501";params+=(scope_id,_subject_id)
            else:
                if anchored_scope:
                    sql+=""" AND r.scope_id=? AND (
                        EXISTS(SELECT 1 FROM assertion_interpretations i WHERE i.scope_id=r.scope_id AND i.assertion_id=r.assertion_id AND i.assertion_revision=r.revision AND i.field='subject_id' AND i.retained_entity_id=?)
                        OR (NOT EXISTS(SELECT 1 FROM assertion_interpretations i WHERE i.scope_id=r.scope_id AND i.assertion_id=r.assertion_id AND i.assertion_revision=r.revision AND i.field='subject_id')
                            AND json_extract(r.body_json,'$.subject_id') IN (SELECT value FROM json_each(?)))) LIMIT 501"""
                    params+=(scope_id,_subject_id,json.dumps(_canonical_subject_ids))
                else:
                    sql+=" AND r.scope_id=? AND json_extract(r.body_json,'$.subject_id') IN (SELECT value FROM json_each(?)) LIMIT 501";params+=(scope_id,json.dumps(_canonical_subject_ids))
        # Semantic and structural scans do not match or score lexical terms.
        names={}
        if terms is not None:
            # L3 may retain an accepted historical body with entirely different
            # references from the current L2 head. Keep the full native name
            # inventory until an accepted-revision-specific selector exists.
            names=(self._entity_names(scope_id,candidates_json) if selected_json is None or layer=='L3' or anchored_scope else
                   self._entity_names(scope_id,candidates_json,_assertion_ids_json=selected_json,_prepared_body=prepared))
        if prepared:
            # Only ordinary L2 uses this path. These are conservative copies of
            # the Python gates below, so excluded bodies never cross SQLite.
            # Keep the native gates too; this is not an eligibility certificate.
            sql+=" AND (c.status IS NULL OR c.status NOT IN ('retracted','disputed'))"
            sql+=" AND (v.assertion_revision IS NULL OR v.assertion_revision!=r.revision OR v.status IS NULL OR v.status NOT IN ('rejected','needs_review'))"
            if min_confidence is not None:
                sql+=" AND v.assertion_revision=r.revision AND v.status='verified' AND v.confidence>=?"
                params+=(min_confidence,)
            normalized_names={key:normalized(name) for key,name in names.items()}
            condition,bindings=_prepared_term_filter(terms,names,_normalized_names=normalized_names)
            sql+=condition;params+=bindings
            # Walk the existing assertion-key index to keep revision/payload
            # joins local instead of probing them in random insertion order.
            # This is scan order only: callers still rank the complete result
            # by score and ID before hashing or paginating it. Structural/L3
            # scans and bounded ID/candidate selections stay unchanged.
            if candidates is None and _assertion_ids is None and _assertion_id is None:
                sql+=' ORDER BY a.id'
        if _grouped:
            if layer!='L3' or _promotion_conflicts or not getattr(self.store,'_reader',False) or not self.store.db.in_transaction:
                raise ValueError('Grouped traversal requires an ordinary native L3 snapshot.')
            sql+=" ORDER BY CASE WHEN json_valid(r.body_json) THEN json_extract(r.body_json,'$.subject_id') END,a.id"
        validity = TemporalEligibility(self.store.clock())
        if _time_windows is not None:_time_windows.append(validity)
        found = [];examined=0
        # Reuse only within this transaction snapshot, never across searches.
        # Share with child structural checks, not with another top-level call.
        # Bound memory even when every assertion has a distinct source.
        source_checks = (_source_checks if _source_checks is not None else {}) if self.store.db.in_transaction else None
        # Source-only promotion facts live for this call's snapshot, never on
        # the service/store or in a policy/acceptance cache.
        source_provenance = {} if self.store.db.in_transaction else None
        policy_snapshot = {} if self.store.db.in_transaction else None
        assertion_reads = None
        single_term=terms[0] if type(terms) in (list,tuple) and len(terms)==1 else None
        if prepared and _defer_prepared_body:
            from .read_result_encoding import PreparedResultBody
        from .read_privacy_facts import privacy_read
        with privacy_read(self.store,session,scope_id,enabled=layer=='L3' and not _promotion_conflicts) as privacy_facts:
            for row, sources in self._candidate_evidence(sql, params, scope_id, _rows=prefetched):
                examined+=1
                if _promotion_conflicts and examined>500:fail('PROMOTION_CONFLICT_SCAN_LIMIT','Structural counterpart scan exceeds its budget; do not infer absence')
                # Count self toward the unchanged scan budget, but it cannot be a
                # counterpart. Avoid decoding/validating evidence only to discard it.
                if _promotion_conflicts and row['id']==_exclude_assertion_id:
                    continue
                if skip_structural is not None and skip_structural.contains(self.store,session,scope_id,(row['id'],row['revision'])):
                    continue
                # A dispute is unresolved, not proof of falsity. Only the private
                # gate examines these current challengers; ordinary recall does not.
                pending_challenger=_promotion_conflicts and layer=='L2' and row['status']=='disputed'
                if row['status']=='retracted' or (row['status']=='disputed' and not pending_challenger) or (layer=='L3' and row['status']!='accepted'):
                    continue
                if layer=='L3':
                    managed=bool(row['managed'])
                assessed = row['reviewed_revision'] == row['revision']
                if assessed and (row['review_status']=='rejected' or (row['review_status']=='needs_review' and not _promotion_conflicts)):
                    continue
                if min_confidence is not None and (not assessed or row['review_status'] != 'verified' or row['confidence'] is None or row['confidence'] < min_confidence):
                    continue
                prepared_row=prepared and row['prepared_credential_content'] is not None
                if prepared_row:
                    if row['prepared_credential_content']:continue
                    body=None
                else:body = json.loads(row['body_json'])
                # Pure lexical rejection precedes expensive gates; matching records still
                # pass every evidence gate. Semantic/conflict scans use terms=None.
                if prepared_row:
                    entity_text=(normalized_names.get(row['prepared_subject_id'],'')+' '+normalized_names.get(row['prepared_object_entity_id'],'')).strip()
                    searchable=(row['prepared_body_lexical_text']+' '+entity_text).strip()
                else:
                    search_body=body
                    if anchored_scope and terms is not None and self.store.db.execute(
                        'SELECT 1 FROM assertion_interpretations WHERE scope_id=? AND assertion_id=? AND assertion_revision=? LIMIT 1',
                        (scope_id,row['id'],row['revision'])).fetchone():
                        from .assertion_interpretation import AssertionInterpretation
                        meaning=AssertionInterpretation(self.store)._read(session,scope_id,row['id'],row['revision'])
                        search_body={**body,**{field:e['interpreted_entity_id'] for field,e in meaning['endpoints'].items() if e['pinned']}}
                    searchable = normalized(' '.join([body['text'], body.get('predicate',''), names.get(search_body.get('subject_id'),''), names.get(search_body.get('object_entity_id'),'')])) if terms is not None else ''
                if terms is not None and (single_term not in searchable if single_term is not None else not all(term in searchable for term in terms)):
                    continue
                # Imported evidence remains auditable, but must not enter normal Agent recall.
                if not prepared_row and (privacy_facts.classify(self.store,session,scope_id,body,row['body_json'],credential_like_json) if privacy_facts is not None else credential_like_json(body,row['body_json'])):continue
                if prepared_row:
                    body=({'valid_from':row['prepared_valid_from'],'valid_until':row['prepared_valid_until']} if _defer_prepared_body else json.loads(row['body_json']))
                if not validity.observe(body):
                    continue
                # Admission is live, including manual L3 and current L2. Stored
                # confidence/acceptance remains auditable; never mutate it on read.
                # Private structural challengers stay conservative, not silently absent.
                if endpoint_reviews:
                    with self.store.transaction(read_only=True):
                        if not check_endpoint_reviews(self.store,session,scope_id,row['id'],row['revision'])['applicable']:
                            continue
                # A lexical miss cannot be returned. Defer the full managed
                # promotion check until cheap canonical filters have passed; matches
                # still undergo the same check in this transaction snapshot.
                if layer=='L3' and managed and not _promotion_conflicts:
                    from .promotion import Promotion,_AssertionReads
                    read_record=None
                    if self.store.db.in_transaction:
                        if assertion_reads is None:assertion_reads=_AssertionReads(self.store,session,scope_id)
                        if assertion_reads.valid():
                            read_record=assertion_reads.capture(row,body,sources((row['id'],row['revision'])))
                    if not Promotion(self.store).check(session,scope_id,row['id'],assertion_revision=row['revision'],_source_checks=source_checks,_source_provenance=source_provenance,_policy_snapshot=policy_snapshot,_structural_rows=sources.structural_rows(signatures=_grouped) if self.structural_batch or _grouped else None,_read_record=read_record)['ready']:
                        continue
                evidence = []
                if prepared_evidence and row['evidence_count']==0:
                    source_keys=()
                elif prepared_evidence and row['evidence_count']==1:
                    # Identity is certified, not validity. The current source head
                    # was joined in this snapshot and still passes the native gate.
                    source_keys=((row['evidence_source_id'],row['evidence_source_revision'],row['evidence_current_revision']),) if row['evidence_current_revision'] is not None else ()
                else:
                    source_keys=((source['source_id'],source['source_revision'],source['current_revision']) for source in sources((row['id'],row['revision'])))
                for key in source_keys:
                    cache_key=(scope_id,*key)
                    if source_checks is not None and cache_key in source_checks:
                        eligible = source_checks[cache_key]
                    else:
                        eligible = self._source_eligible(scope_id,*key,trust)
                        if source_checks is not None and len(source_checks) < 4096:
                            source_checks[cache_key] = eligible
                    if eligible:
                        evidence.append({'source_id': key[0], 'source_revision': key[1]})
                if not evidence:
                    continue
                if prepared_row and _defer_prepared_body:
                    body=PreparedResultBody(row['body_json'])
                if len(evidence)>1:evidence.sort(key=lambda e:(e['source_id'],e['source_revision']))
                found.append({'assertion_id': row['id'], 'revision': row['revision'],
                              'current_revision': row['current_revision'], 'layer': layer,
                              'acceptance_revision': row['acceptance_revision'], 'body': body,
                              'evidence': evidence,
                              'confidence': row['confidence'] if assessed else None,
                              'review_status': row['review_status'] if assessed else 'unassessed',
                              'score': searchable.count(single_term) if single_term is not None else sum(searchable.count(term) for term in (terms or []))})
                if layer=='L3' and not managed and not _promotion_conflicts:
                    from .promotion_conflicts import PromotionConflicts
                    structural=PromotionConflicts(self.store,candidate_index=self.candidate_index).check(session,scope_id,found[-1],_source_checks=source_checks,_policy_snapshot=policy_snapshot,_structural_rows=sources.structural_rows(signatures=_grouped) if self.structural_batch or _grouped else None)
                    if not structural['complete'] or structural['conflicting_counterpart_count']:
                        found[-1].update(requires_conflict_review=True,structural_conflicts=structural)
            return found
