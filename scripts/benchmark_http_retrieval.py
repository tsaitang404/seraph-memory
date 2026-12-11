#!/usr/bin/env python3
"""Synthetic authenticated loopback HTTP capacity probe; never opens a supplied DB."""
import argparse,hashlib,http.client,json,math,secrets,statistics,sys,tempfile,time
from collections import Counter
from concurrent.futures import ThreadPoolExecutor
from contextlib import ExitStack
from unittest.mock import patch
from pathlib import Path
from threading import Barrier,Thread,Lock,BoundedSemaphore
ROOT=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT))
from seraph_platform import PlatformStore,Session
from seraph_platform.retrieval import Retrieval
from seraph_platform.service import Credential,ToolService,local_server

CASES={'L2_selective':('unique-needle','L2'),'L2_broad':('synthetic','L2'),
       'L3_selective':('unique-needle','L3'),'L3_broad':('synthetic','L3')}

def binary_json(value):
    if isinstance(value,bytes):return {'binary_hex':value.hex()}
    raise TypeError('Unsupported inventory value')

def digest(value):return hashlib.sha256(json.dumps(value,sort_keys=True,ensure_ascii=False,default=binary_json).encode()).hexdigest()
def inventory(store):
    return {name:digest(sorted([list(row) for row in store.db.execute('SELECT * FROM "'+name.replace('"','""')+'"')],key=repr))
            for name, in store.db.execute("SELECT name FROM sqlite_master WHERE type='table' ORDER BY name")}

def summarize(outcomes):
    samples=[item['elapsed_ms'] for item in outcomes];ordered=sorted(samples)
    successful=sorted(item['elapsed_ms'] for item in outcomes if item['matches_canonical'])
    return {'samples_ms':samples,'median_ms':statistics.median(samples),
            'sample_p95_ms':ordered[math.ceil(.95*len(ordered))-1],
            'successful_samples':len(successful),'failed_samples':len(samples)-len(successful),
            'successful_sample_p95_ms':successful[math.ceil(.95*len(successful))-1] if successful else None,
            'sample_latency_includes_failed_requests':True,
            'status_counts':dict(Counter(str(item['status']) for item in outcomes)),
            'error_counts':dict(Counter(item['error_code'] for item in outcomes if not item['matches_canonical']))}

def run(rows,entities,readers,repeats,cases,diagnostics=False,candidate_index=False,retrieval_slots=0,execution_slots=0,l2_result_projection=False,source_updates=False,prepared_bodies=False,prepared_evidence=False,rotate_source_updates=False,l2_source_refresh=False,coalesce_pending_reads=False):
    if coalesce_pending_reads and (not l2_source_refresh or execution_slots<1):raise ValueError('Pending sharing requires source refresh and positive execution slots.')
    if l2_source_refresh and (candidate_index or l2_result_projection):raise ValueError('Source refresh requires its exclusive native path.')
    if prepared_evidence and not prepared_bodies:raise ValueError('Prepared evidence requires prepared bodies.')
    if rotate_source_updates and (not source_updates or repeats*len(cases)>(rows+99)//100):raise ValueError('Rotating updates require enough distinct synthetic sources and source updates enabled.')
    scratch=ROOT/'artifacts/packaging/tmp';scratch.mkdir(parents=True,exist_ok=True)
    with tempfile.TemporaryDirectory(dir=scratch) as directory:
        store=PlatformStore(Path(directory)/'synthetic.db');server=None;thread=None
        probes=ExitStack();phases={};phase_lock=Lock();gate_state={'active':0,'peak':0}
        try:
            owner=Session(store.bootstrap('Synthetic benchmark','Owner')['principal_id'])
            scope=store.create_scope(owner,'Synthetic only')
            agent=Session(store.provision_principal(owner,'Synthetic reader'))
            store.set_grants(owner,agent.principal_id,scope,['read'])
            seed_started=time.perf_counter_ns()
            hosts=[store.create_entity(owner,scope,namespace='synthetic',external_key=str(i),type_key='host',name='Synthetic host '+str(i),operation_id='entity-'+str(i))['entity_id'] for i in range(entities)]
            source=None
            # Synthetic setup only: retain all native commands/constraints, but
            # avoid one durable commit per fictional assertion. This is never
            # a production writer benchmark or an API transaction change.
            for first in range(0,rows,1000):
                with store.transaction():
                    for i in range(first,min(first+1000,rows)):
                        if i%100==0:source=store.record_source(owner,scope,system='synthetic',external_id=str(i),content='Synthetic fictional source '+str(i),operation_id='source-'+str(i))
                        claim=store.create_assertion(owner,scope,body={'text':'主机观察 synthetic '+('unique-needle' if i==0 else 'ordinary '+str(i)),
                            'subject_id':hosts[i%entities],'predicate':'value','object_value':{'type':'number','value':i}},
                            source_id=source['source_id'],source_revision=1,operation_id='fact-'+str(i))
                        store.accept(owner,scope,claim['assertion_id'],assertion_revision=1,expected_assertion_revision=1,expected_acceptance_revision=0,
                                     reason='Synthetic manual acceptance',operation_id='accept-'+str(i))
            seed_wall_ms=(time.perf_counter_ns()-seed_started)/1e6
            if candidate_index:
                from seraph_platform.lexical_canonical import CanonicalLexicalIndex
                CanonicalLexicalIndex(store).rebuild()
            prepared_audit=None
            if prepared_bodies:
                from seraph_platform.read_payload_index import ReadPayloadIndex
                prepared_audit=ReadPayloadIndex(store).rebuild()
            evidence_audit=None
            if prepared_evidence:
                from seraph_platform.read_evidence_index import ReadEvidenceIndex
                evidence_audit=ReadEvidenceIndex(store).rebuild()
            before=inventory(store);initial_inventory=before;changes=store.db.total_changes;mutation_count=0
            expected={label:Retrieval(store).search(agent,scope,query=CASES[label][0],layer=CASES[label][1],limit=10) for label in cases}
            token=secrets.token_urlsafe(32)
            credential=Credential(hashlib.sha256(token.encode()).hexdigest(),agent.principal_id,frozenset({scope}),time.time()+900,frozenset({'read'}))
            if retrieval_slots:
                gate=BoundedSemaphore(retrieval_slots);original_search=Retrieval.search
                def gated_search(*args,**kwargs):
                    if not gate.acquire(timeout=180):raise TimeoutError('Synthetic retrieval gate timed out')
                    with phase_lock:
                        gate_state['active']+=1;gate_state['peak']=max(gate_state['peak'],gate_state['active'])
                    try:return original_search(*args,**kwargs)
                    finally:
                        with phase_lock:gate_state['active']-=1
                        gate.release()
                probes.enter_context(patch.object(Retrieval,'search',gated_search))
            if diagnostics:
                from seraph_platform.read_pool import ReadServicePool
                from seraph_platform.retrieval_projection import L2ResultProjections
                from seraph_platform.lexical_canonical import CanonicalLexicalIndex
                def measure(method,label):
                    def measured(*args,**kwargs):
                        wall=time.perf_counter_ns();cpu=time.thread_time_ns()
                        try:return method(*args,**kwargs)
                        finally:
                            elapsed=(time.perf_counter_ns()-wall)/1e6;used=(time.thread_time_ns()-cpu)/1e6
                            with phase_lock:phases.setdefault(label,[]).append((elapsed,used))
                    return measured
                for cls,name,label in ((ToolService,'authenticate','authentication'),(ReadServicePool,'call','pooled_read'),
                                       (Retrieval,'search','retrieval'),(Retrieval,'_eligible','eligible_facts'),
                                       (CanonicalLexicalIndex,'candidates','candidate_lookup'),(L2ResultProjections,'put','projection_build'),
                                       (PlatformStore,'verify_reader_identity','reader_identity')):
                    probes.enter_context(patch.object(cls,name,measure(getattr(cls,name),label)))
                if l2_source_refresh:
                    from seraph_platform.read_l2_refresh_slot import SourceRefreshSlot
                    from seraph_platform.read_l2_source_refresh import L2SourceRefresh
                    from seraph_platform.read_source_impact import SourceEvidenceDependencies
                    from seraph_platform.read_source_revision_changes import SourceRevisionObservation
                    from seraph_platform.read_result_proofs import EncodedBlockFacts
                    from seraph_platform import read_l2_refresh_slot as slot_module,read_l2_source_refresh as refresh_module
                    for target,name,label in ((SourceRefreshSlot,'get','source_state'),(L2SourceRefresh,'refresh','source_refresh'),
                                              (slot_module,'retained_bytes','state_accounting'),(refresh_module,'merge_revalidated','source_merge')):
                        probes.enter_context(patch.object(target,name,measure(getattr(target,name),label)))
                    # Preserve classmethod binding: the saved method is already
                    # bound, so a normal replacement would supply cls twice.
                    for target,label in ((SourceEvidenceDependencies,'source_dependencies'),
                                         (SourceRevisionObservation,'source_observation')):
                        probes.enter_context(patch.object(target,'capture',staticmethod(measure(target.capture,label))))
                    for name,label in (('observe','encoded_block_facts'),('finish','encoded_facts_binding')):
                        probes.enter_context(patch.object(EncodedBlockFacts,name,measure(getattr(EncodedBlockFacts,name),label)))
            service=ToolService(store,[credential],read_connections=readers,lexical_index_enabled=candidate_index,read_execution_slots=execution_slots,l2_result_projection=l2_result_projection,prepared_bodies=prepared_bodies,l2_source_refresh=l2_source_refresh,coalesce_pending_reads=coalesce_pending_reads)
            server=local_server(service);thread=Thread(target=server.serve_forever,kwargs={'poll_interval':.01},daemon=True);thread.start()
            def request(label,barrier=None,authorized=True):
                connection=http.client.HTTPConnection('127.0.0.1',server.server_port,timeout=180)
                try:
                    if barrier is not None:barrier.wait(30)
                    started=time.perf_counter_ns()
                    headers={'Content-Type':'application/json'}
                    if authorized:headers['Authorization']='Bearer '+token
                    connection.request('POST','/v1/tools/call',body=json.dumps({'name':'memory_search','arguments':{'scope_id':scope,'query':CASES[label][0],'layer':CASES[label][1],'limit':10}}),headers=headers)
                    response=connection.getresponse();body=json.loads(response.read());elapsed=(time.perf_counter_ns()-started)/1e6
                    if not authorized:
                        assert response.status==401 and isinstance(body,dict) and body.get('error')=='UNAUTHENTICATED'
                    matched=response.status==200 and isinstance(body,dict) and body.get('result')==expected[label]
                    code=body.get('error') if isinstance(body,dict) else None
                    if not isinstance(code,str) or not code or len(code)>100 or any(c not in 'ABCDEFGHIJKLMNOPQRSTUVWXYZ0123456789_' for c in code):code='RESPONSE_MISMATCH'
                    return {'elapsed_ms':elapsed,'status':response.status,'matches_canonical':matched,'error_code':None if matched else code}
                except (OSError,http.client.HTTPException,ValueError):
                    if not authorized:raise
                    return {'elapsed_ms':(time.perf_counter_ns()-started)/1e6,'status':None,'matches_canonical':False,'error_code':'TRANSPORT_ERROR'}
                finally:connection.close()
            request(cases[0],authorized=False)
            result={}
            with ThreadPoolExecutor(max_workers=readers) as executor:
                for label in cases:
                    if source_updates:expected[label]=Retrieval(store).search(agent,scope,query=CASES[label][0],layer=CASES[label][1],limit=10)
                    phase_start={key:len(values) for key,values in phases.items()}
                    cold=request(label) if l2_result_projection or prepared_bodies or l2_source_refresh else None
                    cold_phases=None
                    if diagnostics and cold is not None:
                        cold_phases={key:{'calls':len(current),'wall_total_ms':sum(v[0] for v in current),'thread_cpu_total_ms':sum(v[1] for v in current)}
                                     for key,values in phases.items() if (current:=values[phase_start.get(key,0):])}
                    assert store.db.total_changes==changes and inventory(store)==before
                    # Warm all client slots together; pool remains lazy and bounded.
                    barrier=Barrier(readers)
                    warm=[executor.submit(request,label,barrier) for _ in range(readers)]
                    warm_outcomes=[future.result() for future in warm]
                    assert store.db.total_changes==changes and inventory(store)==before
                    samples=[];rounds=[]
                    for _ in range(repeats):
                        if source_updates:
                            external_id=str(mutation_count*100) if rotate_source_updates else '0'
                            head=store.db.execute("SELECT current_revision FROM sources WHERE scope_id=? AND system='synthetic' AND external_id=?",(scope,external_id)).fetchone()
                            mutation_count+=1
                            store.record_source(owner,scope,system='synthetic',external_id=external_id,content='Synthetic source update '+str(mutation_count),expected_revision=head[0],operation_id='benchmark-update-'+str(mutation_count))
                            expected[label]=Retrieval(store).search(agent,scope,query=CASES[label][0],layer=CASES[label][1],limit=10)
                            before=inventory(store);changes=store.db.total_changes
                        round_phase_start={key:len(values) for key,values in phases.items()}
                        barrier=Barrier(readers)
                        futures=[executor.submit(request,label,barrier) for _ in range(readers)]
                        outcomes=[future.result() for future in futures];samples.extend(outcomes)
                        assert store.db.total_changes==changes and inventory(store)==before
                        round_phases={key:{'calls':len(current),'wall_total_ms':sum(v[0] for v in current),'wall_median_ms':statistics.median(v[0] for v in current),'thread_cpu_total_ms':sum(v[1] for v in current)}
                                      for key,values in phases.items() if (current:=values[round_phase_start.get(key,0):])} if diagnostics else None
                        rounds.append({'diagnostics':round_phases,'result_total':expected[label]['total'],'response_sha256':digest(expected[label]),**summarize(outcomes)})
                    result[label]={**summarize(samples),'warmup_failed_samples':sum(not item['matches_canonical'] for item in warm_outcomes),
                                   'result_total':expected[label]['total'],'response_sha256':digest(expected[label]),'cold_read':cold,'cold_read_diagnostics':cold_phases,'rounds':rounds}
            projection_statistics=[];source_refresh_statistics=[]
            if service.read_pool is not None:
                with service.read_pool._lock:
                    projection_statistics=[reader_service.retrieval._projection.statistics() for _,reader_service in service.read_pool._idle if reader_service.retrieval._projection is not None]
                    source_refresh_statistics=[reader_service.retrieval._source_refresh.statistics() for _,reader_service in service.read_pool._idle if reader_service.retrieval._source_refresh is not None]
                    assert all(reader.db.total_changes==0 for reader,_ in service.read_pool._idle)
            server.shutdown();thread.join();server.server_close();server=None
            assert store.db.total_changes==changes and inventory(store)==before
            return {'schema':'seraph.http-capacity/1','synthetic_seed':{'wall_ms':seed_wall_ms,'assertion_batch_size':1000,'assertion_transaction_batches':(rows+999)//1000,'native_commands_used':True},'rows':rows,'entities':entities,'readers':readers,'repeats':repeats,
                    'read_execution_slots':execution_slots,'retrieval_slots_experiment':retrieval_slots,'observed_retrieval_peak':gate_state['peak'] if retrieval_slots else None,
                    'coalesce_pending_reads':coalesce_pending_reads,'transport':'authenticated-loopback-http','corpus':'synthetic-manual-L3','candidate_index_enabled':candidate_index,'l2_result_projection_enabled':l2_result_projection,'projection_statistics':projection_statistics,'l2_source_refresh_enabled':l2_source_refresh,'source_refresh_statistics':source_refresh_statistics,'prepared_evidence_enabled':prepared_evidence,'prepared_evidence_index_audit':evidence_audit,'prepared_bodies_enabled':prepared_bodies,'prepared_body_index_audit':prepared_audit,'cold_latency_measured':l2_result_projection or prepared_bodies or l2_source_refresh,'source_updates_between_rounds':source_updates,'rotating_distinct_sources':rotate_source_updates,'synthetic_mutations':mutation_count,
                    'unauthenticated_rejected':True,'all_responses_match_canonical':all(case['failed_samples']==0 and case['warmup_failed_samples']==0 and (case['cold_read'] is None or case['cold_read']['matches_canonical']) for case in result.values()),'inventory_unchanged':inventory(store)==initial_inventory,'inventory_unchanged_during_reads':True,'database_writes_during_reads':0,
                    'real_model_called':False,'production_changed':False,'results':result,'capacity_gate_passed':False,
                    'diagnostics':{'enabled':diagnostics,'includes_warmups':True,'nested_phases_not_additive':True,
                        'phases':{label:{'calls':len(values),'wall_median_ms':statistics.median(v[0] for v in values),
                                          'thread_cpu_median_ms':statistics.median(v[1] for v in values)} for label,values in phases.items()}},
                    'limitations':['cold and warm local synthetic samples' if l2_result_projection or prepared_bodies or l2_source_refresh else 'warm local synthetic samples','no actual Agent or model','manual acceptance corpus','sample p95 is not production p95']}
        finally:
            if server is not None:
                server.shutdown()
                if thread is not None:thread.join()
                server.server_close()
            probes.close()
            store.close()

def main():
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--rows',type=int,default=1000);parser.add_argument('--entities',type=int,default=1000)
    parser.add_argument('--readers',type=int,default=2);parser.add_argument('--repeats',type=int,default=5)
    parser.add_argument('--cases',default='L2_selective,L2_broad,L3_selective');parser.add_argument('--output',type=Path,required=True)
    parser.add_argument('--diagnostics',action='store_true',help='Measure nested service phases; diagnostic overhead is included.')
    parser.add_argument('--candidate-index',action='store_true',help='Explicitly rebuild and use the existing local canonical candidate index.')
    parser.add_argument('--retrieval-slots',type=int,default=0,help='Benchmark-only computation gate, 0 disables; HTTP concurrency remains unchanged.')
    parser.add_argument('--execution-slots',type=int,default=0,help='Use the native bounded execution pool before opening snapshots; 0 preserves existing behavior.')
    parser.add_argument('--prepared-evidence',action='store_true',help='Prepare synthetic evidence identities explicitly; requires --prepared-bodies.')
    parser.add_argument('--prepared-bodies',action='store_true',help='Explicitly rebuild synthetic body preparation and opt in native reader hosts; measure first HTTP request separately.')
    parser.add_argument('--l2-result-projection',action='store_true',help='Explicit native-reader L2 projection opt-in; also measure the first request before warmups.')
    parser.add_argument('--l2-source-refresh',action='store_true',help='Experimental exclusive native-reader source refresh; measures first request and state budgets, not enabled in service defaults.')
    parser.add_argument('--source-updates-between-rounds',action='store_true',help='Revise only the synthetic source before each measured round and recheck canonical results; these are not concurrent writes.')
    parser.add_argument('--rotate-source-updates',action='store_true',help='Use a different synthetic source each measured round; requires enough sources and --source-updates-between-rounds. Still not concurrent writes.')
    parser.add_argument('--coalesce-pending-reads',action='store_true',help='Opt in native pending-only L2 sharing; L3 remains independent. Requires source refresh and positive execution slots.')
    args=parser.parse_args();cases=args.cases.split(',');output=args.output.resolve()
    if args.coalesce_pending_reads and (not args.l2_source_refresh or args.execution_slots<1):parser.error('Pending sharing requires source refresh and positive execution slots.')
    if args.l2_source_refresh and (args.candidate_index or args.l2_result_projection):parser.error('--l2-source-refresh cannot combine with candidate index or the legacy projection.')
    if args.prepared_evidence and not args.prepared_bodies:parser.error('--prepared-evidence requires --prepared-bodies.')
    if not 10<=args.rows<=100000 or not 1<=args.entities<=min(args.rows,10000):parser.error('Use 10..100000 rows and 1..min(rows,10000) entities.')
    if not 1<=args.readers<=10 or not 1<=args.repeats<=30:parser.error('Use 1..10 readers and 1..30 repeats.')
    if not 0<=args.execution_slots<=args.readers:parser.error('Use 0..readers execution slots.')
    if not 0<=args.retrieval_slots<=args.readers:parser.error('Use 0..readers retrieval slots.')
    if not cases or len(cases)!=len(set(cases)) or set(cases)-CASES.keys():parser.error('Use unique known cases.')
    if args.rotate_source_updates and (not args.source_updates_between_rounds or args.repeats*len(cases)>(args.rows+99)//100):parser.error('Rotating updates require source updates and enough distinct sources for all rounds.')
    if not output.is_relative_to(ROOT/'artifacts/retrieval-capacity') or output.exists() or not output.parent.is_dir():parser.error('Use a new report in artifacts/retrieval-capacity.')
    source_before={str(path.relative_to(ROOT)):hashlib.sha256(path.read_bytes()).hexdigest() for path in sorted((ROOT/'seraph_platform').iterdir()) if path.suffix in ('.py','.sql')}
    script_before=hashlib.sha256(Path(__file__).read_bytes()).hexdigest()
    report=run(args.rows,args.entities,args.readers,args.repeats,cases,args.diagnostics,args.candidate_index,args.retrieval_slots,args.execution_slots,args.l2_result_projection,args.source_updates_between_rounds,args.prepared_bodies,args.prepared_evidence,args.rotate_source_updates,args.l2_source_refresh,args.coalesce_pending_reads)
    report['script_sha256']=script_before
    report['script_unchanged']=hashlib.sha256(Path(__file__).read_bytes()).hexdigest()==script_before
    report['source_sha256']=source_before
    report['source_unchanged']=source_before=={str(path.relative_to(ROOT)):hashlib.sha256(path.read_bytes()).hexdigest() for path in sorted((ROOT/'seraph_platform').iterdir()) if path.suffix in ('.py','.sql')}
    with output.open('x') as stream:json.dump(report,stream,ensure_ascii=False,indent=2)
    print(json.dumps({'report':str(output),'cases':len(cases),'responses_attempted':args.readers*args.repeats*len(cases),'responses_verified':sum(case['successful_samples'] for case in report['results'].values())}))
    return 0 if report['all_responses_match_canonical'] else 1
if __name__=='__main__':raise SystemExit(main())
