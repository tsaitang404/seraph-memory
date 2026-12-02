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
  open(id,label='反馈'){if(mode==='L2')return view.all().filter(n=>n.textContent===label)[id==='one'?0:1].events.click();
   const stage=view.all().find(n=>n.innerHTML?.includes('knowledge-graph'));return stage.events.click({target:{closest:()=>({dataset:{action:'correct',id:id+':1'}})}});},
  form(){return dialog.all().find(n=>n.tag==='form');},input(label){return dialog.all().find(n=>n.tag==='label'&&n.textContent===label)?.children[0];},
  cleanup(){ui.clear();globalThis.document=previous;}};
}

for(const label of ['反馈','置信度']){
 test(label+' ignores stale detail and closed loading windows',async()=>{
  const pending=deferred(),f=await fixture({knowledge_detail:a=>a.assertion_id==='one'?pending.promise:detail('two')},'L2');
  try{const old=f.open('one',label);await f.open('two',label);pending.resolve(detail('one'));await old;
   assert.match(text(f.dialog),/Knowledge two/);assert.doesNotMatch(text(f.dialog),/Knowledge one/);
  }finally{f.cleanup();}
  const read=deferred(),g=await fixture({knowledge_detail:()=>read.promise},'L2');
  try{const old=g.open('one',label);g.dialog.close();read.resolve(detail('one'));await old;assert.equal(g.dialog.open,false);}finally{g.cleanup();}
 });
 test(label+' rejects wrong identity and historical detail',async()=>{
  for(const data of [detail('two'),{...detail('one'),record:{...detail('one').record,current_revision:2}}]){
   const f=await fixture({knowledge_detail:()=>data},'L2');try{await f.open('one',label);assert.equal(f.input(label==='反馈'?'反馈依据':'评估依据'),undefined);}finally{f.cleanup();}
  }
 });
 test(label+' save cannot replace a newer window',async()=>{
  const pending=deferred(),name=label==='反馈'?'knowledge_feedback':'knowledge_assess',f=await fixture({[name]:()=>pending.promise},'L2');
  try{await f.open('one',label);f.input(label==='反馈'?'反馈依据':'评估依据').value='Checked source';
   if(label==='置信度')f.dialog.all().find(n=>n.type==='checkbox').checked=true;
   const saving=f.form().events.submit({preventDefault(){}});await f.open('two',label);
   const reads=f.calls.filter(c=>c.name==='knowledge_list').length;
   pending.resolve({});await saving;assert.equal(f.calls.filter(c=>c.name==='knowledge_list').length,reads);assert.equal(f.messages.length,0);assert.match(text(f.dialog),/Knowledge two/);
  }finally{f.cleanup();}
 });
}
test('assessment pins knowledge, review and checked current evidence and acknowledges policy promotion',async()=>{
 const f=await fixture({knowledge_assess:a=>({assertion_id:a.assertion_id,assertion_revision:1,review_revision:3,status:'needs_review',confidence:null})},'L2');
 try{await f.open('one','置信度');f.input('评估依据').value='Checked source';f.input('置信度（0–1）').value='0.95';f.dialog.all().find(n=>n.type==='checkbox').checked=true;
  await f.form().events.submit({preventDefault(){}});const args=f.calls.find(c=>c.name==='knowledge_assess').args;
  assert.equal(args.assertion_revision,1);assert.equal(args.expected_review_revision,1);assert.deepEqual(args.evidence,[{source_id:'source-one',source_revision:1}]);assert.match(f.messages[0],/自动晋升仍受策略/);
 }finally{f.cleanup();}
});
test('blank confidence and stale checked evidence cannot submit',async()=>{
 for(const stale of [false,true]){const d=detail('one');if(stale)d.evidence[0].current_revision=2;
  const f=await fixture({knowledge_detail:()=>d},'L2');try{await f.open('one','置信度');f.input('评估依据').value='Checked';f.input('置信度（0–1）').value=stale?'0.9':'';f.dialog.all().find(n=>n.type==='checkbox').checked=true;
   await f.form().events.submit({preventDefault(){}});assert.equal(f.calls.some(c=>c.name==='knowledge_assess'),false);
  }finally{f.cleanup();}
 }
});
test('malformed feedback receipt does not claim success or refresh',async()=>{
 const f=await fixture({knowledge_feedback:()=>({feedback_id:'saved',review:{...detail('two').review}})},'L2');
 try{await f.open('one');f.input('反馈依据').value='Checked';const reads=f.calls.filter(c=>c.name==='knowledge_list').length;await f.form().events.submit({preventDefault(){}});
  assert.equal(f.calls.filter(c=>c.name==='knowledge_list').length,reads);assert.equal(f.messages.length,0);assert.match(text(f.dialog),/保存结果无法核实/);
 }finally{f.cleanup();}
});
