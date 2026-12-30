import test from 'node:test';
import assert from 'node:assert/strict';
import {renderRecallObservations} from '../seraph_platform/web_assets/recall-observations-ui.mjs';
class Node{
 constructor(tag,text){this.tag=tag;this.textContent=text??'';this.children=[];this.attributes={};this.value='';}
 append(...children){this.children.push(...children);}
 replaceChildren(...children){this.children=[...children];}
 setAttribute(key,value){this.attributes[key]=value;}
}
const e=(tag,text)=>new Node(tag,text),walk=n=>[n,...n.children.flatMap(walk)],text=n=>walk(n).map(n=>n.textContent).join(' ');
const ratio=(n,d)=>({numerator:n,denominator:d,value:d?n/d:null});
const stats=()=>({queries:0,nonempty_rate:ratio(0,0),zero_result_rate:ratio(0,0),useful_feedback_rate:ratio(0,0),feedback_coverage:ratio(0,0)});
const data=()=>({as_of:1000,online:stats(),online_trend_utc:[],previous_online:null,evaluations:[]});
function render(value=data(),request=async()=>({run_id:'run',sample_count:1})){
 let active=true;const host=e('main');
 renderRecallObservations({data:value,element:e,card:(title,description)=>{const c=e('article');c.append(e('h2',title),e('p',description));host.append(c);return c;},
  button:(title,click)=>Object.assign(e('button',title),{click}),active:()=>active,request,scopeId:'scope-A',instanceId:'instance-A'});
 return {host,field:label=>walk(host).find(n=>n.attributes['aria-label']===label),
  click:title=>walk(host).find(n=>n.tag==='button'&&n.textContent===title).click(),close(){active=false;}};
}
test('empty metrics stay unavailable and explicitly unmeasured',()=>{
 const f=render();assert.match(text(f.host),/未评测/);assert.match(text(f.host),/暂无数据/);
 assert.match(text(f.host),/主机明确开启采集的 MCP\/API 首屏查询（词法、语义、混合）/);assert.doesNotMatch(text(f.host),/100.0%/);
 assert.match(text(f.host),/下一 UTC 日自动恢复/);assert.match(text(f.host),/不自动清理/);
 assert.match(text(f.host),/独立私有密钥计算的校验值/);
});
test('over budget is unavailable, not a fabricated zero',()=>{
 const f=render({unavailable:'too_many_observations'});assert.match(text(f.host),/缩短时间范围/);assert.match(text(f.host),/不代表没有查询/);
});
test('each dataset retains K, sample size, per-query denominator and missing IDs',()=>{
 const value=data();value.evaluations=[{dataset_version:'set-v2',layer:'L2',k:5,as_of:1000,sample_count:2,omitted_empty_expected:1,macro_recall:.75,
  items:[{ordinal:0,...ratio(1,2),missing_ids:['missing-id']},{ordinal:1,...ratio(1,1),missing_ids:[]}]}];
 const f=render(value);assert.match(text(f.host),/Recall@5：75.0%/);assert.match(text(f.host),/有效标注样本 2/);assert.match(text(f.host),/50.0%（1\/2）.*missing-id/);
});
test('a lost response retries the same operation and successful recording clears transient query',async()=>{
 const calls=[];let fail=true;const f=render(data(),async(path,args)=>{calls.push({path,args});if(fail){fail=false;throw Error('network');}return {run_id:'saved',sample_count:1};});
 f.field('查询或标注 JSON').value='transient-query';await f.click('执行并记录');
 assert.equal(f.field('查询或标注 JSON').value,'transient-query');await f.click('执行并记录');
 assert.equal(calls[0].args.operation_id,calls[1].args.operation_id);assert.equal(calls[0].args.scope_id,'scope-A');assert.equal(calls[0].args.instance_id,'instance-A');
 assert.equal(f.field('查询或标注 JSON').value,'');await f.click('本次查询有用');
 assert.equal(calls[2].path,'/api/observability/feedback');assert.equal(calls[2].args.run_id,'saved');assert.equal(calls[2].args.useful,true);
});
test('in-flight submits stay single and do not erase a newer transient input',async()=>{
 let finish;const calls=[];const f=render(data(),(path,args)=>{calls.push({path,args});return new Promise(resolve=>finish=resolve);});
 f.field('查询或标注 JSON').value='first';const pending=f.click('执行并记录');
 assert.equal(f.field('查询或标注 JSON').disabled,true);await f.click('执行并记录');assert.equal(calls.length,1);
 f.field('查询或标注 JSON').value='newer programmatic input';finish({run_id:'saved',sample_count:1});await pending;
 assert.equal(f.field('查询或标注 JSON').value,'newer programmatic input');assert.equal(f.field('查询或标注 JSON').disabled,false);
});
test('feedback failure is shown, retry is idempotent and concurrent votes are suppressed',async()=>{
 let rejectVote;const calls=[];let first=true;
 const f=render(data(),async(path,args)=>{calls.push({path,args});if(path.endsWith('/record'))return {run_id:'saved',sample_count:1};
  if(first){first=false;return new Promise((_,reject)=>rejectVote=reject);}return {feedback_recorded:true};});
 f.field('查询或标注 JSON').value='query';await f.click('执行并记录');
 const pending=f.click('本次查询有用');await f.click('本次查询无用');assert.equal(calls.length,2);
 rejectVote(Error('network'));await pending;assert.match(text(f.host),/反馈未完成：network/);
 await f.click('本次查询有用');assert.equal(calls[1].args.operation_id,calls[2].args.operation_id);assert.match(text(f.host),/已记录查询反馈/);
});
test('stale feedback errors cannot update the departed view',async()=>{
 let rejectVote;const f=render(data(),async path=>path.endsWith('/record')?{run_id:'saved',sample_count:1}:new Promise((_,reject)=>rejectVote=reject));
 f.field('查询或标注 JSON').value='query';await f.click('执行并记录');const pending=f.click('本次查询有用');f.close();rejectVote(Error('stale'));await pending;
 assert.doesNotMatch(text(f.host),/反馈未完成|已记录查询反馈/);
});
test('stale views cannot send or display recording and feedback',async()=>{
 let done;const calls=[];const f=render(data(),(path,args)=>{calls.push({path,args});return new Promise(resolve=>done=resolve);});
 f.field('查询或标注 JSON').value='old query';const pending=f.click('执行并记录');f.close();done({run_id:'old',sample_count:1});await pending;
 assert.equal(f.field('查询或标注 JSON').value,'old query');assert.doesNotMatch(text(f.host),/已记录 1 条/);
 await f.click('执行并记录');assert.equal(calls.length,1);
});
test('over-budget previous period leaves current metrics visible',()=>{
 const value=data();value.online.queries=1;value.previous_unavailable='too_many_observations';
 const f=render(value);assert.match(text(f.host),/已记录查询 1 次/);
 assert.match(text(f.host),/暂无上期对比/);assert.doesNotMatch(text(f.host),/查询次数差/);
});
