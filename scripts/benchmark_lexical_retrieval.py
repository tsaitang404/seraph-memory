#!/usr/bin/env python3
"""Local synthetic lexical baseline comparison; no user DB, providers or installation.

Each version reads the same temporary database in its own isolated interpreter.
Output records counts/digests only, never SQL text or credentials. Warm local
samples are not production p95, concurrency or a proof of target capacity.
"""
import argparse,json,os,subprocess,sys,tempfile
from pathlib import Path

ROOT=Path(__file__).resolve().parents[1]
RUNNER=r'''import hashlib,json,statistics,sys,time
from pathlib import Path
site=Path(sys.argv[1]).resolve();sys.path.insert(0,str(site))
from seraph_platform import PlatformStore,Session,PlatformError
from seraph_platform.retrieval import Retrieval
import seraph_platform.retrieval as module
assert Path(module.__file__).resolve().is_relative_to(site)
s=PlatformStore(sys.argv[2],clock=lambda:1800000000);principal=Session(sys.argv[3]);scope=sys.argv[4];repeat=int(sys.argv[5])
report={}
try:
 api=Retrieval(s)
 for label,query,layer in [('L2_selective','needle-unique','L2'),('L2_broad','synthetic','L2'),('L3_selective','needle-unique','L3')]:
  def read():return api.search(principal,scope,query=query,layer=layer,limit=10)
  before=s.db.total_changes
  try:read()
  except PlatformError as error:
   assert s.db.total_changes==before
   report[label]={'error_code':error.code,'database_writes':0};continue
  times=[]
  for _ in range(repeat):
   begin=time.perf_counter_ns();result=read();times.append((time.perf_counter_ns()-begin)/1e6)
  counts={'statements':0,'evidence_queries':0}
  def trace(sql):
   counts['statements']+=1
   if 'FROM assertion_evidence v JOIN sources s' in sql:counts['evidence_queries']+=1
  s.db.set_trace_callback(trace)
  try:counted=read()
  finally:s.db.set_trace_callback(None)
  assert counted==result and s.db.total_changes==before
  report[label]={'samples_ms':times,'median_ms':statistics.median(times),'min_ms':min(times),'max_ms':max(times),'sql':counts,'result_total':result['total'],'result_digest':hashlib.sha256(json.dumps(result,sort_keys=True).encode()).hexdigest(),'database_writes':0}
 print(json.dumps({'schema':s.SCHEMA_VERSION,'retrieval_module_sha256':hashlib.sha256(Path(module.__file__).read_bytes()).hexdigest(),'cases':report}))
finally:s.close()
'''

def main():
 parser=argparse.ArgumentParser(description=__doc__);parser.add_argument('--baseline',required=True);parser.add_argument('--rows',type=int,default=1000);parser.add_argument('--repeats',type=int,default=5);parser.add_argument('--output',type=Path,required=True);parser.add_argument('--facts-per-source',type=int,default=1);args=parser.parse_args()
 if not 1<=args.facts_per_source<=1000:parser.error('Use 1..1000 facts per source.')
 if not 10<=args.rows<=100000 or not 1<=args.repeats<=30:parser.error('Use 10..100000 rows and 1..30 repeats.')
 output=args.output.resolve()
 if not output.is_relative_to(ROOT/'artifacts/retrieval-capacity') or output.exists():parser.error('Use a new output inside artifacts/retrieval-capacity.')
 baseline=subprocess.check_output(['git','rev-parse',args.baseline],cwd=ROOT,text=True).strip()
 scratch=ROOT/'artifacts/packaging/tmp'
 with tempfile.TemporaryDirectory(dir=scratch) as folder:
  work=Path(folder);old=work/'baseline';old.mkdir();data=subprocess.check_output(['git','archive',baseline,'seraph_platform'],cwd=ROOT)
  subprocess.run(['bsdtar','-xf','-','-C',str(old)],input=data,check=True)
  sys.path.insert(0,str(ROOT))
  from seraph_platform import PlatformStore,Session
  db=work/'synthetic.db';s=PlatformStore(db,clock=lambda:1800000000)
  try:
   owner=Session(s.bootstrap('Synthetic retrieval benchmark','Owner')['principal_id']);scope=s.create_scope(owner,'Synthetic only')
   for batch in range(0,args.rows,1000):
    with s.transaction():
     for number in range(batch,min(args.rows,batch+1000)):
      content=f'synthetic memory item {number} '+('needle-unique' if number==args.rows//2 else 'ordinary')
      if number % args.facts_per_source == 0:
       source=s.record_source(owner,scope,system='benchmark.synthetic',external_id=str(number),content='Synthetic source group '+str(number),operation_id='source-'+str(number))
      claim=s.create_assertion(owner,scope,body={'text':content},source_id=source['source_id'],source_revision=1,operation_id='fact-'+str(number))
      s.accept(owner,scope,claim['assertion_id'],assertion_revision=1,expected_assertion_revision=1,expected_acceptance_revision=0,reason='Synthetic benchmark acceptance',operation_id='accept-'+str(number))
   schema=s.SCHEMA_VERSION
  finally:s.close()
  def run(site):
   result=subprocess.check_output([sys.executable,'-I','-B','-c',RUNNER,str(site),str(db),owner.principal_id,scope,str(args.repeats)],cwd=work,env={**os.environ,'PYTHONDONTWRITEBYTECODE':'1','TMPDIR':str(work)},text=True)
   parsed=json.loads(result);assert parsed['schema']==schema;return parsed
  before=run(old);after=run(ROOT)
  comparable=[];recovered=[]
  for name,case in before['cases'].items():
   current=after['cases'][name]
   if 'error_code' in case:
    if 'error_code' in current:assert case['error_code']==current['error_code']
    else:recovered.append(name)
   else:
    assert case['result_digest']==current['result_digest'];comparable.append(name)
  report={'synthetic_only':True,'rows':args.rows,'facts_per_source':args.facts_per_source,'repeats':args.repeats,'schema':schema,'baseline_commit':baseline,'current_base_commit':subprocess.check_output(['git','rev-parse','HEAD'],cwd=ROOT,text=True).strip(),'working_tree_modified':bool(subprocess.check_output(['git','status','--porcelain'],cwd=ROOT,text=True).strip()),'comparable_result_digests_equal':True,'compared_cases':comparable,'recovered_baseline_errors':recovered,'before':before,'after':after,'real_model_called':False,'production_changed':False,'limitations':['warm local samples only','no p95 or concurrency claim','not a full target capacity acceptance']}
 output.parent.mkdir(parents=True,exist_ok=True)
 with output.open('x') as f:f.write(json.dumps(report,indent=2)+'\n')
 print(json.dumps({'output':str(output),'compared_cases':comparable,'recovered_baseline_errors':recovered,'before':before['cases'],'after':after['cases']},indent=2))

if __name__=='__main__':main()
