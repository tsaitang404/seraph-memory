#!/usr/bin/env python3
"""Synthetic HTTP reads overlapping native source commits; no supplied DB/endpoints."""
import argparse,base64,hashlib,http.client,importlib.util,json,secrets,sqlite3,sys,tempfile,time
from collections import Counter
from concurrent.futures import ThreadPoolExecutor
from contextlib import closing,nullcontext
from pathlib import Path
from threading import Barrier,Event,Lock,Thread,local
from unittest.mock import patch
ROOT=Path(__file__).resolve().parents[1];sys.path.insert(0,str(ROOT))
from scripts.read_coalescing_observer import CoalescingReadObserver,HEADER
from seraph_platform import PlatformStore,Session
from seraph_platform.retrieval import Retrieval,results_digest
from seraph_platform.service import Credential,ToolService,local_server
spec=importlib.util.spec_from_file_location('source_churn_helpers',ROOT/'scripts/benchmark_http_retrieval.py')
helpers=importlib.util.module_from_spec(spec);spec.loader.exec_module(helpers)
WRITER_TABLES=frozenset(('sources','source_revisions','outbox','operations','read_mutation_events','sqlite_sequence','scope_mutation_epochs'))
IGNORED_ORACLE_COLUMNS={'source_revisions':{'recorded_at'},'outbox':{'event_id','created_at'},'operations':{'created_at'}}


def normalized_writer_rows(store,table):
    columns=[row[1] for row in store.db.execute('PRAGMA table_info("'+table+'")') if row[1] not in IGNORED_ORACLE_COLUMNS.get(table,set())]
    sql='SELECT '+','.join('"'+name+'"' for name in columns)+' FROM "'+table+'"'
    return helpers.digest(sorted([list(row) for row in store.db.execute(sql)],key=repr))


def run(rows,entities,readers,requests,updates,interval_ms,execution_slots,unreferenced_updates=False,coalesce_pending_reads=False):
    if (not 100<=rows<=100000 or not 1<=entities<=10000 or not 1<=readers<=10 or not 1<=requests<=20
        or type(unreferenced_updates) is not bool or type(coalesce_pending_reads) is not bool or (coalesce_pending_reads and execution_slots<1)
        or not 2<=updates<=(20 if unreferenced_updates else min(20,(rows+99)//100)) or not 1<=interval_ms<=5000 or not 0<=execution_slots<=readers):
        raise ValueError('Use bounded synthetic churn parameters.')
    scratch=ROOT/'artifacts/packaging/tmp';scratch.mkdir(parents=True,exist_ok=True)
    with tempfile.TemporaryDirectory(dir=scratch) as folder:
        path=Path(folder)/'synthetic.db';store=PlatformStore(path);server=None;server_thread=None;writer_thread=None
        stop=Event();writer_start=Event();writer_ready=Event();first_snapshot=Event();first_commit=Event();lock=Lock()
        state={'active':0,'first':True,'overlap_commits':0,'writer_error':None,'snapshot_checks':0,'snapshot_errors':0};commits=[];snapshot_stages=Counter()
        try:
            owner=Session(store.bootstrap('Synthetic churn','Owner')['principal_id']);scope=store.create_scope(owner,'Synthetic only')
            agent=Session(store.provision_principal(owner,'Reader'));store.set_grants(owner,agent.principal_id,scope,['read'])
            hosts=[store.create_entity(owner,scope,namespace='synthetic',external_key=str(i),type_key='host',name='Synthetic host '+str(i),operation_id='host-'+str(i))['entity_id'] for i in range(entities)]
            for start in range(0,rows,1000):
                with store.transaction():
                    for i in range(start,min(start+1000,rows)):
                        if i%100==0:source=store.record_source(owner,scope,system='synthetic',external_id=str(i),content='Synthetic source '+str(i),operation_id='source-'+str(i))
                        store.create_assertion(owner,scope,body={'text':'synthetic observation '+str(i),'subject_id':hosts[i%entities],'predicate':'value','object_value':{'type':'number','value':i}},
                                               source_id=source['source_id'],source_revision=1,operation_id='fact-'+str(i))
            if unreferenced_updates:
                store.record_source(owner,scope,system='synthetic',external_id='unreferenced',content='Synthetic unreferenced source',operation_id='unreferenced-source')
            from seraph_platform.read_payload_index import ReadPayloadIndex
            from seraph_platform.read_evidence_index import ReadEvidenceIndex
            assert ReadPayloadIndex(store).rebuild()['certified'];assert ReadEvidenceIndex(store).rebuild()['certified']
            initial=helpers.inventory(store);expected={};oracle_writer={}
            def apply(writer,index):
                return writer.record_source(owner,scope,system='synthetic',external_id='unreferenced' if unreferenced_updates else str(index*100),content='Synthetic concurrent update '+str(index),
                                            expected_revision=index+1 if unreferenced_updates else 1,operation_id='concurrent-'+str(index))
            # A separate synthetic copy produces the exact native answer for
            # every possible committed watermark before any concurrent work.
            oracle_path=Path(folder)/'oracle.db'
            with closing(sqlite3.connect(oracle_path)) as destination:store.db.backup(destination)
            with closing(PlatformStore(oracle_path)) as oracle:
                for stage in range(updates+1):
                    if stage:apply(oracle,stage-1)
                    answer=Retrieval(oracle).search(agent,scope,query='synthetic',limit=10)
                    expected[answer['watermark']]=(stage,answer)
                oracle_writer={table:normalized_writer_rows(oracle,table) for table in WRITER_TABLES}
            oracle_totals={str(stage):answer['total'] for stage,answer in expected.values()}
            oracle_digests={str(stage):(json.loads(base64.b64decode(answer['next_cursor'],altchars=b'-_',validate=True))['results_digest']
                           if answer['next_cursor'] else results_digest(answer['items'])) for stage,answer in expected.values()}
            token=secrets.token_urlsafe(32)
            credential=Credential(hashlib.sha256(token.encode()).hexdigest(),agent.principal_id,frozenset({scope}),store.clock()+900,frozenset({'read'}))
            service=ToolService(store,[credential],read_connections=readers,read_execution_slots=execution_slots,prepared_bodies=True,l2_source_refresh=True,coalesce_pending_reads=coalesce_pending_reads)
            server=local_server(service);observer=CoalescingReadObserver(service.read_pool,server,expected) if coalesce_pending_reads else None;trace_counter=[0]
            server_thread=Thread(target=server.serve_forever,kwargs={'poll_interval':.01},daemon=True);server_thread.start()
            def request(authorized=True):
                started=time.perf_counter_ns();connection=http.client.HTTPConnection('127.0.0.1',server.server_port,timeout=30)
                try:
                    with lock:
                        trace_counter[0]+=1;trace=trace_counter[0]
                    measured=observer is not None and observer.active
                    headers={'Content-Type':'application/json',HEADER:str(trace)}
                    if authorized:headers['Authorization']='Bearer '+token
                    connection.request('POST','/v1/tools/call',json.dumps({'name':'memory_search','arguments':{'scope_id':scope,'query':'synthetic','limit':10}}),headers)
                    response=connection.getresponse();body=json.loads(response.read());elapsed=(time.perf_counter_ns()-started)/1e6
                    if not authorized:
                        assert response.status==401;return {'unauthorized_rejected':True}
                    result=body.get('result') if isinstance(body,dict) else None
                    watermark=result.get('watermark') if isinstance(result,dict) else None
                    entry=expected.get(watermark) if type(watermark) is int else None
                    match=response.status==200 and entry is not None and result==entry[1]
                    if measured:match=observer.check_client(trace,response.status,body) and match
                    code=body.get('error','RESPONSE_MISMATCH') if isinstance(body,dict) else 'RESPONSE_MISMATCH'
                    if not isinstance(code,str) or not code or len(code)>100 or any(c not in 'ABCDEFGHIJKLMNOPQRSTUVWXYZ_' for c in code):code='RESPONSE_MISMATCH'
                    return {'elapsed_ms':elapsed,'status':response.status,'matches_canonical':match,'error_code':None if match else code,'snapshot_stage':entry[0] if entry else None}
                except (OSError,http.client.HTTPException,ValueError):
                    if not authorized:raise
                    return {'elapsed_ms':(time.perf_counter_ns()-started)/1e6,'status':None,'matches_canonical':False,'error_code':'TRANSPORT_ERROR','snapshot_stage':None}
                finally:connection.close()
            request(False);cold=request();warm=request();assert cold['matches_canonical'] and warm['matches_canonical']
            prewarm_width=execution_slots or readers;warm_barrier=Barrier(prewarm_width);warm_seen=set();warm_lock=Lock()
            native_call=ToolService.call
            def warming(api,*args,**kwargs):
                if getattr(api.store,'_reader',False):
                    with warm_lock:warm_seen.add(id(api.store))
                    warm_barrier.wait(timeout=30)
                return native_call(api,*args,**kwargs)
            warm_started=time.perf_counter_ns()
            with patch.object(service.read_pool,'_coalescer',None),patch.object(ToolService,'call',new=warming),ThreadPoolExecutor(max_workers=prewarm_width) as executor:
                prewarm=[future.result() for future in [executor.submit(request) for _ in range(prewarm_width)]]
            warm_ms=(time.perf_counter_ns()-warm_started)/1e6
            assert len(warm_seen)==prewarm_width and all(item['matches_canonical'] for item in prewarm)
            baseline_changes=store.db.total_changes;started_run=[None]
            def writer():
                try:
                    with closing(PlatformStore(path)) as connection:
                        writer_ready.set()
                        if not writer_start.wait(10) or not first_snapshot.wait(10):raise RuntimeError('Synthetic start gate expired')
                        for index in range(updates):
                            if stop.is_set():break
                            apply(connection,index)
                            with lock:
                                active=state['active'];state['overlap_commits']+=int(active>0)
                                commits.append({'stage':index+1,'active_read_snapshots':active,'elapsed_ms':(time.perf_counter()-started_run[0])*1000})
                            if index==0:first_commit.set()
                            if index+1<updates and stop.wait(interval_ms/1000):break
                except Exception as error:
                    with lock:state['writer_error']=type(error).__name__
                finally:writer_ready.set();first_commit.set()
            writer_thread=Thread(target=writer,daemon=True);writer_thread.start();assert writer_ready.wait(10)
            native=ToolService.call;read_timings=[];timing_local=local()
            execution=service.read_pool._execution
            class TimedExecution:
                def acquire(self,*args,**kwargs):
                    started=time.perf_counter_ns()
                    acquired=execution.acquire(*args,**kwargs)
                    timing_local.wait_ms=(time.perf_counter_ns()-started)/1e6
                    return acquired
                def release(self):return execution.release()
            def observed(api,*args,**kwargs):
                if not getattr(api.store,'_reader',False):return native(api,*args,**kwargs)
                if not api.store.db.in_transaction:raise AssertionError('Observed read must own an active native snapshot')
                with lock:
                    state['active']+=1;gate=state['first'];state['first']=False
                read_started=time.perf_counter_ns()
                try:
                    watermark=api.store.db.execute('SELECT COALESCE(MAX(sequence),0) FROM outbox WHERE scope_id=?',(scope,)).fetchone()[0]
                    snapshot=expected.get(watermark)
                    if observer is not None:observer.snapshot(api,*args,watermark=watermark,**kwargs)
                    with lock:
                        state['snapshot_checks']+=1;snapshot_stages[str(snapshot[0] if snapshot else None)]+=1
                    if gate:
                        first_snapshot.set()
                        if not first_commit.wait(10):raise RuntimeError('Synthetic first commit gate expired')
                    result=native(api,*args,**kwargs)
                    if snapshot is None or result!=snapshot[1]:
                        with lock:state['snapshot_errors']+=1
                    return result
                finally:
                    elapsed=(time.perf_counter_ns()-read_started)/1e6
                    with lock:
                        state['active']-=1
                        read_timings.append({'native_read_ms':elapsed,'execution_wait_ms':getattr(timing_local,'wait_ms',0.0) if execution is not None else None,
                                             'controlled_first_gate':gate})
            barrier=Barrier(readers+1)
            def client():
                barrier.wait(10);outcomes=[]
                for _ in range(requests):
                    if time.perf_counter()-started_run[0]>180:break
                    outcomes.append(request())
                return outcomes
            with (observer.observe() if observer is not None else nullcontext()),patch.object(service.read_pool,'_execution',TimedExecution() if execution is not None else None),patch.object(ToolService,'call',new=observed),ThreadPoolExecutor(max_workers=readers) as executor:
                futures=[executor.submit(client) for _ in range(readers)]
                started_run[0]=time.perf_counter();barrier.wait(10);writer_start.set()
                outcomes=[outcome for future in futures for outcome in future.result()]
                writer_thread.join(timeout=120)
            if writer_thread.is_alive():raise RuntimeError('Synthetic writer did not finish')
            final=request();final_stage=expected[max(expected)][0]
            latest=final['matches_canonical'] and final['snapshot_stage']==final_stage
            after=helpers.inventory(store)
            unrelated=all(after[table]==value for table,value in initial.items() if table not in WRITER_TABLES)
            writer_equal=all(normalized_writer_rows(store,table)==value for table,value in oracle_writer.items())
            idle=service.read_pool._idle
            reader_writes=sum(reader.db.total_changes for reader,_ in idle);assert reader_writes==0 and store.db.total_changes==baseline_changes
            stats=[child.retrieval._source_refresh.statistics() for _,child in idle]
            coalescing=observer.report() if observer is not None else None
            snapshot_valid=(state['snapshot_checks']==len(outcomes)) if observer is None else (
                state['snapshot_checks']==coalescing['native_executions']>0
                and coalescing['requests_observed']==coalescing['response_checks']==len(outcomes)
                and coalescing['validation_errors']==0
                and coalescing['response_stage_counts']==dict(Counter(str(item['snapshot_stage']) for item in outcomes)))
            success=(len(outcomes)==readers*requests and all(item['matches_canonical'] for item in outcomes) and latest
                     and len(commits)==updates and state['writer_error'] is None and state['overlap_commits']>0 and unrelated and writer_equal
                     and snapshot_valid and state['snapshot_errors']==0)
            return {'schema':'seraph.http-source-churn/1','rows':rows,'entities':entities,'clients':readers,'execution_slots':execution_slots,
                    'coalesce_pending_reads':coalesce_pending_reads,'coalescing_provenance':coalescing,
                    'unreferenced_source_updates':unreferenced_updates,'oracle_result_totals':oracle_totals,'oracle_result_digests':oracle_digests,
                    'requests_per_client':requests,'prewarmed_connections':len(warm_seen),'prewarm_elapsed_ms':warm_ms,'prewarm_all_canonical':True,'updates_planned':updates,'writer_min_delay_ms':interval_ms,'writer_commits':commits,
                    'commits_overlapping_active_read_snapshots':state['overlap_commits'],'sustained_overlap_observed':state['overlap_commits']>=2,
                    'first_commit_gated_against_snapshot':True,
                    'writer_error':state['writer_error'],'independent_server_snapshot_checks':state['snapshot_checks'],'server_snapshot_errors':state['snapshot_errors'],
                    'server_snapshot_stage_counts':dict(snapshot_stages),'oracle':'native serial commands on temporary synthetic SQLite backup, keyed by committed watermark',
                    'oracle_ignored_nondeterministic_columns':{k:sorted(v) for k,v in IGNORED_ORACLE_COLUMNS.items()},
                    'all_responses_match_native_snapshots':success,'samples':helpers.summarize(outcomes) if outcomes else None,
                    'snapshot_stage_counts':dict(Counter(str(item['snapshot_stage']) for item in outcomes)),
                    'server_read_timings':read_timings,
                    'server_timing_boundaries':{'execution_wait':'semaphore acquire only, before connection lease and snapshot',
                        'native_read':'inside native snapshot, including validation and the flagged first-commit gate; excludes HTTP encoding',
                        'execution_wait_enabled':execution is not None,'includes_prewarm_or_final_read':False,'paired_with_client_requests':False},
                    'cold_read':cold,'warm_read':warm,'final_read_matches_latest':latest,'unauthenticated_rejected':True,
                    'reader_writes':reader_writes,'unrelated_tables_unchanged':unrelated,'writer_tables_match_oracle':writer_equal,
                    'source_refresh_statistics':stats,'capacity_gate_passed':False,
                    'limitations':['synthetic only','controlled first-snapshot gate and independent snapshot validation SQL included in timing','no model or production data','not production p95']}
        finally:
            stop.set();writer_start.set();first_snapshot.set();first_commit.set()
            if writer_thread is not None:writer_thread.join(timeout=10)
            if server is not None:server.shutdown();server_thread.join(timeout=5);server.server_close()
            store.close()


def main():
    parser=argparse.ArgumentParser(description=__doc__)
    for name,default in (('rows',1000),('entities',100),('readers',2),('requests',6),('updates',5),('interval-ms',100),('execution-slots',1)):
        parser.add_argument('--'+name,type=int,default=default)
    parser.add_argument('--unreferenced-source-updates',action='store_true',help='Revise one synthetic source with no assertion dependencies; data stays identical, watermarks must advance.')
    parser.add_argument('--coalesce-pending-reads',action='store_true',help='Verify optional pending read sharing with independent per-response snapshot provenance.')
    parser.add_argument('--output',type=Path,required=True);args=parser.parse_args();output=args.output.resolve()
    if (not 100<=args.rows<=100000 or not 1<=args.entities<=10000 or not 1<=args.readers<=10 or not 1<=args.requests<=20
        or (args.coalesce_pending_reads and args.execution_slots<1) or not 2<=args.updates<=(20 if args.unreferenced_source_updates else min(20,(args.rows+99)//100)) or not 1<=args.interval_ms<=5000 or not 0<=args.execution_slots<=args.readers):parser.error('Use bounded synthetic churn parameters.')
    if not output.is_relative_to(ROOT/'artifacts/retrieval-capacity') or output.exists() or not output.parent.is_dir():parser.error('Use a new report under artifacts/retrieval-capacity.')
    source={str(p.relative_to(ROOT)):hashlib.sha256(p.read_bytes()).hexdigest() for p in sorted((ROOT/'seraph_platform').iterdir()) if p.suffix in ('.py','.sql')}
    script_hash=hashlib.sha256(Path(__file__).read_bytes()).hexdigest()
    observer_hash=hashlib.sha256((ROOT/'scripts/read_coalescing_observer.py').read_bytes()).hexdigest()
    helper_hash=hashlib.sha256((ROOT/'scripts/benchmark_http_retrieval.py').read_bytes()).hexdigest()
    report=run(args.rows,args.entities,args.readers,args.requests,args.updates,args.interval_ms,args.execution_slots,args.unreferenced_source_updates,args.coalesce_pending_reads)
    report['source_sha256']=source;report['source_unchanged']=source=={str(p.relative_to(ROOT)):hashlib.sha256(p.read_bytes()).hexdigest() for p in sorted((ROOT/'seraph_platform').iterdir()) if p.suffix in ('.py','.sql')}
    report['observer_sha256']=observer_hash;report['observer_unchanged']=hashlib.sha256((ROOT/'scripts/read_coalescing_observer.py').read_bytes()).hexdigest()==observer_hash
    report['script_sha256']=script_hash;report['script_unchanged']=hashlib.sha256(Path(__file__).read_bytes()).hexdigest()==script_hash
    report['helper_script_sha256']=helper_hash;report['helper_script_unchanged']=hashlib.sha256((ROOT/'scripts/benchmark_http_retrieval.py').read_bytes()).hexdigest()==helper_hash
    with output.open('x') as stream:json.dump(report,stream,ensure_ascii=False,indent=2);stream.write('\n')
    print(json.dumps({'all_correct':report['all_responses_match_native_snapshots'],'reader_writes':report['reader_writes'],'overlap_commits':report['commits_overlapping_active_read_snapshots']}))
    return 0 if report['all_responses_match_native_snapshots'] else 1


if __name__=='__main__':raise SystemExit(main())
