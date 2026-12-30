import test from 'node:test';
import assert from 'node:assert/strict';
import {renderRecallObservations} from '../seraph_platform/web_assets/recall-observations-ui.mjs';
class Node {
 constructor(tag,text=''){this.tag=tag;this.textContent=text;this.children=[];this.attributes={};}
 append(...children){this.children.push(...children);}
 replaceChildren(...children){this.children=[...children];}
 setAttribute(key,value){this.attributes[key]=value;}
}
const walk=n=>[n,...n.children.flatMap(walk)],text=n=>walk(n).map(n=>n.textContent).join(' ');
const ratio=(n,d)=>({numerator:n,denominator:d,value:d?n/d:null});
const stats=n=>({queries:n,nonempty_rate:ratio(n,n),zero_result_rate:ratio(0,n),useful_feedback_rate:ratio(0,0),feedback_coverage:ratio(0,n)});
const row=(id,can_feedback=false)=>({run_id:id,origin:'tool',layer:'L2',k:5,as_of:1000,instance_id:null,nonempty:true,useful:null,can_feedback});
function render(items,request=async()=>({feedback_recorded:true})){
 let active=true;const host=new Node('main'),e=(tag,text)=>new Node(tag,text);
 renderRecallObservations({data:{as_of:1000,online:stats(items.length),online_trend_utc:[],evaluations:[],online_items:items},element:e,
  card:(title,description)=>{const n=e('article');n.append(e('h2',title),e('p',description));host.append(n);return n;},
  button:(title,click)=>Object.assign(e('button',title),{click}),active:()=>active,request,scopeId:'scope',instanceId:null});
 return {host,buttons:title=>walk(host).filter(n=>n.tag==='button'&&n.textContent===title),close(){active=false;}};
}
test('query history pages metadata only and offers votes only for writable own records',async()=>{
 const items=Array.from({length:23},(_,i)=>row(`run-${i}`,i===0));
 items[1].useful=false;const f=render(items);
 assert.match(text(f.host),/已记录查询明细（23 条）/);
 assert.match(text(f.host),/工具流量/);assert.match(text(f.host),/未归属实例/);
 assert.match(text(f.host),/run-0/);assert.doesNotMatch(text(f.host),/run-22/);
 assert.equal(f.buttons('本条查询有用').length,1);
 assert.equal(f.buttons('本条查询无用').length,1);
 await f.buttons('继续显示查询')[0].click();assert.match(text(f.host),/run-22/);
 assert.equal(f.buttons('继续显示查询').length,0);
});
test('historical tool feedback retries one operation, suppresses concurrent votes and stays terminal after success',async()=>{
 const calls=[];let reject;let first=true;
 const f=render([row('owned',true)],async(path,args)=>{calls.push({path,args});
  if(first){first=false;return new Promise((_,fail)=>reject=fail);}return {feedback_recorded:true};});
 const yes=f.buttons('本条查询有用')[0],no=f.buttons('本条查询无用')[0];
 const pending=yes.click();await no.click();assert.equal(calls.length,1);
 reject(Error('network'));await pending;assert.match(text(f.host),/反馈未完成/);
 await yes.click();assert.equal(calls.length,2);
 assert.equal(calls[0].path,'/api/observability/feedback');assert.equal(calls[0].args.run_id,'owned');
 assert.equal(calls[0].args.operation_id,calls[1].args.operation_id);
 assert.match(text(f.host),/已记录查询反馈/);
 await yes.click();await no.click();assert.equal(calls.length,2);
});
test('departed query history cannot send feedback or render a late response',async()=>{
 let finish;const calls=[];const f=render([row('owned',true)],(path,args)=>{calls.push({path,args});return new Promise(resolve=>finish=resolve);});
 const yes=f.buttons('本条查询有用')[0];const pending=yes.click();f.close();finish({feedback_recorded:true});await pending;
 assert.doesNotMatch(text(f.host),/已记录查询反馈/);await yes.click();assert.equal(calls.length,1);
});
