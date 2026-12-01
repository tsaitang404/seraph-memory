/* Scope preference is not authority. Every request remains server-authorized. */
export class ScopeChangedError extends Error {constructor(){super('查看空间已变化，请在当前空间重新操作。');this.name='ScopeChangedError';}}
export function createScopeSession(request){
 let revision=0,current=null;
 function clear(){revision++;current=null;}
 function select(identity,scopeId,availableIds){
  if(!identity||!Array.isArray(identity.scope_ids)||!identity.scope_ids.includes(scopeId)||!availableIds.includes(scopeId))throw Error('当前账号无法查看该空间。');
  const version=++revision;
  const active=()=>current===context&&revision===version;
  const check=()=>{if(!active())throw new ScopeChangedError();};
  const context={scopeId,identity,active,request:async(path,data)=>{check();try{const value=await request(path,data,active);check();return value;}catch(error){check();throw error;}},
   call:async(name,args={})=>{check();if(!args||typeof args!=='object'||Array.isArray(args)||Object.hasOwn(args,'scope_id'))throw Error('空间由当前页面确定，请重新打开操作。');const result=await context.request('/api/call',{name,arguments:{...args,scope_id:scopeId}});return result.result;}};
  current=context;return context;
 }
 return {select,clear,get current(){return current;}};
}
export function savedScope(storage,username,availableIds){try{const value=storage.getItem('seraph.selected-scope/'+username);return availableIds.includes(value)?value:availableIds[0]??null;}catch{return availableIds[0]??null;}}
export function saveScope(storage,username,scopeId){try{storage.setItem('seraph.selected-scope/'+username,scopeId);}catch{/* Selection remains usable when browser storage is unavailable. */}}
