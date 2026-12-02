from pathlib import Path
import tempfile
import unittest
from seraph_platform import PlatformStore, Session, PlatformError
from seraph_platform.retrieval import Retrieval

ROOT = Path(__file__).resolve().parents[1]


class RetrievalTests(unittest.TestCase):
    def setUp(self):
        scratch = ROOT/'artifacts/retrieval-tests'; scratch.mkdir(parents=True, exist_ok=True)
        self.temp = tempfile.TemporaryDirectory(dir=scratch); self.addCleanup(self.temp.cleanup)
        self.store = PlatformStore(Path(self.temp.name)/'db', clock=lambda: 1800000000)
        self.addCleanup(self.store.close)
        self.admin = Session(self.store.bootstrap('Local', 'Owner')['principal_id'])
        self.scope = self.store.create_scope(self.admin, 'Shared')
        self.agent = Session(self.store.provision_principal(self.admin, 'Agent'))
        self.store.set_grants(self.admin, self.agent.principal_id, self.scope, ['read'])
        self.retrieval = Retrieval(self.store)
        self.counter = 0

    def add(self, text, **fields):
        self.counter += 1
        source = self.store.record_source(self.admin, self.scope, system='test', external_id=str(self.counter), content=text, operation_id=f's-{self.counter}')
        result = self.store.create_assertion(self.admin, self.scope, body={'text':text, **fields}, source_id=source['source_id'], source_revision=1, operation_id=f'a-{self.counter}')
        return result, source

    def search(self, query='memory', **kwargs):
        return self.retrieval.search(self.agent, self.scope, query=query, **kwargs)

    def test_same_snapshot_watermark_cannot_certify_time_validity(self):
        from datetime import datetime,timezone
        now=[1800000000.0];self.store.clock=lambda:now[0]
        iso=lambda t:datetime.fromtimestamp(t,timezone.utc).isoformat()
        self.add('memory scheduled',valid_from=iso(now[0]+.25),valid_until=iso(now[0]+.75))
        before=self.store.db.total_changes
        with self.store.transaction(read_only=True):
            token=self.store._transaction_token
            early=self.search();self.assertEqual(early['total'],0)
            now[0]+=.25
            active=self.search();self.assertEqual(active['total'],1)
            now[0]+=.5
            expired=self.search();self.assertEqual(expired['total'],0)
            self.assertIs(self.store._transaction_token,token)
            self.assertEqual({early['watermark'],active['watermark'],expired['watermark']},{early['watermark']})
        self.assertEqual(self.store.db.total_changes,before)

    def test_cursor_stales_at_time_boundary_without_any_database_change(self):
        from datetime import datetime,timezone
        now=[1800000000.0];self.store.clock=lambda:now[0]
        expiry=datetime.fromtimestamp(now[0]+.125,timezone.utc).isoformat()
        self.add('memory permanent');self.add('memory expires',valid_until=expiry)
        first=self.search(limit=1);self.assertEqual(first['total'],2);self.assertTrue(first['next_cursor'])
        before=self.store.db.total_changes;now[0]+=.125
        with self.assertRaises(PlatformError) as error:self.search(limit=1,cursor=first['next_cursor'])
        self.assertEqual(error.exception.code,'CURSOR_STALE')
        current=self.search(limit=1);self.assertEqual(current['total'],1);self.assertEqual(current['watermark'],first['watermark'])
        self.assertEqual(self.store.db.total_changes,before)

    def test_clock_rewind_rechecks_previously_active_knowledge(self):
        from datetime import datetime,timezone
        now=[1800000000.0];self.store.clock=lambda:now[0]
        start=datetime.fromtimestamp(now[0],timezone.utc).isoformat()
        self.add('memory starts now',valid_from=start)
        first=self.search();self.assertEqual(first['total'],1)
        now[0]-=.001
        earlier=self.search();self.assertEqual(earlier['total'],0);self.assertEqual(earlier['watermark'],first['watermark'])

    def test_nonmatches_skip_evidence_but_matches_still_require_current_sources(self):
        from unittest.mock import patch
        good, _ = self.add('unique-needle current')
        self.add('unique-needle stale')
        for i in range(5): self.add('unrelated '+str(i))
        self.store.record_source(self.admin, self.scope, system='test', external_id='2',
            content='changed', expected_revision=1, operation_id='changed-source')
        before = self.store.db.total_changes
        with patch.object(self.retrieval, '_source_eligible', wraps=self.retrieval._source_eligible) as check:
            result = self.search('UNIQUE-NEEDLE')
            self.assertEqual(check.call_count, 2)
        self.assertEqual([r['assertion_id'] for r in result['items']], [good['assertion_id']])
        with patch.object(self.retrieval, '_source_eligible', wraps=self.retrieval._source_eligible) as check:
            self.assertEqual(self.search('absent')['total'], 0)
            check.assert_not_called()
        self.assertEqual(self.store.db.total_changes, before)

    def test_large_read_digest_preserves_cursor_format_without_raising_write_limit(self):
        from unittest.mock import patch
        from seraph_platform.core import digest
        from seraph_platform.retrieval import results_digest
        small = [{'assertion_id':'a', 'text':'中文 Ａ', 'score':1}]
        self.assertEqual(results_digest(small), digest(small))
        rows = [{'assertion_id':str(i), 'body':{'text':'记忆'*1000}, 'score':1}
                for i in range(200)]
        with self.assertRaises(PlatformError) as caught: digest(rows)
        self.assertEqual(caught.exception.code, 'INPUT_TOO_LARGE')
        before = self.store.db.total_changes
        with patch.object(self.retrieval, '_eligible', return_value=rows):
            first = self.search(limit=10)
            second = self.search(limit=10, cursor=first['next_cursor'])
            self.assertEqual(first['total'], 200)
            self.assertEqual(len(second['items']), 10)
            self.assertNotEqual(first['items'], second['items'])
            rows[0]['body']['text'] = 'changed'
            with self.assertRaises(PlatformError) as caught:
                self.search(limit=10, cursor=first['next_cursor'])
            self.assertEqual(caught.exception.code, 'CURSOR_STALE')
        self.assertEqual(self.store.db.total_changes, before)

    def test_shared_source_checks_are_snapshot_local_and_revisions_stay_separate(self):
        from unittest.mock import patch
        _, source = self.add('memory shared one')
        for i in range(4):
            self.store.create_assertion(self.admin, self.scope, body={'text':'memory shared '+str(i)},
                source_id=source['source_id'], source_revision=1, operation_id='shared-'+str(i))
        with patch.object(self.retrieval, '_source_eligible', wraps=self.retrieval._source_eligible) as check:
            self.assertEqual(self.search()['total'], 5)
            self.assertEqual(check.call_count, 1)
        self.assertFalse(self.store.db.in_transaction)
        with patch.object(self.retrieval, '_source_eligible', wraps=self.retrieval._source_eligible) as check:
            self.assertEqual(len(self.retrieval._eligible(self.agent,self.scope,'L2',None)), 5)
            self.assertEqual(check.call_count, 5)  # No snapshot, no memoization.
        self.store.record_source(self.admin,self.scope,system='test',external_id='1',
            content='updated source',expected_revision=1,operation_id='shared-update')
        self.store.create_assertion(self.admin,self.scope,body={'text':'memory shared new revision'},
            source_id=source['source_id'],source_revision=2,operation_id='shared-new')
        with patch.object(self.retrieval, '_source_eligible', wraps=self.retrieval._source_eligible) as check:
            result = self.search()
            self.assertEqual(check.call_count, 2)
            self.assertEqual(result['total'], 1)
            self.assertEqual(result['items'][0]['evidence'][0]['source_revision'], 2)
        from seraph_platform.trust import EvidenceTrust
        EvidenceTrust(self.store).source_attest(self.admin,self.scope,source['source_id'],
            source_revision=2,expected_attestation_revision=0,status='retracted',
            origin_family='test',origin_ref='synthetic-source',reason='Stop recall',operation_id='shared-stop')
        self.assertEqual(self.search()['total'], 0)

    def test_read_snapshot_allows_other_connection_commit_and_rechecks_next_search(self):
        from unittest.mock import patch
        fact, source = self.add('memory original')
        writer = PlatformStore(self.store.path, clock=lambda:1800000000)
        self.addCleanup(writer.close)
        writer.db.execute('PRAGMA busy_timeout=100')
        original = self.retrieval._eligible
        def during(*args, **kwargs):
            rows = original(*args, **kwargs)  # Establish the reader snapshot.
            writer.record_source(self.admin,self.scope,system='test',external_id='1',
                content='changed concurrently',expected_revision=1,operation_id='parallel-source')
            self.assertEqual(self.store.db.execute('PRAGMA query_only').fetchone()[0], 1)
            return rows
        with patch.object(self.retrieval, '_eligible', side_effect=during):
            self.assertEqual(self.search()['items'][0]['assertion_id'], fact['assertion_id'])
        self.assertEqual(self.store.db.execute('PRAGMA query_only').fetchone()[0], 0)
        self.assertEqual(self.search()['total'], 0)

    def test_read_transaction_rejects_writes_and_restores_connection_after_failure(self):
        import sqlite3
        with self.assertRaises(sqlite3.OperationalError) as caught:
            with self.store.transaction(read_only=True):
                with self.store.transaction():
                    self.store.db.execute("UPDATE scopes SET name='forbidden' WHERE id=?",(self.scope,))
        self.assertEqual(caught.exception.sqlite_errorcode, sqlite3.SQLITE_READONLY)
        self.assertEqual(self.store._depth, 0)
        self.assertFalse(self.store.db.in_transaction)
        self.assertEqual(self.store.db.execute('PRAGMA query_only').fetchone()[0], 0)
        self.add('memory after failed read')
        self.assertEqual(self.search()['total'], 1)

    def test_ten_readers_hold_snapshots_together_without_writer_lock_serialization(self):
        from concurrent.futures import ThreadPoolExecutor
        from threading import Barrier
        from unittest.mock import patch
        self.add('memory parallel readers')
        stores = [PlatformStore(self.store.path, clock=lambda:1800000000) for _ in range(10)]
        for store in stores:self.addCleanup(store.close)
        gate = Barrier(10, timeout=5)
        def read(store):
            api = Retrieval(store);original = api._eligible
            def synchronized(*args, **kwargs):
                gate.wait()  # Every reader has already authorized/read its watermark.
                return original(*args, **kwargs)
            before = store.db.total_changes
            with patch.object(api,'_eligible',side_effect=synchronized):
                result = api.search(self.agent,self.scope,query='memory')
            self.assertEqual(store.db.total_changes,before)
            self.assertFalse(store.db.in_transaction)
            self.assertEqual(store.db.execute('PRAGMA query_only').fetchone()[0],0)
            return result
        with ThreadPoolExecutor(max_workers=10) as pool:
            results = list(pool.map(read,stores))
        self.assertEqual(results, [results[0]]*10)
        self.assertEqual(results[0]['total'],1)

    def test_evidence_batches_cross_boundary_without_mixing_sources_or_dropping_gates(self):
        facts = [self.add('memory batch '+str(i)) for i in range(130)]
        self.store.record_source(self.admin,self.scope,system='test',external_id='130',
            content='changed last source',expected_revision=1,operation_id='batch-stale')
        statements=[];self.store.db.set_trace_callback(statements.append)
        try:
            first=self.search(limit=100)
            second=self.search(limit=100,cursor=first['next_cursor'])
            absent=self.search('not-present-anywhere')
        finally:self.store.db.set_trace_callback(None)
        self.assertEqual(first['total'],129)
        self.assertEqual(absent['total'],0)
        expected={fact['assertion_id']:source['source_id'] for fact,source in facts[:-1]}
        items=first['items']+second['items']
        self.assertEqual({item['assertion_id'] for item in items},set(expected))
        for item in items:
            self.assertEqual(item['evidence'],[{'source_id':expected[item['assertion_id']],'source_revision':1}])
        edge_queries=[sql for sql in statements if 'FROM active_assertion_evidence v JOIN sources s' in sql or 'CROSS JOIN active_assertion_evidence v' in sql]
        self.assertEqual(len(edge_queries),4)  # Two batches per matched query, zero for absent.
        plan=[row['detail'] for row in self.store.db.execute('EXPLAIN QUERY PLAN '+edge_queries[0])]
        self.assertTrue(any('assertion_id=? AND assertion_revision=?' in detail for detail in plan),plan)

    def test_managed_marker_is_exact_acceptance_and_does_not_duplicate_candidates(self):
        from unittest.mock import patch
        auto,_ = self.add('memory managed')
        manual,_ = self.add('memory manual')
        for name,fact in [('auto',auto),('manual',manual)]:
            self.store.accept(self.admin,self.scope,fact['assertion_id'],assertion_revision=1,
                expected_assertion_revision=1,expected_acceptance_revision=0,
                reason='Synthetic acceptance',operation_id=name+'-accept')
            for copy in range(2):
                self.store.db.execute('INSERT INTO promotion_records VALUES (?,?,?,?,?,?,?,?,?)',
                    (name+str(copy),self.scope,fact['assertion_id'],1,1,'accepted',1,'{}',1800000000))
        self.store.accept(self.admin,self.scope,manual['assertion_id'],assertion_revision=1,
            expected_assertion_revision=1,expected_acceptance_revision=1,
            reason='Manual replacement of prior acceptance',operation_id='manual-reaccept')
        with patch('seraph_platform.promotion.Promotion.check',return_value={'ready':False}) as guard:
            result=self.search(layer='L3')
            self.assertEqual([r['assertion_id'] for r in result['items']],[manual['assertion_id']])
            self.assertEqual(guard.call_count,1)
        with patch('seraph_platform.promotion.Promotion.check',return_value={'ready':True}) as guard:
            result=self.search(layer='L3')
            self.assertEqual(result['total'],2)
            self.assertEqual(len({r['assertion_id'] for r in result['items']}),2)
            self.assertEqual(guard.call_count,1)

    def test_digest_batch_boundaries_and_one_shot_iterators_preserve_exact_bytes(self):
        import hashlib,json
        from seraph_platform.retrieval import results_digest
        for count in (0,1,63,64,65,127,128,129,10000):
            rows=[{'id':str(i),'body':{'text':'中文 [ ], \" '+str(i),'nested':[None,True,{'z':i,'a':-0.0}]}} for i in range(count)]
            expected=hashlib.sha256(json.dumps(rows,ensure_ascii=False,sort_keys=True,separators=(',',':'),allow_nan=False).encode()).hexdigest()
            self.assertEqual(results_digest(iter(rows)),expected)
        for count in (63,64,65):
            rows=[{'value':1} for _ in range(count)]+[{'value':float('nan')}]
            with self.assertRaises(ValueError):results_digest(iter(rows))

    def test_result_digest_matches_canonical_arrays_for_nested_json_and_large_records(self):
        import hashlib
        import json
        from seraph_platform.retrieval import results_digest
        cases=[[],[{}],[{'z':[None,True,False,0,-0.0,1e100,1e-100],
            'a':{'escaped':'line\nquote" slash\\','unicode':'中文 é Ａ 😀'}}],
            [{'text':'大'*400000}, {'text':'second', 'empty':[]}]]
        for records in cases:
            with self.subTest(count=len(records)):
                canonical=json.dumps(records,ensure_ascii=False,sort_keys=True,
                    separators=(',',':'),allow_nan=False).encode('utf-8')
                self.assertEqual(results_digest(records),hashlib.sha256(canonical).hexdigest())
        for invalid in (float('nan'),float('inf'),float('-inf')):
            with self.assertRaises(ValueError):results_digest([{'score':invalid}])

    def test_lexical_prefilter_skips_nonmatches_but_not_privacy_or_time_guards(self):
        from unittest.mock import patch
        from seraph_platform.privacy import credential_like_json
        good,_=self.add('needle valid')
        self.add('needle password: synthetic-placeholder-only')
        self.add('needle expired',valid_until='2026-01-01T00:00:00Z')
        self.add('needle future',valid_from='2099-01-01T00:00:00Z')
        for i in range(20):self.add('unrelated '+str(i))
        before=self.store.db.total_changes
        with patch('seraph_platform.retrieval.credential_like_json',wraps=credential_like_json) as guard:
            found=self.search('NEEDLE')
            self.assertEqual(guard.call_count,4)
            import json
            for checked in guard.call_args_list:
                self.assertEqual(json.loads(checked.args[1]),checked.args[0])
            self.assertEqual([r['assertion_id'] for r in found['items']],[good['assertion_id']])
        with self.store.transaction(read_only=True):
            with patch('seraph_platform.retrieval.credential_like_json',wraps=credential_like_json) as guard:
                rows=self.retrieval._eligible(self.agent,self.scope,'L2',None)
                self.assertEqual(guard.call_count,24)  # Semantic scans still guard every candidate.
                self.assertEqual(len(rows),21)
        self.assertEqual(self.store.db.total_changes,before)

    def test_current_revision_only_and_read_has_no_business_writes(self):
        fact, source = self.add('memory old')
        self.store.revise_assertion(self.admin, self.scope, fact['assertion_id'], body={'text':'memory corrected'}, source_id=source['source_id'], source_revision=1, expected_revision=1, reason='Correction', operation_id='revise')
        before = self.store.db.total_changes
        self.assertEqual(self.search()['items'][0]['body']['text'], 'memory corrected')
        self.assertEqual(self.search('old')['total'], 0)
        self.assertEqual(self.store.db.total_changes, before)

    def test_credential_label_guard_applies_to_l2_and_l3_without_deleting_evidence(self):
        fact,source=self.add('memory password: synthetic-placeholder-only')
        self.store.accept(self.admin,self.scope,fact['assertion_id'],assertion_revision=1,expected_assertion_revision=1,
            expected_acceptance_revision=0,reason='Synthetic archived acceptance',operation_id='sensitive-accept')
        before=self.store.db.total_changes
        self.assertEqual(self.search(layer='L2')['total'],0);self.assertEqual(self.search(layer='L3')['total'],0)
        self.assertIn('synthetic-placeholder-only',self.store.get_assertion(self.admin,self.scope,fact['assertion_id'])['body']['text'])
        self.assertEqual(self.store.db.total_changes,before)

    def test_l3_requires_acceptance_and_preserves_independent_revision(self):
        fact, source = self.add('memory accepted')
        self.assertEqual(self.search(layer='L3')['total'], 0)
        self.store.accept(self.admin, self.scope, fact['assertion_id'], assertion_revision=1, expected_assertion_revision=1, expected_acceptance_revision=0, reason='Verified', operation_id='accept')
        self.store.revise_assertion(self.admin, self.scope, fact['assertion_id'], body={'text':'memory proposed'}, source_id=source['source_id'], source_revision=1, expected_revision=1, reason='Proposal', operation_id='propose')
        result = self.search(layer='L3')['items'][0]
        self.assertEqual((result['revision'], result['current_revision']), (1,2))
        self.assertEqual(self.search()['items'][0]['revision'], 2)
        self.store.accept(self.admin, self.scope, fact['assertion_id'], assertion_revision=1, expected_assertion_revision=2, expected_acceptance_revision=1, reason='Disputed', operation_id='dispute', status='disputed')
        self.assertEqual(self.search()['total'], 0)
        self.assertEqual(self.search(layer='L3')['total'], 0)

    def test_stale_sources_future_and_expired_are_excluded(self):
        _, source = self.add('memory stale')
        self.store.record_source(self.admin, self.scope, system='test', external_id='1', content='New source', expected_revision=1, operation_id='source-update')
        self.add('memory expired', valid_until='2026-01-01T00:00:00Z')
        self.add('memory future', valid_from='2099-01-01T00:00:00Z')
        self.assertEqual(self.search()['total'], 0)

    def test_pagination_is_stable_and_rejects_changed_knowledge(self):
        for i in range(3): self.add('memory '+str(i))
        first = self.search(limit=2)
        second = self.search(limit=2,cursor=first['next_cursor'])
        self.assertEqual(len({r['assertion_id'] for r in first['items']+second['items']}), 3)
        self.add('memory new')
        with self.assertRaises(PlatformError) as exc: self.search(limit=2,cursor=first['next_cursor'])
        self.assertEqual(exc.exception.code, 'CURSOR_STALE')

    def test_authorization_rechecked_and_private_scope_never_searchable(self):
        self.add('memory shared')
        private = self.store.create_scope(self.admin, 'Private')
        with self.assertRaises(PlatformError): self.retrieval.search(self.agent, private, query='memory')
        self.store.set_grants(self.admin, self.agent.principal_id, self.scope, [])
        with self.assertRaises(PlatformError): self.search()

    def test_literal_query_unicode_and_invalid_cursor(self):
        self.add('记忆平台 ＡＢＣ 100%')
        self.assertEqual(self.search('记忆平台 abc')['total'], 1)
        self.assertEqual(self.search('%')['total'], 1)
        self.assertEqual(self.search("' OR 1=1 --")['total'], 0)
        for cursor in ('!', 'e30=', 'bnVsbA=='):
            with self.assertRaises(PlatformError): self.search(cursor=cursor)

    def test_manual_l3_structural_checks_share_source_eligibility_only_inside_one_query(self):
        from unittest.mock import patch
        from seraph_platform.trust import EvidenceTrust
        subject=self.store.create_entity(self.admin,self.scope,namespace='shared-structure',external_key='host',
            type_key='host',name='Synthetic host',operation_id='shared-structure-host')['entity_id']
        fact,source=self.add('memory shared structural',subject_id=subject,predicate='online',object_value={'type':'boolean','value':True})
        ids=[fact['assertion_id']]
        for number in range(3):
            ids.append(self.store.create_assertion(self.admin,self.scope,
                body={'text':'memory shared structural '+str(number),'subject_id':subject,'predicate':'observed_'+str(number),'object_value':{'type':'boolean','value':True}},
                source_id=source['source_id'],source_revision=1,operation_id='shared-structure-'+str(number))['assertion_id'])
        for number,key in enumerate(ids):
            self.store.accept(self.admin,self.scope,key,assertion_revision=1,expected_assertion_revision=1,
                expected_acceptance_revision=0,reason='Synthetic manual acceptance',operation_id='shared-accept-'+str(number))
        original=Retrieval._source_eligible;before=self.store.db.total_changes
        with patch.object(Retrieval,'_source_eligible',autospec=True,side_effect=original) as checked:
            result=self.search(layer='L3');self.assertEqual(result['total'],4)
            self.assertEqual(checked.call_count,1)
        self.assertEqual(self.store.db.total_changes,before)
        self.assertTrue(all(not row.get('requires_conflict_review') for row in result['items']))
        with patch.object(Retrieval,'_source_eligible',autospec=True,side_effect=original) as checked:
            self.assertEqual(self.search(layer='L3'),result);self.assertEqual(checked.call_count,1)
        EvidenceTrust(self.store).source_attest(self.admin,self.scope,source['source_id'],source_revision=1,
            expected_attestation_revision=0,status='retracted',origin_family='test',origin_ref='shared-structural',
            reason='Synthetic evidence stop',operation_id='shared-structure-stop')
        with patch.object(Retrieval,'_source_eligible',autospec=True,side_effect=original) as checked:
            self.assertEqual(self.search(layer='L3')['total'],0);self.assertEqual(checked.call_count,1)

    def test_structural_children_without_transaction_do_not_reuse_source_results(self):
        from unittest.mock import patch
        subject=self.store.create_entity(self.admin,self.scope,namespace='shared-structure',external_key='host',
            type_key='host',name='Synthetic host',operation_id='shared-structure-host')['entity_id']
        fact,_=self.add('memory structural no snapshot',subject_id=subject,predicate='online',object_value={'type':'boolean','value':True})
        self.store.accept(self.admin,self.scope,fact['assertion_id'],assertion_revision=1,
            expected_assertion_revision=1,expected_acceptance_revision=0,reason='Synthetic',operation_id='accept-no-snapshot')
        other,_=self.add('memory other structural no snapshot',subject_id=subject,predicate='powered',object_value={'type':'boolean','value':True})
        self.store.accept(self.admin,self.scope,other['assertion_id'],assertion_revision=1,
            expected_assertion_revision=1,expected_acceptance_revision=0,reason='Synthetic',operation_id='accept-other-no-snapshot')
        original=Retrieval._source_eligible
        self.assertFalse(self.store.db.in_transaction)
        with patch.object(Retrieval,'_source_eligible',autospec=True,side_effect=original) as checked:
            self.assertEqual(len(self.retrieval._eligible(self.agent,self.scope,'L3',None)),2)
            self.assertEqual(checked.call_count,6)  # Two outer rows, plus two counterpart layers each.
        self.assertFalse(self.store.db.in_transaction)
