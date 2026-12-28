from test_schema_fixture import SOURCE_REVIEW_HISTORY_OBJECTS,SCOPE_CURRENT_OBJECTS,INSTANCE_OBJECTS
from test_schema_fixture import EVIDENCE_APPROVAL_LOOKUP_OBJECTS
from test_schema_fixture import EVIDENCE_APPEND_SCAN_OBJECTS,EVIDENCE_APPEND_SCAN_TABLES
from test_schema_fixture import COALESCENCE_EXTENSION_LOOKUP_OBJECTS
from test_schema_fixture import COALESCENCE_EXTENSION_OBJECTS,COALESCENCE_EXTENSION_TABLES
from test_schema_fixture import COALESCENCE_ADOPTION_STATE_OBJECTS,COALESCENCE_ADOPTION_STATE_TABLES
from test_schema_fixture import COALESCENCE_ADOPTION_OBJECTS,COALESCENCE_ADOPTION_TABLES
from test_schema_fixture import COALESCENCE_EVIDENCE_OBJECTS,COALESCENCE_EVIDENCE_TABLES
from test_schema_fixture import ASSERTION_IDENTITY_OBJECTS
from test_schema_fixture import PARENT_LINK_OBJECTS
from seraph_platform.scope_mutation_tracking import expected_objects as scope_objects
from test_schema_fixture import EVIDENCE_IDENTITY_TABLES,EVIDENCE_IDENTITY_OBJECTS,NOTE_SELECTION_OBJECTS,MAPPING_MULTIPLICITY_OBJECTS,INTERPRETATION_OBJECTS
from test_schema_fixture import IDENTITY_REVIEW_TABLES,IDENTITY_REVIEW_OBJECTS
from test_schema_fixture import ALIAS_OBJECTS,REFRESH_INDEX_OBJECTS,assert_current_schema,assert_empty_alias_table
"""Command attribution is append-only, exact-revision and not unlink permission."""
from concurrent.futures import ThreadPoolExecutor
from contextlib import closing
from pathlib import Path
import json,sqlite3,threading,unittest
from unittest.mock import patch
import test_retrieval as fixtures
from test_schema_fixture import without_evidence_contributions_schema,EVIDENCE_CONTRIBUTION_OBJECTS,EVIDENCE_PRODUCER_OBJECTS,EVIDENCE_WITHDRAWAL_OBJECTS,EVIDENCE_TASK_OBJECTS,READ_PAYLOAD_OBJECTS,READ_EVIDENCE_OBJECTS,READ_MUTATION_OBJECTS,REVIEW_LOOKUP_OBJECTS,REDIRECT_OBJECTS,REDIRECT_TABLES
from seraph_platform import PlatformStore,PlatformError
from seraph_platform.evidence_contributions import EvidenceContributions


class ContributionTests(unittest.TestCase):
    add=fixtures.RetrievalTests.add
    def setUp(self):
        fixtures.RetrievalTests.setUp(self)
        self.api=EvidenceContributions(self.store)
        self.source=self.store.record_source(self.admin,self.scope,system='test',external_id='contribution',content='Synthetic evidence',operation_id='contribution-source')
        self.body={'text':'Synthetic contribution claim'}
    def create(self,op='producer-one',*,store=None):
        return (store or self.store).create_assertion(self.admin,self.scope,body=self.body,
            source_id=self.source['source_id'],source_revision=1,operation_id=op)
    def read(self,fact,**kw):return self.api.get(self.agent,self.scope,fact['assertion_id'],assertion_revision=fact['revision'],**kw)
    def test_shared_edge_commands_are_separate_and_replay_does_not_add_a_claim(self):
        fact=self.create();self.assertEqual(self.create('producer-two'),fact)
        self.assertEqual(self.create(),fact)
        before=self.store.db.total_changes;value=self.read(fact)
        self.assertEqual(self.store.db.total_changes,before)
        self.assertEqual([r['edge_added'] for r in value['items']],[True,False])
        self.assertTrue(all(r['attribution_known'] for r in value['items']))
        self.assertFalse(value['exclusive_ownership_proven']);self.assertFalse(value['withdrawal_available'])
        self.assertFalse(value['has_unknown_attribution']);self.assertFalse(value['has_unrecorded_evidence'])
        self.assertEqual(self.store.db.execute('SELECT count(*) FROM assertion_evidence').fetchone()[0],1)
        self.assertNotIn('producer-one',json.dumps(value));self.assertNotIn('principal_id',json.dumps(value))
        with self.assertRaises(PlatformError) as error:
            self.store.create_assertion(self.admin,self.scope,body={'text':'Changed input'},source_id=self.source['source_id'],source_revision=1,operation_id='producer-one')
        self.assertEqual(error.exception.code,'OPERATION_REUSED');self.assertEqual(self.read(fact),value)
    def test_exact_revision_and_monotone_pagination_preserve_contributors(self):
        fact=self.create();self.create('producer-two');self.create('producer-three')
        first=self.read(fact,limit=1);second=self.read(fact,limit=2,after_sequence=first['next_after_sequence'])
        self.assertTrue(first['has_more']);self.assertFalse(second['has_more'])
        self.assertEqual(len({r['contribution_id'] for r in first['items']+second['items']}),3)
        revised=self.store.revise_assertion(self.admin,self.scope,fact['assertion_id'],body={'text':'Synthetic newer contribution'},
            source_id=self.source['source_id'],source_revision=1,expected_revision=1,reason='Synthetic revision',operation_id='producer-revise')
        self.assertEqual(len(self.read(fact)['items']),3)
        current=self.read(revised);self.assertEqual(len(current['items']),1)
        self.assertEqual(current['items'][0]['origin_kind'],'assertion.revise');self.assertTrue(current['items'][0]['edge_added'])
        for options in ({'limit':True},{'limit':101},{'after_sequence':True},{'after_sequence':-1},{'after_sequence':2**63}):
            with self.assertRaises(PlatformError):self.read(fact,**options)
        with self.assertRaises(PlatformError):self.api.get(self.agent,self.scope,fact['assertion_id'],assertion_revision=True)
    def test_ledger_and_physical_edge_roll_back_with_receipt_and_event(self):
        event=self.store._event
        def fail(*a,**kw):
            if a[4]=='evidence.attached':raise RuntimeError('Synthetic last-event failure')
            return event(*a,**kw)
        with patch.object(self.store,'_event',side_effect=fail):
            with self.assertRaises(RuntimeError):self.create()
        for table in ('assertions','assertion_evidence','evidence_contributions'):
            self.assertEqual(self.store.db.execute('SELECT count(*) FROM '+table).fetchone()[0],0)
        self.assertFalse(self.store.db.execute("SELECT 1 FROM operations WHERE operation_id='producer-one'").fetchone())
        fact=self.create();self.assertEqual(len(self.read(fact)['items']),1)
    def test_immutable_ledger_requires_a_real_command_receipt_and_known_added_state(self):
        fact=self.create()
        for sql in ('UPDATE evidence_contributions SET edge_added=0','DELETE FROM evidence_contributions'):
            with self.assertRaises(sqlite3.IntegrityError),self.store.transaction():self.store.db.execute(sql)
        with self.assertRaises(sqlite3.IntegrityError),self.store.transaction():
            self.api._record(self.admin,self.scope,fact['assertion_id'],1,self.source['source_id'],1,operation_id='no-command-receipt',kind='assertion.create',edge_added=False)
        self.assertEqual(len(self.read(fact)['items']),1)
        with self.assertRaises(RuntimeError):
            self.api._record(self.admin,self.scope,fact['assertion_id'],1,self.source['source_id'],1,operation_id='outside',kind='assertion.create',edge_added=False)
    def test_two_connections_contribute_once_each_to_one_canonical_edge(self):
        barrier=threading.Barrier(2)
        def create(number):
            with closing(PlatformStore(self.store.path)) as other:
                barrier.wait(timeout=5);return self.create('concurrent-'+str(number),store=other)
        with ThreadPoolExecutor(max_workers=2) as pool:results=list(pool.map(create,range(2)))
        self.assertEqual(results[0],results[1]);value=self.read(results[0])
        self.assertEqual(sorted(r['edge_added'] for r in value['items']),[False,True])
        self.assertEqual(len(value['items']),2)
    def test_scope_revocation_and_unrecorded_edge_are_not_silently_repaired(self):
        fact=self.create();private=self.store.create_scope(self.admin,'Private evidence')
        with self.assertRaises(PlatformError):self.api.get(self.agent,private,fact['assertion_id'],assertion_revision=1)
        other=self.store.record_source(self.admin,self.scope,system='test',external_id='untracked',content='Synthetic external write',operation_id='untracked-source')
        with self.store.transaction():self.store.db.execute('INSERT INTO assertion_evidence VALUES (?,?,?,?,?)',(fact['assertion_id'],1,self.scope,other['source_id'],1))
        before=self.store.db.total_changes;value=self.read(fact)
        self.assertTrue(value['has_unrecorded_evidence']);self.assertEqual(len(value['items']),1)
        self.assertEqual(self.store.db.total_changes,before)
        self.store.set_grants(self.admin,self.agent.principal_id,self.scope,[])
        with self.assertRaises(PlatformError):self.read(fact)
    def test_metadata_queries_do_not_load_body_or_scan_all_native_contributions(self):
        fact=self.create();self.create('metadata-second')
        def measured():
            steps=[0]
            def tick():steps[0]+=1;return 0
            self.store.db.set_progress_handler(tick,1)
            try:
                with patch.object(self.store,'get_assertion',side_effect=AssertionError('Metadata must not load body/evidence')):
                    value=self.read(fact,limit=1)
            finally:self.store.db.set_progress_handler(None,0)
            self.assertTrue(value['has_more']);return value,steps[0]
        value,before=measured()
        for number in range(200):self.create('metadata-producer-'+str(number))
        newer,after=measured();self.assertEqual(newer,value);self.assertLessEqual(after,before+100)

    def historical(self):
        fact=self.create();self.create('producer-two');path=self.store.path.parent/'historical56.db'
        with closing(sqlite3.connect(path)) as db:
            self.store.db.backup(db);without_evidence_contributions_schema(db)
            db.execute("UPDATE platform_meta SET value='56' WHERE key='schema_version'");db.commit()
        return fact,path
    def snapshot(self,path):
        with closing(sqlite3.connect(path)) as db:
            return {'schema':list(db.execute('SELECT type,name,sql FROM sqlite_master ORDER BY type,name')),
                'tables':{name:sorted(repr(tuple(r)) for r in db.execute('SELECT * FROM "'+name+'"')) for (name,) in db.execute("SELECT name FROM sqlite_master WHERE type='table' AND name NOT LIKE 'sqlite_%'").fetchall()}}
    def test_56_backfill_is_unknown_not_reconstructed_from_old_receipts(self):
        fact,path=self.historical();before=self.snapshot(path);inode=path.stat().st_ino
        with closing(PlatformStore(path)) as upgraded:
            assert_current_schema(self,upgraded);assert_empty_alias_table(self,upgraded)
            api=EvidenceContributions(upgraded);old=api.get(self.agent,self.scope,fact['assertion_id'],assertion_revision=1)
            self.assertEqual(len(old['items']),1);entry=old['items'][0]
            self.assertEqual(entry['origin_kind'],'legacy_unknown');self.assertIsNone(entry['edge_added']);self.assertIsNone(entry['created_at'])
            self.assertTrue(old['has_unknown_attribution']);self.assertFalse(entry['attribution_known'])
            self.assertEqual(self.create(store=upgraded),fact)  # Replay the pre-upgrade receipt.
            self.assertEqual(api.get(self.agent,self.scope,fact['assertion_id'],assertion_revision=1),old)
            self.create('new-after-upgrade',store=upgraded)
            now=api.get(self.agent,self.scope,fact['assertion_id'],assertion_revision=1)
            self.assertEqual(len(now['items']),2);self.assertFalse(now['items'][1]['edge_added']);self.assertTrue(now['has_unknown_attribution'])
            self.assertFalse(upgraded.db.execute('PRAGMA foreign_key_check').fetchall())
        self.assertEqual(path.stat().st_ino,inode)
        after=self.snapshot(path)
        self.assertEqual({k:after['tables'][k] for k in before['tables'] if k not in ('platform_meta','operations')},
            {k:v for k,v in before['tables'].items() if k not in ('platform_meta','operations')})
        self.assertEqual({row[1] for row in after['schema']}-{row[1] for row in before['schema']},EVIDENCE_CONTRIBUTION_OBJECTS|EVIDENCE_PRODUCER_OBJECTS|EVIDENCE_WITHDRAWAL_OBJECTS|EVIDENCE_TASK_OBJECTS|READ_PAYLOAD_OBJECTS|READ_EVIDENCE_OBJECTS|READ_MUTATION_OBJECTS|REVIEW_LOOKUP_OBJECTS|REDIRECT_OBJECTS|IDENTITY_REVIEW_OBJECTS|EVIDENCE_IDENTITY_OBJECTS|NOTE_SELECTION_OBJECTS|MAPPING_MULTIPLICITY_OBJECTS|{'endpoint_review_bindings','verification_resumption_events','verification_resumption_receipts'}|INTERPRETATION_OBJECTS|set(scope_objects())|ALIAS_OBJECTS|REFRESH_INDEX_OBJECTS|PARENT_LINK_OBJECTS|ASSERTION_IDENTITY_OBJECTS|COALESCENCE_EVIDENCE_OBJECTS|COALESCENCE_ADOPTION_OBJECTS|COALESCENCE_ADOPTION_STATE_OBJECTS|COALESCENCE_EXTENSION_OBJECTS|COALESCENCE_EXTENSION_LOOKUP_OBJECTS|EVIDENCE_APPEND_SCAN_OBJECTS|EVIDENCE_APPROVAL_LOOKUP_OBJECTS|SOURCE_REVIEW_HISTORY_OBJECTS|SCOPE_CURRENT_OBJECTS|INSTANCE_OBJECTS)
    def test_partial_migration_rolls_back_backfill_and_metadata(self):
        _,path=self.historical();before=self.snapshot(path);read=Path.read_text
        def broken(p,*a,**kw):
            return read(p,*a,**kw)+'\nCREATE TABLE incomplete(' if p.name=='migration_v57.sql' else read(p,*a,**kw)
        with patch.object(Path,'read_text',broken):
            with self.assertRaises(PlatformError):PlatformStore(path)
        self.assertEqual(self.snapshot(path),before)

class ContributionHTTPTests(unittest.TestCase):
    def test_read_tool_schema_and_authentication_use_existing_permission_ceiling(self):
        import test_platform_service as fixtures
        from seraph_platform.service import Credential
        h=fixtures.ServiceTests();h.setUp();self.addCleanup(h.doCleanups)
        source=h.store.record_source(h.owner,h.scope,system='test',external_id='ledger-http',content='Synthetic HTTP evidence',operation_id='ledger-http-source')
        fact=h.store.create_assertion(h.owner,h.scope,body={'text':'Synthetic HTTP contribution'},source_id=source['source_id'],source_revision=1,operation_id='ledger-http-claim')
        existing=h.service.credentials[0]
        h.service.credentials=(Credential(existing.digest,existing.principal_id,existing.scope_ids,existing.expires_at,frozenset({'read'})),)
        spec=next(item for item in h.service.descriptors() if item['name']=='evidence_contributions_get')
        self.assertEqual(spec['inputSchema']['properties']['after_sequence']['type'],'integer')
        self.assertFalse(spec['inputSchema']['additionalProperties'])
        before=h.store.db.total_changes
        status,reply=h.call('evidence_contributions_get',assertion_id=fact['assertion_id'],assertion_revision=1,limit=1)
        self.assertEqual(status,200);self.assertEqual(len(reply['result']['items']),1)
        self.assertTrue(reply['result']['read_only']);self.assertFalse(reply['result']['withdrawal_available'])
        self.assertEqual(h.store.db.total_changes,before)
        self.assertEqual(h.call('evidence_contributions_get',assertion_id=fact['assertion_id'],assertion_revision=1,principal_id=h.owner.principal_id)[0],400)
        self.assertEqual(h.call('evidence_contributions_get',scope_id=h.private,assertion_id=fact['assertion_id'],assertion_revision=1)[0],404)
        h.store.set_grants(h.owner,h.agent.principal_id,h.scope,[])
        self.assertEqual(h.call('evidence_contributions_get',assertion_id=fact['assertion_id'],assertion_revision=1)[0],404)
