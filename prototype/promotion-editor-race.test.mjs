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
 protected_content:false,held:false,review:{assertion_id:id,assertion_revision:1,status:'verified',confidence:.9,review_revision:1},
 acceptance:{revision:1,accepted_revision:1,status:'accepted'},evidence:[{source_id:'source-'+id,source_revision:1,current_revision:1,system:'fixture',preview:'Evidence '+id}],history:[]});
const text=n=>n.all().map(n=>n.textContent+' '+n.value).join(' ');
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
  open(id,label='晋升检查'){if(mode==='L2')return view.all().filter(n=>n.textContent===label)[id==='one'?0:1].events.click();
   const stage=view.all().find(n=>n.innerHTML?.includes('knowledge-graph'));return stage.events.click({target:{closest:()=>({dataset:{action:'correct',id:id+':1'}})}});},
  form(){return dialog.all().find(n=>n.tag==='form');},input(label){return dialog.all().find(n=>n.tag==='label'&&n.textContent===label)?.children[0];},
  cleanup(){ui.clear();globalThis.document=previous;}};
}

const report=id=>({assertion_id:id,assertion_revision:1,current_revision:1,enabled:true,ready:true,reasons:[],independent_sources:2});
const receipt=id=>({action:'accepted',report:report(id),acceptance:{assertion_id:id,accepted_revision:1,acceptance_revision:2,status:'accepted'}});
const setup=extra=>fixture({promotion_check:a=>report(a.assertion_id),knowledge_promote:a=>receipt(a.assertion_id),...extra},'L2');
test('old promotion reads cannot replace newer windows at either read boundary',async()=>{
 for(const stage of ['knowledge_detail','promotion_check']){
  const pending=deferred(),f=await setup({[stage]:a=>a.assertion_id==='one'?pending.promise:stage==='knowledge_detail'?detail('two'):report('two')});
  try{const old=f.open('one');await f.open('two');pending.resolve(stage==='knowledge_detail'?detail('one'):report('one'));await old;assert.match(text(f.dialog),/Knowledge two/);assert.doesNotMatch(text(f.dialog),/Knowledge one/);}finally{f.cleanup();}
 }
});
test('closing loading window cannot reopen promotion form',async()=>{
 const pending=deferred(),f=await setup({promotion_check:()=>pending.promise});try{const old=f.open('one');f.dialog.close();pending.resolve(report('one'));await old;assert.equal(f.dialog.open,false);}finally{f.cleanup();}
});
test('mismatched identity or report versions and held records cannot promote',async()=>{
 for(const extra of [{knowledge_detail:()=>detail('two')},{knowledge_detail:()=>({...detail('one'),held:true})},{promotion_check:()=>({...report('one'),current_revision:2})}]){
  const f=await setup(extra);try{await f.open('one');await f.form().events.submit({preventDefault(){}});assert.equal(f.calls.some(c=>c.name==='knowledge_promote'),false);}finally{f.cleanup();}
 }
});
test('promotion pins both versions and prevents duplicate pending submissions',async()=>{
 const pending=deferred(),f=await setup({knowledge_promote:()=>pending.promise});try{await f.open('one');const form=f.form(),saving=form.events.submit({preventDefault(){}});await form.events.submit({preventDefault(){}});
  const calls=f.calls.filter(c=>c.name==='knowledge_promote');assert.equal(calls.length,1);assert.equal(calls[0].args.expected_assertion_revision,1);assert.equal(calls[0].args.expected_acceptance_revision,1);
  pending.resolve(receipt('one'));await saving;assert.deepEqual(f.messages,['已晋升到 L3。']);
 }finally{f.cleanup();}
});
test('older promotion completion cannot close or refresh newer window',async()=>{
 const pending=deferred(),f=await setup({knowledge_promote:()=>pending.promise});try{await f.open('one');const saving=f.form().events.submit({preventDefault(){}});await f.open('two');const reads=f.calls.filter(c=>c.name==='knowledge_list').length;
  pending.resolve(receipt('one'));await saving;assert.equal(f.dialog.open,true);assert.match(text(f.dialog),/Knowledge two/);assert.equal(f.messages.length,0);assert.equal(f.calls.filter(c=>c.name==='knowledge_list').length,reads);
 }finally{f.cleanup();}
});
test('wrong promotion receipt cannot claim acceptance',async()=>{
 const f=await setup({knowledge_promote:()=>receipt('two')});try{await f.open('one');await f.form().events.submit({preventDefault(){}});assert.equal(f.messages.length,0);assert.match(text(f.dialog),/保存结果无法核实/);}finally{f.cleanup();}
});
test('policy changes are shown as blocked rather than success',async()=>{
 const f=await setup({knowledge_promote:()=>({action:'blocked',report:{...report('one'),ready:false,reasons:['SOURCE_UNVERIFIED']}})});try{await f.open('one');await f.form().events.submit({preventDefault(){}});assert.match(f.messages[0],/未晋升/);}finally{f.cleanup();}
});
