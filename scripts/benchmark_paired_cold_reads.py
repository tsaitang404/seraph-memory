#!/usr/bin/env python3
"""Same-input cold platform-cache HTTP comparison, using synthetic data only."""
import argparse
from contextlib import ExitStack,closing
import hashlib
import http.client
import json
from pathlib import Path
import secrets
import statistics
import sys
import tempfile
from threading import Thread
import time
from unittest.mock import patch

ROOT=Path(__file__).resolve().parents[1];sys.path.insert(0,str(ROOT))
from seraph_platform import PlatformStore,Session
from seraph_platform.retrieval import Retrieval
from seraph_platform.service import Credential,ToolService,local_server
from seraph_platform.read_result_encoding import encode_result_batch
from seraph_platform.read_result_proofs import EncodedBlockFacts
from seraph_platform.read_source_impact import SourceEvidenceDependencies
from seraph_platform.read_pool import ReadServicePool
from seraph_platform import read_l2_source_refresh as refresh_module
from scripts.benchmark_http_source_churn import helpers


def run(rows=100000,entities=10000,pairs=4,compare_scope_index=False):
    if (type(rows) is not int or not 100<=rows<=100000 or type(entities) is not int
        or not 1<=entities<=min(rows,10000) or type(pairs) is not int or not 1<=pairs<=8
        or type(compare_scope_index) is not bool):
        raise ValueError('Use 100..100000 rows, 1..10000 entities and 1..8 alternating pairs.')
    paths=list((ROOT/'seraph_platform').glob('*.py'))+[ROOT/'scripts/benchmark_paired_cold_reads.py']
    def hashes():return {str(p.relative_to(ROOT)):hashlib.sha256(p.read_bytes()).hexdigest() for p in paths}
    source=hashes();samples=({'original_head_indexes':[],'scope_covering_index':[]} if compare_scope_index
                            else {'independent_reencoding':[],'native_one_pass':[]})
    index_sql='CREATE INDEX assertions_scope_current ON assertions(scope_id,id,current_revision)'
    def legacy(builder,batch,encoder):
        raw=encode_result_batch(batch,encoder).encode('utf-8');builder.observe(raw,batch);return raw
    def builder(*args,**kwargs):return EncodedBlockFacts(*args,**{**kwargs,'encoded_records':True})
    scratch=ROOT/'artifacts/packaging/tmp';scratch.mkdir(parents=True,exist_ok=True)
    with tempfile.TemporaryDirectory(dir=scratch) as folder,closing(PlatformStore(Path(folder)/'synthetic.db')) as store:
        owner=Session(store.bootstrap('Synthetic paired reads','Owner')['principal_id'])
        scope=store.create_scope(owner,'Synthetic only');agent=Session(store.provision_principal(owner,'Reader'))
        store.set_grants(owner,agent.principal_id,scope,['read'])
        hosts=[store.create_entity(owner,scope,namespace='synthetic',external_key=str(i),type_key='host',
                                  name='Synthetic host '+str(i),operation_id='host-'+str(i))['entity_id'] for i in range(entities)]
        for start in range(0,rows,1000):
            with store.transaction():
                for i in range(start,min(start+1000,rows)):
                    if i%100==0:origin=store.record_source(owner,scope,system='synthetic',external_id=str(i),
                                                         content='Synthetic source '+str(i),operation_id='source-'+str(i))
                    store.create_assertion(owner,scope,body={'text':'synthetic observation '+str(i),'subject_id':hosts[i%entities],
                                           'predicate':'value','object_value':{'type':'number','value':i}},
                                           source_id=origin['source_id'],source_revision=1,operation_id='fact-'+str(i))
        from seraph_platform.read_payload_index import ReadPayloadIndex
        from seraph_platform.read_evidence_index import ReadEvidenceIndex
        assert ReadPayloadIndex(store).rebuild()['certified'] and ReadEvidenceIndex(store).rebuild()['certified']
        expected=Retrieval(store).search(agent,scope,query='synthetic',limit=10)
        initial=helpers.inventory(store);changes=store.db.total_changes
        original_indexes=tuple(tuple(r) for r in store.db.execute("SELECT name,sql FROM sqlite_master WHERE type='index' ORDER BY name"))
        original_index=store.db.execute("SELECT sql FROM sqlite_master WHERE type='index' AND name='assertions_scope_current'").fetchone()
        if compare_scope_index and original_index is not None:
            assert ''.join(original_index[0].split()).lower()==''.join(index_sql.split()).lower()
        token=secrets.token_urlsafe(32)
        credential=Credential(hashlib.sha256(token.encode()).hexdigest(),agent.principal_id,frozenset({scope}),
                              store.clock()+900,frozenset({'read'}))
        for trial in range(pairs):
            methods=list(samples)
            for name in methods if trial%2==0 else reversed(methods):
                if name=='original_head_indexes':store.db.execute('DROP INDEX IF EXISTS assertions_scope_current')
                elif name=='scope_covering_index':store.db.execute(index_sql.replace('CREATE INDEX ','CREATE INDEX IF NOT EXISTS ',1))
                service=ToolService(store,[credential],read_connections=1,read_execution_slots=1,
                                    prepared_bodies=True,l2_source_refresh=True)
                server=local_server(service)
                thread=Thread(target=server.serve_forever,kwargs={'poll_interval':.01},daemon=True);thread.start()
                native=ToolService.call;timings=[];stages={};plans=[]
                native_candidates=Retrieval._candidate_evidence
                def planned(api,sql,params,scope_id,**kwargs):
                    if not plans and kwargs.get('_rows') is None:
                        plans.append({'sql_sha256':hashlib.sha256(sql.encode()).hexdigest(),
                                      'operations':[row[3] for row in api.store.db.execute('EXPLAIN QUERY PLAN '+sql,params)]})
                    return native_candidates(api,sql,params,scope_id,**kwargs)
                def timed(key,function):
                    def call(*args,**kwargs):
                        start=time.perf_counter_ns();cpu=time.thread_time_ns()
                        try:return function(*args,**kwargs)
                        finally:
                            values=stages.setdefault(key,{'calls':0,'wall_ms':0.0,'thread_cpu_ms':0.0})
                            values['calls']+=1;values['wall_ms']+=(time.perf_counter_ns()-start)/1e6
                            values['thread_cpu_ms']+=(time.thread_time_ns()-cpu)/1e6
                    return call
                def measured(api,*args,**kwargs):
                    if not getattr(api.store,'_reader',False):return native(api,*args,**kwargs)
                    start=time.perf_counter_ns();cpu=time.thread_time_ns()
                    try:return native(api,*args,**kwargs)
                    finally:timings.append({'native_wall_ms':(time.perf_counter_ns()-start)/1e6,
                                            'native_thread_cpu_ms':(time.thread_time_ns()-cpu)/1e6})
                try:
                    with ExitStack() as stack:
                        stack.enter_context(patch.object(refresh_module,'EncodedBlockFacts',builder))
                        stack.enter_context(patch.object(ToolService,'call',measured))
                        if compare_scope_index:stack.enter_context(patch.object(Retrieval,'_candidate_evidence',planned))
                        if name=='independent_reencoding':stack.enter_context(patch.object(EncodedBlockFacts,'encode_and_observe',legacy))
                        for owner,attribute,key in ((ReadServicePool,'_new','reader_open'),
                                                    (PlatformStore,'verify_reader_identity','reader_identity'),
                                                    (SourceEvidenceDependencies,'capture','dependency_capture'),
                                                    (refresh_module.L2SourceRefresh,'capture','refresh_capture'),
                                                    (Retrieval,'_eligible','eligibility'),
                                                    (EncodedBlockFacts,'encode_and_observe','record_encoding')):
                            descriptor=vars(owner)[attribute]
                            if isinstance(descriptor,classmethod):replacement=classmethod(timed(key,descriptor.__func__))
                            elif isinstance(descriptor,staticmethod):replacement=staticmethod(timed(key,descriptor.__func__))
                            else:replacement=timed(key,descriptor)
                            stack.enter_context(patch.object(owner,attribute,replacement))
                        connection=http.client.HTTPConnection('127.0.0.1',server.server_port,timeout=60)
                        try:
                            started=time.perf_counter_ns()
                            connection.request('POST','/v1/tools/call',json.dumps({'name':'memory_search',
                                               'arguments':{'scope_id':scope,'query':'synthetic','limit':10}}),
                                               {'Content-Type':'application/json','Authorization':'Bearer '+token})
                            response=connection.getresponse();body=json.loads(response.read());elapsed=(time.perf_counter_ns()-started)/1e6
                            assert response.status==200 and body.get('result')==expected
                        finally:connection.close()
                    assert len(timings)==1 and len(service.read_pool._idle)==1
                    reader,child=service.read_pool._idle[0];state=child.retrieval._source_refresh._state
                    facts=state.block_proofs;stats=child.retrieval._source_refresh.statistics()
                    assert reader.db.total_changes==0 and stats['captures']==1 and stats['hits']==0
                    assert facts is not None and all(f.encoded_records is not None for f in facts.blocks)
                    assert facts.accounted_bytes<=4*1024*1024 and stats['accounted_bytes']<=16*1024*1024
                    samples[name].append({'http_ms':elapsed,**timings[0],'stages':stages,'proof_accounted_bytes':facts.accounted_bytes,
                                          'slot_accounted_bytes':stats['accounted_bytes'],
                                          **({'query_plans':plans} if compare_scope_index else {})})
                finally:server.shutdown();server.server_close();thread.join(timeout=5)
                assert not thread.is_alive()
        if compare_scope_index:
            if original_index is None:store.db.execute('DROP INDEX IF EXISTS assertions_scope_current')
            else:store.db.execute(original_index[0].replace('CREATE INDEX ','CREATE INDEX IF NOT EXISTS ',1))
        assert tuple(tuple(r) for r in store.db.execute("SELECT name,sql FROM sqlite_master WHERE type='index' ORDER BY name"))==original_indexes
        assert store.db.total_changes==changes and helpers.inventory(store)==initial
    return {'schema':'seraph.paired-cold-http/1','rows':rows,'entities':entities,'pairs':pairs,'samples':samples,
            'comparison':'scope_index' if compare_scope_index else 'record_encoding',
            'schema_index_definitions_restored':True,
            'median_ms':{name:{key:statistics.median(row[key] for row in values)
                              for key in ('http_ms','native_wall_ms','native_thread_cpu_ms')} for name,values in samples.items()},
            'responses_verified':pairs*2,'all_responses_equal_full_native_answer':True,'database_tables_unchanged':True,
            'reader_writes':0,'source_sha256':source,'source_unchanged':source==hashes(),'capacity_gate_passed':False,
            'limitations':['One unchanged synthetic database and identical input identities for all alternating trials',
                           'Fresh service, read connection and platform cache per request; OS page cache is not cleared',
                           'Loopback HTTP, local synthetic credentials only; no external models or supplied data',
                           'Native thread CPU and wall are separate observations; no attribution to unobserved host contention',
                           'Stage wall and CPU times are inclusive and nested; do not add them together',
                           'Not concurrent reads, disk-cold latency, production p95 or full platform capacity acceptance']}


def main():
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--rows',type=int,default=100000);parser.add_argument('--entities',type=int,default=10000)
    parser.add_argument('--pairs',type=int,default=4);parser.add_argument('--output',type=Path,required=True)
    parser.add_argument('--compare-scope-index',action='store_true')
    args=parser.parse_args();output=args.output.resolve()
    if not output.is_relative_to((ROOT/'artifacts/retrieval-capacity').resolve()) or output.exists():
        parser.error('Use a new output inside artifacts/retrieval-capacity.')
    result=run(args.rows,args.entities,args.pairs,args.compare_scope_index)
    with output.open('x') as handle:json.dump(result,handle,indent=2);handle.write('\n')


if __name__=='__main__':main()
