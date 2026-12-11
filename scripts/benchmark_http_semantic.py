#!/usr/bin/env python3
"""Authenticated concurrent loopback semantic/hybrid diagnostic, synthetic only.

No supplied databases, real models, credential files, or external listeners.
The measured transaction-entry time includes lock wait and SQLite entry work;
it must not be described as pure lock wait. Sample p95 is not production p95.
"""
import argparse
from concurrent.futures import ThreadPoolExecutor
from contextlib import contextmanager
import hashlib
import http.client
import json
import math
from pathlib import Path
import secrets
import statistics
import sys
import time
from threading import Barrier,Lock,Thread
from unittest.mock import patch

ROOT=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT))
from scripts import benchmark_semantic_retrieval as fixture
from scripts.benchmark_http_retrieval import inventory,summarize
from seraph_platform.service import Credential,ToolService,local_server

CASES={'L2_hybrid':('L2',True),'L3_hybrid':('L3',True),
       'L2_semantic':('L2',False),'L3_semantic':('L3',False)}


class ObservedTransport:
    def __init__(self,delegate):
        self.delegate=delegate;self.lock=Lock();self.calls=0;self.elapsed_ns=0
    def embedding(self,*args,**kwargs):
        with self.lock:
            start=time.perf_counter_ns()
            result=self.delegate.embedding(*args,**kwargs)
            self.calls+=1;self.elapsed_ns+=time.perf_counter_ns()-start
            return result


def run(rows,dimensions,readers,repeats,cases=('L2_hybrid','L3_hybrid'),*,staged_reads=False,execution_slots=0,numeric_facts=False):
    if (type(rows) is not int or not 20<=rows<=10000 or type(readers) is not int or not 1<=readers<=10
            or type(repeats) is not int or not 1<=repeats<=20 or not cases
            or len(set(cases))!=len(cases) or set(cases)-CASES.keys()
            or type(execution_slots) is not int or not 0<=execution_slots<=readers or type(staged_reads) is not bool
            or type(numeric_facts) is not bool):
        raise ValueError('Use bounded synthetic sizes and unique known cases.')
    def observe(store,agent,scope,index,transport,expected_ids,build_ms,vector_plan,population):
        # The native fixture uses a fixed clock; the HTTP credential lifetime
        # uses real elapsed wall time and remains memory-only for at most 900 s.
        store.clock=time.time
        expected={}
        reference=fixture.VectorIndex(store,transport=transport)
        for case in cases:
            layer,hybrid=CASES[case]
            args=dict(query='dog',layer=layer,limit=10)
            value=reference.hybrid_search(agent,scope,**args,use_semantic=True,candidate_limit=20) if hybrid else reference.search(agent,scope,**args)
            assert value['eligible']==rows and value['unindexed']==0
            assert [item['assertion_id'] for item in value['items']]==fixture.expected_item_ids(expected_ids,hybrid)
            if hybrid:assert value['semantic_total']==rows and value['lexical_total']==(rows+1)//2
            expected[case]=value
        before=inventory(store);changes=store.db.total_changes
        token=secrets.token_urlsafe(32)
        credential=Credential(hashlib.sha256(token.encode()).hexdigest(),agent.principal_id,
                              frozenset({scope}),time.time()+900,frozenset({'read'}))
        provider=ObservedTransport(transport)
        service=ToolService(store,[credential],model_transport=provider,read_connections=readers,
                            staged_semantic_reads=staged_reads,read_execution_slots=execution_slots,
                            vector_numeric_facts=index.numeric_facts)
        server=None;thread=None;entries=[];entry_lock=Lock();native_transaction=store.transaction
        snapshots=[];native_finish=fixture.VectorIndex._finish_search
        def finish(api,*args,**kwargs):
            start=time.perf_counter_ns();cpu=time.thread_time_ns()
            try:return native_finish(api,*args,**kwargs)
            finally:
                value=((time.perf_counter_ns()-start)/1e6,(time.thread_time_ns()-cpu)/1e6)
                with entry_lock:snapshots.append(value)
        def snapshot_summary(values):
            return {'calls':len(values),'wall_median_ms':statistics.median(v[0] for v in values) if values else None,
                    'thread_cpu_median_ms':statistics.median(v[1] for v in values) if values else None,
                    'excludes_provider_and_execution_admission_wait':True}
        @contextmanager
        def transaction(*args,**kwargs):
            start=time.perf_counter_ns();cpu=time.thread_time_ns()
            with native_transaction(*args,**kwargs):
                wall=(time.perf_counter_ns()-start)/1e6;used=(time.thread_time_ns()-cpu)/1e6
                if store._depth==1:
                    with entry_lock:entries.append((wall,used))
                yield
        def request(case,barrier=None,authorized=True):
            connection=http.client.HTTPConnection('127.0.0.1',server.server_port,timeout=180)
            start=None
            try:
                if barrier is not None:barrier.wait(30)
                start=time.perf_counter_ns()
                layer,hybrid=CASES[case]
                arguments={'scope_id':scope,'query':'dog','layer':layer,'limit':10}
                if hybrid:arguments.update(use_semantic=True,candidate_limit=20)
                headers={'Content-Type':'application/json'}
                if authorized:headers['Authorization']='Bearer '+token
                connection.request('POST','/v1/tools/call',json.dumps({
                    'name':'memory_hybrid_search' if hybrid else 'memory_semantic_search','arguments':arguments}),headers)
                response=connection.getresponse();body=json.loads(response.read())
                elapsed=(time.perf_counter_ns()-start)/1e6
                if not authorized:
                    assert response.status==401 and isinstance(body,dict) and body.get('error')=='UNAUTHENTICATED'
                matched=response.status==200 and isinstance(body,dict) and body.get('result')==expected[case]
                error=body.get('error') if isinstance(body,dict) else None
                if not isinstance(error,str) or not error or len(error)>100 or any(c not in 'ABCDEFGHIJKLMNOPQRSTUVWXYZ0123456789_' for c in error):
                    error='RESPONSE_MISMATCH'
                return {'elapsed_ms':elapsed,'status':response.status,'matches_canonical':matched,
                        'error_code':None if matched else error}
            except (OSError,http.client.HTTPException,ValueError):
                if not authorized:raise
                return {'elapsed_ms':(time.perf_counter_ns()-start)/1e6 if start is not None else 0,
                        'status':None,'matches_canonical':False,'error_code':'TRANSPORT_ERROR'}
            finally:connection.close()
        reports={}
        try:
            with patch.object(store,'transaction',transaction),patch.object(fixture.VectorIndex,'_finish_search',finish):
                server=local_server(service)
                thread=Thread(target=server.serve_forever,kwargs={'poll_interval':.01},daemon=True);thread.start()
                request(cases[0],authorized=False)
                assert provider.calls==0
                with ThreadPoolExecutor(max_workers=readers) as executor:
                    for case in cases:
                        cold=request(case)
                        barrier=Barrier(readers)
                        warm=[future.result() for future in [executor.submit(request,case,barrier) for _ in range(readers)]]
                        samples=[];phase_start=len(entries);provider_start=provider.calls;snapshot_start=len(snapshots)
                        for _ in range(repeats):
                            barrier=Barrier(readers)
                            futures=[executor.submit(request,case,barrier) for _ in range(readers)]
                            samples.extend(future.result() for future in futures)
                        phase=entries[phase_start:]
                        wall=sorted(value[0] for value in phase)
                        reports[case]={**summarize(samples),'cold_read':cold,
                            'warmup_failed_samples':sum(not value['matches_canonical'] for value in warm),
                            'model_calls':provider.calls-provider_start,
                            'native_snapshot':snapshot_summary(snapshots[snapshot_start:]),
                            'transaction_entry':{'calls':len(phase),'wall_total_ms':sum(wall),
                                'sample_p95_ms':wall[math.ceil(.95*len(wall))-1] if wall else None,
                                'thread_cpu_total_ms':sum(value[1] for value in phase),
                                'includes_lock_wait_and_sqlite_entry':True,'pure_lock_wait':False,
                                'observed_connection':'primary'}}
                        assert store.db.total_changes==changes and inventory(store)==before
                reader_count=len(service.read_pool._idle)
                assert all(reader._reader and reader.db.total_changes==0 for reader,_ in service.read_pool._idle)
                server.shutdown();thread.join();server.server_close();server=None
            assert service.read_pool._closed and not service.read_pool._idle
            assert store.db.total_changes==changes and inventory(store)==before
            return {'schema':'seraph.http-semantic-capacity/1','rows':rows,'dimensions':dimensions,'readers':readers,
                'repeats':repeats,'transport':'authenticated-loopback-http','results':reports,
                'staged_semantic_reads':staged_reads,'read_execution_slots':execution_slots,
                'native_fixture_build_ms':build_ms,'vector_lookup_plan':vector_plan,
                'vector_population':population,
                'all_responses_match_native':all(value['failed_samples']==0 and value['warmup_failed_samples']==0
                    and value['cold_read']['matches_canonical'] for value in reports.values()),
                'unauthenticated_rejected_before_model':True,'inventory_unchanged':True,'database_writes_during_reads':0,
                'provider_calls':provider.calls,'synthetic_provider_total_ms':provider.elapsed_ns/1e6,
                'reader_connection_count':reader_count,'reader_writes':0,
                'numeric_facts':index.numeric_facts.statistics() if index.numeric_facts else None,
                'listener_closed':True,'read_pool_closed':True,'capacity_gate_passed':False,
                'real_model_called':False,'online_changed':False,'hermes_changed':False,
                'limitations':['Synthetic dense vectors and manual L3 acceptance','No entity corpus or actual Agent',
                    'Synthetic model computation included in HTTP time','Sample p95 is not production p95',
                    'All clients share one read identity and the same query per case',
                    'Transaction-entry observer covers the primary connection only']}
        finally:
            if server is not None:
                if thread is not None and thread.is_alive():server.shutdown();thread.join()
                server.server_close()
            elif not service.read_pool._closed:service.read_pool.close()
    return fixture.run(rows,1,dimensions=dimensions,_fixture_probe=observe,numeric_facts=numeric_facts)


def main():
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--rows',type=int,default=1000);parser.add_argument('--dimensions',type=int,default=1536)
    parser.add_argument('--readers',type=int,default=10);parser.add_argument('--repeats',type=int,default=3)
    parser.add_argument('--staged-reads',action='store_true');parser.add_argument('--execution-slots',type=int,default=0)
    parser.add_argument('--numeric-facts',action='store_true')
    parser.add_argument('--cases',default='L2_hybrid,L3_hybrid');parser.add_argument('--output',type=Path,required=True)
    args=parser.parse_args();output=args.output.resolve()
    if not output.is_relative_to(ROOT/'artifacts/retrieval-capacity') or output.exists():parser.error('Use a new output inside artifacts/retrieval-capacity.')
    hashes={str(p.relative_to(ROOT)):hashlib.sha256(p.read_bytes()).hexdigest()
            for p in (ROOT/'seraph_platform').iterdir() if p.suffix in ('.py','.sql')}
    result=run(args.rows,args.dimensions,args.readers,args.repeats,args.cases.split(','),
               staged_reads=args.staged_reads,execution_slots=args.execution_slots,numeric_facts=args.numeric_facts)
    assert all(hashlib.sha256((ROOT/p).read_bytes()).hexdigest()==value for p,value in hashes.items())
    result.update(source_hashes=hashes,source_unchanged=True,
                  benchmark_sha256=hashlib.sha256(Path(__file__).read_bytes()).hexdigest(),
                  fixture_sha256=hashlib.sha256(Path(fixture.__file__).read_bytes()).hexdigest())
    output.write_text(json.dumps(result,indent=2)+'\n')


if __name__=='__main__':main()
