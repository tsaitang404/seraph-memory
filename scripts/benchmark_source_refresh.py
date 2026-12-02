#!/usr/bin/env python3
"""Local synthetic internal L2 refresh probe; no supplied database or endpoint."""
import argparse,hashlib,json,resource,statistics,sys,tempfile,time
from contextlib import ExitStack
from pathlib import Path
from unittest.mock import patch
ROOT=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT))
from seraph_platform import PlatformStore,Session
from seraph_platform.retrieval import Retrieval,results_digest
from seraph_platform.read_l2_source_refresh import L2SourceRefresh
from seraph_platform.read_source_impact import SourceEvidenceDependencies
from seraph_platform.read_source_revision_changes import SourceRevisionObservation
from seraph_platform import read_l2_source_refresh as refresh_module
from seraph_platform.read_result_proofs import ResultBlockProofs


def run(rows,entities,repeats):
    scratch=ROOT/'artifacts/packaging/tmp';scratch.mkdir(parents=True,exist_ok=True)
    with tempfile.TemporaryDirectory(dir=scratch) as folder:
        store=PlatformStore(Path(folder)/'synthetic.db',clock=lambda:1800000000)
        try:
            owner=Session(store.bootstrap('Synthetic source refresh','Owner')['principal_id'])
            scope=store.create_scope(owner,'Synthetic only');agent=Session(store.provision_principal(owner,'Reader'))
            store.set_grants(owner,agent.principal_id,scope,['read'])
            hosts=[store.create_entity(owner,scope,namespace='synthetic',external_key=str(i),type_key='host',name='Synthetic host '+str(i),operation_id='entity-'+str(i))['entity_id'] for i in range(entities)]
            for first in range(0,rows,1000):
                with store.transaction():
                    for i in range(first,min(first+1000,rows)):
                        if i%100==0:source=store.record_source(owner,scope,system='synthetic',external_id=str(i),content='Synthetic source '+str(i),operation_id='source-'+str(i))
                        store.create_assertion(owner,scope,body={'text':'synthetic observation '+str(i),'subject_id':hosts[i%entities],
                            'predicate':'value','object_value':{'type':'number','value':i}},source_id=source['source_id'],source_revision=1,operation_id='fact-'+str(i))
            from seraph_platform.read_payload_index import ReadPayloadIndex
            from seraph_platform.read_evidence_index import ReadEvidenceIndex
            assert ReadPayloadIndex(store).rebuild()['certified'];assert ReadEvidenceIndex(store).rebuild()['certified']
            reader=store.open_reader()
            try:
                api=Retrieval(reader,prepared_bodies=True);samples=[]
                started=time.perf_counter_ns()
                with reader.transaction(read_only=True):state=L2SourceRefresh.capture(api,agent,scope,query='synthetic')
                capture_ms=(time.perf_counter_ns()-started)/1e6
                if state is None:return {'rows':rows,'entities':entities,'capture_available':False,'capture_ms':capture_ms,'reader_writes':reader.db.total_changes}
                initial_cost={'projection_bytes':state.projection.cost,'dependency_bytes':state.dependencies.accounted_bytes,'block_facts_bytes':state.block_proofs.accounted_bytes if state.block_proofs is not None else 0}
                for iteration in range(repeats):
                    external=str(iteration*100)
                    store.record_source(owner,scope,system='synthetic',external_id=external,content='Synthetic changed '+external,expected_revision=1,operation_id='changed-'+external)
                    phases={}
                    def timed(label,method):
                        def measured(*args,**kwargs):
                            start=time.perf_counter_ns()
                            try:return method(*args,**kwargs)
                            finally:phases[label]=phases.get(label,0)+(time.perf_counter_ns()-start)/1e6
                        return measured
                    with ExitStack() as stack:
                        stack.enter_context(patch.object(SourceEvidenceDependencies,'capture',side_effect=timed('dependencies_capture_ms',SourceEvidenceDependencies.capture)))
                        stack.enter_context(patch.object(SourceRevisionObservation,'capture',side_effect=timed('source_observation_ms',SourceRevisionObservation.capture)))
                        stack.enter_context(patch.object(SourceEvidenceDependencies,'affected_since',new=timed('impact_ms',SourceEvidenceDependencies.affected_since)))
                        stack.enter_context(patch.object(ResultBlockProofs,'capture',side_effect=timed('block_facts_capture_ms',ResultBlockProofs.capture)))
                        stack.enter_context(patch.object(api,'_eligible',side_effect=timed('native_batch_ms',api._eligible)))
                        stack.enter_context(patch.object(refresh_module,'merge_revalidated',side_effect=timed('merge_ms',refresh_module.merge_revalidated)))
                        start=time.perf_counter_ns()
                        with reader.transaction(read_only=True):current=state.refresh(agent)
                        elapsed=(time.perf_counter_ns()-start)/1e6
                    start=time.perf_counter_ns()
                    with reader.transaction(read_only=True):
                        full=api._eligible(agent,scope,'L2',None,['synthetic']);full.sort(key=lambda row:(-row['score'],row['assertion_id']))
                        expected=results_digest(full)
                    reference_ms=(time.perf_counter_ns()-start)/1e6
                    matches=current is not None and current.projection.record_count==len(full) and current.projection.result_hash==expected
                    if matches:
                        matches=all(current.projection.page(offset,100)==full[offset:offset+100] for offset in range(0,len(full),100))
                    old_blocks={id(block) for block in state.projection.batches}
                    samples.append({'refresh_available':current is not None,'matches_all_canonical_pages_and_digest':matches,
                        'refresh_ms':elapsed,'canonical_full_ms':reference_ms,'canonical_total':len(full),'phases_nested_ms':phases,
                        'reused_blocks':sum(id(block) in old_blocks for block in current.projection.batches) if current is not None else 0,
                        'output_blocks':len(current.projection.batches) if current is not None else 0})
                    if current is None:break
                    state=current
                return {'rows':rows,'entities':entities,'capture_available':True,'capture_ms':capture_ms,'initial_accounted':initial_cost,
                        'samples':samples,'reader_writes':reader.db.total_changes,'all_matched':len(samples)==repeats and all(item['matches_all_canonical_pages_and_digest'] for item in samples),
                        'median_refresh_ms':statistics.median(item['refresh_ms'] for item in samples),
                        'peak_process_rss_kib_including_seed_and_reference':resource.getrusage(resource.RUSAGE_SELF).ru_maxrss}
            finally:reader.close()
        finally:store.close()


def main():
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--rows',type=int,default=1000);parser.add_argument('--entities',type=int,default=100)
    parser.add_argument('--repeats',type=int,default=3);parser.add_argument('--output',type=Path,required=True)
    args=parser.parse_args()
    if not 100<=args.rows<=100000 or not 1<=args.entities<=10000 or not 1<=args.repeats<=min(10,(args.rows+99)//100):parser.error('Use bounded synthetic corpus and distinct source updates.')
    output=args.output.resolve()
    if not output.is_relative_to(ROOT/'artifacts/retrieval-capacity') or output.exists():parser.error('Use a new output under artifacts/retrieval-capacity.')
    sources={str(path.relative_to(ROOT)):hashlib.sha256(path.read_bytes()).hexdigest() for path in sorted((ROOT/'seraph_platform').iterdir()) if path.suffix in ('.py','.sql')}
    report=run(args.rows,args.entities,args.repeats)
    report['source_sha256']=sources
    report['source_unchanged']=all(hashlib.sha256((ROOT/path).read_bytes()).hexdigest()==value for path,value in sources.items())
    report.update({'transport':'internal-native-reader-not-http','corpus':'synthetic-L2','prepared_indices':True,'instrumented_nested_phase_timings':True,
                   'writes_between_rounds_not_concurrent':True,'capacity_claim':False,
                   'script_sha256':hashlib.sha256(Path(__file__).read_bytes()).hexdigest()})
    output.parent.mkdir(parents=True,exist_ok=True);output.write_text(json.dumps(report,ensure_ascii=False,indent=2)+'\n')
    print(json.dumps({'capture_available':report['capture_available'],'all_matched':report.get('all_matched'),'reader_writes':report['reader_writes']}))


if __name__=='__main__':main()
