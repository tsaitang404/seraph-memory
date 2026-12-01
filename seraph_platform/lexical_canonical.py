"""Derived index maintenance and startup certification; no schema installation.

Trusted maintenance code only, not an authenticated tool or migration. All
canonical revisions remain authoritative. Startup certification never enables
indexed retrieval, schedules maintenance, or replaces canonical data.
"""
from itertools import zip_longest
import json
import sqlite3
from .core import fail, PlatformError
from .lexical_index import LexicalIndex, NORMALIZATION_VERSION
from .retrieval import normalized


CANONICAL_SCHEMA=(
    'CREATE TABLE lexical_canonical_generation (id INTEGER PRIMARY KEY CHECK(id=1), generation INTEGER NOT NULL CHECK(generation>=0), queue_scope_id TEXT REFERENCES scopes(id))',
    'INSERT INTO lexical_canonical_generation(id,generation) VALUES(1,0)',
)


def tracking_triggers():
    for table in ('assertion_revisions','entities','entity_revisions'):
        for operation in ('INSERT','UPDATE','DELETE'):
            name=f'lexical_canonical_{table}_{operation.lower()}'
            yield name, f'''CREATE TRIGGER {name} AFTER {operation} ON {table} BEGIN
                UPDATE lexical_canonical_generation SET generation=generation+1 WHERE id=1;
                UPDATE lexical_index_meta SET state='building' WHERE id=1;
                END'''


class CanonicalLexicalIndex:
    def __init__(self, store, *, candidate_budget=4096):
        if type(candidate_budget) is not int or not 1<=candidate_budget<=1000000:
            fail('INPUT_INVALID','Invalid candidate memory budget.')
        self.candidate_budget=candidate_budget
        self.store=store
        self.db=store.db
        self.index=LexicalIndex(self.db)

    def initialize(self):
        """Explicit setup or validation of installed derived structures, atomically."""
        with self.store.transaction():
            if self.db.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name='lexical_index_meta'").fetchone():
                if not self._tracking_intact():fail('LEXICAL_INDEX_TRACKING','Installed index tracking is incomplete.')
                head=self.db.execute('SELECT format,state,normalization FROM lexical_index_meta WHERE id=1').fetchone()
                if not head or head[0]!=1:fail('LEXICAL_INDEX_FORMAT','Installed index format is unavailable.')
                if head[1]=='building' and head[2]=='' and not self.db.execute('SELECT 1 FROM lexical_documents LIMIT 1').fetchone():
                    self.db.execute('UPDATE lexical_index_meta SET normalization=? WHERE id=1',(NORMALIZATION_VERSION,))
                return
            self.index.initialize()
            for statement in CANONICAL_SCHEMA:self.db.execute(statement)
            for _,statement in tracking_triggers():self.db.execute(statement)

    def _tracking_intact(self):
        expected=dict(tracking_triggers())
        actual={row[0]:row[1] for row in self.db.execute("SELECT name,sql FROM sqlite_master WHERE type='trigger' AND name LIKE 'lexical_canonical_%'")}
        return actual==expected

    def verify_startup(self):
        """Certify a claimed-ready index, quarantining only derived readiness.

        This is a store-open maintenance transaction, never a retrieval effect.
        Failed certification leaves content and postings untouched and persists
        building state so other connections also fall back to canonical scans.
        """
        with self.store.transaction():
            head=self.db.execute('SELECT state FROM lexical_index_meta WHERE id=1').fetchone()
            if not head or head[0]!='ready':
                return {'state':'unready','code':None}
            try:
                # Roll back any FTS integrity command effects before quarantine.
                with self.store.transaction():self._certify()
            except PlatformError as error:
                if error.code not in ('LEXICAL_INDEX_INTEGRITY','LEXICAL_INDEX_COVERAGE',
                                      'LEXICAL_INDEX_UNAVAILABLE'):
                    raise
                self.db.execute("UPDATE lexical_index_meta SET state='building' WHERE id=1")
                return {'state':'quarantined','code':error.code}
            return {'state':'verified','code':None}

    def _generation(self):
        row=self.db.execute('SELECT generation FROM lexical_canonical_generation WHERE id=1').fetchone()
        if not row or type(row[0]) is not int or row[0]<0:
            fail('LEXICAL_INDEX_UNAVAILABLE','Canonical index tracking is unavailable.')
        return row[0]

    def _expected_documents(self):
        sql='''SELECT scope_id,'assertion' AS kind,assertion_id,revision,body_json,NULL AS name FROM assertion_revisions
            UNION ALL SELECT e.scope_id,'entity',e.id,e.current_revision,NULL,r.name
                FROM entities e JOIN entity_revisions r ON r.entity_id=e.id AND r.revision=e.current_revision
            ORDER BY 1,2,3,4'''
        for scope,kind,key,revision,body_json,name in self.db.execute(sql):
            if kind=='assertion':
                body=json.loads(body_json)
                yield (scope,kind,key,revision,body.get('subject_id'),body.get('object_entity_id'),
                       normalized(body['text']+' '+body.get('predicate','')).replace('\0',' '))
            else:
                yield (scope,kind,key,revision,None,None,normalized(name).replace('\0',' '))

    def audit(self):
        """Read-only exact coverage check; FTS posting integrity is separate."""
        with self.store.transaction(read_only=True):
            generation=self._generation()
            head=self.db.execute('SELECT format,state,watermark,normalization FROM lexical_index_meta WHERE id=1').fetchone()
            documents=self.db.execute('SELECT scope_id,kind,object_id,revision,subject_id,object_entity_id,text FROM lexical_documents ORDER BY scope_id,kind,object_id,revision')
            sentinel=object();mismatches=0;expected_count=0;indexed_count=0
            for expected,indexed in zip_longest(self._expected_documents(),documents,fillvalue=sentinel):
                expected_count+=expected is not sentinel
                indexed_count+=indexed is not sentinel
                if expected is sentinel or indexed is sentinel or expected!=tuple(indexed):mismatches+=1
            tracking=self._tracking_intact()
            checkpoint=bool(head and tuple(head)==(1,'ready',generation,NORMALIZATION_VERSION))
            return {'schema':'seraph.lexical-index-audit/1','read_only':True,
                    'canonical_generation':generation,'expected_documents':expected_count,
                    'indexed_documents':indexed_count,'mismatched_rows':mismatches,
                    'tracking_intact':tracking,'checkpoint_current':checkpoint,
                    'coverage_matches':mismatches==0,'fts_postings_checked':False}

    def rebuild(self):
        """Rebuild and certify canonical coverage + FTS postings in one transaction."""
        with self.store.transaction():
            if not self._tracking_intact():
                fail('LEXICAL_INDEX_TRACKING','Canonical invalidation tracking is incomplete.')
            generation=self._generation()
            assertions=((row[0],row[1],row[2],json.loads(row[3])) for row in self.db.execute(
                'SELECT scope_id,assertion_id,revision,body_json FROM assertion_revisions ORDER BY scope_id,assertion_id,revision'))
            entities=((row[0],row[1],row[2],row[3]) for row in self.db.execute('''SELECT e.scope_id,e.id,e.current_revision,r.name
                FROM entities e JOIN entity_revisions r ON r.entity_id=e.id AND r.revision=e.current_revision
                ORDER BY e.scope_id,e.id'''))
            recovered=False
            try:
                try:
                    self.db.execute("INSERT INTO lexical_fts(lexical_fts,rank) VALUES('integrity-check',1)")
                except sqlite3.DatabaseError:
                    # DELETE triggers require postings for the old derived rows.
                    # Repair only those postings before replacing all derived
                    # content from canonical revisions, in the same transaction.
                    self.db.execute("INSERT INTO lexical_fts(lexical_fts) VALUES('rebuild')")
                    recovered=True
                self.index.rebuild(assertions,entities,watermark=generation)
            except sqlite3.DatabaseError:
                fail('LEXICAL_INDEX_RECOVERY','Explicit index rebuild could not restore derived storage.')
            return {**self._certify(),'postings_recovered':recovered}

    def _certify(self):
        # rank=1 compares postings with the external content table. This is
        # explicit maintenance, not a hidden write during a normal query.
        try:
            self.db.execute("INSERT INTO lexical_fts(lexical_fts,rank) VALUES('integrity-check',1)")
        except sqlite3.DatabaseError:
            fail('LEXICAL_INDEX_INTEGRITY','Candidate postings failed integrity validation.')
        report=self.audit()
        if not report['tracking_intact'] or not report['checkpoint_current'] or not report['coverage_matches']:
            fail('LEXICAL_INDEX_COVERAGE','Maintained index does not cover canonical data.')
        return {**report,'read_only':False,'fts_postings_checked':True}

    def refresh(self):
        """Update missing revisions/current entity heads, then certify everything.

        Pending keys are materialized before writes so scans never mutate their
        own join inputs. This still scans/audits canonical coverage; it is not
        an O(changes) queue and is never invoked as a read side effect.
        """
        with self.store.transaction():
            if not self._tracking_intact():
                fail('LEXICAL_INDEX_TRACKING','Canonical invalidation tracking is incomplete.')
            generation=self._generation()
            self.index._dirty()
            removed=self.db.execute('''DELETE FROM lexical_documents WHERE
                (kind='assertion' AND NOT EXISTS (SELECT 1 FROM assertion_revisions r
                    WHERE r.scope_id=lexical_documents.scope_id AND r.assertion_id=lexical_documents.object_id
                    AND r.revision=lexical_documents.revision))
                OR (kind='entity' AND NOT EXISTS (SELECT 1 FROM entities e
                    WHERE e.scope_id=lexical_documents.scope_id AND e.id=lexical_documents.object_id))''').rowcount
            assertions=self.db.execute('''SELECT r.scope_id,r.assertion_id,r.revision FROM assertion_revisions r
                WHERE NOT EXISTS (SELECT 1 FROM lexical_documents d WHERE d.scope_id=r.scope_id
                    AND d.kind='assertion' AND d.object_id=r.assertion_id AND d.revision=r.revision)
                ORDER BY r.scope_id,r.assertion_id,r.revision''').fetchall()
            entities=self.db.execute('''SELECT e.scope_id,e.id,e.current_revision FROM entities e
                WHERE NOT EXISTS (SELECT 1 FROM lexical_documents d WHERE d.scope_id=e.scope_id
                    AND d.kind='entity' AND d.object_id=e.id AND d.revision=e.current_revision)
                ORDER BY e.scope_id,e.id''').fetchall()
            for scope,key,revision in assertions:
                row=self.db.execute('SELECT body_json FROM assertion_revisions WHERE scope_id=? AND assertion_id=? AND revision=?',
                                    (scope,key,revision)).fetchone()
                self.index.put_assertion(scope,key,revision,json.loads(row[0]))
            for scope,key,revision in entities:
                row=self.db.execute('SELECT name FROM entity_revisions WHERE scope_id=? AND entity_id=? AND revision=?',
                                    (scope,key,revision)).fetchone()
                self.index.put_entity(scope,key,revision,row[0])
            self.index.seal(generation)
            return {**self._certify(),'added_assertion_revisions':len(assertions),
                    'updated_entity_heads':len(entities),'removed_documents':removed}

    def subject_candidates(self, scope, subject_id):
        self.index._transaction()
        try:
            if not self._tracking_intact():return None
            return self.index.subject_candidates(scope,subject_id,expected_watermark=self._generation(),max_candidates=self.candidate_budget)
        except sqlite3.DatabaseError:
            return None
        except PlatformError as error:
            if error.code in ('LEXICAL_INDEX_STALE','LEXICAL_INDEX_FORMAT','LEXICAL_INDEX_UNAVAILABLE'):return None
            raise

    def candidates(self, scope, query):
        """Internal safe fallback: None means canonical scanning, never no hits.

        Must be called after authorization, within the retrieval transaction.
        Does not certify silent physical corruption on every read; explicit
        maintenance checks external-content postings during each full rebuild.
        """
        self.index._transaction()
        try:
            if not self._tracking_intact():return None
            return self.index.candidates(scope,query,expected_watermark=self._generation(),max_candidates=self.candidate_budget)
        except sqlite3.DatabaseError:
            return None
        except PlatformError as error:
            if error.code in ('LEXICAL_INDEX_STALE','LEXICAL_INDEX_FORMAT','LEXICAL_INDEX_UNAVAILABLE'):
                return None
            raise
