import test from 'node:test';
import assert from 'node:assert/strict';
import {prepareWithdrawal} from '../seraph_platform/web_assets/knowledge-withdrawal.mjs';
const plan={impact:{active_jobs:{},known_evidence_refs:1,related_entities:2,stored_vectors:0},schema:'seraph.knowledge-withdrawal/1',assertion_id:'claim',target_assertion_revision:1,network_request_made:false,physical_deletion_performed:false,source_and_history_preserved:true,assertion_revision:2,acceptance_revision:1,plan_digest:'a'.repeat(64),already_retracted:false};
const receipt=(retracted=true)=>({receipt:{acceptance:{assertion_id:'claim',accepted_revision:1,acceptance_revision:2,status:'retracted'}},current:{assertion_id:'claim',assertion_revision:2,acceptance_revision:retracted?2:3,acceptance_status:retracted?'retracted':'accepted'},current_state_is_retracted:retracted});
test('preview is read-only; duplicate in-flight submissions share one operation',async()=>{
 const calls=[];let resolve;const result=new Promise(r=>resolve=r);
 const session=await prepareWithdrawal(async(name,args)=>{calls.push({name,args});return name.endsWith('preview')?plan:result;},'claim',{operationId:'stable'});
 assert.equal(calls.length,1);const a=session.submit('Reviewed reason'),b=session.submit('Changed reason');assert.equal(a,b);assert.equal(calls.length,2);
 assert.deepEqual(calls[1].args,{assertion_id:'claim',expected_assertion_revision:2,expected_acceptance_revision:1,plan_digest:plan.plan_digest,reason:'Reviewed reason',operation_id:'stable'});
 resolve(receipt());assert.equal((await a).current_state_is_retracted,true);
});
test('ambiguous response is never automatically retried; explicit retry keeps exact original input',async()=>{
 const submissions=[];const session=await prepareWithdrawal(async(name,args)=>{if(name.endsWith('preview'))return plan;submissions.push(args);if(submissions.length===1)throw Error('Connection lost');return receipt(false);},'claim',{operationId:'stable'});
 await assert.rejects(session.submit('Original reason'),/Connection lost/);assert.equal(submissions.length,1);
 assert.equal((await session.submit('Edited reason')).current_state_is_retracted,false);assert.deepEqual(submissions[0],submissions[1]);
});
test('already withdrawn and empty reason cannot send writes',async()=>{
 for(const already_retracted of [true,false]){let calls=0;const session=await prepareWithdrawal(async()=>{calls++;return {...plan,already_retracted};},'claim',{operationId:'stable'});assert.throws(()=>session.submit(' '));assert.equal(calls,1);}
});

import {createKnowledgeUI} from '../seraph_platform/web_assets/knowledge-ui.mjs';
class Node{
 constructor(tag,text){this.tag=tag;this.textContent=text??'';this.children=[];this.events={};this.value='';this.open=false;}
 append(...nodes){for(const n of nodes){n.parent=this;this.children.push(n);}}
 prepend(n){n.parent=this;this.children.unshift(n);}
 replaceChildren(...nodes){this.children=[];this.append(...nodes);}
 contains(n){return this===n||this.children.some(c=>c.contains(n));}
 addEventListener(event,handler){this.events[event]=handler;}
 setAttribute(){}
 showModal(){this.open=true;}
 close(){this.open=false;}
 all(){return [this,...this.children.flatMap(c=>c.all())];}
}
function fixture(extra={}){
 const view=new Node('main'),dialog=new Node('dialog'),submissions=[],messages=[];let resolve;
 const pending=new Promise(r=>resolve=r);
 const item={assertion_id:'claim',revision:2,body:{text:'Fictional claim',kind:'fact'},review:{status:'verified',confidence:.9},acceptance_status:'accepted',accepted_revision:1};
 const call=async(name,args)=>{if(extra[name])return extra[name](args);if(name==='knowledge_list')return {items:[item],total:1,vectors:0};if(name==='knowledge_withdraw_preview')return {...plan,impact:{active_jobs:{},known_evidence_refs:1,related_entities:2,stored_vectors:0}};if(name==='knowledge_withdraw_apply'){submissions.push(args);return pending;}throw Error(name);};
 const element=(tag,text)=>new Node(tag,text),button=(text,action)=>{const b=element('button',text);b.events.click=action;return b;};
 const previous=globalThis.document;globalThis.document={querySelector:()=>dialog};
 const ui=createKnowledgeUI({view,call,element,button,message:text=>messages.push(text),navigate(){}});
 return {ui,view,dialog,submissions,messages,resolve,cleanup(){globalThis.document=previous;},async open(){await view.all().find(n=>n.textContent==='撤回知识').events.click();const form=dialog.children[0];dialog.all().find(n=>n.tag==='textarea').value='Human-reviewed reason';dialog.all().find(n=>n.type==='checkbox').checked=true;return form;}};
}
test('stale withdrawal form cannot submit after page deactivation',async()=>{
 const f=fixture();try{await f.ui.renderL2();const form=await f.open();f.ui.deactivate();await form.events.submit({preventDefault(){}});assert.equal(f.submissions.length,0);}finally{f.cleanup();}
});
test('an old in-flight withdrawal cannot close a replacement dialog or show a stale result',async()=>{
 const f=fixture();try{await f.ui.renderL2();const old=await f.open();const first=old.events.submit({preventDefault(){}});await old.events.submit({preventDefault(){}});assert.equal(f.submissions.length,1);const replacement=await f.open();assert.notEqual(old,replacement);f.resolve(receipt());await first;assert.equal(f.dialog.open,true);assert.equal(f.dialog.children[0],replacement);assert.equal(f.messages.length,0);}finally{f.cleanup();}
});

test('withdrawal loading cannot reopen a closed window or overwrite another preview',async()=>{
 for(const mode of ['close','replace']){
  let resolve,count=0;const pending=new Promise(r=>resolve=r),f=fixture({knowledge_withdraw_preview:()=>++count===1?pending:{...plan,already_retracted:false}});
  try{await f.ui.renderL2();const first=f.view.all().find(n=>n.textContent==='撤回知识').events.click();
   if(mode==='close')f.dialog.close();else await f.open();const window=f.dialog.children[0];resolve(plan);await first;
   assert.equal(f.dialog.children[0],window);assert.equal(f.dialog.open,mode==='replace');
  }finally{f.cleanup();}
 }
});
test('wrong preview identities and malformed plans never expose a submit session',async()=>{
 for(const patch of [{assertion_id:'other'},{assertion_revision:0},{target_assertion_revision:3},{plan_digest:'invalid'},{physical_deletion_performed:true},{impact:null}]){
  await assert.rejects(prepareWithdrawal(async()=>({...plan,...patch}),'claim'),/CLIENT_RESPONSE_INVALID/);
 }
});
test('invalid receipts are not acknowledged and retries preserve original operation',async()=>{
 const inputs=[];const session=await prepareWithdrawal(async(name,args)=>{if(name.endsWith('preview'))return plan;inputs.push(args);return {...receipt(),current:{...receipt().current,assertion_id:'other'}};},'claim',{operationId:'stable'});
 await assert.rejects(session.submit('Original'),/CLIENT_RESPONSE_INVALID/);await assert.rejects(session.submit('Changed'),/CLIENT_RESPONSE_INVALID/);assert.deepEqual(inputs[0],inputs[1]);
});
