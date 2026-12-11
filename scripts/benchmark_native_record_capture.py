#!/usr/bin/env python3
"""Paired synthetic native projection construction, never a capacity gate."""
import argparse
from contextlib import closing, nullcontext
import hashlib
import json
from pathlib import Path
import statistics
import sys
import tempfile
import time
from unittest.mock import patch
import uuid

ROOT=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT))
from seraph_platform import PlatformStore
from seraph_platform.read_result_encoding import PreparedResultBody,encode_result_batch
from seraph_platform.read_result_proofs import EncodedBlockFacts,ResultBlockProofs
from seraph_platform.reader_version import ReaderDatabaseVersion
from seraph_platform.retrieval_projection import L2ResultProjections
from seraph_platform.retrieval_time import TemporalEligibility


def run(rows=20000,pairs=8):
    if type(rows) is not int or not 64<=rows<=100000 or type(pairs) is not int or not 1<=pairs<=16:
        raise ValueError('Use 64..100000 rows and 1..16 alternating pairs.')
    files=['seraph_platform/read_result_proofs.py','seraph_platform/read_result_encoding.py',
           'seraph_platform/read_encoded_records.py','seraph_platform/retrieval_projection.py',
           'scripts/benchmark_native_record_capture.py']
    def hashes():return {name:hashlib.sha256((ROOT/name).read_bytes()).hexdigest() for name in files}
    source=hashes()
    encoder=json.JSONEncoder(ensure_ascii=False,sort_keys=True,separators=(',',':'),allow_nan=False)
    body=PreparedResultBody(encoder.encode({'text':'Synthetic 中文 '*30,'nested':[None,{'body':None}]}))
    records=[{'assertion_id':str(uuid.UUID(int=i+1)),'score':1,'body':body,
              'evidence':[{'source_id':str(uuid.UUID(int=100001)),'source_revision':1}]}
             for i in range(rows)]
    def legacy(builder,batch,enc):
        raw=encode_result_batch(batch,enc).encode('utf-8');builder.observe(raw,batch);return raw
    samples={'independent_reencoding':[],'native_one_pass':[]}
    scratch=ROOT/'artifacts/packaging/tmp';scratch.mkdir(parents=True,exist_ok=True)
    with tempfile.TemporaryDirectory(dir=scratch) as folder:
        with closing(PlatformStore(Path(folder)/'synthetic.db')) as store,closing(store.open_reader()) as reader:
            expected=None;proof_bytes=None
            for trial in range(pairs):
                methods=list(samples)
                for name in methods if trial%2==0 else reversed(methods):
                    builder=EncodedBlockFacts(encoded_records=True)
                    cache=L2ResultProjections(max_bytes=1024*1024,compression_codec='zstd')
                    context=(patch.object(EncodedBlockFacts,'encode_and_observe',legacy)
                             if name=='independent_reencoding' else nullcontext())
                    with reader.transaction(read_only=True),context:
                        version=ReaderDatabaseVersion.capture(reader);temporal=TemporalEligibility(reader.clock())
                        started=time.perf_counter_ns()
                        projection=cache.put('synthetic',version,temporal,records,_block_facts=builder)
                        facts=builder.finish(projection)
                        samples[name].append((time.perf_counter_ns()-started)/1e6)
                        assert projection is not None and facts is not None and facts.matches(projection)
                        assert all(fact.encoded_records is not None for fact in facts.blocks)
                        signature=(projection.batches,projection.raw_lengths,projection.record_offsets,projection.result_hash,
                                   tuple(fact.encoded_records for fact in facts.blocks),facts.accounted_bytes)
                        if expected is None:expected=signature
                        assert signature==expected
                        if trial==0:assert ResultBlockProofs.capture(projection) is not None
                        proof_bytes=facts.accounted_bytes
            reader_writes=reader.db.total_changes
    assert not reader_writes
    return {'schema':'seraph.native-record-capture-paired/1','rows':rows,'pairs':pairs,
            'samples_ms':samples,'median_ms':{key:statistics.median(value) for key,value in samples.items()},
            'all_projection_bytes_and_record_tables_equal':True,'independent_first_pair_full_validation':True,
            'reader_writes':reader_writes,'proof_accounted_bytes':proof_bytes,'proof_budget_bytes':4*1024*1024,
            'source_sha256':source,'source_unchanged':hashes()==source,'capacity_gate_passed':False,
            'limitations':['Synthetic projection construction only; not HTTP, eligibility or production p95',
                           'Same synthetic native snapshot and exact input records; alternating execution order',
                           'Native one-pass and former independent reencoding measured with unchanged budgets',
                           'Validation and source hashing outside measured construction interval']}


def main():
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--rows',type=int,default=20000);parser.add_argument('--pairs',type=int,default=8)
    parser.add_argument('--output',type=Path,required=True);args=parser.parse_args()
    output=args.output.resolve();root=(ROOT/'artifacts/retrieval-capacity').resolve()
    if not output.is_relative_to(root) or output.exists():parser.error('Use a new output inside artifacts/retrieval-capacity.')
    result=run(args.rows,args.pairs)
    with output.open('x') as handle:json.dump(result,handle,indent=2);handle.write('\n')


if __name__=='__main__':main()
