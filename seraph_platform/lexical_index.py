"""Experimental derived candidate index; not automatically installed by PlatformStore.

No authorization or truth decisions live here. Callers must own a transaction,
provide the current watermark and recheck all candidates against canonical data.
Short/control terms cannot narrow candidates and explicitly require a scan.
"""
import sqlite3
import unicodedata
from .core import fail
from .retrieval import normalized

NORMALIZATION_VERSION = 'nfkc-casefold-space/1;unicode='+unicodedata.unidata_version

SCHEMA = (
    """CREATE TABLE lexical_documents (
        rowid INTEGER PRIMARY KEY, scope_id TEXT NOT NULL,
        kind TEXT NOT NULL CHECK(kind IN ('assertion','entity')),
        object_id TEXT NOT NULL, revision INTEGER NOT NULL CHECK(revision>0),
        subject_id TEXT, object_entity_id TEXT, text TEXT NOT NULL,
        UNIQUE(scope_id,kind,object_id,revision))""",
    'CREATE INDEX lexical_subject ON lexical_documents(scope_id,kind,subject_id)',
    'CREATE INDEX lexical_object ON lexical_documents(scope_id,kind,object_entity_id)',
    """CREATE VIRTUAL TABLE lexical_fts USING fts5(text,
        content='lexical_documents', content_rowid='rowid',
        tokenize='trigram case_sensitive 1')""",
    """CREATE TRIGGER lexical_insert AFTER INSERT ON lexical_documents BEGIN
        INSERT INTO lexical_fts(rowid,text) VALUES(new.rowid,new.text); END""",
    """CREATE TRIGGER lexical_delete AFTER DELETE ON lexical_documents BEGIN
        INSERT INTO lexical_fts(lexical_fts,rowid,text) VALUES('delete',old.rowid,old.text); END""",
    """CREATE TABLE lexical_index_meta (
        id INTEGER PRIMARY KEY CHECK(id=1), format INTEGER NOT NULL,
        state TEXT NOT NULL CHECK(state IN ('building','ready')),
        watermark INTEGER NOT NULL CHECK(watermark>=0), normalization TEXT NOT NULL)""",
)


class LexicalIndex:
    def __init__(self, db):
        self.db = db

    def _transaction(self):
        if not self.db.in_transaction:
            fail('LEXICAL_INDEX_TRANSACTION', 'Index operations require a caller-owned transaction.')

    def initialize(self):
        self._transaction()
        for statement in SCHEMA:
            self.db.execute(statement)
        self.db.execute("INSERT INTO lexical_index_meta VALUES(1,1,'building',0,?)",(NORMALIZATION_VERSION,))

    def _dirty(self, *, rebuild=False):
        self._transaction()
        row = self.db.execute('SELECT format,normalization FROM lexical_index_meta WHERE id=1').fetchone()
        if not row or row[0] != 1 or (not rebuild and row[1]!=NORMALIZATION_VERSION):
            fail('LEXICAL_INDEX_FORMAT', 'Candidate index format is unavailable.')
        self.db.execute("UPDATE lexical_index_meta SET state='building' WHERE id=1")

    @staticmethod
    def _identity(scope, object_id, revision):
        if not all(isinstance(v,str) and v for v in (scope,object_id)) or type(revision) is not int or revision < 1:
            fail('INPUT_INVALID', 'Invalid candidate index identity.')

    def put_assertion(self, scope, assertion_id, revision, body):
        self._identity(scope,assertion_id,revision)
        if not isinstance(body,dict) or not isinstance(body.get('text'),str) or not isinstance(body.get('predicate',''),str):
            fail('INPUT_INVALID', 'Invalid candidate index body.')
        if any(body.get(key) is not None and (not isinstance(body[key],str) or not body[key])
               for key in ('subject_id','object_entity_id')):
            fail('INPUT_INVALID', 'Invalid candidate entity reference.')
        self._dirty()
        # NUL is a boundary for terms without NUL. Replace it so FTS indexes the
        # suffix too; queries containing NUL always use the original scan path.
        content = normalized(body['text']+' '+body.get('predicate','')).replace('\0',' ')
        values=(scope,'assertion',assertion_id,revision,body.get('subject_id'),body.get('object_entity_id'),content)
        old=self.db.execute('SELECT scope_id,kind,object_id,revision,subject_id,object_entity_id,text FROM lexical_documents WHERE scope_id=? AND kind=? AND object_id=? AND revision=?',values[:4]).fetchone()
        if old:
            if tuple(old) != values:
                fail('LEXICAL_INDEX_REVISION', 'Index revision content changed; rebuild from canonical data.')
            return
        self.db.execute('INSERT INTO lexical_documents(scope_id,kind,object_id,revision,subject_id,object_entity_id,text) VALUES(?,?,?,?,?,?,?)',values)

    def put_entity(self, scope, entity_id, revision, name):
        self._identity(scope,entity_id,revision)
        if not isinstance(name,str):fail('INPUT_INVALID','Invalid candidate entity name.')
        self._dirty()
        content=normalized(name).replace('\0',' ')
        old=self.db.execute("SELECT revision,text FROM lexical_documents WHERE scope_id=? AND kind='entity' AND object_id=?",
                            (scope,entity_id)).fetchone()
        if old and (old[0]>revision or (old[0]==revision and old[1]!=content)):
            fail('LEXICAL_INDEX_REVISION','Entity index update is older than its current revision.')
        # Current entity names apply to both current and accepted assertions.
        # Historical entity revisions remain in canonical storage, not here.
        self.db.execute("DELETE FROM lexical_documents WHERE scope_id=? AND kind='entity' AND object_id=?",(scope,entity_id))
        self.db.execute("INSERT INTO lexical_documents(scope_id,kind,object_id,revision,text) VALUES(?,'entity',?,?,?)",
                        (scope,entity_id,revision,content))

    def seal(self, watermark):
        self._transaction()
        if type(watermark) is not int or watermark < 0:fail('INPUT_INVALID','Invalid index watermark.')
        head=self.db.execute('SELECT format,watermark,normalization FROM lexical_index_meta WHERE id=1').fetchone()
        if not head or head[0]!=1 or head[2]!=NORMALIZATION_VERSION:fail('LEXICAL_INDEX_FORMAT','Candidate index format is unavailable.')
        if watermark<head[1]:fail('LEXICAL_INDEX_STALE','Index watermark cannot move backwards.')
        self.db.execute("UPDATE lexical_index_meta SET state='ready',watermark=? WHERE id=1 AND format=1",(watermark,))

    def rebuild(self, assertions, entities, *, watermark):
        """Replace derived data atomically in the caller's transaction.

        assertion tuples: (scope,id,revision,body); entity tuples: (scope,id,revision,name).
        The caller, not this component, certifies that input coverage is complete.
        """
        self._dirty(rebuild=True)
        self.db.execute('DELETE FROM lexical_documents')
        self.db.execute('UPDATE lexical_index_meta SET normalization=? WHERE id=1',(NORMALIZATION_VERSION,))
        for record in assertions:self.put_assertion(*record)
        for record in entities:self.put_entity(*record)
        self.seal(watermark)

    def _checkpoint(self, expected_watermark):
        self._transaction()
        if type(expected_watermark) is not int or expected_watermark<0:fail('INPUT_INVALID','Invalid index watermark.')
        try:
            head=self.db.execute('SELECT format,state,watermark,normalization FROM lexical_index_meta WHERE id=1').fetchone()
        except sqlite3.DatabaseError:
            fail('LEXICAL_INDEX_UNAVAILABLE','Candidate index is unavailable; use canonical retrieval.')
        if not head or tuple(head)!=(1,'ready',expected_watermark,NORMALIZATION_VERSION):
            fail('LEXICAL_INDEX_STALE','Candidate index is incomplete or stale; use canonical retrieval.')

    def subject_candidates(self, scope, subject_id, *, expected_watermark, max_candidates=None):
        """Exact subject revisions only; canonical structural gates still apply."""
        self._identity(scope,subject_id,1)
        self._checkpoint(expected_watermark)
        if max_candidates is not None and (type(max_candidates) is not int or not 1<=max_candidates<=1000000):
            fail('INPUT_INVALID','Invalid candidate memory budget.')
        sql="SELECT object_id,revision FROM lexical_documents WHERE scope_id=? AND kind='assertion' AND subject_id=?"
        arguments=[scope,subject_id]
        if max_candidates is not None:sql+=' LIMIT ?';arguments.append(max_candidates+1)
        try:
            result={(row[0],row[1]) for row in self.db.execute(sql,arguments)}
            return None if max_candidates is not None and len(result)>max_candidates else result
        except sqlite3.DatabaseError:
            fail('LEXICAL_INDEX_UNAVAILABLE','Subject candidate index cannot be read; use canonical retrieval.')

    def candidates(self, scope, query, *, expected_watermark, max_candidates=None):
        """Return a superset of exact (assertion_id,revision), or None for scan.

        Long terms may match different fields/names. Remaining short/control
        terms must still be tested by canonical lexical matching afterwards.
        Optional memory budget returns None for a complete scan when exceeded;
        no top-k cap may silently discard candidates.
        """
        self._transaction()
        if not isinstance(scope,str) or not scope or not isinstance(query,str) or not query.strip() or len(query)>500:
            fail('INPUT_INVALID','Invalid candidate query.')
        if type(expected_watermark) is not int or expected_watermark<0:fail('INPUT_INVALID','Invalid index watermark.')
        if max_candidates is not None and (type(max_candidates) is not int or not 1<=max_candidates<=1000000):
            fail('INPUT_INVALID','Invalid candidate memory budget.')
        self._checkpoint(expected_watermark)
        terms=list(dict.fromkeys(normalized(query).split()))
        usable=[term for term in terms if len(term)>=3 and all(c.isprintable() for c in term)]
        if not usable:return None
        parts=[];arguments=[]
        for term in usable:
            # Quoted FTS literals prevent operators, punctuation and quotes from
            # changing the query. Matching stays a substring candidate filter.
            literal='"'+term.replace('"','""')+'"'
            parts.append("""SELECT object_id,revision FROM lexical_documents
                WHERE scope_id=? AND kind='assertion' AND rowid IN (
                    SELECT rowid FROM lexical_fts WHERE lexical_fts MATCH ?)
                UNION SELECT a.object_id,a.revision FROM lexical_documents e
                    JOIN lexical_documents a ON a.scope_id=e.scope_id AND a.kind='assertion' AND a.subject_id=e.object_id
                    WHERE e.scope_id=? AND e.kind='entity' AND e.rowid IN (
                        SELECT rowid FROM lexical_fts WHERE lexical_fts MATCH ?)
                UNION SELECT a.object_id,a.revision FROM lexical_documents e
                    JOIN lexical_documents a ON a.scope_id=e.scope_id AND a.kind='assertion' AND a.object_entity_id=e.object_id
                    WHERE e.scope_id=? AND e.kind='entity' AND e.rowid IN (
                        SELECT rowid FROM lexical_fts WHERE lexical_fts MATCH ?)""")
            arguments.extend((scope,literal)*3)
        # Parenthesize each term's union via CTEs before intersecting terms.
        ctes=','.join(f't{i} AS ({part})' for i,part in enumerate(parts))
        sql='WITH '+ctes+' '+' INTERSECT '.join(f'SELECT object_id,revision FROM t{i}' for i in range(len(parts)))
        if max_candidates is not None:
            sql+=' LIMIT ?';arguments.append(max_candidates+1)
        try:
            if max_candidates is not None:
                # A bounded direct-body intersection is a lower bound on the
                # union-of-fields candidate set. If it already exceeds budget,
                # avoid materializing the full union and request the same scan.
                expression=' AND '.join('"'+term.replace('"','""')+'"' for term in usable)
                probe='''SELECT 1 FROM lexical_fts CROSS JOIN lexical_documents d
                    WHERE lexical_fts MATCH ? AND d.rowid=lexical_fts.rowid
                    AND d.scope_id=? AND d.kind='assertion' LIMIT ?'''
                if sum(1 for _ in self.db.execute(probe,(expression,scope,max_candidates+1)))>max_candidates:
                    return None
            result={(row[0],row[1]) for row in self.db.execute(sql,arguments)}
            return None if max_candidates is not None and len(result)>max_candidates else result
        except sqlite3.DatabaseError:
            fail('LEXICAL_INDEX_UNAVAILABLE','Candidate index cannot be read; use canonical retrieval.')
