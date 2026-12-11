/* Scoped storage metadata only; never requests an embedding or a rebuild. */
export function validVectorIndexStatus(value,scopeId){
 const count=n=>Number.isSafeInteger(n)&&n>=0;
 if(value?.schema!=='seraph.vector-index-status/1'||value.scope_id!==scopeId||value.read_only!==true||value.model_called!==false||value.coverage_kind!=='stored_revision_heads'||value.recall_eligibility_checked!==false||value.vector_integrity_checked!==false)return false;
 const c=value.configuration,s=value.storage;
 if(!c||!s||typeof c.configured!=='boolean'||!count(c.model_revision)||!count(c.embedding_generation)||!['total_rows','current_generation_rows','other_generation_rows'].every(k=>count(s[k]))||s.total_rows!==s.current_generation_rows+s.other_generation_rows)return false;
 if(c.configured){if(c.embedding_generation<1||c.embedding_generation>c.model_revision||!Number.isSafeInteger(c.dimensions)||c.dimensions<1||c.dimensions>65536)return false;}
 else if(c.model_revision!==0||c.embedding_generation!==0||c.dimensions!==null||s.current_generation_rows!==0)return false;
 return ['L2','L3'].every(layer=>{const r=value.layers?.[layer];return r&&['revision_heads','stored_vectors','missing_vectors'].every(k=>count(r[k]))&&r.stored_vectors+r.missing_vectors===r.revision_heads&&r.stored_vectors<=s.current_generation_rows;});
}

export async function renderVectorIndexStatus({parent,call,scopeId,element:e,button,active}){
 parent.setAttribute('aria-label','向量存储覆盖');
 const head=e('div',undefined,'panel-head'),body=e('div',undefined,'panel-body');
 let busy=false,serial=0;
 const refresh=button('刷新向量状态',()=>load());
 head.append(e('h2','向量存储覆盖'),refresh);parent.append(head,body);
 async function load(){
  if(!active()||busy)return;busy=true;refresh.disabled=true;const ticket=++serial;
  body.replaceChildren(e('p','正在读取向量存储状态。','muted'));
  try{
   const value=await call('vector_index_status',{});
   if(!active()||ticket!==serial)return;
   if(!validVectorIndexStatus(value,scopeId))throw Error('INVALID_VECTOR_STATUS');
   const c=value.configuration,s=value.storage;
   body.replaceChildren(e('p',c.configured?`已配置向量模型 · 当前代次 ${c.embedding_generation} · ${c.dimensions} 维`:'尚未配置向量模型，可在设置中配置。'));
   body.append(e('p','当前空间的存储覆盖，不随知识筛选变化。','muted'));
   const table=e('table',undefined,'data-table vector-status-table'),thead=e('thead'),tr=e('tr');
   for(const label of ['版本范围','版本数','已有向量','缺失向量'])tr.append(e('th',label));
   thead.append(tr);table.append(thead);const tbody=e('tbody');
   for(const [layer,label] of [['L2','L2 当前版本'],['L3','L3 采信记录']]){
    const row=e('tr'),r=value.layers[layer];row.setAttribute('data-vector-layer',layer);
    row.append(e('td',label),e('td',String(r.revision_heads)),e('td',String(r.stored_vectors)),e('td',String(r.missing_vectors)));tbody.append(row);
   }
   table.append(tbody);const scroll=e('div',undefined,'vector-status-scroll');scroll.append(table);body.append(scroll,
    e('p',`总存储 ${s.total_rows} 条 · 当前代次 ${s.current_generation_rows} 条 · 历史代次 ${s.other_generation_rows} 条。各层可共用向量，总存储包含历史版本。`,'muted'),
    e('p','已有向量只表示已存储；召回仍需通过来源、审核和有效期检查。','muted'));
  }catch{
   if(active()&&ticket===serial)body.replaceChildren(e('p','向量状态读取失败，未显示数量。可刷新重试。','error'));
  }finally{busy=false;if(active()&&ticket===serial)refresh.disabled=false;}
 }
 await load();
}
