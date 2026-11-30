"""Differential no-vector retrieval against the original lexical implementation."""
import sqlite3,unittest
from types import SimpleNamespace
from retrieval import FactRetriever
from seraph_platform.legacy_search import rank_records


class SearchTests(unittest.TestCase):
    def setUp(self):
        self.records=[]
        for identity,content,tags in [(1,'soul stores memory in SQLite','infra'),(2,'Trilium holds reviewed notes','soul'),
            (3,'Unrelated runtime metadata','poto'),(4,'soul 的记忆文件存储与配置','记忆'),(5,'generic 配置','unrelated')]:
            self.records.append({'fact_id':identity,'content':content,'tags':tags,'category':'general','trust_score':.8,'legacy_metadata_only':True})
        self.connection=sqlite3.connect(':memory:');self.connection.row_factory=sqlite3.Row;self.addCleanup(self.connection.close)
        self.connection.execute('CREATE TABLE facts (fact_id INTEGER PRIMARY KEY,content TEXT,tags TEXT,category TEXT,trust_score REAL,hrr_vector BLOB,created_at TEXT,updated_at TEXT)')
        self.connection.execute('CREATE VIRTUAL TABLE facts_fts USING fts5(content,tags,content=facts,content_rowid=fact_id)')
        for r in self.records:
            self.connection.execute('INSERT INTO facts VALUES (?,?,?,?,?,NULL,?,?)',(r['fact_id'],r['content'],r['tags'],r['category'],r['trust_score'],'',''))
            self.connection.execute('INSERT INTO facts_fts(rowid,content,tags) VALUES (?,?,?)',(r['fact_id'],r['content'],r['tags']))
        self.original=FactRetriever(SimpleNamespace(_conn=self.connection),fts_weight=.6,jaccard_weight=.4,hrr_weight=0)

    def test_natural_language_tags_or_and_chinese_match_original_scores_and_order(self):
        for query in ('soul Trilium','how does soul store memory','poto','soul 记忆配置','soul ("Trilium")'):
            with self.subTest(query=query):
                old=self.original.search(query,limit=10)
                new=rank_records(self.records,query,10)
                self.assertEqual([(r['fact_id'],r['score']) for r in old],[(r['fact_id'],r['score']) for r in new])
        self.assertEqual([r['fact_id'] for r in rank_records(self.records,'poto',10)],[3])
        self.assertNotIn(5,[r['fact_id'] for r in rank_records(self.records,'soul 记忆配置',10)])

    def test_only_supplied_eligible_records_are_indexed_and_no_confidence_is_invented(self):
        remaining=[r for r in self.records if r['fact_id']!=2]
        self.assertNotIn(2,[r['fact_id'] for r in rank_records(remaining,'soul Trilium',10)])
        native={**self.records[0],'trust_score':None,'legacy_metadata_only':False}
        result=rank_records([native],'soul',10)[0]
        self.assertIsNone(result['trust_score']);self.assertIsNone(native['trust_score'])
        with self.assertRaises(ValueError):rank_records([native,native],'soul',10)

    def test_provider_corruption_is_not_reported_as_empty_recall(self):
        from seraph_platform.legacy_search import _NoVectorRetriever
        class Broken:
            def execute(self,*_):raise sqlite3.OperationalError('database disk image is malformed')
        with self.assertRaises(sqlite3.OperationalError):_NoVectorRetriever(Broken()).search('soul')
        self.assertEqual(rank_records(self.records,'AND',10),[])
