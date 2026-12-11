#!/usr/bin/env python3
"""Local synthetic native coalescence/compensation probe, not production capacity.

No raw SQL descendants: each generation uses preparation, a synthetic transport,
a native independent review and candidate creation. No upstream or real data.
"""
import argparse,json,sys,tempfile,time,tracemalloc,statistics,math,cProfile
from pathlib import Path
ROOT=Path(__file__).resolve().parents[1]
sys.dont_write_bytecode=True
sys.path[:0]=[str(ROOT),str(ROOT/'tests')]
from seraph_platform.core import encode,digest
from seraph_platform.source_review_history import SourceReviewHistory
from test_source_compensation_execution import ExecutionTests

def sample(db,action,repeats):
 times=[];queries=[];values=[];counter=[0]
 def trace(_):counter[0]+=1
 db.set_trace_callback(trace);tracemalloc.start()
 try:
  for _ in range(repeats):
   before=counter[0];started=time.perf_counter();values.append(action());times.append((time.perf_counter()-started)*1000);queries.append(counter[0]-before)
  _,peak=tracemalloc.get_traced_memory()
 finally:tracemalloc.stop();db.set_trace_callback(None)
 ordered=sorted(times)
 return values,dict(samples=repeats,median_ms=statistics.median(times),max_ms=max(times),p95_ms=ordered[max(0,math.ceil(.95*len(ordered))-1)],sql_statements=queries,python_peak_bytes=peak)

def run(generations,repeats,background,profile_preview=None):
 artifacts=ROOT/'artifacts/retrieval-capacity';artifacts.mkdir(parents=True,exist_ok=True)
 with tempfile.TemporaryDirectory(dir=artifacts,prefix='compensation-capacity-') as temporary:
  old_temp=tempfile.tempdir;tempfile.tempdir=temporary;f=ExecutionTests()
  try:
   started=time.perf_counter();f.setUp()
   for i in range(generations):f.native_descendant(label='capacity-descendant-'+str(i))
   staging_seconds=time.perf_counter()-started
   if background:
    with f.store.transaction():
     for _ in range(background):f.store._event(f.scope,'synthetic.capacity','unrelated',1,'synthetic.capacity.unrelated','synthetic-capacity-background')
   before=f.store.db.total_changes
   profiler=cProfile.Profile() if profile_preview is not None else None
   if profiler is not None:profiler.enable()
   try:plans,preview=sample(f.store.db,lambda:f.api.preview(f.admin,f.scope,source_review_job_id=f.job),repeats)
   finally:
    if profiler is not None:
     profiler.disable()
     # Open exclusively: failed/interrupted runs must never overwrite evidence.
     import marshal
     profiler.create_stats()
     with profile_preview.open('xb') as target:marshal.dump(profiler.stats,target)
   assert f.store.db.total_changes==before;assert len({p['preview_digest'] for p in plans})==1;p=plans[0];assert p['executable'] and p['impact']['derived_contributions']==generations and len(p['targets'])==generations+1
   history=SourceReviewHistory(f.store);after=0;through=None;pages=0;scanned=0;ids=[];history_start=time.perf_counter();history_changes=f.store.db.total_changes
   while True:
    page=history.list(f.agent,f.scope,extension_id=p['extension_id'],after_sequence=after,through_sequence=through,limit=100);pages+=1;scanned+=page['scanned'];ids.extend(r['job_id'] for r in page['items']);through=page['through_sequence']
    if not page['has_more']:break
    assert page['next_after']>after;after=page['next_after'];assert pages<=100000
   history_ms=(time.perf_counter()-history_start)*1000;assert ids==[f.job] and f.store.db.total_changes==history_changes
   physical=f.store.db.execute('SELECT count(*) FROM assertion_evidence').fetchone()[0];bodies=f.store.db.execute('SELECT count(*) FROM assertion_revisions').fetchone()[0]
   receipts,execution=sample(f.store.db,lambda:f.api.apply(f.admin,f.scope,source_review_job_id=f.job,expected_digest=p['preview_digest'],reason='Synthetic native compensation capacity probe',operation_id='capacity-source-compensation',confirm_compensate=True),1);r=receipts[0];assert len(r['holds'])==generations+1
   for edge in p['impact']['edges']:
    refs=f.store.get_assertion(f.agent,f.scope,edge['assertion_id'],edge['assertion_revision'])['evidence'];present=any((e['source_id'],e['source_revision'])==(edge['source_id'],edge['source_revision']) for e in refs);assert present==edge['edge_active_after']
   assert f.store.db.execute('SELECT count(*) FROM assertion_evidence').fetchone()[0]==physical and f.store.db.execute('SELECT count(*) FROM assertion_revisions').fetchone()[0]==bodies
   changes=f.store.db.total_changes;saved,get=sample(f.store.db,lambda:f.api.get(f.agent,f.scope,source_review_job_id=f.job),repeats);assert f.store.db.total_changes==changes and all(x['receipt']==r and x['current_state_checked'] is False for x in saved)
   assert not f.store.db.execute('PRAGMA foreign_key_check').fetchall()
   return dict(schema='seraph.synthetic-compensation-capacity/1',generations=generations,background_events=background,staging_seconds=staging_seconds,affected_versions=len(p['targets']),preview_bytes=len(encode(p).encode()),receipt_bytes=len(encode(r).encode()),preview=preview,execution=execution,receipt_read=get,history=dict(pages=pages,events_read=scanned,scan_kind='matching_source_requests' if int(f.store.SCHEMA_VERSION)>=93 else 'scope_events',matching_tasks=len(ids),elapsed_ms=history_ms),verification=dict(native_generations=True,exact_active_evidence_matches_counterfactual=True,physical_evidence_and_bodies_retained=True,read_only_preview_and_history_and_get=True,foreign_keys_valid=True),source_digest=digest({name:(ROOT/name).read_text() for name in ['seraph_platform/source_compensation_execution.py','seraph_platform/source_review_history.py','scripts/benchmark_source_compensation.py','tests/test_source_compensation_execution.py']}),limits=['Synthetic local warm single-writer samples, not production SLO or total platform capacity','Python traced allocation peak excludes SQLite/native allocator peaks; timings include tracing overhead','Only one native root family and fixed two-member component; no network model calls or real data'])
  finally:
   try:f.doCleanups()
   finally:tempfile.tempdir=old_temp

if __name__=='__main__':
 parser=argparse.ArgumentParser();parser.add_argument('--generations',type=int,default=4);parser.add_argument('--repeats',type=int,default=3);parser.add_argument('--background-events',type=int,default=0);parser.add_argument('--output',type=Path,required=True);parser.add_argument('--profile-preview',type=Path,help='Optional new pstats file inside artifacts; profiles preview only, excluding fixture construction.');a=parser.parse_args()
 if not 0<=a.generations<=64 or not 1<=a.repeats<=10 or not 0<=a.background_events<=100000:parser.error('Use generations 0..64, repeats 1..10 and background events 0..100000.')
 out=a.output.resolve()
 if not out.is_relative_to(ROOT/'artifacts') or out.exists():parser.error('Use a new output file inside this project artifacts directory.')
 profile=a.profile_preview.resolve() if a.profile_preview is not None else None
 if profile is not None and (not profile.is_relative_to(ROOT/'artifacts') or profile.exists() or profile==out):parser.error('Use a distinct new profile file inside this project artifacts directory.')
 result=run(a.generations,a.repeats,a.background_events,profile)
 result['preview_cprofile_enabled']=profile is not None
 with out.open('x') as target:json.dump(result,target,ensure_ascii=False,indent=2);target.write('\n')
 print(json.dumps({k:result[k] for k in ['generations','affected_versions','preview_bytes','receipt_bytes','preview','execution','receipt_read','history']},ensure_ascii=False))
