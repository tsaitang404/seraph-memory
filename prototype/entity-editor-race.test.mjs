import test from 'node:test';
import assert from 'node:assert/strict';
import {createKnowledgeUI} from '../seraph_platform/web_assets/knowledge-ui.mjs';
class Node{
 constructor(tag,text){this.tag=tag;this.textContent=text??'';this.children=[];this.events={};this.value='';this.open=false;}
 append(...nodes){for(const n of nodes){n.parent=this;this.children.push(n);}}prepend(...nodes){for(const n of nodes)n.parent=this;this.children.unshift(...nodes);}
 replaceChildren(...nodes){this.children=[];this.append(...nodes);}contains(n){return this===n||this.children.some(c=>c.contains(n));}
 addEventListener(k,fn){this.events[k]=fn;}setAttribute(){}showModal(){this.open=true;}close(){this.open=false;}
 querySelectorAll(){return [];}querySelector(){return null;}all(){return [this,...this.children.flatMap(n=>n.all())];}
}
const deferred=()=>{let resolve,reject;const promise=new Promise((a,b)=>{resolve=a;reject=b;});return {promise,resolve,reject};};
const entity=id=>({entity_id:id,revision:1,current_revision:1,name:'Entity '+id,type_key:'host',description:'Description '+id});
const tags=id=>({entity_id:id,revision:0,tags:[]});
const text=n=>n.all().map(n=>n.textContent+' '+n.value).join(' ');
async function fixture(overrides={}){
 const view=new Node('main'),dialog=new Node('dialog'),calls=[],messages=[],previous=globalThis.document;
 globalThis.document={querySelector:selector=>selector==='#knowledge-dialog'?dialog:null};
 const call=async(name,args)=>{calls.push({name,args});if(overrides[name])return overrides[name](args);
  if(name==='knowledge_graph')return {nodes:['one','two'].map(id=>({id,name:'Entity '+id,type:'host',tags:[]})),edges:[],accepted_relationships:0};
  if(name==='graph_view_get')return {revision:0,value:null};if(name==='entity_get')return entity(args.entity_id);if(name==='graph_tags_get')return tags(args.entity_id);
  if(name==='graph_entity_edit')return {entity:{...entity(args.entity_id),revision:2,current_revision:2},tags:tags(args.entity_id)};
  if(name==='entity_aliases_get')return {entity_id:args.entity_id,revision:0,aliases:[]};
  throw Error('Unexpected '+name);
 };
 const element=(tag,value)=>new Node(tag,value),button=(label,fn)=>{const n=element('button',label);n.events.click=fn;return n;};
 const ui=createKnowledgeUI({view,call,element,button,message:value=>messages.push(value),scopeId:'scope-one',navigate(){}});await ui.renderGraph();
 return {ui,view,dialog,calls,messages,
  open(id){const stage=view.all().find(n=>n.innerHTML?.includes('knowledge-graph'));return stage.events.click({target:{closest:()=>({dataset:{action:'edit-entity',id}})}});},
  close(){dialog.close();},form(){return dialog.all().find(n=>n.tag==='form');},
  input(label){return dialog.all().find(n=>n.tag==='label'&&n.textContent===label)?.children[0];},
  cleanup(){ui.clear();globalThis.document=previous;}};
}
test('late entity reads cannot replace a newer entity editor',async()=>{
 const old=deferred(),f=await fixture({entity_get:a=>a.entity_id==='one'?old.promise:entity('two')});
 try{const pending=f.open('one');await f.open('two');old.resolve(entity('one'));await pending;
  assert.match(text(f.dialog),/Entity two/);assert.doesNotMatch(text(f.dialog),/Entity one/);
  assert.equal(f.calls.filter(c=>c.name==='graph_tags_get'&&c.args.entity_id==='one').length,0);
 }finally{f.cleanup();}
});
test('closing or leaving while reads are pending cannot reopen an editable form',async()=>{
 for(const mode of ['close','deactivate']){const pending=deferred(),f=await fixture({entity_get:()=>pending.promise});
  try{const opened=f.open('one');mode==='close'?f.close():f.ui.deactivate();pending.resolve(entity('one'));await opened;
   assert.equal(f.dialog.open,false);assert.equal(f.calls.filter(c=>c.name==='graph_tags_get').length,0);
  }finally{f.cleanup();}}
});
test('late tags cannot replace a newer dialog and stale failure remains silent',async()=>{
 for(const fail of [false,true]){const pending=deferred(),f=await fixture({graph_tags_get:a=>a.entity_id==='one'?pending.promise:tags('two')});
  try{const opened=f.open('one');await Promise.resolve();await f.open('two');fail?pending.reject(Error('Private upstream details')):pending.resolve(tags('one'));await opened;
   assert.match(text(f.dialog),/Entity two/);assert.equal(f.messages.length,0);
  }finally{f.cleanup();}}
});
test('closed loaded forms cannot send writes',async()=>{
 const f=await fixture();try{await f.open('one');const form=f.form();f.close();await form.events.submit({preventDefault(){}});
  assert.equal(f.calls.filter(c=>c.name==='graph_entity_edit').length,0);
 }finally{f.cleanup();}
});
test('old saved response cannot refresh the graph or invalidate a newer editor',async()=>{
 const saved=deferred(),f=await fixture({graph_entity_edit:()=>saved.promise});
 try{await f.open('one');const form=f.form(),submission=form.events.submit({preventDefault(){}});await f.open('two');
  const reads=f.calls.filter(c=>c.name==='knowledge_graph').length;saved.resolve({entity:{...entity('one'),revision:2,current_revision:2},tags:tags('one')});await submission;
  assert.equal(f.calls.filter(c=>c.name==='knowledge_graph').length,reads);assert.match(text(f.dialog),/Entity two/);assert.equal(f.messages.length,0);assert.equal(f.dialog.open,true);
 }finally{f.cleanup();}
});
test('mismatched identity or revisions never become editable snapshots',async()=>{
 const cases=[{entity_get:()=>entity('wrong')},{entity_get:()=>({...entity('one'),current_revision:2})},
  {graph_tags_get:()=>tags('wrong')},{graph_tags_get:()=>({...tags('one'),revision:true})},
  {graph_tags_get:()=>({...tags('one'),tags:[{}]})}];
 for(const overrides of cases){const f=await fixture(overrides);try{await f.open('one');
  assert.match(text(f.dialog),/身份、版本不匹配/);assert.equal(f.input('名称'),undefined);
  await f.form().events.submit({preventDefault(){}});assert.equal(f.calls.filter(c=>c.name==='graph_entity_edit').length,0);
 }finally{f.cleanup();}}
});
test('active read failure clears old data and hides raw provider errors',async()=>{
 const f=await fixture({graph_tags_get:()=>{throw Error('Private upstream details');}});
 try{await f.open('one');assert.match(text(f.dialog),/实体或标签读取失败/);assert.doesNotMatch(text(f.dialog),/Private upstream|Entity one/);assert.equal(f.input('名称'),undefined);
 }finally{f.cleanup();}
});
test('one in-flight save keeps exact target and revisions despite duplicate submission',async()=>{
 const saved=deferred(),f=await fixture({graph_entity_edit:()=>saved.promise});
 try{await f.open('one');const form=f.form();f.input('名称').value='Original submitted name';
  const first=form.events.submit({preventDefault(){}});f.input('名称').value='Changed while pending';
  await form.events.submit({preventDefault(){}});const writes=f.calls.filter(c=>c.name==='graph_entity_edit');assert.equal(writes.length,1);
  assert.equal(writes[0].args.entity_id,'one');assert.equal(writes[0].args.expected_revision,1);assert.equal(writes[0].args.expected_tags_revision,0);
  assert.equal(writes[0].args.name,'Original submitted name');assert.ok(writes[0].args.operation_id);
  saved.resolve({entity:{...entity('one'),revision:2,current_revision:2},tags:tags('one')});await first;
  assert.equal(f.messages.length,1);assert.equal(f.dialog.open,false);
  await form.events.submit({preventDefault(){}});assert.equal(f.calls.filter(c=>c.name==='graph_entity_edit').length,1);
 }finally{f.cleanup();}
});
test('mismatched save receipt stays unconfirmed and does not refresh knowledge',async()=>{
 const f=await fixture({graph_entity_edit:()=>({entity:entity('wrong'),tags:tags('one')})});
 try{await f.open('one');const reads=f.calls.filter(c=>c.name==='knowledge_graph').length;
  await f.form().events.submit({preventDefault(){}});
  assert.equal(f.calls.filter(c=>c.name==='knowledge_graph').length,reads);assert.equal(f.messages.length,0);
  assert.match(text(f.dialog),/保存结果无法核实/);assert.equal(f.dialog.open,true);
 }finally{f.cleanup();}
});
test('deactivation only closes a dialog owned by this controller',async()=>{
 const f=await fixture();try{await f.open('one');const other=new Node('form','Other view');f.dialog.replaceChildren(other);
  f.ui.deactivate();assert.equal(f.dialog.open,true);assert.equal(f.dialog.children[0],other);
 }finally{f.cleanup();}
});
test('confirmed entity save remains distinct from a failed graph refresh',async()=>{
 let reads=0;const f=await fixture({knowledge_graph:()=>{if(++reads>1)throw Error('Private refresh details');return {nodes:['one','two'].map(id=>({id,name:'Entity '+id,type:'host',tags:[]})),edges:[],accepted_relationships:0};}});
 try{await f.open('one');await f.form().events.submit({preventDefault(){}});
  assert.equal(f.dialog.open,false);assert.equal(f.calls.filter(c=>c.name==='graph_entity_edit').length,1);
  assert.equal(f.messages.length,1);assert.match(f.messages[0],/修改已保存，视图刷新失败/);assert.doesNotMatch(f.messages[0],/Private refresh details/);
 }finally{f.cleanup();}
});

const aliasNames='名称别名（每行一个，最多 128 个）';
const clickAliases=f=>f.dialog.all().find(n=>n.tag==='button'&&n.textContent==='名称别名').events.click();
const aliasRow=name=>({normalized_alias:name.toLowerCase(),display_alias:name});
test('native name aliases open independently and preserve comma-containing names',async()=>{
 let saved=false;const f=await fixture({entity_aliases_get:()=>({entity_id:'one',revision:saved?1:0,aliases:saved?[aliasRow('Name, with comma')]:[]}),entity_aliases_set:a=>{saved=true;return {entity_id:'one',revision:1,aliases:[aliasRow(a.aliases[0])],previous_revision:0,previous_aliases:[],changed:true};}});
 try{await f.open('one');await clickAliases(f);f.input(aliasNames).value='Name, with comma';f.input('修改原因').value='Reviewed';await f.form().events.submit({preventDefault(){}});
  assert.equal(f.dialog.open,false);assert.match(f.messages[0],/当前版本已核对/);
  const writes=f.calls.filter(c=>c.name==='entity_aliases_set');assert.equal(writes.length,1);assert.deepEqual(writes[0].args.aliases,['Name, with comma']);assert.equal(writes[0].args.expected_revision,0);
  assert.equal(f.calls.filter(c=>c.name==='graph_entity_edit').length,0);
 }finally{f.cleanup();}
});
test('name alias read failures hide details and do not expose a clearing form',async()=>{
 const f=await fixture({entity_aliases_get:()=>{throw Error('Private alias data');}});
 try{await f.open('one');await clickAliases(f);assert.match(text(f.dialog),/名称别名读取失败/);assert.doesNotMatch(text(f.dialog),/Private alias/);assert.equal(f.input(aliasNames),undefined);assert.equal(f.calls.filter(c=>c.name==='entity_aliases_set').length,0);}finally{f.cleanup();}
});
test('late alias read cannot replace another entity editor',async()=>{
 const p=deferred(),f=await fixture({entity_aliases_get:()=>p.promise});
 try{await f.open('one');const old=clickAliases(f);await f.open('two');p.resolve({entity_id:'one',revision:1,aliases:[aliasRow('Old private name')]});await old;
  assert.match(text(f.dialog),/Entity two/);assert.doesNotMatch(text(f.dialog),/Old private name/);
 }finally{f.cleanup();}
});
test('closing or deactivating a loaded alias editor blocks submission',async()=>{
 for(const mode of ['close','deactivate']){const f=await fixture();try{await f.open('one');await clickAliases(f);const form=f.form();f.input(aliasNames).value='Name';f.input('修改原因').value='Reviewed';mode==='close'?f.close():f.ui.deactivate();await form.events.submit({preventDefault(){}});assert.equal(f.calls.filter(c=>c.name==='entity_aliases_set').length,0);}finally{f.cleanup();}}
});
test('late alias write does not reread or alter a newer editor',async()=>{
 const p=deferred(),f=await fixture({entity_aliases_set:()=>p.promise});
 try{await f.open('one');await clickAliases(f);f.input(aliasNames).value='Name';f.input('修改原因').value='Reviewed';const saving=f.form().events.submit({preventDefault(){}});await f.open('two');p.resolve({entity_id:'one',revision:1,aliases:[aliasRow('Name')],previous_revision:0,previous_aliases:[],changed:true});await saving;
  assert.match(text(f.dialog),/Entity two/);assert.equal(f.messages.length,0);assert.equal(f.calls.filter(c=>c.name==='entity_aliases_get').length,1);
 }finally{f.cleanup();}
});
test('clear checkbox and independent revision reach only alias write',async()=>{
 let saved=false;const f=await fixture({entity_aliases_get:()=>({entity_id:'one',revision:saved?4:3,aliases:saved?[]:[aliasRow('Old')]}),entity_aliases_set:()=>{saved=true;return {entity_id:'one',revision:4,aliases:[],previous_revision:3,previous_aliases:[aliasRow('Old')],changed:true};}});
 try{await f.open('one');await clickAliases(f);f.input(aliasNames).value='';f.input('修改原因').value='Clear reviewed names';await f.form().events.submit({preventDefault(){}});assert.equal(f.calls.filter(c=>c.name==='entity_aliases_set').length,0);assert.match(text(f.dialog),/请勾选确认/);
  f.input('确认清空全部现有名称别名').checked=true;await f.form().events.submit({preventDefault(){}});assert.equal(f.calls.find(c=>c.name==='entity_aliases_set').args.expected_revision,3);assert.equal(f.dialog.open,false);
 }finally{f.cleanup();}
});

const lockPacket=(revision=0,locked=false)=>({schema:'seraph.knowledge-lock/1',scope_id:'scope-one',target_kind:'entity',target_id:'one',revision,locked,source_id:revision?'lock-source':null,reason:revision?'Human hold':null,read_only:true});
const openLock=f=>f.dialog.all().find(n=>n.tag==='button'&&n.textContent==='自动修改锁').events.click();
test('entity lock editor uses independent metadata and never edits the entity',async()=>{
 let saved=false;const f=await fixture({knowledge_lock_get:()=>lockPacket(saved?1:0,saved),knowledge_lock_set:()=>{saved=true;return {...lockPacket(1,true),read_only:false,lock_recorded:true,knowledge_changed:false,model_called:false};}});
 try{await f.open('one');await openLock(f);f.input('禁止自动修改此对象').checked=true;f.input('锁修改原因').value='Human hold';await f.form().events.submit({preventDefault(){}});
  assert.equal(f.dialog.open,false);assert.match(f.messages[0],/当前已锁定/);assert.equal(f.calls.filter(c=>c.name==='graph_entity_edit').length,0);assert.equal(f.calls.find(c=>c.name==='knowledge_lock_set').args.target_id,'one');
 }finally{f.cleanup();}
});
test('failed or wrong-scope lock reads cannot render an unlocked control',async()=>{
 for(const read of [()=>{throw Error('Private lock details');},()=>({...lockPacket(),scope_id:'other'})]){
  const f=await fixture({knowledge_lock_get:read});try{await f.open('one');await openLock(f);assert.match(text(f.dialog),/当前锁读取失败/);assert.doesNotMatch(text(f.dialog),/Private lock/);assert.equal(f.input('禁止自动修改此对象'),undefined);}finally{f.cleanup();}
 }
});
test('late lock responses cannot replace a different entity editor',async()=>{
 const p=deferred(),f=await fixture({knowledge_lock_get:()=>p.promise});try{await f.open('one');const old=openLock(f);await f.open('two');p.resolve(lockPacket());await old;assert.match(text(f.dialog),/Entity two/);assert.equal(f.input('禁止自动修改此对象'),undefined);}finally{f.cleanup();}
});
