import test from 'node:test';
import assert from 'node:assert/strict';
import {prepareEntityNameAliases} from '../seraph_platform/web_assets/entity-name-aliases.mjs';
const row=name=>({normalized_alias:name.toLowerCase(),display_alias:name});
const empty={entity_id:'one',revision:0,aliases:[]};
const next={entity_id:'one',revision:1,aliases:[row('Name, with comma')]};
const receipt={...next,previous_revision:0,previous_aliases:[],changed:true};
const args={aliases:['Name, with comma'],reason:'Reviewed name'};
const deferred=()=>{let resolve;const promise=new Promise(r=>{resolve=r;});return {promise,resolve};};
async function fixture({initial=empty,write=()=>receipt,read=()=>next,active=()=>true}={}){
 const calls=[];let reads=0;
 const call=async(name,params)=>{calls.push({name,params:structuredClone(params)});return name==='entity_aliases_get'?(reads++?read():initial):write(params);};
 const session=await prepareEntityNameAliases(call,'one',{operationId:'stable',active});return {session,calls};
}
test('native alias CAS and comma-containing spelling are preserved, current state reread',async()=>{
 const f=await fixture();const result=await f.session.submit(args);
 assert.deepEqual(result,{saved_revision:1,current_revision:1,current_state:'same'});
 assert.deepEqual(f.calls.map(c=>c.name),['entity_aliases_get','entity_aliases_set','entity_aliases_get']);
 assert.deepEqual(f.calls[1].params,{entity_id:'one',aliases:args.aliases,reason:args.reason,expected_revision:0,operation_id:'stable'});
 assert.ok(Object.isFrozen(f.session.snapshot));assert.ok(Object.isFrozen(f.session.snapshot.aliases));
});
test('JSON member order differs between stored receipts and native source reads',async()=>{
 const reversed={display_alias:'Name, with comma',normalized_alias:'name, with comma'};
 const f=await fixture({read:()=>({...next,aliases:[reversed]})});
 assert.equal((await f.session.submit(args)).current_state,'same');
 const initial={...next,aliases:[reversed]};
 const g=await fixture({initial,write:()=>({...next,previous_revision:1,previous_aliases:next.aliases,changed:false})});
 assert.equal((await g.session.submit(args)).current_state,'same');
});
test('baseline and exposed snapshot cannot be mutated to change the CAS basis',async()=>{
 const initial=structuredClone(next),f=await fixture({initial,write:()=>({...next,previous_revision:1,previous_aliases:next.aliases,changed:false})});
 initial.revision=900;initial.aliases=[];
 assert.throws(()=>{f.session.snapshot.aliases[0].display_alias='Other';},TypeError);
 assert.equal((await f.session.submit(args)).saved_revision,1);
 assert.equal(f.calls[1].params.expected_revision,1);
});
test('clear requires explicit confirmation and retains exact old baseline',async()=>{
 const f=await fixture({initial:next,write:()=>({...empty,revision:2,previous_revision:1,previous_aliases:next.aliases,changed:true}),read:()=>({...empty,revision:2})});
 assert.throws(()=>f.session.submit({aliases:[],reason:'Clear'}),/CLIENT_ALIAS_CLEAR_CONFIRM/);
 assert.equal(f.calls.length,1);
 assert.equal((await f.session.submit({aliases:[],reason:'Clear',confirmClear:true})).current_state,'same');
});
test('lost write response retries same operation and payload, never duplicates in flight',async()=>{
 let writes=0;const pending=deferred(),f=await fixture({write:()=>{if(++writes===1)throw Error('Private network details');return pending.promise;}});
 await assert.rejects(f.session.submit(args),/^Error: CLIENT_ALIAS_REQUEST_FAILED$/);
 assert.throws(()=>f.session.submit({...args,reason:'Different'}),/CLIENT_RETRY_CHANGED/);
 const first=f.session.submit(args),second=f.session.submit(args);assert.equal(first,second);
 pending.resolve(receipt);await first;
 assert.deepEqual(f.calls.filter(c=>c.name==='entity_aliases_set').map(c=>c.params),[f.calls[1].params,f.calls[1].params]);
});
test('historical receipt is not current state when aliases have changed later',async()=>{
 const f=await fixture({read:()=>({...next,revision:2,aliases:[row('Later')]})});
 assert.deepEqual(await f.session.submit(args),{saved_revision:1,current_revision:2,current_state:'changed'});
});
test('confirmed write and failed current read stays saved, does not write again',async()=>{
 const f=await fixture({read:()=>{throw Error('Private stopped data');}});
 assert.deepEqual(await f.session.submit(args),{saved_revision:1,current_state:'unavailable'});
 await f.session.submit(args);assert.equal(f.calls.filter(c=>c.name==='entity_aliases_set').length,1);
});
test('deactivation before submission prevents writes and after write prevents cross-scope reread',async()=>{
 let active=true;const p=deferred(),f=await fixture({active:()=>active,write:()=>p.promise});
 active=false;assert.throws(()=>f.session.submit(args),/CLIENT_VIEW_INACTIVE/);assert.equal(f.calls.length,1);
 active=true;const saving=f.session.submit(args);active=false;p.resolve(receipt);
 assert.equal((await saving).current_state,'not_read');assert.equal(f.calls.length,2);
});
test('bad or stopped initial read never becomes an empty editable baseline',async()=>{
 for(const value of [{...empty,entity_id:'wrong'},{...empty,revision:true},{...empty,revision:0,aliases:[row('Name')]},{...empty,aliases:[{}]},{...next,aliases:[row('Name'),row('NAME')]}]){
  await assert.rejects(prepareEntityNameAliases(async()=>value,'one'),/CLIENT_RESPONSE_INVALID/);
 }
 await assert.rejects(prepareEntityNameAliases(async()=>{throw Error('SOURCE_USE_BLOCKED');},'one'),/SOURCE_USE_BLOCKED/);
});
test('invalid receipts never trigger current reread or confirmation',async()=>{
 for(const invalid of [{...receipt,entity_id:'wrong'},{...receipt,revision:2},{...receipt,changed:false},{...receipt,previous_aliases:[row('Other')]},{...receipt,aliases:[{}]}]){
  const f=await fixture({write:()=>invalid});await assert.rejects(f.session.submit(args),/CLIENT_RESPONSE_INVALID/);assert.equal(f.calls.length,2);
 }
});
test('same-version mismatches and older current heads stay unconfirmed',async()=>{
 for(const current of [empty,{...next,aliases:[row('Wrong')]}]){
  const f=await fixture({read:()=>current});assert.equal((await f.session.submit(args)).current_state,'unavailable');
 }
});
test('bad input and capacity fail without a write',async()=>{
 const f=await fixture();
 for(const change of [{aliases:['']},{aliases:Array(129).fill('x')},{aliases:['x'.repeat(201)]},{reason:''},{aliases:[{}]}])assert.throws(()=>f.session.submit({...args,...change}),/CLIENT_ALIAS_INPUT_INVALID/);
 assert.equal(f.calls.length,1);
});
