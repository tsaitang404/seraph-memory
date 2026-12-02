"""Optional independent checksum frames preserve canonical result semantics."""
from dataclasses import replace
from unittest.mock import patch
import json,unittest
from seraph_platform import PlatformError
from seraph_platform import read_result_codec as codec
from seraph_platform.reader_version import ReaderDatabaseVersion
from seraph_platform.retrieval_time import TemporalEligibility
from seraph_platform.retrieval_projection import L2ResultProjections,ProjectionUnavailable
from seraph_platform.retrieval import Retrieval,results_digest
from seraph_platform.read_result_proofs import EncodedBlockFacts,ResultBlockProofs
from seraph_platform.read_result_merge import merge_revalidated
from seraph_platform.read_l2_source_refresh import L2SourceRefresh
from seraph_platform.read_payload_index import ReadPayloadIndex
from seraph_platform.read_evidence_index import ReadEvidenceIndex
import test_retrieval_projection as fixtures


class OptionalCodecTests(unittest.TestCase):
    def test_missing_optional_module_keeps_legacy_codec_and_rejects_explicit_zstd(self):
        with patch.object(codec,'_zstd',None):
            self.assertEqual(codec.preferred_codec(),'zlib')
            self.assertEqual(L2ResultProjections().compression_codec,'zlib')
            with self.assertRaises(ValueError):L2ResultProjections(compression_codec='zstd')
            with self.assertRaises(ValueError):codec.zstd_template(b'')
            with self.assertRaises(ValueError):codec.zstd_decompress(b'frame',b'',2)
        for value in ('unknown',False,None):
            with self.assertRaises(ValueError):L2ResultProjections(compression_codec=value)


@unittest.skipUnless(codec.preferred_codec()=='zstd','Optional standard-library Zstandard unavailable')
class ZstdResultTests(unittest.TestCase):
    def setUp(self):
        self.h=fixtures.ProjectionTests();self.h.setUp();self.addCleanup(self.h.doCleanups)
        self.f=self.h.f;self.reader=self.h.reader

    def rows(self,count=200):
        return [{'assertion_id':f'{i:05}','score':1,'body':{'text':'中文 " \\ \0'*200,'index':i,'nested':{'body':None}},
                 'evidence':[{'source_id':'synthetic-shared-source','source_revision':1}]} for i in range(count)]

    def put(self,rows=None,*,budget=16384,cache=None):
        rows=self.rows() if rows is None else rows
        cache=cache or L2ResultProjections(max_bytes=budget,compression_codec='zstd');builder=EncodedBlockFacts()
        with self.reader.transaction(read_only=True):
            entry=cache.put('test',ReaderDatabaseVersion.capture(self.reader),TemporalEligibility(self.reader.clock()),rows,_block_facts=builder)
        return entry,builder.finish(entry) if entry else None,cache

    def test_frames_pages_digest_and_encoder_facts_equal_independent_validation(self):
        rows=self.rows();entry,facts,cache=self.put(rows)
        self.assertEqual(entry.codec,'zstd');self.assertLessEqual(entry.cost,16384)
        self.assertEqual(entry.result_hash,results_digest(rows));self.assertEqual(cache.statistics()['compressed_entries'],1)
        independent=ResultBlockProofs.capture(entry)
        self.assertTrue(facts.matches(entry));self.assertEqual(facts.blocks,independent.blocks)
        for offset in (0,1,63,64,65,127,128,199,200):
            for limit in (1,50,200):self.assertEqual(entry.page(offset,limit),rows[offset:offset+limit])
        self.assertEqual(self.reader.db.total_changes,0)

    def test_rewrite_and_sorted_replacement_preserve_independent_frames_and_next_facts(self):
        rows=self.rows();entry,facts,_=self.put(rows)
        corrected=[{**row,'body':{'text':'Corrected synthetic body'}} for row in rows[64:128]]
        edited=entry._rewrite_blocks({1:corrected},max_bytes=16384)
        self.assertIs(edited.batches[0],entry.batches[0]);self.assertEqual(edited.codec,'zstd')
        expected=rows[:64]+corrected+rows[128:]
        self.assertEqual(edited.page(0,200),expected);self.assertEqual(edited.result_hash,results_digest(expected))
        selected=('00010','00070','new');new=[{'assertion_id':'new','score':2,'body':{'text':'Synthetic insertion'}},
                                            {**rows[70],'score':0}]
        expected=sorted([r for r in rows if r['assertion_id'] not in selected]+new,key=lambda r:(-r['score'],r['assertion_id']))
        for supplied in (None,facts):
            merged=merge_revalidated(entry,selected,new,max_bytes=16384,block_proofs=supplied,_with_facts=True)
            self.assertEqual(merged.projection.codec,'zstd');self.assertEqual(merged.projection.page(0,200),expected)
            self.assertEqual(merged.projection.result_hash,results_digest(expected))
            if supplied:
                self.assertTrue(merged.block_proofs.matches(merged.projection))
                self.assertEqual(merged.block_proofs.blocks,ResultBlockProofs.capture(merged.projection).blocks)

    def test_corrupt_truncated_trailing_multiframe_and_bad_bounds_reject(self):
        entry,_,_=self.put();data=entry.batches[0]
        damaged=data[:-1]+bytes([data[-1]^1])
        for bad in (data[:-1],data+b'trailing',data+data,damaged):
            with self.subTest(length=len(bad)),self.assertRaises(ProjectionUnavailable):
                replace(entry,batches=(bad,*entry.batches[1:])).raw_block(0)
        for length in (True,1,8*1024*1024+1,entry.raw_lengths[0]-1,entry.raw_lengths[0]+1):
            with self.subTest(length=length),self.assertRaises(ProjectionUnavailable):
                replace(entry,raw_lengths=(length,*entry.raw_lengths[1:])).raw_block(0)
        for dictionary in (bytearray(entry.dictionary),b'x'*32769):
            with self.assertRaises(ProjectionUnavailable):replace(entry,dictionary=dictionary).raw_block(0)

    def test_empty_dictionary_checksum_wrong_dictionary_and_large_window(self):
        template=codec.zstd_template(b'')
        for raw in (b'[]',b'[{"body":"synthetic"}]'):
            data=codec.zstd_compress(raw,b'',template=template)
            self.assertEqual(codec.zstd_decompress(data,b'',len(raw)),raw)
            with self.assertRaises(ValueError):codec.zstd_decompress(data[:-1]+bytes([data[-1]^1]),b'',len(raw))
        dictionary=b'unique-synthetic-dictionary-token-'*100
        raw=b'["'+dictionary[-1000:]+b'"]';data=codec.zstd_compress(raw,dictionary)
        with self.assertRaises(ValueError):codec.zstd_decompress(data,b'x'*len(dictionary),len(raw))
        zstd=codec._zstd
        unchecked=zstd.compress(b'[]',options={zstd.CompressionParameter.checksum_flag:0})
        with self.assertRaises(ValueError):codec.zstd_decompress(unchecked,b'',2)
        compressor=zstd.ZstdCompressor(options={zstd.CompressionParameter.window_log:24,zstd.CompressionParameter.content_size_flag:0,zstd.CompressionParameter.checksum_flag:1})
        data=compressor.compress(b'[',mode=compressor.CONTINUE)+compressor.compress(b']',mode=compressor.FLUSH_FRAME)
        allowed=zstd.ZstdDecompressor(options={zstd.DecompressionParameter.window_log_max:24})
        self.assertEqual(allowed.decompress(data,max_length=3),b'[]')
        with self.assertRaises(ValueError):codec.zstd_decompress(data,b'',2)

    def test_budget_rejection_and_cross_codec_hint_cannot_publish_wrong_bytes(self):
        entry,_,cache=self.put(budget=700)
        self.assertIsNone(entry);self.assertEqual(cache.statistics()['entries'],0)
        legacy=L2ResultProjections(max_bytes=16384);old,_,_=self.put(cache=legacy)
        self.assertEqual(old.codec,'zlib')
        self.f.store.create_entity(self.f.admin,self.f.scope,namespace='synthetic',external_key='codec',type_key='host',name='Synthetic host',operation_id='codec-host')
        with self.reader.transaction(read_only=True):
            version=ReaderDatabaseVersion.capture(self.reader)
            self.assertIsNone(legacy.get('test',version,self.reader.clock()))
            self.assertEqual(legacy.statistics()['rebuild_hints'],1)
        legacy.compression_codec='zstd';current,_,_=self.put(cache=legacy)
        self.assertEqual(current.codec,'zstd');self.assertEqual(current.page(0,200),self.rows())
        self.assertEqual(legacy.statistics()['reused_blocks'],0)

    def native_api(self):
        with self.f.store.transaction():
            for i in range(150):self.f.add('memory '+str(i)+' 中文'*200)
        ReadPayloadIndex(self.f.store).rebuild();ReadEvidenceIndex(self.f.store).rebuild()
        return Retrieval(self.reader,prepared_bodies=True,source_refresh=True),Retrieval(self.reader)

    def test_native_source_refresh_and_missing_capability_fall_back_to_complete_results(self):
        api,reference=self.native_api();capture=L2SourceRefresh.capture
        def bounded(*args,**kwargs):return capture(*args,**kwargs,max_bytes=65536)
        def read(target):return target.search(self.f.agent,self.f.scope,query='memory',limit=10)
        with patch.object(L2SourceRefresh,'capture',staticmethod(bounded)):
            self.assertEqual(read(api),read(reference));self.assertEqual(api._source_refresh.statistics()['codec'],'zstd')
            self.f.store.record_source(self.f.admin,self.f.scope,system='test',external_id='1',content='Synthetic changed source',expected_revision=1,operation_id='zstd-source')
            self.assertEqual(read(api),read(reference));self.assertEqual(api._source_refresh.statistics()['refreshes'],1)
            self.assertEqual(api._source_refresh.statistics()['codec'],'zstd')
            with patch.object(codec,'_zstd',None):
                self.assertEqual(read(api),read(reference));self.assertEqual(api._source_refresh.statistics()['entries'],0)
                self.assertEqual(read(api),read(reference));self.assertEqual(api._source_refresh.statistics()['codec'],'zlib')
        self.assertEqual(self.reader.db.total_changes,0)

    def test_revoked_permission_is_checked_before_warm_compressed_decode(self):
        api,_=self.native_api();capture=L2SourceRefresh.capture
        with patch.object(L2SourceRefresh,'capture',staticmethod(lambda *a,**kw:capture(*a,**kw,max_bytes=65536))):
            api.search(self.f.agent,self.f.scope,query='memory')
        self.assertEqual(api._source_refresh.statistics()['codec'],'zstd')
        self.f.store.set_grants(self.f.admin,self.f.agent.principal_id,self.f.scope,[])
        with patch('seraph_platform.retrieval_projection.zstd_decompress',side_effect=AssertionError('Authorize before decoding')):
            with self.assertRaises(PlatformError):api.search(self.f.agent,self.f.scope,query='memory')

    def test_corrupt_warm_native_frame_discards_state_and_returns_complete_reference(self):
        _,reference=self.native_api();capture=L2SourceRefresh.capture
        expected=reference.search(self.f.agent,self.f.scope,query='memory',limit=10)
        for fault in ('truncated','checksum','trailing','multiframe'):
            with self.subTest(fault=fault):
                api=Retrieval(self.reader,prepared_bodies=True,source_refresh=True)
                with patch.object(L2SourceRefresh,'capture',staticmethod(lambda *a,**kw:capture(*a,**kw,max_bytes=65536))):
                    self.assertEqual(api.search(self.f.agent,self.f.scope,query='memory',limit=10),expected)
                state=api._source_refresh._state;entry=state.projection;data=entry.batches[0]
                bad={'truncated':data[:-1],'checksum':data[:-1]+bytes([data[-1]^1]),
                     'trailing':data+b'trailing','multiframe':data+data}[fault]
                api._source_refresh._state=replace(state,projection=replace(entry,batches=(bad,*entry.batches[1:])))
                with patch.object(api,'_eligible',wraps=api._eligible) as scan:
                    self.assertEqual(api.search(self.f.agent,self.f.scope,query='memory',limit=10),expected)
                self.assertEqual(scan.call_count,1);self.assertNotIn('_assertion_ids',scan.call_args.kwargs)
                self.assertEqual(api._source_refresh.statistics()['entries'],0)
        self.assertEqual(self.reader.db.total_changes,0)
