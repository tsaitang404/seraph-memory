// Sticky automatic-edit metadata; never an access grant or manual-edit ban.
const copy=v=>JSON.parse(JSON.stringify(v));
const fields=['schema','scope_id','target_kind','target_id','revision','source_id','locked','reason','read_only'];
const exact=(v,names)=>v&&typeof v==='object'&&!Array.isArray(v)&&Object.keys(v).sort().join('|')===[...names].sort().join('|');
function valid(v,target,write=false){
 if(!exact(v,write?[...fields,'lock_recorded','knowledge_changed','model_called']:fields)||v.schema!=='seraph.knowledge-lock/1'||v.scope_id!==target.scopeId||v.target_kind!==target.targetKind||v.target_id!==target.targetId||!Number.isSafeInteger(v.revision)||v.revision<0||typeof v.locked!=='boolean'||v.read_only!==!write)throw Error('CLIENT_RESPONSE_INVALID');
 if(v.revision===0){if(write||v.locked||v.source_id!==null||v.reason!==null)throw Error('CLIENT_RESPONSE_INVALID');}
 else if(typeof v.source_id!=='string'||!v.source_id||typeof v.reason!=='string'||!v.reason)throw Error('CLIENT_RESPONSE_INVALID');
 if(write&&(v.lock_recorded!==true||v.knowledge_changed!==false||v.model_called!==false))throw Error('CLIENT_RESPONSE_INVALID');
 return copy(v);
}
const safe=new Set(['REVISION_CONFLICT','FORBIDDEN','NOT_FOUND','UNAUTHENTICATED','CREDENTIAL_CONTENT','INPUT_INVALID','IMPORT_INTEGRITY','SOURCE_USE_BLOCKED','OPERATION_REUSED']);
async function invoke(call,name,args){try{return await call(name,copy(args));}catch(e){throw Error(safe.has(e?.message)?e.message:'CLIENT_LOCK_REQUEST_FAILED');}}
export async function prepareKnowledgeLock(call,target,{active=()=>true,operationId=crypto.randomUUID()}={}){
 target=Object.freeze({...target});
 if(!['entity','assertion'].includes(target.targetKind)||typeof target.scopeId!=='string'||!target.scopeId||typeof target.targetId!=='string'||!target.targetId)throw Error('CLIENT_RESPONSE_INVALID');
 const args={target_kind:target.targetKind,target_id:target.targetId};
 if(!active())throw Error('CLIENT_VIEW_INACTIVE');
 const initial=valid(await invoke(call,'knowledge_lock_get',args),target);
 let payload=null,pending=null,receipt=null;
 return {snapshot:Object.freeze(copy(initial)),submit({locked,reason,confirmRelease=false}){
  if(!active())throw Error('CLIENT_VIEW_INACTIVE');
  if(typeof locked!=='boolean'||typeof reason!=='string'||!reason.trim())throw Error('CLIENT_LOCK_REASON_REQUIRED');
  if(initial.locked&&!locked&&confirmRelease!==true)throw Error('CLIENT_LOCK_RELEASE_CONFIRM');
  const proposed={...args,locked,expected_revision:initial.revision,reason:reason.trim(),operation_id:operationId};
  if(payload&&JSON.stringify(payload)!==JSON.stringify(proposed))throw Error('CLIENT_RETRY_CHANGED');
  if(!payload)payload=copy(proposed);
  if(!pending)pending=(async()=>{
   if(!receipt){
    const value=valid(await invoke(call,'knowledge_lock_set',payload),target,true);
    if(value.revision!==initial.revision+1||value.locked!==payload.locked||value.reason!==payload.reason||(initial.source_id&&value.source_id!==initial.source_id))throw Error('CLIENT_RESPONSE_INVALID');
    receipt=value;
   }
   if(!active())return {saved_revision:receipt.revision,current_state:'not_read'};
   try{
    const current=valid(await invoke(call,'knowledge_lock_get',args),target);
    if(current.revision<receipt.revision||current.source_id!==receipt.source_id||(current.revision===receipt.revision&&(current.locked!==receipt.locked||current.reason!==receipt.reason)))throw Error('CLIENT_RESPONSE_INVALID');
    return {saved_revision:receipt.revision,current_revision:current.revision,locked:current.locked,current_state:current.revision===receipt.revision?'same':'changed'};
   }catch{return {saved_revision:receipt.revision,current_state:'unavailable'};}
  })().finally(()=>{pending=null;});
  return pending;
 }};
}
