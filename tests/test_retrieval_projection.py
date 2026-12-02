"""Canonical differential tests for opt-in native-reader L2 projections."""
from datetime import datetime,timezone
from unittest.mock import patch
import base64,json,unittest
from seraph_platform import Session,PlatformError
from seraph_platform.retrieval import Retrieval
from seraph_platform.retrieval_projection import L2ResultProjections
import test_retrieval as fixtures


class ProjectionTests(unittest.TestCase):
    def setUp(self):
        self.f=fixtures.RetrievalTests();self.f.setUp();self.addCleanup(self.f.doCleanups)
        self.a,self.source=self.f.add('memory alpha');self.f.add('memory beta')
        self.reader=self.f.store.open_reader();self.addCleanup(self.reader.close)
        self.fast=Retrieval(self.reader,result_projection=True);self.reference=Retrieval(self.reader)

    def read(self,api=None,session=None,**kw):
        return (api or self.fast).search(session or self.f.agent,self.f.scope,query=kw.pop('query','memory'),**kw)

    def test_cold_warm_and_all_cursor_pages_match_canonical_without_rescanning(self):
        with patch.object(self.fast,'_eligible',wraps=self.fast._eligible) as scan:
            first=self.read(limit=1);self.assertEqual(first,self.read(self.reference,limit=1))
            again=self.read(limit=1);self.assertEqual(again,first)
            second=self.read(limit=1,cursor=first['next_cursor'])
            self.assertEqual(second,self.read(self.reference,limit=1,cursor=first['next_cursor']))
            self.assertEqual(scan.call_count,1)
            self.assertEqual(len({x['assertion_id'] for r in (first,second) for x in r['items']}),2)

    def test_response_mutations_cannot_change_cached_bodies_or_evidence(self):
        expected=self.read(self.reference)
        cold=self.read();cold['items'][0]['body']['text']='Changed by caller';cold['items'][0]['evidence'].clear()
        warm=self.read();self.assertEqual(warm,expected);warm['items'][0]['body'].clear()
        self.assertEqual(self.read(),expected)

    def test_source_update_invalidates_projection_and_old_cursor(self):
        first=self.read(limit=1)
        self.f.store.record_source(self.f.admin,self.f.scope,system='test',external_id='1',content='Updated source',expected_revision=1,operation_id='changed')
        current=self.read(limit=1);self.assertEqual(current,self.read(self.reference,limit=1));self.assertEqual(current['total'],1)
        with self.assertRaises(PlatformError) as error:self.read(limit=1,cursor=first['next_cursor'])
        self.assertEqual(error.exception.code,'CURSOR_STALE')

    def test_no_event_grant_revocation_is_authorized_before_projection_access(self):
        self.read();count=self.f.store.db.execute('SELECT count(*) FROM outbox').fetchone()[0]
        self.f.store.set_grants(self.f.admin,self.f.agent.principal_id,self.f.scope,[])
        self.assertEqual(self.f.store.db.execute('SELECT count(*) FROM outbox').fetchone()[0],count)
        with patch.object(self.fast._projection,'get',wraps=self.fast._projection.get) as lookup:
            with self.assertRaises(PlatformError):self.read()
            lookup.assert_not_called()

    def test_no_outbox_changes_also_invalidate_still_authorized_callers(self):
        self.read();count=self.f.store.db.execute('SELECT count(*) FROM outbox').fetchone()[0]
        self.f.store.set_grants(self.f.admin,self.f.agent.principal_id,self.f.scope,['read','write'])
        self.assertEqual(self.f.store.db.execute('SELECT count(*) FROM outbox').fetchone()[0],count)
        with patch.object(self.fast,'_eligible',wraps=self.fast._eligible) as scan:
            self.assertEqual(self.read(),self.read(self.reference));self.assertEqual(scan.call_count,1)

    def test_review_and_retraction_invalidate_warm_projections(self):
        from seraph_platform.review import KnowledgeReview
        self.read()
        KnowledgeReview(self.f.store).feedback(self.f.admin,self.f.scope,self.a['assertion_id'],assertion_revision=1,kind='uncertain',reason='Check synthetic evidence',operation_id='projection-feedback')
        self.assertEqual(self.read()['total'],1);self.assertEqual(self.read(),self.read(self.reference))
        other=self.f.store.db.execute('SELECT id FROM assertions WHERE id!=?',(self.a['assertion_id'],)).fetchone()[0]
        self.f.store.accept(self.f.admin,self.f.scope,other,assertion_revision=1,expected_assertion_revision=1,expected_acceptance_revision=0,status='retracted',reason='Synthetic withdrawal',operation_id='projection-retract')
        self.assertEqual(self.read()['total'],0);self.assertEqual(self.read(),self.read(self.reference))

    def test_principals_and_queries_have_distinct_projection_bindings(self):
        other=Session(self.f.store.provision_principal(self.f.admin,'Other'))
        self.f.store.set_grants(self.f.admin,other.principal_id,self.f.scope,['read'])
        with patch.object(self.fast,'_eligible',wraps=self.fast._eligible) as scan:
            self.read();self.read(session=other);self.read(query='alpha');self.read(query='alpha')
            self.assertEqual(scan.call_count,3)

    def test_projection_does_not_cross_scopes_for_the_same_principal(self):
        scope=self.f.store.create_scope(self.f.admin,'Second')
        self.f.store.set_grants(self.f.admin,self.f.agent.principal_id,scope,['read'])
        source=self.f.store.record_source(self.f.admin,scope,system='synthetic',external_id='private',content='Synthetic separate scope',operation_id='private-source')
        self.f.store.create_assertion(self.f.admin,scope,body={'text':'memory separate'},source_id=source['source_id'],source_revision=1,operation_id='private-fact')
        self.assertEqual(self.read()['total'],2)
        other=self.fast.search(self.f.agent,scope,query='memory')
        self.assertEqual(other['total'],1);self.assertEqual(other,self.reference.search(self.f.agent,scope,query='memory'))
        self.assertEqual(self.read()['total'],2)

    def test_source_trust_retraction_invalidates_warm_result(self):
        from seraph_platform.trust import EvidenceTrust
        self.read()
        EvidenceTrust(self.f.store).source_attest(self.f.admin,self.f.scope,self.source['source_id'],source_revision=1,expected_attestation_revision=0,status='retracted',origin_family='synthetic',origin_ref='record://synthetic',reason='Synthetic source withdrawn',operation_id='projection-trust')
        self.assertEqual(self.read()['total'],1);self.assertEqual(self.read(),self.read(self.reference))

    def test_future_start_expiry_and_clock_rewind_recompute_without_writes(self):
        now=[1800000000.0];self.f.store.clock=lambda:now[0]
        iso=lambda t:datetime.fromtimestamp(t,timezone.utc).isoformat()
        self.f.add('memory scheduled',valid_from=iso(now[0]+.25),valid_until=iso(now[0]+.5))
        before=self.reader.db.total_changes
        with patch.object(self.fast,'_eligible',wraps=self.fast._eligible) as scan:
            for delta,total in [(0,2),(.125,2),(.25,3),(.5,2),(-.25,2)]:
                now[0]=1800000000+delta;result=self.read();self.assertEqual(result['total'],total)
                self.assertEqual(result,self.read(self.reference))
            self.assertEqual(scan.call_count,4)
        self.assertEqual(self.reader.db.total_changes,before)

    def test_tampered_result_digest_is_rejected_even_on_warm_projection(self):
        first=self.read(limit=1);cursor=json.loads(base64.urlsafe_b64decode(first['next_cursor']))
        cursor['results_digest']='not-the-eligible-set';bad=base64.urlsafe_b64encode(json.dumps(cursor).encode()).decode()
        with self.assertRaises(PlatformError) as error:self.read(limit=1,cursor=bad)
        self.assertEqual(error.exception.code,'CURSOR_STALE')

    def test_oversized_and_empty_projections_fall_back_without_truncation(self):
        self.fast._projection=L2ResultProjections(max_bytes=1)
        with patch.object(self.fast,'_eligible',wraps=self.fast._eligible) as scan:
            for query in ('memory','absent'):
                expected=self.read(self.reference,query=query)
                self.assertEqual(self.read(query=query),expected);self.assertEqual(self.read(query=query),expected)
            self.assertEqual(scan.call_count,4);self.assertEqual(self.fast._projection._bytes,0)

    def test_batched_encoding_digest_and_pages_match_canonical_at_every_boundary(self):
        from seraph_platform.reader_version import ReaderDatabaseVersion
        from seraph_platform.retrieval_time import TemporalEligibility
        from seraph_platform.retrieval import results_digest
        cache=L2ResultProjections()
        with self.reader.transaction(read_only=True):
            version=ReaderDatabaseVersion.capture(self.reader);window=TemporalEligibility(self.reader.clock())
            for count in (0,1,63,64,65,127,128,129,257,10000):
                rows=[{'id':i,'body':{'text':'中文 [ ] \" '+str(i),'nested':[True,None,{'z':-0.0,'a':i}]}} for i in range(count)]
                entry=cache.put(('fixture',str(count)),version,window,iter(rows))
                self.assertIsNotNone(entry);self.assertEqual(entry.record_count,count)
                self.assertEqual(entry.result_hash,results_digest(rows))
                self.assertEqual(len(entry.batches),(count+63)//64)
                for offset in (0,1,62,63,64,65,127,128,255,10001):
                    for limit in (1,10,64,100):self.assertEqual(entry.page(offset,limit),rows[offset:offset+limit])
                if rows:
                    page=entry.page(0,1);page[0]['body']['nested'].clear();self.assertEqual(entry.page(0,1),rows[:1])

    def test_nonfinite_values_after_batch_boundary_do_not_publish_partial_projection(self):
        from seraph_platform.reader_version import ReaderDatabaseVersion
        from seraph_platform.retrieval_time import TemporalEligibility
        cache=L2ResultProjections()
        with self.reader.transaction(read_only=True):
            version=ReaderDatabaseVersion.capture(self.reader);window=TemporalEligibility(self.reader.clock())
            for count in (63,64,65):
                with self.assertRaises(ValueError):cache.put(('fixture',str(count)),version,window,[{}]*count+[{'score':float('nan')}])
                self.assertEqual(cache.statistics()['entries'],0)

    def test_compressed_batches_keep_exact_digest_and_random_access_pages(self):
        from seraph_platform.reader_version import ReaderDatabaseVersion
        from seraph_platform.retrieval_time import TemporalEligibility
        from seraph_platform.retrieval import results_digest
        cache=L2ResultProjections(max_bytes=16384)
        rows=[{'id':i,'body':{'text':'中文'*1000},'evidence':[{'source_id':'shared-source','source_revision':1}]} for i in range(129)]
        with self.reader.transaction(read_only=True):
            version=ReaderDatabaseVersion.capture(self.reader);window=TemporalEligibility(self.reader.clock())
            entry=cache.put(('fixture','compressed'),version,window,iter(rows))
            self.assertIsNotNone(entry);self.assertEqual(entry.codec,'zlib');self.assertTrue(entry.dictionary)
            self.assertEqual(entry.result_hash,results_digest(rows));self.assertLessEqual(entry.cost,16384)
            for offset in (0,1,63,64,65,127,128,129):
                for limit in (1,64,100):self.assertEqual(entry.page(offset,limit),rows[offset:offset+limit])
            self.assertEqual(cache.statistics()['compressed_entries'],1)

    def test_variable_block_sizes_preserve_all_page_boundaries_and_exact_result_digest(self):
        from dataclasses import replace
        import zlib
        from seraph_platform.reader_version import ReaderDatabaseVersion
        from seraph_platform.retrieval_time import TemporalEligibility
        from seraph_platform.retrieval import results_digest
        rows=[{'id':i,'body':{'text':'中文 '+str(i),'nested':[None,True]}} for i in range(129)]
        with self.reader.transaction(read_only=True):
            original=L2ResultProjections().put(('fixture','variable'),ReaderDatabaseVersion.capture(self.reader),TemporalEligibility(self.reader.clock()),rows)
        encoder=json.JSONEncoder(ensure_ascii=False,sort_keys=True,separators=(',',':'),allow_nan=False)
        for bounds in ((0,1,4,5,69,129),(0,64,65,128,129),tuple(range(130))):
            raw=[encoder.encode(rows[start:end]).encode() for start,end in zip(bounds,bounds[1:])]
            for codec in ('json','zlib'):
                blocks=raw
                if codec=='zlib':
                    def compress(value):
                        stream=zlib.compressobj(4,zdict=b'');return stream.compress(value)+stream.flush()
                    blocks=[compress(value) for value in raw]
                entry=replace(original,batches=tuple(blocks),raw_lengths=tuple(map(len,raw)),record_offsets=bounds,codec=codec,dictionary=b'')
                self.assertEqual(entry.result_hash,results_digest(rows))
                for offset in range(131):
                    for limit in (1,10,64,100):self.assertEqual(entry.page(offset,limit),rows[offset:offset+limit])

    def test_variable_block_builder_hashes_complete_records_and_enforces_bounds(self):
        from seraph_platform.reader_version import ReaderDatabaseVersion
        from seraph_platform.retrieval_time import TemporalEligibility
        from seraph_platform.retrieval import results_digest
        rows=[{'id':i,'body':{'text':'中文'*200}} for i in range(129)]
        for budget in (32768,1024*1024):
            cache=L2ResultProjections(max_bytes=budget)
            with self.reader.transaction(read_only=True):
                version=ReaderDatabaseVersion.capture(self.reader);window=TemporalEligibility(self.reader.clock())
                groups=[[],rows[:1],rows[1:4],rows[4:5],rows[5:69],rows[69:],[]]
                entry=cache._put_batches(('fixture','built-variable'),version,window,iter(groups))
                self.assertIsNotNone(entry);self.assertEqual(entry.record_offsets,(0,1,4,5,69,129))
                self.assertEqual(entry.result_hash,results_digest(rows));self.assertLessEqual(entry.cost,budget)
                self.assertEqual(entry.codec,'zlib' if budget==32768 else 'json')
                for offset in range(131):self.assertEqual(entry.page(offset,100),rows[offset:offset+100])
                for bad in ([rows[:1],rows],[[{}]*65],['invalid']):
                    with self.assertRaises(ValueError):cache._put_batches(('fixture','bad'),version,window,bad)
                self.assertEqual(cache.statistics()['entries'],1)
        self.assertEqual(self.reader.db.total_changes,0)

    def editable_blocks(self, budget):
        from seraph_platform.reader_version import ReaderDatabaseVersion
        from seraph_platform.retrieval_time import TemporalEligibility
        rows=[{'id':i,'body':{'text':'中文'*1000}} for i in range(129)]
        cache=L2ResultProjections(max_bytes=budget)
        with self.reader.transaction(read_only=True):
            entry=cache.put(('fixture','editable'),ReaderDatabaseVersion.capture(self.reader),TemporalEligibility(self.reader.clock()),rows)
        self.assertIsNotNone(entry)
        return cache,rows,entry

    def test_block_edit_reuses_neighbors_and_preserves_digest_pages_and_original_certificate(self):
        from seraph_platform.retrieval import results_digest
        for budget in (16384,1024*1024):
            cache,rows,old=self.editable_blocks(budget)
            replacements={0:rows[1:64],1:[{'id':64,'body':{'text':'Synthetic corrected block'}}]}
            expected=rows[1:64]+replacements[1]+rows[128:]
            with patch.object(L2ResultProjections,'_compress',wraps=L2ResultProjections._compress) as compress:
                edited=old._rewrite_blocks(replacements,max_bytes=budget)
            self.assertEqual(compress.call_count,2 if old.codec=='zlib' else 0)
            self.assertIs(edited.batches[2],old.batches[2]);self.assertIs(edited.version,old.version)
            self.assertEqual((edited.evaluated_at,edited.next_transition),(old.evaluated_at,old.next_transition))
            self.assertFalse(edited.version.active());self.assertEqual(edited.result_hash,results_digest(expected))
            self.assertEqual(edited.record_count,len(expected));self.assertEqual(edited.record_offsets,(0,63,64,65))
            for offset in range(67):self.assertEqual(edited.page(offset,100),expected[offset:offset+100])
            self.assertIs(cache._entries[('fixture','editable')],old);self.assertEqual(old.page(0,100),rows[:100])
            self.assertLessEqual(edited.cost,budget);self.assertEqual(self.reader.db.total_changes,0)

    def test_block_edit_empty_result_invalid_input_and_budget_failure_do_not_publish(self):
        from seraph_platform.retrieval import results_digest
        for budget in (16384,1024*1024):
            cache,rows,old=self.editable_blocks(budget)
            edited=old._rewrite_blocks({0:[],1:[],2:[]},max_bytes=budget)
            self.assertEqual(edited.record_offsets,(0,));self.assertEqual(edited.record_count,0)
            self.assertEqual(edited.page(0,100),[]);self.assertEqual(edited.result_hash,results_digest([]))
            for replacements in ({-1:[]},{True:[]},{3:[]},{0:[{}]*65},{0:'invalid'}):
                with self.assertRaises(ValueError):old._rewrite_blocks(replacements,max_bytes=budget)
            with self.assertRaises(ValueError):old._rewrite_blocks({0:[{'score':float('nan')}]},max_bytes=budget)
            self.assertIsNone(old._rewrite_blocks({},max_bytes=1))
            self.assertIs(cache._entries[('fixture','editable')],old);self.assertEqual(old.page(0,100),rows[:100])

    def test_block_edit_rejects_corrupt_untouched_stream_or_boundaries(self):
        from dataclasses import replace
        from seraph_platform.retrieval_projection import ProjectionUnavailable
        cache,rows,old=self.editable_blocks(16384)
        for bad in (replace(old,batches=(*old.batches[:2],b'invalid')),replace(old,record_offsets=(0,)),replace(old,codec='unknown')):
            with self.assertRaises(ProjectionUnavailable):bad._rewrite_blocks({0:rows[:10]},max_bytes=16384)
        self.assertIs(cache._entries[('fixture','editable')],old)

    def test_random_block_replacements_match_complete_canonical_encoding(self):
        import random
        from seraph_platform.retrieval import results_digest
        rng=random.Random(921)
        for budget in (16384,1024*1024):
            _,rows,old=self.editable_blocks(budget)
            for _ in range(20):
                replacements={index:[{'id':index*64+n,'body':{'text':'Synthetic replacement '+str(n)}} for n in range(rng.randrange(65))] for index in range(3) if rng.choice((True,False))}
                expected=[row for index in range(3) for row in replacements.get(index,rows[index*64:(index+1)*64])]
                edited=old._rewrite_blocks(replacements,max_bytes=budget)
                self.assertIsNotNone(edited);self.assertEqual(edited.result_hash,results_digest(expected))
                for offset in (0,1,63,64,65,max(0,len(expected)-1),len(expected)):
                    for limit in (1,10,100):self.assertEqual(edited.page(offset,limit),expected[offset:offset+limit])

    def test_invalid_variable_block_offsets_fail_closed(self):
        from dataclasses import replace
        from seraph_platform.retrieval_projection import ProjectionUnavailable
        cache,rows,entry=self.stale_block_fixture()
        for offsets in ((),(0,129),(1,64,128,129),(0,65,128,129),(0,64,63,129),(0,64,128,130),(0,64,128,True)):
            with self.subTest(offsets=offsets),self.assertRaises(ProjectionUnavailable):replace(entry,record_offsets=offsets).page(0,10)

    def test_compression_template_is_initialized_once_and_preserves_every_block_byte(self):
        import json,zlib
        from seraph_platform.reader_version import ReaderDatabaseVersion
        from seraph_platform.retrieval_time import TemporalEligibility
        cache=L2ResultProjections(max_bytes=16384)
        rows=[{'id':i,'body':{'text':'中文'*1000},'evidence':[{'source_id':'shared-source','source_revision':1}]} for i in range(129)]
        original=zlib.compressobj
        with self.reader.transaction(read_only=True):
            version=ReaderDatabaseVersion.capture(self.reader);window=TemporalEligibility(self.reader.clock())
            with patch('seraph_platform.retrieval_projection.zlib.compressobj',wraps=original) as constructor:
                entry=cache.put(('fixture','template'),version,window,rows)
                self.assertIsNotNone(entry);self.assertEqual(constructor.call_count,1)
        self.assertEqual(entry.codec,'zlib')
        encoder=json.JSONEncoder(ensure_ascii=False,sort_keys=True,separators=(',',':'),allow_nan=False)
        for index,data in enumerate(entry.batches):
            raw=encoder.encode(rows[index*64:(index+1)*64]).encode()
            compressor=original(4,zdict=entry.dictionary)
            self.assertEqual(data,compressor.compress(raw)+compressor.flush())
        self.assertFalse(any(hasattr(value,'compress') for value in vars(entry).values()))
        self.assertFalse(any(hasattr(value,'compress') for value in vars(cache).values()))
        self.assertEqual(entry.page(63,66),rows[63:129])

    def test_unavailable_template_copy_falls_back_to_original_compressor(self):
        import zlib
        class Unavailable:
            def copy(self):raise zlib.error('Synthetic template unavailable')
        raw=b'synthetic body'*100;dictionary=b'synthetic dictionary'
        self.assertEqual(L2ResultProjections._compress(raw,dictionary,template=Unavailable()),L2ResultProjections._compress(raw,dictionary))

    def stale_block_fixture(self):
        from seraph_platform.reader_version import ReaderDatabaseVersion
        from seraph_platform.retrieval_time import TemporalEligibility
        cache=L2ResultProjections(max_bytes=16384)
        rows=[{'id':i,'body':{'text':'中文'*1000},'evidence':[{'source_id':'shared-source','source_revision':1}]} for i in range(129)]
        with self.reader.transaction(read_only=True):
            entry=cache.put(('fixture','blocks'),ReaderDatabaseVersion.capture(self.reader),TemporalEligibility(self.reader.clock()),rows)
        self.assertEqual(entry.codec,'zlib')
        self.f.store.record_source(self.f.admin,self.f.scope,system='test',external_id='unrelated-block-test-'+str(self.f.store.db.total_changes),content='Synthetic unrelated commit',operation_id='unrelated-block-test-'+str(self.f.store.db.total_changes))
        return cache,rows,entry

    def test_invalidated_bytes_are_not_hits_but_identical_canonical_blocks_are_reused(self):
        from seraph_platform.reader_version import ReaderDatabaseVersion
        from seraph_platform.retrieval_time import TemporalEligibility
        cache,rows,old=self.stale_block_fixture()
        with self.reader.transaction(read_only=True):
            version=ReaderDatabaseVersion.capture(self.reader)
            self.assertIsNone(cache.get(('fixture','blocks'),version,self.reader.clock()))
            stats=cache.statistics();self.assertEqual(stats['entries'],0);self.assertEqual(stats['rebuild_hints'],1)
            self.assertEqual(stats['accounted_bytes'],old.cost);self.assertLessEqual(stats['accounted_bytes'],cache.max_bytes)
            with patch.object(cache,'_compress',side_effect=AssertionError('Identical blocks need no compression')):
                entry=cache.put(('fixture','blocks'),version,TemporalEligibility(self.reader.clock()),rows)
            self.assertEqual(entry.result_hash,old.result_hash);self.assertEqual(entry.page(63,65),rows[63:128])
        self.assertEqual(cache.statistics()['reused_blocks'],3);self.assertEqual(cache.statistics()['rebuild_hints'],0)
        self.assertEqual(self.reader.db.total_changes,0)

    def test_changed_or_corrupt_block_is_rebuilt_while_identical_neighbors_are_reused(self):
        from dataclasses import replace
        from seraph_platform.reader_version import ReaderDatabaseVersion
        from seraph_platform.retrieval_time import TemporalEligibility
        from seraph_platform.retrieval import results_digest
        for mode in ('changed','corrupt'):
            with self.subTest(mode=mode):
                cache,rows,old=self.stale_block_fixture()
                if mode=='changed':rows[70]={'id':70,'body':{'text':'Different synthetic content'},'evidence':rows[70]['evidence']}
                else:cache._entries[('fixture','blocks')]=replace(old,batches=(b'invalid',*old.batches[1:]))
                with self.reader.transaction(read_only=True):
                    version=ReaderDatabaseVersion.capture(self.reader);self.assertIsNone(cache.get(('fixture','blocks'),version,self.reader.clock()))
                    with patch.object(cache,'_compress',wraps=cache._compress) as compress:
                        entry=cache.put(('fixture','blocks'),version,TemporalEligibility(self.reader.clock()),rows)
                    self.assertEqual(compress.call_count,1)
                self.assertEqual(entry.result_hash,results_digest(rows));self.assertEqual(entry.page(0,100),rows[:100])
                self.assertEqual(cache.statistics()['reused_blocks'],2)

    def test_rebuild_hint_is_key_bound_and_explicit_clear_releases_it(self):
        from seraph_platform.reader_version import ReaderDatabaseVersion
        from seraph_platform.retrieval_time import TemporalEligibility
        cache,rows,old=self.stale_block_fixture()
        with self.reader.transaction(read_only=True):
            version=ReaderDatabaseVersion.capture(self.reader);cache.get(('fixture','blocks'),version,self.reader.clock())
            with patch.object(cache,'_compress',wraps=cache._compress) as compress:
                entry=cache.put(('different-principal','blocks'),version,TemporalEligibility(self.reader.clock()),rows)
            self.assertEqual(compress.call_count,3);self.assertEqual(cache.statistics()['reused_blocks'],0)
        cache.clear();self.assertEqual(cache.statistics()['accounted_bytes'],0);self.assertIsNone(cache._rebuild_hint)

    def test_native_rebuild_rechecks_eligibility_before_reusing_identical_bytes(self):
        self.compressed_native()
        self.f.store.record_source(self.f.admin,self.f.scope,system='test',external_id='unrelated-native',content='Synthetic unrelated source',operation_id='unrelated-native')
        with patch.object(self.fast,'_eligible',wraps=self.fast._eligible) as scan:
            with patch.object(self.fast._projection,'_compress',side_effect=AssertionError('Rechecked identical bytes can reuse compression')):
                self.assertEqual(self.read(),self.read(self.reference))
            self.assertEqual(scan.call_count,1)
        self.assertGreater(self.fast._projection.statistics()['reused_blocks'],0)

    def compressed_native(self):
        for i in range(4):self.f.add('memory compressed '+str(i)+' 文'*5000)
        self.fast._projection=L2ResultProjections(max_bytes=4096)
        expected=self.read(self.reference);self.assertEqual(self.read(),expected)
        self.assertEqual(self.fast._projection.statistics()['compressed_entries'],1)
        return expected

    def test_compressed_native_hit_and_source_invalidation_match_canonical(self):
        expected=self.compressed_native();self.assertEqual(self.read(),expected)
        self.assertEqual(self.fast._projection.statistics()['hits'],1)
        self.f.store.record_source(self.f.admin,self.f.scope,system='test',external_id='1',content='Changed synthetic evidence',expected_revision=1,operation_id='compressed-source-change')
        self.assertEqual(self.read(),self.read(self.reference))
        self.assertEqual(self.fast._projection.statistics()['version_invalidations'],1)

    def test_compressed_time_transitions_and_rewind_match_canonical(self):
        now=[1800000000.0];self.f.store.clock=lambda:now[0]
        self.compressed_native()
        iso=lambda t:datetime.fromtimestamp(t,timezone.utc).isoformat()
        self.f.add('memory scheduled',valid_from=iso(now[0]+.25),valid_until=iso(now[0]+.5))
        before=self.reader.db.total_changes
        with patch.object(self.fast,'_eligible',wraps=self.fast._eligible) as scan:
            for delta,total in [(0,6),(.125,6),(.25,7),(.5,6),(-.25,6)]:
                now[0]=1800000000+delta
                result=self.read();self.assertEqual(result,self.read(self.reference));self.assertEqual(result['total'],total)
                self.assertEqual(self.fast._projection.statistics()['compressed_entries'],1)
            self.assertEqual(scan.call_count,4)
        self.assertEqual(self.reader.db.total_changes,before)

    def test_revoked_grants_cannot_access_warm_compressed_projection(self):
        expected=self.compressed_native();self.assertEqual(self.read(),expected)
        outbox=self.f.store.db.execute('SELECT count(*) FROM outbox').fetchone()[0]
        self.f.store.set_grants(self.f.admin,self.f.agent.principal_id,self.f.scope,[])
        with patch.object(self.fast._projection,'get',wraps=self.fast._projection.get) as lookup:
            with self.assertRaises(PlatformError):self.read()
            lookup.assert_not_called()
        self.f.store.set_grants(self.f.admin,self.f.agent.principal_id,self.f.scope,['read'])
        self.assertEqual(self.f.store.db.execute('SELECT count(*) FROM outbox').fetchone()[0],outbox)
        self.assertEqual(self.read(),expected);self.assertEqual(self.fast._projection.statistics()['version_invalidations'],1)

    def test_concurrent_source_commit_preserves_old_snapshot_then_invalidates_compressed_result(self):
        from concurrent.futures import ThreadPoolExecutor
        expected=self.compressed_native()
        with self.reader.transaction(read_only=True):
            self.assertEqual(self.read(),expected)
            def revise():
                return self.f.store.record_source(self.f.admin,self.f.scope,system='test',external_id='1',content='Concurrent synthetic change',expected_revision=1,operation_id='concurrent-compressed-source')
            with ThreadPoolExecutor(max_workers=1) as pool:pool.submit(revise).result(timeout=10)
            self.assertEqual(self.read(),expected);self.assertEqual(self.read(),self.read(self.reference))
            self.assertEqual(self.fast._projection.statistics()['version_invalidations'],0)
        current=self.read();self.assertEqual(current,self.read(self.reference));self.assertEqual(current['total'],5)
        self.assertEqual(self.fast._projection.statistics()['version_invalidations'],1)
        self.assertEqual(self.reader.db.total_changes,0)

    def test_corrupt_compressed_blocks_fall_back_to_full_canonical_scan(self):
        from dataclasses import replace
        for fault in ('truncated','trailing','dictionary','length','bound','codec','offsets'):
            expected=self.compressed_native();cache=self.fast._projection;key=next(iter(cache._entries));entry=cache._entries[key]
            if fault=='truncated':bad=replace(entry,batches=(entry.batches[0][:-1],)+entry.batches[1:])
            elif fault=='trailing':bad=replace(entry,batches=(entry.batches[0]+b'extra',)+entry.batches[1:])
            elif fault=='dictionary':bad=replace(entry,dictionary=b'wrong dictionary')
            elif fault=='length':bad=replace(entry,raw_lengths=(entry.raw_lengths[0]-1,)+entry.raw_lengths[1:])
            elif fault=='bound':bad=replace(entry,raw_lengths=(8*1024*1024+1,)+entry.raw_lengths[1:])
            elif fault=='offsets':bad=replace(entry,record_offsets=(0,))
            else:bad=replace(entry,codec='unknown')
            cache._entries[key]=bad
            with patch.object(self.fast,'_eligible',wraps=self.fast._eligible) as scan:
                self.assertEqual(self.read(),expected);self.assertEqual(scan.call_count,1)
            self.assertEqual(cache.statistics()['decode_failures'],1);self.assertEqual(cache.statistics()['hits'],0)

    def test_compression_does_not_publish_partial_entries_and_raw_blocks_are_bounded(self):
        from seraph_platform.reader_version import ReaderDatabaseVersion
        from seraph_platform.retrieval_time import TemporalEligibility
        cache=L2ResultProjections(max_bytes=16384)
        with self.reader.transaction(read_only=True):
            version=ReaderDatabaseVersion.capture(self.reader);window=TemporalEligibility(self.reader.clock())
            rows=[{'text':'repeat'*1000} for _ in range(64)]+[{'value':float('nan')}]
            with self.assertRaises(ValueError):cache.put(('fixture','nan'),version,window,rows)
            self.assertEqual(cache.statistics()['entries'],0)
            with patch('seraph_platform.retrieval_projection._MAX_RAW_BLOCK',256):
                self.assertIsNone(cache.put(('fixture','bound'),version,window,[{'text':'x'*1000}]))
            self.assertEqual(cache.statistics()['entries'],0)

    def test_lru_and_byte_budgets_remain_bounded(self):
        self.fast._projection=L2ResultProjections(max_bytes=4096,max_entries=1)
        self.read();self.read(query='alpha')
        self.assertEqual(len(self.fast._projection._entries),1)
        self.assertLessEqual(self.fast._projection._bytes,4096)
        with patch.object(self.fast,'_eligible',wraps=self.fast._eligible) as scan:self.read();self.assertEqual(scan.call_count,1)

    def test_l3_never_reuses_l2_projection_and_writer_opt_in_is_rejected(self):
        self.read()
        with patch.object(self.fast,'_eligible',wraps=self.fast._eligible) as scan:
            self.assertEqual(self.read(layer='L3'),self.read(self.reference,layer='L3'))
            self.read(layer='L3');self.assertEqual(scan.call_count,2)
        for store,value in [(self.f.store,True),(self.reader,1)]:
            with self.assertRaises(ValueError):Retrieval(store,result_projection=value)
