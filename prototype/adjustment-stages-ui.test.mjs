import test from 'node:test';
import assert from 'node:assert/strict';
import {renderAdjustmentStages} from '../seraph_platform/web_assets/adjustment-stages-ui.mjs';
class Node{constructor(tag,text){this.tag=tag;this.textContent=text??'';this.children=[];}append(...n){this.children.push(...n);}replaceChildren(...n){this.children=[...n];}}
const walk=n=>[n,...n.children.flatMap(walk)];
const meta=(id,phase)=>({id,scope_id:'scope',kind:phase==='assessment'?'knowledge.adjust-assess':'knowledge.adjust-execute',state:'succeeded',attempts:1,max_attempts:3,stored_result_present:true});
function page(kind='plan',id='plan',items=[meta('assess','assessment')],more=false){return {schema:'seraph.adjustment-children/1',scope_id:'scope',parent_kind:kind,parent_job_id:id,child_phase:kind==='plan'?'assessment':'execution',items,has_more:more,next_after:more?items.at(-1).id:null,ordering:'id_ascending',relation:'stored_parent_reference',relation_verified:false,current_inputs_checked:false,complete_graph_proven:false,coverage:'bounded_valid_json_text_references',excluded_payloads:'oversized_invalid_or_nontext_references',read_only:true,automatic_write_authorized:false};}
const assessment=(id='assess')=>({schema:'seraph.adjustment-assessment-detail/1',task:meta(id,'assessment'),parent_plan_job_id:'plan',input_status:'current',result_state:'available',reason:null,observations:[{change_index:0,verdict:'supported',meaning:'equivalent',evidence_count:1}],read_only:true,model_called:false,knowledge_changed:false,automatic_write_authorized:false});
const execution=()=>({schema:'seraph.adjustment-execution-detail/1',task:meta('execute','execution'),parent_assessment_job_id:'assess',parent_plan_job_id:'plan',parent_assessment_state:'available',input_status:'stale',result_state:'available',reason:null,dispositions:[{change_index:0,target:{kind:'entity',id:'entity',revision:2},action:'applied',reason:null,written_revision:3,tags_added_count:0,aliases_added_count:0}],recorded_effects:{knowledge_changed:true,labels_changed:false,aliases_changed:false},read_only:true,model_called:false,knowledge_changed:false,automatic_write_authorized:false});
function fixture(overrides={},options={}){
 const body=new Node('section'),calls=[];let active=true;
 const call=async(name,args)=>{calls.push({name,args});if(overrides[name])return overrides[name](args);if(name==='adjustment_children_list')return args.parent_kind==='plan'?page():page('assessment','assess',[meta('execute','execution')]);return name==='adjustment_assessment_get'?assessment(args.job_id):execution();};
 const config={body,call,element:(...a)=>new Node(...a),button:(label,fn)=>{const n=new Node('button',label);n.click=fn;return n;},scopeId:'scope',parentKind:'plan',parentJobId:'plan',rootPlanId:'plan',active:()=>active,...options};
 return {calls,body,render:()=>renderAdjustmentStages(config),clear(){active=false;},find:t=>walk(body).find(n=>n.textContent===t),text:()=>walk(body).map(n=>n.textContent).join('\n')};
}
async function toExecution(f){await f.render();await f.find('读取复核结果 assess').click();await f.find('查找执行任务').click();await f.find('读取执行回执 execute').click();}
test('per-hop planning assessment execution inspection only calls four read tools',async()=>{
 const f=fixture();await toExecution(f);assert.match(f.text(),/原意等价/);assert.match(f.text(),/知识曾修改/);assert.match(f.text(),/写入第 3 版/);assert.match(f.text(),/原输入已变化/);assert.match(f.text(),/不代表当前正文/);
 assert.deepEqual(f.calls.map(c=>c.name),['adjustment_children_list','adjustment_assessment_get','adjustment_children_list','adjustment_execution_get']);assert.match(f.text(),/不是完整处理链/);
});
test('stored reference listing does not automatically fetch or verify a child',async()=>{
 const f=fixture();await f.render();assert.equal(f.calls.length,1);assert.match(f.text(),/尚未核对父关联与结果/);assert.doesNotMatch(f.text(),/这一段父关联已核对/);
});
test('wrong scope parent cursor or asserted verified list is rejected',async()=>{
 for(const change of [{scope_id:'other'},{parent_job_id:'other'},{relation_verified:true},{complete_graph_proven:true},{has_more:true,next_after:'wrong'}]){
  const f=fixture({adjustment_children_list:()=>({...page(),...change})});await f.render();assert.match(f.text(),/读取失败或父引用不匹配/);assert.equal(f.find('读取复核结果 assess'),undefined);
 }
});
test('a mismatched native parent never attaches observations to a stored reference',async()=>{
 const f=fixture({adjustment_assessment_get:()=>({...assessment(),parent_plan_job_id:'other'})});await f.render();await f.find('读取复核结果 assess').click();assert.match(f.text(),/父关联无法核实/);assert.doesNotMatch(f.text(),/原意等价/);
});
test('protected assessment still permits metadata audit without claiming the full upstream chain',async()=>{
 const f=fixture({adjustment_assessment_get:()=>({...assessment(),parent_plan_job_id:null,result_state:'suppressed',input_status:'unavailable',reason:'SOURCE_STOPPED',observations:[]}),adjustment_execution_get:()=>({...execution(),parent_plan_job_id:null,parent_assessment_state:'suppressed'})});
 await toExecution(f);assert.doesNotMatch(f.text(),/原意等价/);assert.match(f.text(),/当前无法核对到上游规划/);assert.match(f.text(),/知识曾修改/);assert.match(f.text(),/来源受保护/);
});
test('wrong root plan or false effect counts hide all execution effects',async()=>{
 for(const change of [{parent_plan_job_id:'different-plan'},{recorded_effects:{knowledge_changed:false,labels_changed:false,aliases_changed:false}},{knowledge_changed:true},{automatic_write_authorized:true}]){
  const f=fixture({adjustment_execution_get:()=>({...execution(),...change})});await toExecution(f);assert.match(f.text(),/父关联无法核实/);assert.doesNotMatch(f.text(),/知识曾修改/);
 }
});
test('pending unsupported and unavailable outcomes do not become successful observations',async()=>{
 for(const state of ['not_saved','unsupported','unavailable']){
  const f=fixture({adjustment_assessment_get:()=>({...assessment(),task:{...meta('assess','assessment'),stored_result_present:state!=='not_saved'},result_state:state,input_status:state==='unsupported'?'unsupported':'current',reason:state==='not_saved'?null:state==='unsupported'?'FORMAT_UNSUPPORTED':'STAGE_INTEGRITY',observations:[],parent_plan_job_id:state==='not_saved'?'plan':null})});await f.render();await f.find('读取复核结果 assess').click();assert.doesNotMatch(f.text(),/原意等价/);assert.doesNotMatch(f.text(),/知识曾修改/);
 }
});
test('pagination binds both parent identity and returned cursor',async()=>{
 const rows=Array.from({length:25},(_,i)=>meta(String(i).padStart(3,'0'),'assessment'));
 const f=fixture({adjustment_children_list:a=>a.after?page('plan','plan',[meta('025','assessment')]):page('plan','plan',rows,true)});await f.render();await f.find('下一页独立复核关联').click();assert.equal(f.calls[1].args.after,'024');assert.equal(f.calls[1].args.parent_kind,'plan');assert.equal(f.calls[1].args.parent_job_id,'plan');
});
test('a newer selected child keeps late old observations out of the view',async()=>{
 let resolve;const f=fixture({adjustment_children_list:()=>page('plan','plan',[meta('a','assessment'),meta('b','assessment')]),adjustment_assessment_get:a=>a.job_id==='a'?new Promise(r=>resolve=r):assessment('b')});
 await f.render();const old=f.find('读取复核结果 a').click();await f.find('读取复核结果 b').click();resolve({...assessment('a'),observations:[{change_index:0,verdict:'unsupported',meaning:'changed',evidence_count:1}]});await old;assert.ok(f.find('独立复核 b'));assert.doesNotMatch(f.text(),/未获证据支持/);
});
test('departure suppresses late reads and disables retained callbacks',async()=>{
 let resolve;const f=fixture({adjustment_children_list:()=>new Promise(r=>resolve=r)});const pending=f.render();f.clear();resolve(page());await pending;assert.equal(f.find('读取复核结果 assess'),undefined);const n=f.calls.length;await f.find('刷新独立复核关联').click();assert.equal(f.calls.length,n);
});
test('held and no-change native dispositions do not render as modifications',async()=>{
 for(const action of ['held','no_change']){
  const value=execution();value.dispositions[0]={...value.dispositions[0],action,reason:action==='held'?'MANUAL_LOCK':null,written_revision:null};value.recorded_effects.knowledge_changed=false;
  const f=fixture({adjustment_execution_get:()=>value});await toExecution(f);assert.match(f.text(),/知识未修改/);assert.doesNotMatch(f.text(),/写入第 3 版/);if(action==='held')assert.match(f.text(),/人工锁阻止自动调整/);
 }
});
test('entity correction history is lazy under the exact assessment and closes cleanly',async()=>{
 const f=fixture({adjustment_entity_children_list:()=>({schema:'seraph.entity-change-children/1',scope_id:'scope',parent_assessment_job_id:'assess',items:[],has_more:false,next_after:null,ordering:'id_ascending',relation:'stored_parent_reference',relation_verified:false,current_inputs_checked:false,complete_graph_proven:false,coverage:'bounded_valid_json_text_references',excluded_payloads:'oversized_invalid_or_nontext_references',read_only:true,automatic_write_authorized:false})});
 await f.render();await f.find('读取复核结果 assess').click();assert.equal(f.calls.length,2);await f.find('查看改名与改类型执行任务').click();assert.equal(f.calls.at(-1).name,'adjustment_entity_children_list');assert.equal(f.calls.at(-1).args.parent_assessment_job_id,'assess');const refresh=f.find('刷新实体执行关联');await f.find('收起实体执行记录').click();const count=f.calls.length;await refresh.click();assert.equal(f.calls.length,count);assert.equal(f.find('实体名称与类型执行记录'),undefined);await f.find('查看改名与改类型执行任务').click();assert.equal(f.calls.length,count+1);
});
test('composite history is lazy and scoped to the exact assessment with close protection',async()=>{
 const f=fixture({adjustment_composite_children_list:()=>({schema:'seraph.adjustment-composite-children/1',scope_id:'scope',parent_assessment_job_id:'assess',items:[],has_more:false,next_after:null,ordering:'id_ascending',relation:'stored_parent_reference',relation_verified:false,current_inputs_checked:false,complete_graph_proven:false,coverage:'bounded_valid_json_text_references',excluded_payloads:'oversized_invalid_or_nontext_references',read_only:true,automatic_write_authorized:false})});
 await f.render();await f.find('读取复核结果 assess').click();assert.equal(f.calls.length,2);await f.find('查看组合修改执行任务').click();assert.equal(f.calls.at(-1).name,'adjustment_composite_children_list');assert.equal(f.calls.at(-1).args.parent_assessment_job_id,'assess');const refresh=f.find('刷新组合执行关联');await f.find('收起组合执行记录').click();const n=f.calls.length;await refresh.click();assert.equal(f.calls.length,n);assert.equal(f.find('组合修改执行记录'),undefined);await f.find('查看组合修改执行任务').click();assert.equal(f.calls.length,n+1);
});
test('candidate history loads only on explicit expansion and closing suppresses late responses',async()=>{
 let resolve;const f=fixture({adjustment_knowledge_children_list:()=>new Promise(r=>resolve=r)});
 await f.render();await f.find('读取复核结果 assess').click();assert.equal(f.calls.length,2);
 const pending=f.find('查看知识候选创建任务').click();assert.equal(f.calls.at(-1).name,'adjustment_knowledge_children_list');assert.equal(f.calls.at(-1).args.parent_assessment_job_id,'assess');
 await f.find('收起候选创建记录').click();resolve({schema:'invalid-late-response'});await pending;
 assert.doesNotMatch(f.text(),/候选创建关联读取失败|本页无有界保存引用/);
});
