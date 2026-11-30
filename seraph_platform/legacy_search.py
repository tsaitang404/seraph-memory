"""Legacy no-vector BM25/Jaccard query behavior over current eligible facts only.

The lexical kernel follows retrieval.FactRetriever's no-NumPy mode. It does not
load old stores, execute HRR, set confidence, or persist a second search index.
"""
import math,re,sqlite3
from datetime import datetime,timezone
from types import SimpleNamespace


def rank_records(records,query,limit,*,include_total=False):
    """Return selected original records and scores; transient index stays in RAM."""
    if not records:return ([],0) if include_total else []
    connection=sqlite3.connect(':memory:');connection.row_factory=sqlite3.Row
    try:
        connection.execute('PRAGMA temp_store=MEMORY')
        connection.execute('CREATE TABLE facts (fact_id INTEGER PRIMARY KEY,content TEXT,tags TEXT,category TEXT,trust_score REAL,hrr_vector BLOB,created_at TEXT,updated_at TEXT)')
        connection.execute('CREATE VIRTUAL TABLE facts_fts USING fts5(content,tags)')
        rows=[];by_id={}
        for record in records:
            identity=record['fact_id']
            if identity in by_id:raise ValueError('Duplicate legacy fact identity')
            by_id[identity]=record
            trust=record['trust_score']
            weight=trust if record['legacy_metadata_only'] and trust is not None else .5
            tags=record['tags'] if isinstance(record['tags'],str) else ''
            category=record['category'] if isinstance(record['category'],str) else None
            rows.append((identity,record['content'],tags,category,weight,None,'',''))
        connection.executemany('INSERT INTO facts VALUES (?,?,?,?,?,?,?,?)',rows)
        connection.executemany('INSERT INTO facts_fts(rowid,content,tags) VALUES (?,?,?)',[(r[0],r[1],r[2]) for r in rows])
        retriever=_NoVectorRetriever(connection)
        scored=retriever.search(query,min_trust=0,limit=limit)
        selected=[{**by_id[row['fact_id']],'score':row['score']} for row in scored]
        if include_total:return selected,len(retriever.search(query,min_trust=0,limit=len(records)))
        return selected
    finally:connection.close()


class _NoVectorRetriever:

    def __init__(self, connection):
        self.store = SimpleNamespace(_conn=connection)
        self.half_life = 0
        self.fts_weight = 0.6
        self.jaccard_weight = 0.4
        self.hrr_weight = 0.0

    def search(self, query: str, category: str | None=None, min_trust: float=0.3, limit: int=10) -> list[dict]:
        """Hybrid search: FTS5 candidates → Jaccard rerank → trust weighting.

        Pipeline:
        1. FTS5 search: Get limit*3 candidates from SQLite full-text search
        2. Jaccard boost: Token overlap between query and fact content
        3. Trust weighting: final_score = relevance * trust_score
        4. Temporal decay (optional): decay = 0.5^(age_days / half_life)

        Returns list of dicts with fact data + 'score' field, sorted by score desc.
        """
        if limit <= 0 or not query.strip():
            return []
        candidates = self._fts_candidates(query, category, min_trust, limit * 3)
        if re.search('[\\u3400-\\u9fff]', query):
            seen = {f['fact_id'] for f in candidates}
            candidates.extend((f for f in self._substring_candidates(query, category, min_trust, limit * 3) if f['fact_id'] not in seen))
        if not candidates:
            return []
        query_tokens = self._tokenize(query)
        scored = []
        for fact in candidates:
            content_tokens = self._tokenize(fact['content'])
            tag_tokens = self._tokenize(fact.get('tags', ''))
            all_tokens = content_tokens | tag_tokens
            jaccard = self._jaccard_similarity(query_tokens, all_tokens)
            fts_score = fact.get('fts_rank', 0.0)
            hrr_sim = 0.5
            relevance = self.fts_weight * fts_score + self.jaccard_weight * jaccard + self.hrr_weight * hrr_sim
            score = relevance * fact['trust_score']
            if self.half_life > 0:
                score *= self._temporal_decay(fact.get('updated_at') or fact.get('created_at'))
            fact['score'] = score
            scored.append(fact)
        scored.sort(key=lambda x: x['score'], reverse=True)
        results = scored[:limit]
        for fact in results:
            fact.pop('hrr_vector', None)
        return results

    def _fts_candidates(self, query: str, category: str | None, min_trust: float, limit: int) -> list[dict]:
        """Get raw FTS5 candidates from the store.

        Uses the store's database connection directly for FTS5 MATCH
        with rank scoring. Normalizes FTS5 rank to [0, 1] range.
        """
        conn = self.store._conn
        params: list = []
        where_clauses = ['facts_fts MATCH ?']
        params.append(self._sanitize_fts_query(query))
        if category:
            where_clauses.append('f.category = ?')
            params.append(category)
        where_clauses.append('f.trust_score >= ?')
        params.append(min_trust)
        where_sql = ' AND '.join(where_clauses)
        sql = f'\n            SELECT f.*, facts_fts.rank as fts_rank_raw\n            FROM facts_fts\n            JOIN facts f ON f.fact_id = facts_fts.rowid\n            WHERE {where_sql}\n            ORDER BY facts_fts.rank\n            LIMIT ?\n        '
        params.append(limit)
        try:
            rows = conn.execute(sql, params).fetchall()
        except sqlite3.OperationalError as error:
            if any(message in str(error).lower() for message in ('fts5: syntax error','unterminated string')):return []
            raise
        if not rows:
            return []
        raw_ranks = [abs(row['fts_rank_raw']) for row in rows]
        max_rank = max(raw_ranks) if raw_ranks else 1.0
        max_rank = max(max_rank, 1e-06)
        results = []
        for row, raw_rank in zip(rows, raw_ranks):
            fact = dict(row)
            fact.pop('fts_rank_raw', None)
            fact['fts_rank'] = raw_rank / max_rank
            results.append(fact)
        return results

    def _substring_candidates(self, query, category, min_trust, limit):
        terms = sorted(self._tokenize(query) - self._FTS_STOPWORDS)[:32]
        if not terms:
            return []
        hit_sql = ' + '.join(("(instr(lower(content || ' ' || tags), ?) > 0)" for _ in terms))
        filters = ['trust_score >= ?']
        params = terms + [min_trust]
        if category:
            filters.append('category = ?')
            params.append(category)
        anchors = [term for term in terms if re.fullmatch('[a-z0-9_]+', term)]
        if anchors:
            filters.append('(' + ' OR '.join(("instr(lower(content || ' ' || tags), ?) > 0" for _ in anchors)) + ')')
            params.extend(anchors)
        rows = self.store._conn.execute('SELECT * FROM (SELECT facts.*, (' + hit_sql + ') AS term_hits FROM facts WHERE ' + ' AND '.join(filters) + ') WHERE term_hits > 0 ORDER BY term_hits DESC, fact_id DESC LIMIT ?', params + [limit]).fetchall()
        return [dict(row, fts_rank=row['term_hits'] / len(terms)) for row in rows]

    @staticmethod
    def _tokenize(text: str) -> set[str]:
        """Latin identifiers and overlapping CJK bigrams, shared by reranking.

        Bigrams support Chinese substring recall without requiring a segmenter
        or rewriting existing FTS indexes. Single CJK characters are omitted
        to avoid flooding candidates with common grammatical particles.
        """
        tokens = set()
        for word in re.findall('[a-z0-9_]+|[\\u3400-\\u9fff]+', text.lower()):
            if re.search('[\\u3400-\\u9fff]', word):
                tokens.update((word[i:i + 2] for i in range(len(word) - 1)))
            elif len(word) >= 2:
                tokens.add(word)
        return tokens
    _FTS_STOPWORDS = frozenset({'a', 'about', 'above', 'after', 'again', 'all', 'am', 'an', 'and', 'any', 'are', 'as', 'at', 'be', 'because', 'been', 'before', 'being', 'between', 'both', 'but', 'by', 'can', 'could', 'did', 'do', 'does', 'doing', 'don', 'down', 'during', 'each', 'few', 'for', 'from', 'further', 'had', 'has', 'have', 'having', 'he', 'her', 'here', 'hers', 'herself', 'him', 'himself', 'his', 'how', 'i', 'if', 'in', 'into', 'is', 'it', 'its', 'itself', 'just', 'me', 'more', 'most', 'my', 'myself', 'no', 'nor', 'not', 'now', 'of', 'off', 'on', 'once', 'only', 'or', 'other', 'our', 'ours', 'ourselves', 'out', 'over', 'own', 'same', 'she', 'should', 'so', 'some', 'such', 'than', 'that', 'the', 'their', 'theirs', 'them', 'themselves', 'then', 'there', 'these', 'they', 'this', 'those', 'through', 'to', 'too', 'under', 'until', 'up', 'very', 'was', 'we', 'were', 'what', 'when', 'where', 'which', 'while', 'who', 'whom', 'why', 'will', 'with', 'would', 'you', 'your', 'yours', 'yourself', 'yourselves'})

    @classmethod
    def _sanitize_fts_query(cls, query: str) -> str:
        """Convert a natural-language query to an FTS5-safe OR expression.

        FTS5 treats a multi-word MATCH argument as AND-joined by default,
        which tanks recall on prose queries. This helper:
          - tokenizes the query
          - drops stopwords and short (<2 char) tokens
          - strips FTS5 special characters from each token
          - OR-joins the survivors

        If nothing remains (pathological query), falls back to the raw
        query so the caller sees zero results instead of a SQL error.
        """
        if not query:
            return ''
        _FTS_SPECIAL = '"()*^:-+'
        tokens: list[str] = []
        for raw in query.lower().split():
            cleaned = raw.strip('.,;:!?"\'()[]{}#@<>').translate(str.maketrans('', '', _FTS_SPECIAL))
            if len(cleaned) < 2:
                continue
            if cleaned in cls._FTS_STOPWORDS:
                continue
            tokens.append(f'"{cleaned}"')
        if not tokens:
            return query
        return ' OR '.join(tokens)

    @staticmethod
    def _jaccard_similarity(set_a: set, set_b: set) -> float:
        """Jaccard similarity coefficient: |A ∩ B| / |A ∪ B|."""
        if not set_a or not set_b:
            return 0.0
        intersection = len(set_a & set_b)
        union = len(set_a | set_b)
        return intersection / union if union > 0 else 0.0

    def _temporal_decay(self, timestamp_str: str | None) -> float:
        """Exponential decay: 0.5^(age_days / half_life_days).

        Returns 1.0 if decay is disabled or timestamp is missing.
        """
        if not self.half_life or not timestamp_str:
            return 1.0
        try:
            if isinstance(timestamp_str, str):
                ts = datetime.fromisoformat(timestamp_str.replace('Z', '+00:00'))
            else:
                ts = timestamp_str
            if ts.tzinfo is None:
                ts = ts.replace(tzinfo=timezone.utc)
            age_days = (datetime.now(timezone.utc) - ts).total_seconds() / 86400
            if age_days < 0:
                return 1.0
            return math.pow(0.5, age_days / self.half_life)
        except (ValueError, TypeError):
            return 1.0
