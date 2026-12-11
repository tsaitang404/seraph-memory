// Name aliases are weak search hints, independent of strong identity redirects.
function same(a,b){
 if(a===b)return true;
 if(!a||!b||typeof a!=='object'||typeof b!=='object'||Array.isArray(a)!==Array.isArray(b))return false;
 if(Array.isArray(a))return a.length===b.length&&a.every((item,i)=>same(item,b[i]));
 const names=Object.keys(a).sort();
 return same(names,Object.keys(b).sort())&&names.every(name=>same(a[name],b[name]));
}
const clone=value=>JSON.parse(JSON.stringify(value));
const revision=value=>Number.isSafeInteger(value)&&value>=0;
const keys=(value,names)=>value&&typeof value==='object'&&!Array.isArray(value)&&same(Object.keys(value).sort(),[...names].sort());
function aliases(value){
 return Array.isArray(value)&&value.length<=128&&value.every(row=>keys(row,['normalized_alias','display_alias'])&&typeof row.normalized_alias==='string'&&row.normalized_alias.length>0&&typeof row.display_alias==='string'&&row.display_alias.length>0&&Array.from(row.display_alias).length<=200)&&new Set(value.map(row=>row.normalized_alias)).size===value.length;
}
function snapshot(value,id){
 if(!keys(value,['entity_id','revision','aliases'])||value.entity_id!==id||!revision(value.revision)||!aliases(value.aliases)||(value.revision===0&&value.aliases.length))throw Error('CLIENT_RESPONSE_INVALID');
 return clone(value);
}
const safeErrors=new Set(['REVISION_CONFLICT','FORBIDDEN','NOT_FOUND','CREDENTIAL_CONTENT','INPUT_INVALID','SOURCE_USE_BLOCKED','IMPORT_INTEGRITY','OPERATION_REUSED','UNAUTHENTICATED']);
async function invoke(call,name,args){
 try{return await call(name,clone(args));}
 catch(error){throw Error(safeErrors.has(error?.message)?error.message:'CLIENT_ALIAS_REQUEST_FAILED');}
}

export async function prepareEntityNameAliases(call,entityId,{operationId=crypto.randomUUID(),active=()=>true}={}){
 if(!active())throw Error('CLIENT_VIEW_INACTIVE');
 const initial=snapshot(await invoke(call,'entity_aliases_get',{entity_id:entityId}),entityId);
 let payload=null,pending=null,receipt=null;
 const exposed=clone(initial);exposed.aliases.forEach(Object.freeze);
 // Freeze the actual exposed array as well; no caller-owned state is a CAS baseline.
 Object.freeze(exposed.aliases);Object.freeze(exposed);
 return {snapshot:exposed,submit({aliases:names,reason,confirmClear=false}){
  if(!active())throw Error('CLIENT_VIEW_INACTIVE');
  if(!Array.isArray(names)||names.length>128||names.some(n=>typeof n!=='string'||!n.trim()||Array.from(n).length>200)||typeof reason!=='string'||!reason.trim())throw Error('CLIENT_ALIAS_INPUT_INVALID');
  if(initial.aliases.length&&names.length===0&&confirmClear!==true)throw Error('CLIENT_ALIAS_CLEAR_CONFIRM');
  const proposed={entity_id:entityId,aliases:[...names],expected_revision:initial.revision,reason:reason.trim(),operation_id:operationId};
  if(payload&&!same(payload,proposed))throw Error('CLIENT_RETRY_CHANGED');
  if(!payload)payload=clone(proposed);
  if(!pending)pending=(async()=>{
   if(!receipt){
    const result=await invoke(call,'entity_aliases_set',payload);
    if(!keys(result,['entity_id','revision','aliases','previous_revision','previous_aliases','changed'])||result.entity_id!==entityId||!revision(result.revision)||typeof result.changed!=='boolean'||result.previous_revision!==initial.revision||!aliases(result.aliases)||!same(result.previous_aliases,initial.aliases)||result.revision!==initial.revision+Number(result.changed)||result.changed===same(result.aliases,initial.aliases))throw Error('CLIENT_RESPONSE_INVALID');
    receipt=clone(result);
   }
   // A closed/replaced editor must not issue a second read in a new scope.
   if(!active())return {saved_revision:receipt.revision,current_state:'not_read'};
   let current;
   try{
    current=snapshot(await invoke(call,'entity_aliases_get',{entity_id:entityId}),entityId);
    if(current.revision<receipt.revision||(current.revision===receipt.revision&&!same(current.aliases,receipt.aliases)))throw Error('CLIENT_RESPONSE_INVALID');
   }catch{return {saved_revision:receipt.revision,current_state:'unavailable'};}
   return {saved_revision:receipt.revision,current_revision:current.revision,current_state:current.revision===receipt.revision?'same':'changed'};
  })().finally(()=>{pending=null;});
  return pending;
 }};
}
