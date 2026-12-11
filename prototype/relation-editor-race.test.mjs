import test from 'node:test';
import assert from 'node:assert/strict';
import {createKnowledgeUI} from '../seraph_platform/web_assets/knowledge-ui.mjs';
class Node{
 constructor(tag,text){this.tag=tag;this.textContent=text??'';this.children=[];this.events={};this.value='';this.open=false;}
 append(...nodes){for(const n of nodes){n.parent=this;this.children.push(n);}}prepend(...nodes){for(const n of nodes)n.parent=this;this.children.unshift(...nodes);}
 replaceChildren(...nodes){this.children=[];this.append(...nodes);}contains(n){return this===n||this.children.some(c=>c.contains(n));}
 addEventListener(k,fn){this.events[k]=fn;}setAttribute(){}showModal(){this.open=true;}close(){this.open=false;}
 closest(tag){for(let n=this;n;n=n.parent)if(n.tag===tag)return n;return null;}
 querySelectorAll(){return [];}querySelector(selector){return selector==='[type=submit]'?this.all().find(n=>n.type==='submit'):null;}all(){return [this,...this.children.flatMap(n=>n.all())];}
}
const deferred=()=>{let resolve,reject;const promise=new Promise((a,b)=>{resolve=a;reject=b;});return {promise,resolve,reject};};
const catalogue=()=>({nodes:[{id:'host',name:'Host',type:'host',tags:[]},{id:'service',name:'Service',type:'service',tags:[]}],
 edges:['one','two'].map(id=>({id:id+':1',assertion_id:id,revision:1,layer:'L3',subject:'host',target:'service',predicate:'runs',text:'Knowledge '+id,status:'confirmed'})),accepted_relationships:2});
const detail=id=>({record:{assertion_id:id,revision:1,current_revision:1,body:{kind:'fact',text:'Knowledge '+id,subject_id:'host',predicate:'runs',object_entity_id:'service'}},
 protected_content:false,held:false,review:{assertion_revision:1,status:'verified',confidence:.9,review_revision:1},
 acceptance:{revision:1,accepted_revision:1,status:'accepted'},evidence:[],history:[]});
const text=n=>n.all().map(n=>n.textContent+' '+n.value).join(' ');
test('relation editor rechecks and displays exact selected-version admission without writing',async()=>{
 const data=detail('one');data.endpoint_dependencies={schema:'seraph.endpoint-review-dependencies/1',assertion_id:'one',assertion_revision:1,
  metadata_only:true,applicable:true,bindings_checked:0,required_revisions:[],inactive_revisions:[],input_digest:'a'.repeat(64)};
 const f=await fixture({knowledge_detail:()=>data});try{await f.open('one');assert.match(text(f.dialog),/本版本没有绑定的对象审核/);
  assert.deepEqual(f.calls.find(c=>c.name==='knowledge_detail').args,{assertion_id:'one',assertion_revision:1});
  assert.equal(f.calls.filter(c=>c.name==='knowledge_edit').length,0);
 }finally{f.cleanup();}
});
async function fixture(extra={},mode='graph'){
 const view=new Node('main'),dialog=new Node('dialog'),calls=[],messages=[],previous=globalThis.document;
 globalThis.document={querySelector:selector=>selector==='#knowledge-dialog'?dialog:null};
 const call=async(name,args)=>{calls.push({name,args});if(extra[name])return extra[name](args);
  if(name==='knowledge_graph')return catalogue();if(name==='graph_view_get')return {revision:0,value:null};
  if(name==='knowledge_list')return {items:['one','two'].map(id=>({assertion_id:id,revision:1,body:detail(id).record.body,review:{status:'verified',confidence:.9},evidence_count:1})),total:2,vectors:0};
  if(name==='knowledge_detail')return detail(args.assertion_id);
  if(name==='knowledge_edit')return {assertion_id:args.assertion_id,revision:2,layer:args.layer};
  throw Error('Unexpected '+name);
 };
 const element=(tag,value)=>new Node(tag,value),button=(label,fn)=>{const n=element('button',label);n.events.click=fn;return n;};
 const ui=createKnowledgeUI({view,call,element,button,message:value=>messages.push(value),navigate(){}});
 mode==='graph'?await ui.renderGraph():await ui.renderL2();
 return {ui,view,dialog,calls,messages,
  open(id){if(mode==='L2')return view.all().filter(n=>n.textContent==='修正候选')[id==='one'?0:1].events.click();
   const stage=view.all().find(n=>n.innerHTML?.includes('knowledge-graph'));return stage.events.click({target:{closest:()=>({dataset:{action:'correct',id:id+':1'}})}});},
  form(){return dialog.all().find(n=>n.tag==='form');},input(label){return dialog.all().find(n=>n.tag==='label'&&n.textContent===label)?.children[0];},
  cleanup(){ui.clear();globalThis.document=previous;}};
}
test('old relation detail cannot replace the newer relation editor',async()=>{
 const old=deferred(),f=await fixture({knowledge_detail:a=>a.assertion_id==='one'?old.promise:detail('two')});
 try{const pending=f.open('one');await f.open('two');old.resolve(detail('one'));await pending;
  assert.match(text(f.dialog),/Knowledge two/);assert.doesNotMatch(text(f.dialog),/Knowledge one/);
 }finally{f.cleanup();}
});
test('closing or deactivating during detail load cannot reopen an editor',async()=>{
 for(const mode of ['close','deactivate']){const old=deferred(),f=await fixture({knowledge_detail:()=>old.promise});
  try{const pending=f.open('one');mode==='close'?f.dialog.close():f.ui.deactivate();old.resolve(detail('one'));await pending;assert.equal(f.dialog.open,false);
  }finally{f.cleanup();}}
});
test('wrong detail identity is never editable or submitted under the requested identity',async()=>{
 const f=await fixture({knowledge_detail:()=>detail('two')});try{await f.open('one');
  assert.equal(f.input('知识内容'),undefined);await f.form().events.submit({preventDefault(){}});
  assert.equal(f.calls.filter(c=>c.name==='knowledge_edit').length,0);
 }finally{f.cleanup();}
});
test('historical or held knowledge has no submit-capable editor',async()=>{
 for(const patch of [{held:true},{protected_content:true},{record:{...detail('one').record,current_revision:2}}]){
  const f=await fixture({knowledge_detail:()=>({...detail('one'),...patch})});try{await f.open('one');
   await f.form().events.submit({preventDefault(){}});assert.equal(f.calls.filter(c=>c.name==='knowledge_edit').length,0);
  }finally{f.cleanup();}}
});
test('old completed save cannot refresh the graph or invalidate a newer form',async()=>{
 const pending=deferred(),f=await fixture({knowledge_edit:()=>pending.promise});
 try{await f.open('one');const saved=f.form().events.submit({preventDefault(){}});await f.open('two');
  const count=f.calls.filter(c=>c.name==='knowledge_graph').length;pending.resolve({assertion_id:'one',revision:2,layer:'L3'});await saved;
  assert.equal(f.calls.filter(c=>c.name==='knowledge_graph').length,count);assert.equal(f.messages.length,0);assert.match(text(f.dialog),/Knowledge two/);
 }finally{f.cleanup();}
});
test('late entity catalogue cannot overwrite a newer catalogue used by the next editor',async()=>{
 const old=deferred(),entered=deferred();let reads=0;const fresh=catalogue();fresh.nodes.push({id:'fresh',name:'New target',type:'service',tags:[]});
 const f=await fixture({knowledge_graph:()=>{if(++reads===1){entered.resolve();return old.promise;}return fresh;},
  knowledge_detail:a=>a.assertion_id==='two'?{...detail('two'),record:{...detail('two').record,body:{...detail('two').record.body,object_entity_id:'fresh'}}}:detail('one')},'L2');
 try{const pending=f.open('one');await entered.promise;await f.open('two');old.resolve(catalogue());await pending;
  await f.open('two');assert.ok(f.input('目标对象').children.some(n=>n.value==='fresh'));
 }finally{f.cleanup();}
});
test('wrong selected revision, review binding or L3 acceptance cannot enable editing',async()=>{
 const base=detail('one');const cases=[{record:{...base.record,revision:2,current_revision:2}},
  {review:{...base.review,assertion_revision:2}},{acceptance:null},
  {acceptance:{...base.acceptance,status:'disputed'}},{acceptance:{...base.acceptance,revision:true}}];
 for(const patch of cases){const f=await fixture({knowledge_detail:()=>({...base,...patch})});
  try{await f.open('one');assert.equal(f.input('知识内容'),undefined);await f.form().events.submit({preventDefault(){}});
   assert.equal(f.calls.filter(c=>c.name==='knowledge_edit').length,0);
  }finally{f.cleanup();}}
});
test('missing endpoints or malformed catalogue never redirect a relation or create objects',async()=>{
 for(const nodes of [[catalogue().nodes[0]],[catalogue().nodes[0],catalogue().nodes[0]]]){
  const f=await fixture({knowledge_graph:()=>({...catalogue(),nodes})},'L2');try{await f.open('one');
   assert.equal(f.input('知识内容'),undefined);await f.form().events.submit({preventDefault(){}});
   assert.equal(f.calls.filter(c=>c.name==='knowledge_edit').length,0);
   assert.ok(f.calls.every(c=>['knowledge_list','knowledge_detail','knowledge_graph','vector_index_status'].includes(c.name)));
  }finally{f.cleanup();}}
});
test('invalid save identity, layer or revision is not confirmed or refreshed',async()=>{
 for(const patch of [{assertion_id:'two'},{layer:'L2'},{revision:1},{revision:true}]){
  const f=await fixture({knowledge_edit:()=>({assertion_id:'one',layer:'L3',revision:2,...patch})});try{await f.open('one');
   const count=f.calls.filter(c=>c.name==='knowledge_graph').length;await f.form().events.submit({preventDefault(){}});
   assert.equal(f.calls.filter(c=>c.name==='knowledge_graph').length,count);assert.equal(f.messages.length,0);
   assert.match(text(f.dialog),/保存结果无法核实/);assert.equal(f.dialog.open,true);
  }finally{f.cleanup();}}
});
test('L3 save binds selected identity and independent acceptance revision with one submission',async()=>{
 const saved=deferred(),f=await fixture({knowledge_detail:a=>({...detail(a.assertion_id),acceptance:{revision:4,accepted_revision:1,status:'accepted'}}),knowledge_edit:()=>saved.promise});
 try{await f.open('one');const read=f.calls.find(c=>c.name==='knowledge_detail');assert.equal(read.args.assertion_revision,1);
  f.input('知识内容').value='Changed relation';f.input('关系类型').value='depends_on';
  const form=f.form(),first=form.events.submit({preventDefault(){}});await form.events.submit({preventDefault(){}});
  const writes=f.calls.filter(c=>c.name==='knowledge_edit');assert.equal(writes.length,1);assert.equal(writes[0].args.assertion_id,'one');
  assert.equal(writes[0].args.expected_assertion_revision,1);assert.equal(writes[0].args.expected_acceptance_revision,4);
  assert.equal(writes[0].args.layer,'L3');assert.equal(writes[0].args.body.predicate,'depends_on');
  saved.resolve({assertion_id:'one',revision:2,layer:'L3'});await first;assert.equal(f.messages.length,1);assert.equal(f.dialog.open,false);
 }finally{f.cleanup();}
});
test('L2 save refreshes only its own list without promoting the knowledge',async()=>{
 const f=await fixture({},'L2');try{await f.open('one');await f.form().events.submit({preventDefault(){}});
  const writes=f.calls.filter(c=>c.name==='knowledge_edit');assert.equal(writes.length,1);assert.equal(writes[0].args.layer,'L2');
  assert.equal(f.calls.filter(c=>c.name==='knowledge_list').length,2);assert.equal(f.messages.length,1);assert.equal(f.dialog.open,false);
  assert.equal(f.calls.filter(c=>c.name==='knowledge_promote').length,0);
 }finally{f.cleanup();}
});
test('typed property editing retains type and parses values without inventing an entity target',async()=>{
 const value={type:'boolean',value:false};const body={...detail('one').record.body,object_value:value};delete body.object_entity_id;
 const f=await fixture({knowledge_detail:()=>({...detail('one'),record:{...detail('one').record,body}})},'L2');
 try{await f.open('one');f.input('属性值').value='true';await f.form().events.submit({preventDefault(){}});
  const write=f.calls.find(c=>c.name==='knowledge_edit');assert.deepEqual(write.args.body.object_value,{type:'boolean',value:true});
  assert.equal(Object.hasOwn(write.args.body,'object_entity_id'),false);
 }finally{f.cleanup();}
});
test('an unaccepted L2 candidate remains editable with zero acceptance revision',async()=>{
 const f=await fixture({knowledge_detail:a=>({...detail(a.assertion_id),acceptance:null,review:{assertion_revision:1,status:'unassessed'}})},'L2');
 try{await f.open('one');await f.form().events.submit({preventDefault(){}});
  const write=f.calls.find(c=>c.name==='knowledge_edit');assert.equal(write.args.expected_acceptance_revision,0);assert.equal(write.args.layer,'L2');
  assert.equal(f.messages.length,1);
 }finally{f.cleanup();}
});
test('confirmed save with failed refresh reports the two outcomes separately',async()=>{
 for(const mode of ['graph','L2']){let graphs=0,lists=0;
  const f=await fixture({knowledge_graph:()=>{if(mode==='graph'&&++graphs>1)throw Error('Private refresh error');return catalogue();},
   knowledge_list:()=>{if(++lists>1)throw Error('Private refresh error');return {items:['one','two'].map(id=>({assertion_id:id,revision:1,body:detail(id).record.body,review:{status:'verified',confidence:.9},evidence_count:1})),total:2,vectors:0};}},mode);
  try{await f.open('one');await f.form().events.submit({preventDefault(){}});
   assert.equal(f.calls.filter(c=>c.name==='knowledge_edit').length,1);assert.equal(f.dialog.open,false);
   assert.equal(f.messages.length,1);assert.match(f.messages[0],/修改已保存，视图刷新失败/);assert.doesNotMatch(f.messages[0],/Private refresh error/);
  }finally{f.cleanup();}}
});
test('a newer editor stays usable when an earlier confirmed save refresh finishes late',async()=>{
 const pending=deferred(),entered=deferred();let reads=0;
 const f=await fixture({knowledge_graph:()=>{if(++reads===2){entered.resolve();return pending.promise;}return catalogue();}});
 try{await f.open('one');const saving=f.form().events.submit({preventDefault(){}});await entered.promise;
  await f.open('two');pending.resolve(catalogue());await saving;
  assert.equal(f.dialog.open,true);assert.match(text(f.dialog),/Knowledge two/);assert.equal(f.messages.length,0);
  await f.form().events.submit({preventDefault(){}});
  assert.deepEqual(f.calls.filter(c=>c.name==='knowledge_edit').map(c=>c.args.assertion_id),['one','two']);
  assert.equal(f.messages.length,1);
 }finally{f.cleanup();}
});

test('projected graph retains original endpoint and requires explicit new-version consent',async()=>{
 const projected=()=>({...catalogue(),nodes:[{id:'canonical',name:'Canonical host',type:'host',tags:[],alias_entity_ids:['host']},catalogue().nodes[1]]});
 const f=await fixture({knowledge_graph:projected});try{await f.open('one');
  assert.equal(f.input('主体对象').value,'host');assert.ok(f.input('主体对象').children.some(n=>n.value==='host'));
  assert.match(text(f.dialog),/原 ID host → 规范对象 Canonical host/);
  const consent=f.input('我已核对原端点与规范对象，确认保存新版本');assert.ok(consent);assert.equal(Boolean(consent.checked),false);
  await f.form().events.submit({preventDefault(){}});assert.equal(f.calls.filter(c=>c.name==='knowledge_edit').length,0);
  assert.match(text(f.dialog),/请先核对原端点/);consent.checked=true;
  await f.form().events.submit({preventDefault(){}});
  const write=f.calls.find(c=>c.name==='knowledge_edit');assert.equal(write.args.body.subject_id,'host');assert.equal(write.args.body.object_entity_id,'service');assert.deepEqual(write.args.expected_entity_ids,{subject_id:'canonical',object_entity_id:'service'});assert.equal(write.args.expected_assertion_revision,1);
 }finally{f.cleanup();}
});
test('ambiguous, duplicated or canonical-overlapping aliases never enable editing',async()=>{
 const variants=[
  [{id:'canonical',name:'Canonical',type:'host',tags:[],alias_entity_ids:['host','host']},catalogue().nodes[1]],
  [{id:'canonical',name:'Canonical',type:'host',tags:[],alias_entity_ids:['host']},{id:'other',name:'Other',type:'host',tags:[],alias_entity_ids:['host']},catalogue().nodes[1]],
  [{...catalogue().nodes[0],alias_entity_ids:['service']},catalogue().nodes[1]],
  [{id:'canonical',name:'Canonical',type:'host',tags:[],alias_entity_ids:'host'},catalogue().nodes[1]],
 ];
 for(const nodes of variants){const f=await fixture({knowledge_graph:()=>({...catalogue(),nodes})});try{
  await f.open('one');assert.equal(f.input('知识内容'),undefined);await f.form().events.submit({preventDefault(){}});
  assert.equal(f.calls.filter(c=>c.name==='knowledge_edit').length,0);assert.match(text(f.dialog),/原 ID 对应关系不完整或有歧义/);
 }finally{f.cleanup();}}
});

const retainedDetail=()=>({...detail('one'),identity_interpretation:{assertion_id:'one',assertion_revision:1,endpoints:{
 subject_id:{stored_entity_id:'host',interpreted_entity_id:'original-host',pinned:true},
 object_entity_id:{stored_entity_id:'service',interpreted_entity_id:'service',pinned:false},
}}});
test('text-only edits preserve retained meaning despite a later alias redirect without new identity consent',async()=>{
 const f=await fixture({knowledge_detail:retainedDetail,knowledge_graph:()=>({...catalogue(),nodes:[
  {id:'current-host',name:'Current host',type:'host',alias_entity_ids:['host']},catalogue().nodes[1],
 ]})});try{
  await f.open('one');assert.match(text(f.dialog),/主体保留含义：original-host/);
  f.input('知识内容').value='Updated text';await f.form().events.submit({preventDefault(){}});
  const write=f.calls.find(c=>c.name==='knowledge_edit');assert.ok(write);
  assert.equal(write.args.body.subject_id,'host');assert.deepEqual(write.args.expected_entity_ids,{subject_id:'original-host',object_entity_id:'service'});
 }finally{f.cleanup();}
});
test('explicit endpoint replacement uses current identity rather than the previous retained meaning',async()=>{
 const f=await fixture({knowledge_detail:retainedDetail,knowledge_graph:()=>({...catalogue(),nodes:[
  {...catalogue().nodes[0],current_canonical_id:'current-host'},
  {id:'current-host',name:'Current host',type:'host'},catalogue().nodes[1],
 ]})});try{
  await f.open('one');f.input('主体对象').value='current-host';await f.form().events.submit({preventDefault(){}});
  const write=f.calls.find(c=>c.name==='knowledge_edit');assert.equal(write.args.expected_entity_ids.subject_id,'current-host');
 }finally{f.cleanup();}
});
test('retained metadata must match exact assertion, revision and stored endpoints before editing',async()=>{
 for(const mutate of [d=>d.assertion_id='two',d=>d.assertion_revision=2,d=>d.endpoints.subject_id.stored_entity_id='other',d=>delete d.endpoints.object_entity_id]){
  const d=retainedDetail();mutate(d.identity_interpretation);const f=await fixture({knowledge_detail:()=>d});try{
   await f.open('one');assert.equal(f.input('知识内容'),undefined);assert.match(text(f.dialog),/保留含义与当前正文或版本不匹配/);
   await f.form().events.submit({preventDefault(){}});assert.equal(f.calls.some(c=>c.name==='knowledge_edit'),false);
  }finally{f.cleanup();}
 }
});
test('L2 relation can become typed property with no retained entity field',async()=>{
 const f=await fixture({},'L2');try{await f.open('one');const shape=f.input('对象形式');shape.value='property';shape.events.change();f.input('属性类型').value='number';f.input('属性类型').events.change();f.input('属性值').value='42';
  assert.equal(f.input('目标对象').disabled,true);assert.equal(f.input('属性值').disabled,false);await f.form().events.submit({preventDefault(){}});
  const write=f.calls.find(c=>c.name==='knowledge_edit');assert.deepEqual(write.args.body.object_value,{type:'number',value:42});assert.equal(Object.hasOwn(write.args.body,'object_entity_id'),false);assert.deepEqual(write.args.expected_entity_ids,{subject_id:'host'});
 }finally{f.cleanup();}
});
test('L2 property can become existing entity without retaining typed value',async()=>{
 const body={...detail('one').record.body,object_value:{type:'string',value:'old'}};delete body.object_entity_id;
 const f=await fixture({knowledge_detail:()=>({...detail('one'),record:{...detail('one').record,body}})},'L2');try{await f.open('one');f.input('对象形式').value='entity';f.input('对象形式').events.change();f.input('目标对象').value='service';await f.form().events.submit({preventDefault(){}});
  const write=f.calls.find(c=>c.name==='knowledge_edit');assert.equal(write.args.body.object_entity_id,'service');assert.equal(Object.hasOwn(write.args.body,'object_value'),false);assert.deepEqual(write.args.expected_entity_ids,{subject_id:'host',object_entity_id:'service'});
 }finally{f.cleanup();}
});
test('invalid typed replacement never reaches a write command',async()=>{
 for(const [type,value] of [['number','true'],['number','1e999'],['boolean','1'],['boolean','{}'],['json','{"n":1e999}'],['json','{']]){
  const f=await fixture({},'L2');try{await f.open('one');f.input('对象形式').value='property';f.input('对象形式').events.change();f.input('属性类型').value=type;f.input('属性值').value=value;await f.form().events.submit({preventDefault(){}});assert.equal(f.calls.filter(c=>c.name==='knowledge_edit').length,0);assert.match(text(f.dialog),/属性值与所选类型不匹配/);
  }finally{f.cleanup();}
 }
});
test('switching object mode preserves drafts but submits only the selected shape',async()=>{
 const f=await fixture({},'L2');try{await f.open('one');f.input('对象形式').value='property';f.input('对象形式').events.change();f.input('属性值').value='draft';f.input('对象形式').value='entity';f.input('对象形式').events.change();assert.equal(f.input('属性值').value,'draft');assert.equal(f.input('属性值').disabled,true);await f.form().events.submit({preventDefault(){}});const write=f.calls.find(c=>c.name==='knowledge_edit');assert.equal(write.args.body.object_entity_id,'service');assert.equal(Object.hasOwn(write.args.body,'object_value'),false);
 }finally{f.cleanup();}
});
