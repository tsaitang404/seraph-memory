#!/usr/bin/env python3
"""Local synthetic lexical baseline comparison; no user DB, providers or installation.

Each version reads the same temporary database in its own isolated interpreter.
Output records counts/digests only, never SQL text or credentials. Warm local
samples, including optional multi-process runs, are not production capacity proof.
"""
import argparse,hashlib,shutil,json,math,os,selectors,statistics,subprocess,sys,tempfile,time
from pathlib import Path

ROOT=Path(__file__).resolve().parents[1]
RUNNER=r'''import hashlib,json,os,statistics,sys,time
from pathlib import Path
site=Path(sys.argv[1]).resolve();sys.path.insert(0,str(site))
from seraph_platform import PlatformStore,Session,PlatformError
from seraph_platform.retrieval import Retrieval
import seraph_platform.retrieval as module
assert Path(module.__file__).resolve().is_relative_to(site)
s=PlatformStore(sys.argv[2],clock=lambda:1800000000);principal=Session(sys.argv[3]);scope=sys.argv[4];repeat=int(sys.argv[5])
report={}
def gate(label):
 if os.environ.get('SERAPH_BENCH_GATE')=='1':
  print('GATE:'+label,flush=True)
  assert sys.stdin.readline()=='\n'
try:
 gate('initialized')
 if os.environ.get('SERAPH_BENCH_INDEX')=='1':
  from seraph_platform.lexical_canonical import CanonicalLexicalIndex
  api=Retrieval(s,candidate_index=CanonicalLexicalIndex(s))
 else:api=Retrieval(s)
 cases={'L2_selective':('needle-unique','L2'),'L2_broad':('synthetic','L2'),
        'L3_selective':('needle-unique','L3'),'L3_broad':('synthetic','L3'),
        'L2_entity':('benchmark-host-000000','L2')}
 for label in json.loads(sys.argv[6]):
  query,layer=cases[label]
  def read():return api.search(principal,scope,query=query,layer=layer,limit=10)
  before=s.db.total_changes
  try:read()
  except PlatformError as error:
   assert s.db.total_changes==before
   report[label]={'error_code':error.code,'database_writes':0};continue
  times=[]
  gate(label+':timed-start')
  for _ in range(repeat):
   begin=time.perf_counter_ns();result=read();times.append((time.perf_counter_ns()-begin)/1e6)
  gate(label+':timed-end')
  counts={'statements':0,'evidence_queries':0}
  def trace(sql):
   counts['statements']+=1
   if 'FROM assertion_evidence v JOIN sources s' in sql or 'CROSS JOIN assertion_evidence v' in sql or 'CROSS JOIN active_assertion_evidence v' in sql:counts['evidence_queries']+=1
  s.db.set_trace_callback(trace)
  try:counted=read()
  finally:s.db.set_trace_callback(None)
  assert counted==result and s.db.total_changes==before
  report[label]={'samples_ms':times,'median_ms':statistics.median(times),'min_ms':min(times),'max_ms':max(times),'sql':counts,'result_total':result['total'],'result_digest':hashlib.sha256(json.dumps(result,sort_keys=True).encode()).hexdigest(),'database_writes':0}
 print(json.dumps({'schema':s.SCHEMA_VERSION,'retrieval_module_sha256':hashlib.sha256(Path(module.__file__).read_bytes()).hexdigest(),'cases':report}))
finally:s.close()
'''

def read_phase(processes, timeout=120):
 """Observe every child; one failed reader must not strand peers at a gate."""
 deadline=time.monotonic()+timeout;lines={}
 with selectors.DefaultSelector() as selector:
  for index,process in enumerate(processes):selector.register(process.stdout,selectors.EVENT_READ,index)
  while len(lines)<len(processes):
   remaining=deadline-time.monotonic()
   if remaining<=0:raise TimeoutError('Reader phase exceeded its time limit')
   events=selector.select(remaining)
   if not events:raise TimeoutError('Reader phase exceeded its time limit')
   for key,_ in events:
    line=key.fileobj.readline()
    if not line:raise RuntimeError('Reader exited before completing its phase')
    lines[key.data]=line.strip();selector.unregister(key.fileobj)
 return [lines[index] for index in range(len(processes))]


def main():
 benchmark_sha=hashlib.sha256(Path(__file__).read_bytes()).hexdigest()
 parser=argparse.ArgumentParser(description=__doc__);parser.add_argument('--baseline',required=True,help='Git revision or current-source for a Git-independent same-source protocol check');parser.add_argument('--rows',type=int,default=1000);parser.add_argument('--repeats',type=int,default=5);parser.add_argument('--output',type=Path,required=True);parser.add_argument('--facts-per-source',type=int,default=1);parser.add_argument('--readers',type=int,default=1);parser.add_argument('--entities',type=int,default=0);parser.add_argument('--cases',default='L2_selective,L2_broad,L3_selective,L3_broad');parser.add_argument('--candidate-index',action='store_true');parser.add_argument('--baseline-index',action='store_true');args=parser.parse_args()
 cases=args.cases.split(',')
 if not cases or len(set(cases))!=len(cases) or set(cases)-{'L2_selective','L2_broad','L3_selective','L3_broad','L2_entity'}:parser.error('Use unique known case names.')
 if not 0<=args.entities<=10000:parser.error('Use 0..10000 entities.')
 if 'L2_entity' in cases and not args.entities:parser.error('Entity-name case requires entities.')
 if not 1<=args.readers<=10:parser.error('Use 1..10 reader processes.')
 if not 1<=args.facts_per_source<=1000:parser.error('Use 1..1000 facts per source.')
 if not 10<=args.rows<=100000 or not 1<=args.repeats<=30:parser.error('Use 10..100000 rows and 1..30 repeats.')
 output=args.output.resolve()
 if not output.is_relative_to(ROOT/'artifacts/retrieval-capacity') or output.exists():parser.error('Use a new output inside artifacts/retrieval-capacity.')
 same_source=args.baseline=='current-source'
 baseline=None if same_source else subprocess.check_output(['git','rev-parse',args.baseline],cwd=ROOT,text=True).strip()
 source_hashes={str(p.relative_to(ROOT)):hashlib.sha256(p.read_bytes()).hexdigest() for p in sorted((ROOT/'seraph_platform').iterdir()) if p.suffix in ('.py','.sql')} if same_source else None
 scratch=ROOT/'artifacts/packaging/tmp';scratch.mkdir(parents=True,exist_ok=True)
 with tempfile.TemporaryDirectory(dir=scratch) as folder:
  work=Path(folder);old=work/'baseline';old.mkdir()
  if same_source:
   (old/'seraph_platform').mkdir()
   for relative in source_hashes:shutil.copyfile(ROOT/relative,old/relative)
  else:
   data=subprocess.check_output(['git','archive',baseline,'seraph_platform'],cwd=ROOT)
   subprocess.run(['bsdtar','-xf','-','-C',str(old)],input=data,check=True)
  sys.path.insert(0,str(ROOT))
  from seraph_platform import PlatformStore,Session
  db=work/'synthetic.db';s=PlatformStore(db,clock=lambda:1800000000)
  try:
   owner=Session(s.bootstrap('Synthetic retrieval benchmark','Owner')['principal_id']);scope=s.create_scope(owner,'Synthetic only')
   entities=[]
   for batch in range(0,args.entities,1000):
    with s.transaction():
     for number in range(batch,min(args.entities,batch+1000)):
      entity=s.create_entity(owner,scope,namespace='benchmark.synthetic',external_key=str(number),
          type_key='host',name=f'benchmark-host-{number:06d}',operation_id='entity-'+str(number))
      entities.append(entity['entity_id'])
   for batch in range(0,args.rows,1000):
    with s.transaction():
     for number in range(batch,min(args.rows,batch+1000)):
      content=f'synthetic memory item {number} '+('needle-unique' if number==args.rows//2 else 'ordinary')
      if number % args.facts_per_source == 0:
       source=s.record_source(owner,scope,system='benchmark.synthetic',external_id=str(number),content='Synthetic source group '+str(number),operation_id='source-'+str(number))
      body={'text':content}
      if entities:body.update(subject_id=entities[number%len(entities)],predicate='benchmark_value',object_value={'type':'number','value':number})
      claim=s.create_assertion(owner,scope,body=body,source_id=source['source_id'],source_revision=1,operation_id='fact-'+str(number))
      s.accept(owner,scope,claim['assertion_id'],assertion_revision=1,expected_assertion_revision=1,expected_acceptance_revision=0,reason='Synthetic benchmark acceptance',operation_id='accept-'+str(number))
   assert s.db.execute('SELECT count(*) FROM assertions').fetchone()[0]==args.rows
   assert s.db.execute('SELECT count(*) FROM entities').fetchone()[0]==args.entities
   index_build=None
   if args.candidate_index or args.baseline_index:
    from seraph_platform.lexical_canonical import CanonicalLexicalIndex
    started=time.perf_counter();adapter=CanonicalLexicalIndex(s);adapter.initialize()
    index_build={**adapter.rebuild(),'seconds':time.perf_counter()-started}
   schema=s.SCHEMA_VERSION
  finally:s.close()
  def run(site):
   command=[sys.executable,'-I','-B','-c',RUNNER,str(site),str(db),owner.principal_id,scope,str(args.repeats),json.dumps(cases)]
   env={**os.environ,'PYTHONDONTWRITEBYTECODE':'1','TMPDIR':str(work),'SERAPH_BENCH_GATE':'1','SERAPH_BENCH_INDEX':'1' if (args.candidate_index if site==ROOT else args.baseline_index) else '0'}
   processes=[]
   try:
    for _ in range(args.readers):
     processes.append(subprocess.Popen(command,cwd=work,env=env,text=True,
         stdin=subprocess.PIPE,stdout=subprocess.PIPE,stderr=subprocess.PIPE))
    while True:
     lines=read_phase(processes)
     if all(line.startswith('GATE:') for line in lines):
      assert len(set(lines))==1,'Reader phases diverged'
      for process in processes:process.stdin.write('\n');process.stdin.flush()
     else:
      assert all(line.startswith('{') for line in lines),'Reader failed before reporting'
      readers=[json.loads(line) for line in lines];break
    for process in processes:
     process.communicate(timeout=60);assert process.returncode==0,'Reader failed'
    for reader in readers:assert reader['schema']==schema
    parsed=readers[0]
    expected={'L2_selective':1,'L3_selective':1,'L2_broad':args.rows,'L3_broad':args.rows,
              'L2_entity':math.ceil(args.rows/args.entities) if args.entities else 0}
    for label,case in parsed['cases'].items():
     for reader in readers:
      other=reader['cases'][label]
      assert other.get('error_code')==case.get('error_code')
      assert other.get('result_digest')==case.get('result_digest')
     if 'error_code' not in case:
      assert case['result_total']==expected[label],'Unexpected synthetic recall count'
      samples=[sample for reader in readers for sample in reader['cases'][label]['samples_ms']]
      case['concurrent_samples']={'count':len(samples),'median_ms':statistics.median(samples),
          'sample_p95_ms':sorted(samples)[math.ceil(.95*len(samples))-1],'max_ms':max(samples)}
    parsed['readers']=readers[1:]  # First reader is represented by cases above.
    return parsed
   finally:
    for process in processes:
     if process.poll() is None:process.kill()
     process.wait()
     for stream in (process.stdin,process.stdout,process.stderr):stream.close()
  before=run(old);after=run(ROOT)
  comparable=[];recovered=[]
  for name,case in before['cases'].items():
   current=after['cases'][name]
   if 'error_code' in case:
    if 'error_code' in current:assert case['error_code']==current['error_code']
    else:recovered.append(name)
   else:
    assert case['result_digest']==current['result_digest'];comparable.append(name)
  report={'benchmark_script_sha256':benchmark_sha,'runner_sha256':hashlib.sha256(RUNNER.encode()).hexdigest(),'synthetic_only':True,'rows':args.rows,'entities':args.entities,'structured_assertions':bool(args.entities),'requested_cases':cases,'facts_per_source':args.facts_per_source,'repeats':args.repeats,'reader_processes':args.readers,'candidate_index_requested':args.candidate_index,'baseline_index_requested':args.baseline_index,'candidate_index_build':index_build,'schema':schema,'baseline_mode':'current-source' if same_source else 'git-commit','same_source_sha256':source_hashes,'baseline_commit':baseline,'current_base_commit':None if same_source else subprocess.check_output(['git','rev-parse','HEAD'],cwd=ROOT,text=True).strip(),'working_tree_modified':None if same_source else bool(subprocess.check_output(['git','status','--porcelain'],cwd=ROOT,text=True).strip()),'all_cases_succeeded':all('error_code' not in case for result in (before,after) for case in result['cases'].values()),'comparable_result_digests_equal':True,'compared_cases':comparable,'recovered_baseline_errors':recovered,'before':before,'after':after,'real_model_called':False,'production_changed':False,'limitations':['warm local samples only','sample p95 only; not production p95', 'separate process connections; no HTTP or model workload','not a full target capacity acceptance']}
 output.parent.mkdir(parents=True,exist_ok=True)
 with output.open('x') as f:f.write(json.dumps(report,indent=2)+'\n')
 print(json.dumps({'output':str(output),'compared_cases':comparable,'recovered_baseline_errors':recovered,'before':before['cases'],'after':after['cases']},indent=2))

if __name__=='__main__':main()
