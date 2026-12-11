import test from 'node:test';
import assert from 'node:assert/strict';
import {prepareKnowledgeLock} from '../seraph_platform/web_assets/knowledge-lock-session.mjs';
const target={scopeId:'scope',targetKind:'entity',targetId:'one'};
const initial={schema:'seraph.knowledge-lock/1',scope_id:'scope',target_kind:'entity',target_id:'one',revision:0,source_id:null,locked:false,reason:null,read_only:true};
const current={...initial,revision:1,source_id:'lock-source',locked:true,reason:'Human hold'};
const receipt={...current,read_only:false,lock_recorded:true,knowledge_changed:false,model_called:false};
const args={locked:true,reason:'Human hold'};
const deferred=()=>{let resolve;const promise=new Promise(r=>resolve=r);return {resolve,promise};};
async function fixture({first=initial,read=()=>current,write=()=>receipt,active=()=>true,identity=target}={}){
 const calls=[];let reads=0;
 const call=async(name,params)=>{calls.push({name,args:structuredClone(params)});return name==='knowledge_lock_get'?(reads++?read():first):write(params);};
 const session=await prepareKnowledgeLock(call,identity,{active,operationId:'stable'});return {calls,session};
}
test('lock writes bind exact identity, independent CAS and stable operation then reread',async()=>{
 const f=await fixture();assert.deepEqual(await f.session.submit(args),{saved_revision:1,current_revision:1,locked:true,current_state:'same'});
 assert.deepEqual(f.calls[1],{name:'knowledge_lock_set',args:{target_kind:'entity',target_id:'one',locked:true,expected_revision:0,reason:'Human hold',operation_id:'stable'}});
 assert.ok(Object.isFrozen(f.session.snapshot));
});
test('assertion lock uses the same native protocol without inventing a new identity',async()=>{
 const identity={...target,targetKind:'assertion'},f=await fixture({identity,first:{...initial,target_kind:'assertion'},read:()=>({...current,target_kind:'assertion'}),write:()=>({...receipt,target_kind:'assertion'})});
 assert.equal((await f.session.submit(args)).locked,true);assert.equal(f.calls[1].args.target_kind,'assertion');
});
test('explicit release requires confirmation and does not change original baseline',async()=>{
 const unlocked={...current,revision:2,locked:false,reason:'Human release'};
 const f=await fixture({first:current,read:()=>unlocked,write:()=>({...receipt,...unlocked,read_only:false})});
 assert.throws(()=>f.session.submit({locked:false,reason:'Human release'}),/CLIENT_LOCK_RELEASE_CONFIRM/);assert.equal(f.calls.length,1);
 assert.equal((await f.session.submit({locked:false,reason:'Human release',confirmRelease:true})).locked,false);assert.equal(f.calls[1].args.expected_revision,1);
});
test('lost response retries only exact payload, coalesces duplicate in-flight requests',async()=>{
 let writes=0;const p=deferred(),f=await fixture({write:()=>{if(++writes===1)throw Error('Private response');return p.promise;}});
 await assert.rejects(f.session.submit(args),/CLIENT_LOCK_REQUEST_FAILED/);
 assert.throws(()=>f.session.submit({...args,reason:'Changed'}),/CLIENT_RETRY_CHANGED/);
 const a=f.session.submit(args),b=f.session.submit(args);assert.equal(a,b);p.resolve(receipt);await a;
 assert.deepEqual(f.calls.filter(c=>c.name==='knowledge_lock_set').map(c=>c.args),[f.calls[1].args,f.calls[1].args]);
});
test('old successful receipt is not current permission or current lock state',async()=>{
 const f=await fixture({read:()=>({...current,revision:2,locked:false,reason:'Released later'})});
 assert.deepEqual(await f.session.submit(args),{saved_revision:1,current_revision:2,locked:false,current_state:'changed'});
});
test('confirmed write is retained on current-read failure and is never rewritten',async()=>{
 const f=await fixture({read:()=>{throw Error('Private failure');}});
 assert.equal((await f.session.submit(args)).current_state,'unavailable');await f.session.submit(args);
 assert.equal(f.calls.filter(c=>c.name==='knowledge_lock_set').length,1);
});
test('malformed or wrong-scope reads never become unlocked editable defaults',async()=>{
 for(const first of [{...initial,scope_id:'other'},{...initial,target_kind:'assertion'},{...initial,target_id:'other'},{...initial,revision:true},{...initial,locked:true},{...current,source_id:null},{...initial,extra:true}])await assert.rejects(fixture({first}),/CLIENT_RESPONSE_INVALID/);
});
test('invalid receipts cannot confirm or trigger another read',async()=>{
 for(const bad of [{...receipt,scope_id:'other'},{...receipt,locked:false},{...receipt,revision:2},{...receipt,knowledge_changed:true},{...receipt,reason:'Different'}]){
  const f=await fixture({write:()=>bad});await assert.rejects(f.session.submit(args),/CLIENT_RESPONSE_INVALID/);assert.equal(f.calls.length,2);
 }
});
test('scope departure blocks writes and post-write rereads',async()=>{
 let active=true;const p=deferred(),f=await fixture({active:()=>active,write:()=>p.promise});
 active=false;assert.throws(()=>f.session.submit(args),/CLIENT_VIEW_INACTIVE/);active=true;
 const pending=f.session.submit(args);active=false;p.resolve(receipt);assert.equal((await pending).current_state,'not_read');assert.equal(f.calls.length,2);
});
test('blank reason and nonboolean states cannot submit',async()=>{
 const f=await fixture();for(const a of [{locked:1,reason:'Reason'},{locked:true,reason:''}])assert.throws(()=>f.session.submit(a),/CLIENT_LOCK_REASON_REQUIRED/);assert.equal(f.calls.length,1);
});
