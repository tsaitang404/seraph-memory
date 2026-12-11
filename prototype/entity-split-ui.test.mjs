import test from 'node:test';
import assert from 'node:assert/strict';
import {createEntitySplitUI,splitCanonical} from '../seraph_platform/web_assets/entity-split-ui.mjs';
class Node{
 constructor(tag,text){this.tag=tag;this.textContent=text??'';this.children=[];this.attrs={};this.value='';this.checked=false;}
 append(...nodes){this.children.push(...nodes);}replaceChildren(...nodes){this.children=nodes;}setAttribute(k,v){this.attrs[k]=v;}contains(n){return this===n||this.children.some(v=>v.contains(n));}
 set innerHTML(_){throw Error('HTML insertion forbidden');}
}
const e=(tag,text)=>new Node(tag,text),walk=n=>[n,...n.children.flatMap(walk)],text=n=>walk(n).map(v=>v.textContent).join(' ');
const APPLY='seraph.entity-split-command/1',UNDO='seraph.entity-split-compensation-command/1',hash='a'.repeat(64);
const entity=key=>({entity_id:key,revision:1,current_revision:1,name:key==='source'?'<script>Source</script>':'Target',type_key:'host'});
const template={assertion_id:'claim',before_body_digest:hash,after_body_digest:hash};
function plan(a){return {schema:'seraph.entity-split-application-plan/1',scope_id:'scope',source_entity_id:'source',plan_digest:hash,core_plan_digest:hash,
 authorization_granted:false,full_split_complete:false,explicit_confirmation_required:true,execution_scope:'candidate_endpoints_only_existing_independent_entities',
 entities:[{entity_id:'source',revision:1,component_members:['source']},{entity_id:'target',revision:1,component_members:['target']}],
 current_assertions:[{assertion_id:'claim',revision:1,body_digest:hash,source_fields:['subject_id'],original_endpoint_ids:{subject_id:'source'}}],
 blockers:a.support_reviews?.length?[]:['SPLIT_TARGET_SUPPORT_REVIEW_REQUIRED'],execution_available:!!a.support_reviews?.length,
 partition:a.routes?{assignments:structuredClone(a.routes),changes:[{assertion_id:'claim'}]}:null,
 note_obligations:{notes:[],notes_checked:0,bindings_changed:false,baselines_changed:false,notes_deleted:false,synchronization_resumed:false,remote_observation_performed:false,write_fences_installed:false,sync_interlock:{blocked:false}},
 target_support_reviews:{review_templates:a.routes&&!a.support_reviews?.length?[template]:[],semantic_review_complete:!!a.support_reviews?.length}};}
function receipt(args,undo=false){return {schema:undo?UNDO:APPLY,scope_id:'scope',principal_id:'admin',operation_id:args.operation_id,request:structuredClone(Object.fromEntries(Object.entries(args).filter(([key])=>key!=='operation_id'))),native_operation_id:'native',source_entity_id:'source',assertions_revised:1,history_retained:true,accepted_revisions_transferred:false,synchronization_resumed:false,full_split_complete:false,...(undo?{compensation_applied:true}:{})};}
async function fixture(overrides={}){
 let body,live=true;const calls=[],messages=[],records=new Map();
 const defaults={entity_get:a=>entity(a.entity_id),entity_split_preview:plan,
  knowledge_detail:a=>({record:{assertion_id:a.assertion_id,revision:a.assertion_revision,body:{text:'<img src=invalid>Original assertion'}},protected_content:false}),
  source_get:a=>({source_id:a.source_id,revision:a.source_revision,content:JSON.stringify(template)}),
  source_attestation_get:a=>({source_id:a.source_id,current_source_revision:1,source_revision:1,status:'verified',lineage:{model_derived:false,invalid_ancestor:false}}),
  entity_split_apply:a=>{const r=receipt(a);records.set(a.operation_id,r);return r;},
  entity_split_compensate:a=>{const r=receipt(a,true);records.set(a.operation_id,r);return r;},
  entity_split_get:a=>{if(!records.has(a.operation_id))throw Error('NOT_FOUND');return {record:records.get(a.operation_id),historical_record_only:true,current_eligibility_checked:false,authorization_granted:false};},
  entity_split_list:()=>({items:[...records.values()],has_more:false,next_after:null,historical_record_only:true,authorization_granted:false}),
  entity_split_compensation_preview:a=>({schema:'seraph.entity-split-compensation-plan/1',scope_id:'scope',original_operation_id:a.original_operation_id,original_principal_id:a.original_principal_id,plan_digest:hash,authorization_granted:false,blockers:[],execution_available:true})};
 const ui=createEntitySplitUI({scopeId:'scope',element:e,message:(s,bad)=>messages.push({s,bad}),button(label,fn){const node=e('button',label);node.click=fn;return node;},
  modal(){live=true;const current=body=e('section');return {body,current:()=>live&&body===current};},
  async request(path){calls.push({name:'entities',path});return overrides.entities?overrides.entities(path):{items:['source','target'].map(key=>({id:key,name:entity(key).name,current_revision:1})),next_after:null};},
  async call(name,args){calls.push({name,args:structuredClone(args)});return overrides[name]?overrides[name](args,{defaults,records}):defaults[name](args);}});
 const find=(label,root=body)=>walk(root).find(v=>v.attrs['aria-label']===label||v.tag==='button'&&v.textContent===label);
 const click=async label=>{const b=find(label);assert.ok(b,`Missing ${label}: ${text(body)}`);await b.click();};
 async function prepare(){await ui.open();const cards=walk(body).filter(v=>v.tag==='article');await find('设为原对象',cards[0]).click();await find('加入目标对象',cards[1]).click();await click('读取待分配关系');}
 async function assign(){await prepare();find('claim subject_id').value='target';await click('检查分配与证据');}
 async function evidence(){await assign();find('已有独立依据编号').value='proof';await click('读取并核对依据');await click('重新核对全部条件');}
 async function ready(){await evidence();find('拆分原因（请勿填写凭据）').value='Synthetic split';find('已逐条核对归属与独立依据，确认新增候选修订').checked=true;}
 return {ui,calls,messages,records,find,click,prepare,assign,evidence,ready,body:()=>body,close:()=>live=false};
}

test('canonical request comparison preserves nested arrays and scalar types',()=>{assert.equal(splitCanonical({z:[{b:2,a:1}],a:false}),splitCanonical({a:false,z:[{a:1,b:2}]}));assert.notEqual(splitCanonical({a:true}),splitCanonical({a:1}));assert.throws(()=>splitCanonical({x:NaN}));});
test('no inferred assignment, unreviewed evidence or confirmation can write',async()=>{const f=await fixture();await f.prepare();await f.click('检查分配与证据');assert.equal(f.calls.some(v=>v.name==='entity_split_apply'),false);f.find('claim subject_id').value='target';await f.click('检查分配与证据');await f.click('重新核对全部条件');assert.equal(f.find('确认拆分知识'),undefined);});
test('explicit assignment and independent review create one receipt after readback',async()=>{const f=await fixture();await f.ready();await f.click('确认拆分知识');assert.match(text(f.body()),/拆分历史回执/);assert.equal(f.calls.filter(v=>v.name==='entity_split_apply').length,1);assert.equal(f.calls.at(-1).name,'entity_split_get');});
test('original assertion and decision content remain inert text',async()=>{const f=await fixture({source_get:a=>({source_id:a.source_id,revision:a.source_revision,content:'<img src=invalid>Independent support'})});await f.prepare();await f.click('查看这条知识原文');assert.match(text(f.body()),/<img src=invalid>Original/);f.find('claim subject_id').value='target';await f.click('检查分配与证据');f.find('已有独立依据编号').value='proof';await f.click('读取并核对依据');assert.match(text(f.body()),/<img src=invalid>Independent/);});
test('a committed lost response recovers by reading without repeating write',async()=>{const f=await fixture({entity_split_apply:(a,{defaults})=>{defaults.entity_split_apply(a);throw Error('NETWORK');}});await f.ready();await f.click('确认拆分知识');assert.match(text(f.body()),/提交结果尚未核实/);await f.click('只读核对原操作');assert.match(text(f.body()),/拆分历史回执/);assert.equal(f.calls.filter(v=>v.name==='entity_split_apply').length,1);});
test('unknown receipt not found retains the same request and operation',async()=>{let tries=0;const f=await fixture({entity_split_apply:(a,{defaults})=>{if(++tries===1)throw Error('NETWORK');return defaults.entity_split_apply(a);}});await f.ready();await f.click('确认拆分知识');await f.click('只读核对原操作');assert.match(text(f.body()),/提交结果尚未核实/);await f.click('重试原拆分操作');const sent=f.calls.filter(v=>v.name==='entity_split_apply');assert.deepEqual(sent[0].args,sent[1].args);assert.match(text(f.body()),/拆分历史回执/);});
test('a changed nested request in readback is never accepted as success',async()=>{const f=await fixture({entity_split_get:(a,{defaults})=>{const v=structuredClone(defaults.entity_split_get(a));v.record.request.routes[0].target_entity_id='foreign';return v;}});await f.ready();await f.click('确认拆分知识');assert.match(text(f.body()),/提交结果尚未核实/);assert.doesNotMatch(text(f.body()),/拆分历史回执/);});
test('one in-flight click cannot dispatch duplicate mutations',async()=>{let resolve;const f=await fixture({entity_split_apply:(a,{defaults})=>new Promise(r=>resolve=()=>r(defaults.entity_split_apply(a)))});await f.ready();const b=f.find('确认拆分知识'),job=b.click();while(!resolve)await new Promise(r=>setImmediate(r));await b.click();assert.equal(f.calls.filter(v=>v.name==='entity_split_apply').length,1);resolve();await job;await b.click();assert.equal(f.calls.filter(v=>v.name==='entity_split_apply').length,1);});
test('closing or clearing during a late mutation cannot reopen or show a receipt',async()=>{let resolve;const f=await fixture({entity_split_apply:(a,{defaults})=>new Promise(r=>resolve=()=>r(defaults.entity_split_apply(a)))});await f.ready();const job=f.click('确认拆分知识');while(!resolve)await new Promise(r=>setImmediate(r));f.ui.clear();f.close();resolve();await job;await f.ui.open();assert.doesNotMatch(text(f.body()),/提交结果尚未核实|拆分历史回执/);});
test('late previews cannot replace a newer history modal',async()=>{let resolve;const f=await fixture({entity_split_preview:a=>new Promise(r=>resolve=()=>r(plan(a)))});const job=f.prepare();while(!resolve)await new Promise(r=>setImmediate(r));await f.ui.history();resolve();await job;assert.match(text(f.body()),/本页没有更多操作记录/);});
test('foreign scope, version or alias endpoints do not become assignment controls',async()=>{for(const change of [p=>({...p,scope_id:'foreign'}),p=>({...p,entities:p.entities.map(v=>({...v,revision:2}))}),p=>({...p,current_assertions:[{...p.current_assertions[0],original_endpoint_ids:{subject_id:'foreign'}}]})]){const f=await fixture({entity_split_preview:a=>change(plan(a))});await f.prepare();assert.equal(f.find('claim subject_id'),undefined);assert.match(f.messages.at(-1).s,/不匹配/);}});
test('unverified or stale decision sources never reach final confirmation',async()=>{const f=await fixture({source_attestation_get:a=>({source_id:a.source_id,status:'stale',current_source_revision:2,source_revision:1,lineage:{model_derived:false,invalid_ancestor:false}})});await f.assign();f.find('已有独立依据编号').value='proof';await f.click('读取并核对依据');await f.click('重新核对全部条件');assert.equal(f.find('确认拆分知识'),undefined);assert.equal(f.records.size,0);});
test('later changes in final preview prevent write confirmation',async()=>{const f=await fixture({entity_split_preview:a=>a.support_reviews?{...plan(a),blockers:['REVISION_CONFLICT'],execution_available:false}:plan(a)});await f.evidence();assert.equal(f.find('确认拆分知识'),undefined);assert.match(text(f.body()),/资料已有变化/);});
test('history and guarded undo require fresh plan, reason and confirmation',async()=>{const f=await fixture();await f.ready();await f.click('确认拆分知识');await f.click('拆分与撤销记录');await f.click('查看拆分回执');await f.click('检查撤销条件');await f.click('确认撤销拆分');assert.equal(f.calls.some(v=>v.name==='entity_split_compensate'),false);f.find('撤销拆分原因（请勿填写凭据）').value='Synthetic undo';f.find('已核对后续变更，确认追加撤销修订').checked=true;await f.click('确认撤销拆分');assert.match(text(f.body()),/撤销历史回执/);assert.equal(f.calls.at(-1).name,'entity_split_get');});
test('blocked undo never offers an execution button',async()=>{const f=await fixture({entity_split_compensation_preview:a=>({schema:'seraph.entity-split-compensation-plan/1',scope_id:'scope',original_operation_id:a.original_operation_id,original_principal_id:a.original_principal_id,plan_digest:hash,authorization_granted:false,blockers:['REVISION_CONFLICT'],execution_available:false})});await f.ready();await f.click('确认拆分知识');await f.click('检查撤销条件');assert.equal(f.find('确认撤销拆分'),undefined);});


test('changing support A to B and back prevents late body from restoring approval',async()=>{
 let resolve;const f=await fixture({source_get:(a,{defaults})=>new Promise(r=>resolve=()=>r(defaults.source_get(a)))});
 await f.assign();const key=f.find('已有独立依据编号');key.value='proof';const reading=f.click('读取并核对依据');
 while(!resolve)await new Promise(r=>setImmediate(r));key.value='different';key.oninput();key.value='proof';key.oninput();resolve();await reading;
 assert.equal(f.calls.some(v=>v.name==='source_attestation_get'),false);await f.click('重新核对全部条件');assert.equal(f.find('确认拆分知识'),undefined);
});
test('changing support version away and back prevents late attestation approval',async()=>{
 let resolve;const f=await fixture({source_attestation_get:(a,{defaults})=>new Promise(r=>resolve=()=>r(defaults.source_attestation_get(a)))});
 await f.assign();f.find('已有独立依据编号').value='proof';const reading=f.click('读取并核对依据');
 while(!resolve)await new Promise(r=>setImmediate(r));const version=f.find('依据版本');version.value='2';version.oninput();version.value='1';version.oninput();resolve();await reading;
 await f.click('重新核对全部条件');assert.equal(f.find('确认拆分知识'),undefined);
});
test('verified support with a different decision document stays on the review page',async()=>{
 const f=await fixture({source_get:a=>({source_id:a.source_id,revision:a.source_revision,content:JSON.stringify({...template,assertion_id:'another-claim'})})});
 await f.assign();f.find('已有独立依据编号').value='proof';await f.click('读取并核对依据');await f.click('重新核对全部条件');assert.equal(f.find('确认拆分知识'),undefined);
});
test('protected original knowledge never exposes the returned body',async()=>{
 const f=await fixture({knowledge_detail:a=>({record:{assertion_id:a.assertion_id,revision:a.assertion_revision,body:{text:'protected-body-must-not-render'}},protected_content:true})});
 await f.prepare();await f.click('查看这条知识原文');assert.doesNotMatch(text(f.body()),/protected-body-must-not-render/);
});

test('support inspection accepts reordered exact JSON keys',async()=>{
 const f=await fixture({source_get:a=>({source_id:a.source_id,revision:a.source_revision,content:JSON.stringify(Object.fromEntries(Object.entries(template).reverse()))})});
 await f.ready();await f.click('确认拆分知识');assert.match(text(f.body()),/拆分历史回执/);
});
test('oversized support is not rendered or approved',async()=>{
 const f=await fixture({source_get:a=>({source_id:a.source_id,revision:a.source_revision,content:'oversized-marker'+'.'.repeat(65536)})});
 await f.assign();f.find('已有独立依据编号').value='proof';await f.click('读取并核对依据');assert.doesNotMatch(text(f.body()),/oversized-marker/);
 await f.click('重新核对全部条件');assert.equal(f.find('确认拆分知识'),undefined);
});
test('editing an inspected source clears the review even if its ID is restored',async()=>{
 const f=await fixture();await f.assign();const key=f.find('已有独立依据编号');key.value='proof';await f.click('读取并核对依据');
 key.value='different';key.oninput();key.value='proof';key.oninput();await f.click('重新核对全部条件');assert.equal(f.find('确认拆分知识'),undefined);
 await f.click('读取并核对依据');await f.click('重新核对全部条件');assert.ok(f.find('确认拆分知识'));
});
test('closing a review while its body is pending prevents proof reads and rendering',async()=>{
 let resolve;const f=await fixture({source_get:(a,{defaults})=>new Promise(r=>resolve=()=>r(defaults.source_get(a)))});
 await f.assign();f.find('已有独立依据编号').value='proof';const job=f.click('读取并核对依据');while(!resolve)await new Promise(r=>setImmediate(r));
 f.ui.deactivate();f.close();resolve();await job;assert.equal(f.calls.some(v=>v.name==='source_attestation_get'),false);
});

test('assignment displays literal fixed counterpart meaning without resolving it again',async()=>{
 const f=await fixture({entity_split_preview:a=>{const p=plan(a);p.current_assertions[0].retained_endpoints={object_entity_id:{stored_entity_id:'old-alias',interpreted_entity_id:'fixed-host',pinned:true}};p.current_assertions[0].before_meaning_digest=hash;return p;}});
 await f.prepare();assert.match(text(f.body()),/关联对象固定含义：fixed-host（原始编号：old-alias）/);assert.ok(f.find('claim subject_id'));
});
test('malformed fixed endpoint metadata cannot produce assignment controls',async()=>{
 const f=await fixture({entity_split_preview:a=>{const p=plan(a);p.current_assertions[0].retained_endpoints={subject_id:{stored_entity_id:'other-source',interpreted_entity_id:'source',pinned:true}};p.current_assertions[0].before_meaning_digest=hash;return p;}});
 await f.prepare();assert.equal(f.find('claim subject_id'),undefined);assert.match(f.messages.at(-1).s,/不匹配/);
});
test('fixed rewrite and new self relation return to assignment without asking for sources',async()=>{
 for(const blocker of ['SPLIT_FIXED_ENDPOINT_REVIEW_REQUIRED','SPLIT_SELF_RELATION_REVIEW_REQUIRED']){
  const f=await fixture({entity_split_preview:a=>{const p=plan(a);if(a.routes)p.blockers.push(blocker);return p;}});
  await f.assign();assert.equal(f.find('已有独立依据编号'),undefined);assert.ok(f.find('重新分配关系'));await f.click('重新分配关系');assert.ok(f.find('claim subject_id'));
 }
});

function fixedReviewPlan(a){
 const p=plan(a),t={schema:'seraph.current-endpoint-review/1',scope_id:'scope',assertion_id:'claim',assertion_revision:1,decision:'reinterpret_fixed_endpoints',before_body_fingerprint:hash,before_meaning_digest:hash,proposed_body_fingerprint:hash,knowledge_accepted:false,identity_merge_authorized:false,endpoints:{subject_id:{stored_entity_id:'source',retained_entity_id:'source',proposed_stored_entity_id:'target',target_entity_id:'target',target_entity_revision:1,retained_entity_revision:1,target_resolution_digest:hash}}};
 p.current_assertions[0].retained_endpoints={subject_id:{stored_entity_id:'source',interpreted_entity_id:'source',pinned:true}};p.current_assertions[0].before_meaning_digest=hash;
 const required=a.routes?[{assertion_id:'claim',assertion_revision:1,fields:['subject_id'],review_template:t}]:[],refs=a.endpoint_reviews??null;
 p.fixed_endpoint_reviews={schema:'seraph.split-fixed-endpoint-reviews/1',items:required,references:refs,complete:true,all_required_verified:!required.length||!!refs?.length,historical_meaning_rewritten:false,sources_created:false,knowledge_accepted:false,authorization_granted:false,verified:!required.length||!refs?.length?[]:refs.map(r=>({assertion_id:r.assertion_id,assertion_revision:r.assertion_revision,reference:{source_id:r.source_id,source_revision:r.source_revision,fields:r.fields},proof:{source_id:r.source_id,source_revision:r.source_revision,fields:r.fields,document_digest:hash,source_state_digest:hash,attestation_revision:1,attestation_digest:hash,review_bytes:100}}))};
 if(required.length&&!refs?.length){p.blockers.push('SPLIT_FIXED_ENDPOINT_REVIEW_REQUIRED');p.execution_available=false;}return p;
}
async function fixedFixture(overrides={}){
 const f=await fixture({entity_split_preview:fixedReviewPlan,source_get:a=>({source_id:a.source_id,revision:a.source_revision,content:JSON.stringify(a.source_id==='endpoint-proof'?fixedReviewPlan({routes:[{assertion_id:'claim',expected_revision:1,field:'subject_id',target_entity_id:'target'}]}).fixed_endpoint_reviews.items[0].review_template:template)}),...overrides});
 f.fixed=async()=>{await f.assign();f.find('固定审核来源编号 · claim').value='endpoint-proof';await f.click('读取固定端点审核来源');f.find('保留旧固定含义和审批，确认只为当前版本新增候选').checked=true;await f.click('重新核对固定端点审核');};
 f.complete=async()=>{await f.fixed();f.find('已有独立依据编号').value='proof';await f.click('读取并核对依据');await f.click('重新核对全部条件');f.find('拆分原因（请勿填写凭据）').value='Synthetic fixed review';f.find('已逐条核对归属与独立依据，确认新增候选修订').checked=true;};return f;
}
test('fixed endpoint review precedes target support and survives exact receipt comparison',async()=>{
 const f=await fixedFixture();await f.assign();assert.equal(f.find('已有独立依据编号'),undefined);await f.click('重新核对固定端点审核');assert.equal(f.find('已有独立依据编号'),undefined);
 f.find('固定审核来源编号 · claim').value='endpoint-proof';await f.click('读取固定端点审核来源');f.find('保留旧固定含义和审批，确认只为当前版本新增候选').checked=true;await f.click('重新核对固定端点审核');
 assert.ok(f.find('已有独立依据编号'));f.find('已有独立依据编号').value='proof';await f.click('读取并核对依据');await f.click('重新核对全部条件');f.find('拆分原因（请勿填写凭据）').value='Synthetic fixed split';f.find('已逐条核对归属与独立依据，确认新增候选修订').checked=true;await f.click('确认拆分知识');
 assert.match(text(f.body()),/拆分历史回执/);assert.deepEqual(f.calls.find(v=>v.name==='entity_split_apply').args.endpoint_reviews,[{assertion_id:'claim',assertion_revision:1,source_id:'endpoint-proof',source_revision:1,fields:['subject_id']}]);
});
test('late fixed source replies cannot survive editing away and back',async()=>{
 let resolve;const f=await fixedFixture({source_get:a=>new Promise(r=>resolve=()=>r({source_id:a.source_id,revision:1,content:'{}'}))});await f.assign();const key=f.find('固定审核来源编号 · claim');key.value='endpoint-proof';const job=f.click('读取固定端点审核来源');while(!resolve)await new Promise(r=>setImmediate(r));key.value='changed';key.oninput();key.value='endpoint-proof';key.oninput();resolve();await job;
 assert.equal(f.calls.some(r=>r.name==='source_attestation_get'),false);f.find('保留旧固定含义和审批，确认只为当前版本新增候选').checked=true;await f.click('重新核对固定端点审核');assert.equal(f.find('已有独立依据编号'),undefined);
});
test('replacing a fixed source discards previously read target support',async()=>{
 const f=await fixedFixture();await f.fixed();f.find('已有独立依据编号').value='proof';await f.click('读取并核对依据');await f.click('修改固定端点审核来源');assert.ok(f.find('固定审核来源编号 · claim'));assert.equal(f.find('已有独立依据编号'),undefined);assert.equal(f.calls.at(-1).args.support_reviews,undefined);
});
test('wrong fixed documents and non-independent proof cannot reach target support',async()=>{
 for(const overrides of [{source_get:a=>({source_id:a.source_id,revision:1,content:'{}'})},{source_attestation_get:a=>({source_id:a.source_id,status:'verified',source_revision:1,current_source_revision:1,lineage:{model_derived:true,invalid_ancestor:false}})}]){
  const f=await fixedFixture(overrides);await f.assign();f.find('固定审核来源编号 · claim').value='endpoint-proof';await f.click('读取固定端点审核来源');f.find('保留旧固定含义和审批，确认只为当前版本新增候选').checked=true;await f.click('重新核对固定端点审核');assert.equal(f.find('已有独立依据编号'),undefined);
 }
});
test('foreign or altered fixed templates fail closed before source inputs',async()=>{
 for(const mutate of [p=>p.fixed_endpoint_reviews.items[0].review_template.scope_id='foreign',p=>p.fixed_endpoint_reviews.items[0].review_template.endpoints.subject_id.target_entity_id='other',p=>p.fixed_endpoint_reviews.items.push(p.fixed_endpoint_reviews.items[0])]){
  const f=await fixedFixture({entity_split_preview:a=>{const p=fixedReviewPlan(a);if(a.routes)mutate(p);return p;}});await f.assign();assert.equal(f.find('固定审核来源编号 · claim'),undefined);assert.match(f.messages.at(-1).s,/不匹配/);
 }
});
test('fixed review retry keeps deeply frozen original arguments',async()=>{
 let attempts=0;const f=await fixedFixture({entity_split_apply:(a,{defaults})=>{assert.ok(Object.isFrozen(a));assert.ok(Object.isFrozen(a.endpoint_reviews));assert.ok(Object.isFrozen(a.endpoint_reviews[0].fields));if(++attempts===1)throw Error('NETWORK');return defaults.entity_split_apply(a);}});
 await f.complete();await f.click('确认拆分知识');await f.click('重试原拆分操作');const sent=f.calls.filter(r=>r.name==='entity_split_apply');assert.deepEqual(sent[0].args,sent[1].args);assert.match(text(f.body()),/拆分历史回执/);
});
test('late fixed attestation cannot survive version edits away and back',async()=>{
 let resolve;const f=await fixedFixture({source_attestation_get:a=>new Promise(r=>resolve=()=>r({source_id:a.source_id,status:'verified',source_revision:1,current_source_revision:1,lineage:{model_derived:false,invalid_ancestor:false}}))});await f.assign();f.find('固定审核来源编号 · claim').value='endpoint-proof';const job=f.click('读取固定端点审核来源');while(!resolve)await new Promise(r=>setImmediate(r));const version=f.find('固定审核来源版本 · claim');version.value='2';version.oninput();version.value='1';version.oninput();resolve();await job;f.find('保留旧固定含义和审批，确认只为当前版本新增候选').checked=true;await f.click('重新核对固定端点审核');assert.equal(f.find('已有独立依据编号'),undefined);
});
test('closing fixed review prevents late inspection from continuing',async()=>{
 let resolve;const f=await fixedFixture({source_get:a=>new Promise(r=>resolve=()=>r({source_id:a.source_id,revision:1,content:'{}'}))});await f.assign();f.find('固定审核来源编号 · claim').value='endpoint-proof';const job=f.click('读取固定端点审核来源');while(!resolve)await new Promise(r=>setImmediate(r));f.ui.deactivate();f.close();resolve();await job;assert.equal(f.calls.some(r=>r.name==='source_attestation_get'),false);
});
test('a claimed verified result must match selected fixed references and proof',async()=>{
 const f=await fixedFixture({entity_split_preview:a=>{const p=fixedReviewPlan(a);if(a.endpoint_reviews?.length)p.fixed_endpoint_reviews.verified[0].proof.source_id='foreign-source';return p;}});await f.fixed();assert.equal(f.find('已有独立依据编号'),undefined);assert.match(f.messages.at(-1).s,/不匹配/);
});
test('changed fixed review reference in a receipt stays pending',async()=>{
 const f=await fixedFixture({entity_split_get:(a,{defaults})=>{const v=structuredClone(defaults.entity_split_get(a));v.record.request.endpoint_reviews[0].source_id='different-source';return v;}});await f.complete();await f.click('确认拆分知识');assert.match(text(f.body()),/提交结果尚未核实/);assert.doesNotMatch(text(f.body()),/拆分历史回执/);
});
test('oversized fixed sources are neither displayed nor approved',async()=>{
 const f=await fixedFixture({source_get:a=>({source_id:a.source_id,revision:1,content:'oversized-fixed-marker'+'.'.repeat(65536)})});await f.assign();f.find('固定审核来源编号 · claim').value='endpoint-proof';await f.click('读取固定端点审核来源');assert.doesNotMatch(text(f.body()),/oversized-fixed-marker/);f.find('保留旧固定含义和审批，确认只为当前版本新增候选').checked=true;await f.click('重新核对固定端点审核');assert.equal(f.find('已有独立依据编号'),undefined);
});

test('a rejected fixed recheck retains source drafts without restoring approval',async()=>{
 let rejected=false;const f=await fixedFixture({entity_split_preview:a=>{if(a.endpoint_reviews?.length&&!rejected){rejected=true;throw Error('INTERPRETATION_REVIEW_REQUIRED');}return fixedReviewPlan(a);}});
 await f.fixed();assert.ok(f.find('返回并修改固定端点审核来源'));await f.click('返回并修改固定端点审核来源');assert.equal(f.find('固定审核来源编号 · claim').value,'endpoint-proof');assert.equal(f.find('已有独立依据编号'),undefined);
 f.find('保留旧固定含义和审批，确认只为当前版本新增候选').checked=true;await f.click('重新核对固定端点审核');assert.equal(f.find('已有独立依据编号'),undefined);
 await f.click('读取固定端点审核来源');await f.click('重新核对固定端点审核');assert.ok(f.find('已有独立依据编号'));
});

test('a definite endpoint review refusal is not reported as unknown delivery',async()=>{
 const f=await fixedFixture({entity_split_apply:()=>{throw Error('INTERPRETATION_REVIEW_REQUIRED');}});await f.complete();await f.click('确认拆分知识');assert.doesNotMatch(text(f.body()),/提交结果尚未核实/);assert.match(text(f.body()),/固定端点审核来源已变化/);assert.ok(f.find('重新选择对象'));assert.equal(f.records.size,0);
});
function separatedPlan(a,literal='separated-id'){
 const p=fixedReviewPlan(a),row=p.current_assertions[0];row.original_endpoint_ids.subject_id=literal;row.retained_endpoints.subject_id.stored_entity_id=literal;
 p.retained_source_obligations={schema:'seraph.split-retained-source-obligations/1',complete:true,items:[{assertion_id:'claim',assertion_revision:1,retained_endpoints:structuredClone(row.retained_endpoints),before_meaning_digest:hash,action:'explicit_fixed_endpoint_assignment_required'}],assignment_complete:!!a.routes,interpretations_rewritten:false,execution_authorized:false};
 for(const item of p.fixed_endpoint_reviews.items)item.review_template.endpoints.subject_id.stored_entity_id=literal;return p;
}
test('separated fixed source appears in assignment and moves with exact literal preserved in metadata',async()=>{
 const f=await fixture({entity_split_preview:a=>separatedPlan(a)});await f.prepare();assert.ok(f.find('claim subject_id'));assert.match(text(f.body()),/主体固定含义：source（原始编号：separated-id）/);
 f.find('claim subject_id').value='target';await f.click('检查分配与证据');assert.ok(f.find('固定审核来源编号 · claim'));const route=f.calls.filter(r=>r.name==='entity_split_preview').at(-1).args.routes[0];assert.equal(route.target_entity_id,'target');assert.equal(route.reinterpret_fixed,undefined);
});
test('same literal target and retaining fixed meaning have distinct choices and requests',async()=>{
 for(const assign of [false,true]){
  const f=await fixture({entity_split_preview:a=>separatedPlan(a,'target')});await f.prepare();const select=f.find('claim subject_id');const values=select.children.map(n=>n.value);assert.ok(values.includes('target'));assert.ok(values.includes(JSON.stringify(['retain','target'])));
  select.value=assign?'target':JSON.stringify(['retain','target']);await f.click('检查分配与证据');const route=f.calls.filter(r=>r.name==='entity_split_preview').at(-1).args.routes[0];assert.equal(route.target_entity_id,'target');assert.equal(route.reinterpret_fixed,assign?true:undefined);
 }
});
test('a false completed retained-source inventory cannot reach source review',async()=>{
 const f=await fixture({entity_split_preview:a=>{const p=separatedPlan(a);if(a.routes)p.retained_source_obligations.assignment_complete=false;return p;}});await f.prepare();f.find('claim subject_id').value='target';await f.click('检查分配与证据');assert.equal(f.find('固定审核来源编号 · claim'),undefined);assert.match(f.messages.at(-1).s,/不匹配/);
});
test('separated raw IDs without matching fixed-source proof cannot become assignments',async()=>{
 const f=await fixture({entity_split_preview:a=>{const p=separatedPlan(a);p.current_assertions[0].retained_endpoints.subject_id.interpreted_entity_id='foreign';return p;}});await f.prepare();assert.equal(f.find('claim subject_id'),undefined);
});
function mappedPlan(a){
 const p=plan(a);p.note_obligations.preservation_confirmed=!!a.preserve_notes;p.note_obligations.notes=[{mapping_id:'mapping',instance_id:'instance',entity_id:'source',note_id:'existing-note',mapping_revision:1,pause_revision:0,current_pause_state_digest:hash,current_identity_status_digest:hash,current_sync_write_blocked:false,planned_write_fence_required:true,disposition:a.preserve_notes?'preserve_paused':'undecided',baseline_fingerprints:{document_json:hash,remote_revision:hash,manual_hash:hash}}];p.note_obligations.notes_checked=1;
 if(!a.preserve_notes){p.blockers.push('SPLIT_NOTE_DISPOSITION_REQUIRED');p.execution_available=false;}return p;
}
async function mappedFixture(overrides={}){
 const f=await fixture({entity_split_preview:mappedPlan,entity_split_apply:(a,{defaults})=>{const r=defaults.entity_split_apply(a);r.notes_preserved=1;return r;},...overrides});
 f.mapReady=async()=>{await f.prepare();f.find('claim subject_id').value='target';f.find('保留全部现有笔记并暂停同步，不移动或改写笔记').checked=true;await f.click('检查分配与证据');f.find('已有独立依据编号').value='proof';await f.click('读取并核对依据');await f.click('重新核对全部条件');};return f;
}
test('mapped notes require an explicit complete preservation choice before evidence',async()=>{
 const f=await mappedFixture();await f.prepare();f.find('claim subject_id').value='target';await f.click('检查分配与证据');assert.equal(f.find('已有独立依据编号'),undefined);assert.match(text(f.body()),/existing-note/);f.find('保留全部现有笔记并暂停同步，不移动或改写笔记').checked=true;await f.click('检查分配与证据');assert.equal(f.calls.filter(r=>r.name==='entity_split_preview').at(-1).args.preserve_notes,true);
});
test('mapped-note split final confirmation lists notes and records preservation',async()=>{
 const f=await mappedFixture();await f.mapReady();assert.match(text(f.body()),/以下既有笔记全部保留并暂停/);assert.match(text(f.body()),/existing-note/);f.find('拆分原因（请勿填写凭据）').value='Synthetic preserve notes';await f.click('确认拆分知识');assert.equal(f.calls.some(r=>r.name==='entity_split_apply'),false);f.find('已核对知识归属、独立依据和全部笔记保留暂停范围，确认新增候选修订').checked=true;await f.click('确认拆分知识');assert.match(text(f.body()),/保留 1 篇既有笔记并记录暂停/);assert.equal(f.calls.find(r=>r.name==='entity_split_apply').args.preserve_notes,true);
});
test('unconfirmed note preservation cannot claim an executable plan',async()=>{
 const f=await mappedFixture({entity_split_preview:a=>{const p=mappedPlan(a);if(a.preserve_notes){p.note_obligations.preservation_confirmed=false;p.execution_available=true;p.blockers=[];}return p;}});await f.prepare();f.find('claim subject_id').value='target';f.find('保留全部现有笔记并暂停同步，不移动或改写笔记').checked=true;await f.click('检查分配与证据');assert.equal(f.find('已有独立依据编号'),undefined);assert.match(f.messages.at(-1).s,/不匹配/);
});
test('missing preserved-note count cannot be rendered as a successful receipt',async()=>{
 const f=await mappedFixture({entity_split_apply:(a,{defaults})=>defaults.entity_split_apply(a)});await f.mapReady();f.find('拆分原因（请勿填写凭据）').value='Synthetic preserve notes';f.find('已核对知识归属、独立依据和全部笔记保留暂停范围，确认新增候选修订').checked=true;await f.click('确认拆分知识');assert.match(text(f.body()),/提交结果尚未核实/);assert.doesNotMatch(text(f.body()),/拆分历史回执/);
});
test('mapped-note metadata for duplicate mappings fails before any choices',async()=>{
 const f=await mappedFixture({entity_split_preview:a=>{const p=mappedPlan(a);p.note_obligations.notes.push(p.note_obligations.notes[0]);p.note_obligations.notes_checked=2;return p;}});await f.prepare();assert.equal(f.find('claim subject_id'),undefined);
});
