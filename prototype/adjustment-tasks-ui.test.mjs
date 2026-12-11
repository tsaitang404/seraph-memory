import test from 'node:test';
import assert from 'node:assert/strict';
import {renderAdjustmentTasks} from '../seraph_platform/web_assets/adjustment-tasks-ui.mjs';
class Node{constructor(tag,text){this.tag=tag;this.textContent=text??'';this.children=[];this.attrs={};this.events={};}append(...n){this.children.push(...n);}replaceChildren(...n){this.children=[...n];}setAttribute(k,v){this.attrs[k]=v;}addEventListener(k,f){this.events[k]=f;}}
const walk=n=>[n,...n.children.flatMap(walk)];
const meta=(id='001',state='succeeded')=>({id,scope_id:'scope',kind:'knowledge.adjust-plan',state,attempts:1,max_attempts:3,stored_result_present:state==='succeeded'});
const list=(items=[meta()],has_more=false)=>({schema:'seraph.adjustment-task-list/1',items,has_more,next_after:has_more?items.at(-1).id:null,ordering:'id_ascending',current_inputs_checked:false,read_only:true,automatic_write_authorized:false});
const target={kind:'entity',id:'entity-one',revision:1};
function packet(id='001'){return {schema:'seraph.adjustment-task-detail/1',task:meta(id),current_inputs:{state:'current',reason:null},plan_state:'available',detail_reason:null,targets:[target],evidence:[],plan_digest:'a'.repeat(64),read_only:true,proposal_only:true,automatic_write_authorized:false,plan:{schema:'seraph.adjustment-plan/2',scope_id:'scope',proposal_only:true,knowledge_changed:false,model_called:true,commit_time_recheck_required:true,proposal:{schema:'seraph.adjustment-proposal/1',proposal_only:true,knowledge_changed:false,model_confidence_is_authority:false,changes:[{target,reason:'Synthetic proposal',patch:{description:'Proposed text'},automatic_write_authorized:false}]}}};}
function fixture(overrides={},options={}){
 let active=true;const body=new Node('section'),calls=[];
 const call=async(name,args)=>{calls.push({name,args});return overrides[name]?overrides[name](args):name==='adjustment_task_list'?list():packet(args.job_id);};
 const config={body,call,element:(...a)=>new Node(...a),button:(label,fn)=>{const n=new Node('button',label);n.click=fn;return n;},scopeId:'scope',active:()=>active,...options};
 return {body,calls,render:()=>renderAdjustmentTasks(config),clear(){active=false;},find:s=>walk(body).find(n=>n.textContent===s),select:()=>walk(body).find(n=>n.tag==='select'),text:()=>walk(body).map(n=>n.textContent).join('\n')};
}
test('list and detail are read-only and proposals never render as applied knowledge',async()=>{
 const f=fixture();await f.render();await f.find('查看提案任务 001').click();assert.match(f.text(),/规划已完成/);assert.match(f.text(),/当前输入仍有效/);assert.match(f.text(),/Proposed text/);assert.match(f.text(),/尚不代表执行/);
 assert.deepEqual(f.calls.map(c=>c.name),['adjustment_task_list','adjustment_task_get']);
});
test('metadata paging uses the returned cursor and preserves stable target filter',async()=>{
 const page=Array.from({length:25},(_,i)=>meta(String(i).padStart(3,'0')));
 const f=fixture({adjustment_task_list:a=>a.after?list([meta('025')]):list(page,true)},{targetKind:'entity',targetId:'entity-one'});await f.render();await f.find('加载下一页提案任务').click();
 assert.equal(f.calls[1].args.after,'024');assert.equal(f.calls[1].args.target_kind,'entity');assert.equal(f.calls[1].args.target_id,'entity-one');assert.match(f.text(),/025/);
});
test('wrong scope, bad cursor and inconsistent state are rejected without rows',async()=>{
 for(const data of [list([{...meta(),scope_id:'other'}]),{...list(),has_more:true,next_after:'wrong'},list([meta('002'),meta('001')])]){
  const f=fixture({adjustment_task_list:()=>data});await f.render();assert.match(f.text(),/读取失败或分页引用不匹配/);assert.equal(f.find('查看提案任务 001'),undefined);
 }
});
test('stale input status retains a readable historical proposal without authority',async()=>{
 const f=fixture({adjustment_task_get:()=>({...packet(),current_inputs:{state:'stale',reason:'INPUTS_CHANGED'}})});await f.render();await f.find('查看提案任务 001').click();assert.match(f.text(),/输入已变化/);assert.match(f.text(),/Proposed text/);assert.equal(f.calls.length,2);
});
test('source-protected and unsupported results do not expose a retained patch',async()=>{
 for(const plan_state of ['suppressed','unsupported','unavailable']){
  const f=fixture({adjustment_task_get:()=>({...packet(),plan_state,detail_reason:plan_state==='suppressed'?'SOURCE_STOPPED':plan_state==='unsupported'?'FORMAT_UNSUPPORTED':'PLAN_INTEGRITY',plan:null,plan_digest:null})});await f.render();await f.find('查看提案任务 001').click();assert.doesNotMatch(f.text(),/Proposed text/);assert.equal(f.calls.length,2);
 }
});
test('wrong task identity or proposal write authority hides all plan content',async()=>{
 for(const data of [packet('other'),{...packet(),automatic_write_authorized:true},{...packet(),plan_state:'suppressed'}]){
  const f=fixture({adjustment_task_get:()=>data});await f.render();await f.find('查看提案任务 001').click();assert.match(f.text(),/身份不匹配/);assert.doesNotMatch(f.text(),/Proposed text/);
 }
});
test('a newer detail selection suppresses a late previous reply',async()=>{
 let resolve;const f=fixture({adjustment_task_list:()=>list([meta('001'),meta('002')]),adjustment_task_get:a=>a.job_id==='001'?new Promise(r=>resolve=r):packet('002')});
 await f.render();const old=f.find('查看提案任务 001').click();await f.find('查看提案任务 002').click();resolve({...packet(),plan:{...packet().plan,proposal:{...packet().plan.proposal,changes:[{...packet().plan.proposal.changes[0],reason:'Late private proposal'}]}}});await old;assert.doesNotMatch(f.text(),/Late private/);assert.match(f.text(),/提案任务 002/);
});
test('leaving the page suppresses late list results and prevents further reads',async()=>{
 let resolve;const f=fixture({adjustment_task_list:()=>new Promise(r=>resolve=r)});const pending=f.render();f.clear();resolve(list());await pending;assert.equal(f.find('查看提案任务 001'),undefined);const before=f.calls.length;await f.find('刷新提案任务').click();assert.equal(f.calls.length,before);
});
test('changing state resets the old cursor and does not retain old proposal text',async()=>{
 const f=fixture({adjustment_task_list:a=>a.state?list([meta('002','failed')]):list()});await f.render();await f.find('查看提案任务 001').click();f.select().value='failed';await f.select().events.change();assert.doesNotMatch(f.text(),/Proposed text/);assert.equal(f.calls.at(-1).args.state,'failed');assert.equal(f.calls.at(-1).args.after,undefined);assert.match(f.text(),/规划失败/);
});

test('global scan entry is lazy and hidden from exact target views',async()=>{
 const f=fixture({adjustment_scan_list:()=>({schema:'seraph.adjustment-scan-list/1',scope_id:'scope',phase:'planning',items:[],has_more:false,next_after:null,ordering:'id_ascending',current_inputs_checked:false,report_verified:false,complete_graph_proven:false,read_only:true,automatic_write_authorized:false})});
 await f.render();assert.equal(f.calls.length,1);await f.find('查看扫描与追补').click();assert.equal(f.calls.at(-1).name,'adjustment_scan_list');assert.match(f.text(),/本页没有匹配任务/);await f.find('收起扫描与追补').click();assert.doesNotMatch(f.text(),/本页没有匹配任务/);
 const scoped=fixture({}, {targetKind:'entity',targetId:'entity-one'});await scoped.render();assert.equal(scoped.find('查看扫描与追补'),undefined);
});
