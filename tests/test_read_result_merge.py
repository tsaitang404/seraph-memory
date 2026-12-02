"""Pure replacement must preserve global canonical ordering and digest."""
from dataclasses import replace
import hashlib,json,unittest,zlib
from seraph_platform.retrieval_projection import _Projection,ProjectionUnavailable
from seraph_platform.read_result_merge import merge_revalidated
from seraph_platform.retrieval import results_digest


class ResultMergeTests(unittest.TestCase):
    def rows(self,n=130):return [{'assertion_id':str(i).zfill(4),'score':3-i//50,'body':{'text':'Synthetic '+str(i)}} for i in range(n)]

    def projection(self,rows,codec='json',sizes=(1,3,64)):
        raw=[];start=0
        for size in (*sizes,*([64]*(len(rows)//64+1))):
            if start>=len(rows):break
            block=rows[start:start+size];start+=len(block)
            raw.append(json.dumps(block,ensure_ascii=False,sort_keys=True,separators=(',',':')).encode())
        def compress(value):
            stream=zlib.compressobj(4,zdict=b'');return stream.compress(value)+stream.flush()
        blocks=tuple(compress(value) for value in raw) if codec=='zlib' else tuple(raw)
        offsets=[0]
        for value in raw:offsets.append(offsets[-1]+len(json.loads(value)))
        return _Projection(object(),object(),object(),blocks,len(rows),results_digest(rows),1000,codec,b'',tuple(map(len,raw)),tuple(offsets))

    def test_delete_update_insert_and_global_rank_move_for_both_codecs(self):
        rows=self.rows();selected=('0000','0064','0129','new')
        replacements=[{'assertion_id':'new','score':5,'body':{'text':'Newly eligible'}},
                      {'assertion_id':'0064','score':0,'body':{'text':'Revalidated correction'}}]
        expected=sorted([row for row in rows if row['assertion_id'] not in selected]+replacements,key=lambda row:(-row['score'],row['assertion_id']))
        for codec in ('json','zlib'):
            old=self.projection(rows,codec);merged=merge_revalidated(old,selected,replacements,max_bytes=1024*1024)
            self.assertEqual(merged.result_hash,results_digest(expected));self.assertEqual(merged.record_count,len(expected))
            self.assertIs(merged.version,old.version);self.assertIs(merged.evaluated_at,old.evaluated_at);self.assertIs(merged.next_transition,old.next_transition)
            self.assertEqual(old.page(0,130),rows)
            for offset in range(len(expected)+2):self.assertEqual(merged.page(offset,70),expected[offset:offset+70])

    def test_noop_empty_all_deleted_and_only_insert(self):
        rows=self.rows(4)
        for base,selected,new,expected in ((rows,(),[],rows),(rows,tuple(row['assertion_id'] for row in rows),[],[]),([],('new',),[{'assertion_id':'new','score':1}], [{'assertion_id':'new','score':1}])):
            merged=merge_revalidated(self.projection(base),selected,new,max_bytes=100000)
            self.assertEqual(merged.page(0,100),expected);self.assertEqual(merged.result_hash,results_digest(expected))

    def test_corruption_digest_order_duplicate_and_count_fail_closed(self):
        rows=self.rows(4);old=self.projection(rows)
        invalid=[replace(old,result_hash='0'*64),replace(old,batches=(b'invalid',*old.batches[1:])),replace(old,record_count=5),
                 self.projection(list(reversed(rows))),self.projection([rows[0],{**rows[0],'score':0}])]
        for bad in invalid:
            with self.assertRaises(ProjectionUnavailable):merge_revalidated(bad,(),[],max_bytes=100000)

    def test_invalid_selection_and_replacements_rejected(self):
        old=self.projection(self.rows(2))
        for selected,rows in ((['0000'],[]),(('0000','0000'),[]),(('',),[]),(('0000',),[{'assertion_id':'other','score':1}]),(('0000',),[{'assertion_id':'0000','score':1}]*2)):
            with self.assertRaises(ValueError):merge_revalidated(old,selected,rows,max_bytes=100000)
        with self.assertRaises(ProjectionUnavailable):merge_revalidated(old,('0000',),[{'assertion_id':'0000','score':True}],max_bytes=100000)

    def test_budgets_do_not_return_partial_results(self):
        old=self.projection(self.rows())
        self.assertIsNone(merge_revalidated(old,(),[],max_bytes=512))
        self.assertIsNone(merge_revalidated(old,(),[],max_bytes=100000,max_work_bytes=512))
        with self.assertRaises(ValueError):merge_revalidated(old,(),[],max_bytes=True)

    def test_seeded_differential_replacements_preserve_complete_sorted_digest(self):
        import random
        rng=random.Random(4317)
        for case in range(60):
            rows=[{'assertion_id':str(i).zfill(4),'score':rng.randrange(8),'body':{'text':'Synthetic '+str(i)}} for i in range(rng.randrange(150))]
            rows.sort(key=lambda row:(-row['score'],row['assertion_id']))
            selected=tuple(row['assertion_id'] for row in rows if rng.randrange(3)==0)+('new-a','new-b')
            replacements=[{'assertion_id':key,'score':rng.randrange(10),'body':{'text':'Revalidated '+key}} for key in selected if rng.randrange(3)!=0]
            expected=sorted([row for row in rows if row['assertion_id'] not in selected]+replacements,key=lambda row:(-row['score'],row['assertion_id']))
            old=self.projection(rows,'zlib' if case%2 else 'json')
            merged=merge_revalidated(old,selected,replacements,max_bytes=1024*1024)
            self.assertEqual(merged.page(0,200),expected);self.assertEqual(merged.result_hash,results_digest(expected))

    def test_actual_seen_set_capacity_avoids_fixed_per_id_overreservation(self):
        rows=[{'assertion_id':str(i).zfill(4),'score':1} for i in range(2000)]
        old=self.projection(rows)
        merged=merge_revalidated(old,(),[],max_bytes=1024*1024,max_work_bytes=280000)
        self.assertIsNotNone(merged);self.assertEqual(merged.result_hash,old.result_hash)
        self.assertIsNone(merge_revalidated(old,(),[],max_bytes=1024*1024,max_work_bytes=200000))

    def test_noop_reuses_all_blocks_without_compression(self):
        from unittest.mock import patch
        from seraph_platform.retrieval_projection import L2ResultProjections
        rows=self.rows();old=self.projection(rows,'zlib')
        with patch.object(L2ResultProjections,'_compress',side_effect=AssertionError('No compression for unchanged blocks')):
            merged=merge_revalidated(old,(),[],max_bytes=1024*1024)
        self.assertEqual(merged.result_hash,old.result_hash)
        self.assertEqual(merged.record_offsets,old.record_offsets)
        for before,after in zip(old.batches,merged.batches):self.assertIs(before,after)

    def test_local_delete_and_gap_insertion_preserve_neighbor_block_bytes(self):
        from unittest.mock import patch
        from seraph_platform.retrieval_projection import L2ResultProjections
        rows=[{'assertion_id':str(i).zfill(4),'score':1} for i in range(130)]
        old=self.projection(rows,'zlib',sizes=(64,64))
        with patch.object(L2ResultProjections,'_compress',wraps=L2ResultProjections._compress) as compress:
            merged=merge_revalidated(old,('0064',),[],max_bytes=1024*1024)
        self.assertEqual(compress.call_count,1);self.assertEqual(merged.record_offsets,(0,64,127,129))
        self.assertIs(merged.batches[0],old.batches[0]);self.assertIs(merged.batches[2],old.batches[2])
        inserted={'assertion_id':'0063z','score':1}
        with patch.object(L2ResultProjections,'_compress',wraps=L2ResultProjections._compress) as compress:
            merged=merge_revalidated(old,('0063z',),[inserted],max_bytes=1024*1024)
        self.assertEqual(compress.call_count,1)
        self.assertIs(merged.batches[0],old.batches[0]);self.assertIs(merged.batches[2],old.batches[1]);self.assertIs(merged.batches[3],old.batches[2])
        self.assertEqual(merged.result_hash,results_digest(rows[:64]+[inserted]+rows[64:]))
