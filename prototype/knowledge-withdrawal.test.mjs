import test from 'node:test';
import assert from 'node:assert/strict';
import {prepareWithdrawal} from '../seraph_platform/web_assets/knowledge-withdrawal.mjs';
const plan={assertion_revision:2,acceptance_revision:1,plan_digest:'a'.repeat(64),already_retracted:false};
test('preview is read-only; duplicate in-flight submissions share one operation',async()=>{
 const calls=[];let resolve;const result=new Promise(r=>resolve=r);
 const session=await prepareWithdrawal(async(name,args)=>{calls.push({name,args});return name.endsWith('preview')?plan:result;},'claim',{operationId:'stable'});
 assert.equal(calls.length,1);const a=session.submit('Reviewed reason'),b=session.submit('Changed reason');assert.equal(a,b);assert.equal(calls.length,2);
 assert.deepEqual(calls[1].args,{assertion_id:'claim',expected_assertion_revision:2,expected_acceptance_revision:1,plan_digest:plan.plan_digest,reason:'Reviewed reason',operation_id:'stable'});
 resolve({current_state_is_retracted:true});assert.equal((await a).current_state_is_retracted,true);
});
test('ambiguous response is never automatically retried; explicit retry keeps exact original input',async()=>{
 const submissions=[];const session=await prepareWithdrawal(async(name,args)=>{if(name.endsWith('preview'))return plan;submissions.push(args);if(submissions.length===1)throw Error('Connection lost');return {receipt:{},current_state_is_retracted:false};},'claim',{operationId:'stable'});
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
function fixture(){
 const view=new Node('main'),dialog=new Node('dialog'),submissions=[],messages=[];let resolve;
 const pending=new Promise(r=>resolve=r);
 const item={assertion_id:'claim',revision:2,body:{text:'Fictional claim',kind:'fact'},review:{status:'verified',confidence:.9},acceptance_status:'accepted',accepted_revision:1};
 const call=async(name,args)=>{if(name==='knowledge_list')return {items:[item],total:1,vectors:0};if(name==='knowledge_withdraw_preview')return {...plan,impact:{active_jobs:{},known_evidence_refs:1,related_entities:2,stored_vectors:0}};if(name==='knowledge_withdraw_apply'){submissions.push(args);return pending;}throw Error(name);};
 const element=(tag,text)=>new Node(tag,text),button=(text,action)=>{const b=element('button',text);b.events.click=action;return b;};
 const previous=globalThis.document;globalThis.document={querySelector:()=>dialog};
 const ui=createKnowledgeUI({view,call,element,button,message:text=>messages.push(text),navigate(){}});
 return {ui,view,dialog,submissions,messages,resolve,cleanup(){globalThis.document=previous;},async open(){await view.all().find(n=>n.textContent==='撤回知识').events.click();const form=dialog.children[0];dialog.all().find(n=>n.tag==='textarea').value='Human-reviewed reason';dialog.all().find(n=>n.type==='checkbox').checked=true;return form;}};
}
test('stale withdrawal form cannot submit after page deactivation',async()=>{
 const f=fixture();try{await f.ui.renderL2();const form=await f.open();f.ui.deactivate();await form.events.submit({preventDefault(){}});assert.equal(f.submissions.length,0);}finally{f.cleanup();}
});
test('an old in-flight withdrawal cannot close a replacement dialog or show a stale result',async()=>{
 const f=fixture();try{await f.ui.renderL2();const old=await f.open();const first=old.events.submit({preventDefault(){}});await old.events.submit({preventDefault(){}});assert.equal(f.submissions.length,1);const replacement=await f.open();assert.notEqual(old,replacement);f.resolve({current_state_is_retracted:true});await first;assert.equal(f.dialog.open,true);assert.equal(f.dialog.children[0],replacement);assert.equal(f.messages.length,0);}finally{f.cleanup();}
});
