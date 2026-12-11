/* Read-only composite execution history; references and effects are separate proofs. */
const states={queued:'排队中',running:'领取处理中',retry_wait:'等待重试',succeeded:'阶段任务完成（存储状态）',failed:'失败',cancelled:'已取消',superseded:'已失效'};
const inputs={current:'当前输入仍有效，不代表可以再次执行',stale:'原输入已失效，仅作历史查看',unavailable:'当前输入无法核实',unsupported:'历史格式暂不支持'};
const results={available:'原生历史回执已核实',not_saved:'尚无保存结果',unavailable:'保存结果无法核实',unsupported:'历史结果格式暂不支持'};
const integer=v=>Number.isSafeInteger(v)&&v>=0;
function meta(v,scope){return v&&typeof v.id==='string'&&v.id&&v.scope_id===scope&&v.kind==='knowledge.adjust-composite'&&[null,'seraph.adjustment-composite-task/1'].includes(v.format)&&Object.hasOwn(states,v.state)&&integer(v.attempts)&&integer(v.max_attempts)&&v.max_attempts>0&&typeof v.stored_result_present==='boolean';}
function page(v,scope,parent,after){
 if(v?.schema!=='seraph.adjustment-composite-children/1'||v.scope_id!==scope||v.parent_assessment_job_id!==parent||v.relation!=='stored_parent_reference'||v.relation_verified!==false||v.current_inputs_checked!==false||v.complete_graph_proven!==false||v.coverage!=='bounded_valid_json_text_references'||v.excluded_payloads!=='oversized_invalid_or_nontext_references'||v.read_only!==true||v.automatic_write_authorized!==false||v.ordering!=='id_ascending'||!Array.isArray(v.items)||v.items.length>25||typeof v.has_more!=='boolean'||v.has_more!==(v.next_after!==null))return false;
 let previous=after||'';for(const row of v.items){if(!meta(row,scope)||row.id<=previous)return false;previous=row.id;}
 return !v.has_more||(v.items.length===25&&v.next_after===previous);
}
function checked(v,scope,parent,id){
 if(v?.schema!=='seraph.adjustment-composite-detail/1'||!meta(v.task,scope)||v.task.id!==id||v.read_only!==true||v.model_called!==false||v.knowledge_changed!==false||v.automatic_write_authorized!==false||v.complete_graph_proven!==false||!Object.hasOwn(inputs,v.input_status)||!Object.hasOwn(results,v.result_state)||!Array.isArray(v.items)||v.items.length>20)return false;
 if(v.parent_assessment_job_id!==null&&v.parent_assessment_job_id!==parent)return false;
 if(v.result_state==='available'){
  if(v.task.state!=='succeeded'||!v.task.stored_result_present||v.task.format!=='seraph.adjustment-composite-task/1'||v.input_status==='unsupported'||v.reason!==null||v.parent_assessment_job_id!==parent||v.parent_reference_verified!==true||!['completed','held'].includes(v.recorded_state))return false;
  const fx=v.recorded_effects,fields=['knowledge_changed','labels_changed','aliases_changed'];
  if(!fx||typeof fx!=='object'||Object.keys(fx).sort().join('|')!==fields.sort().join('|')||fields.some(k=>typeof fx[k]!=='boolean'))return false;
  const ids=new Set();for(const i of v.items){
   if(i.target?.kind!=='entity'||typeof i.target.id!=='string'||!i.target.id||ids.has(i.target.id)||!integer(i.target.revision)||i.target.revision<1||!integer(i.revision)||typeof i.changed!=='boolean'||(i.changed?![i.target.revision+1,i.target.revision+2].includes(i.revision):i.revision!==i.target.revision))return false;ids.add(i.target.id);
   for(const key of ['tag_change','alias_change']){if(!Object.hasOwn(i,key))continue;const p=i[key];if(!p||!integer(p.previous_revision)||!integer(p.revision)||!integer(p.added_count)||p.added_count>32||typeof p.changed!=='boolean'||p.changed!==(p.added_count>0)||p.revision!==p.previous_revision+Number(p.changed))return false;}
  }
  if(v.recorded_state==='held')return !v.items.length&&fields.every(k=>fx[k]===false);
  return fx.knowledge_changed===v.items.some(i=>i.changed)&&fx.labels_changed===v.items.some(i=>i.tag_change?.changed)&&fx.aliases_changed===v.items.some(i=>i.alias_change?.changed);
 }
 if(v.items.length||v.recorded_effects!==null||v.recorded_state!==null||v.parent_reference_verified!==false)return false;
 if(v.result_state==='not_saved')return v.parent_assessment_job_id===parent&&v.reason===null&&!v.task.stored_result_present&&v.input_status!=='unsupported';
 return v.parent_assessment_job_id===null&&(v.result_state==='unavailable'?['STAGE_INTEGRITY','RECORD_BUDGET'].includes(v.reason):v.reason==='FORMAT_UNSUPPORTED'&&v.input_status==='unsupported');
}
export async function renderCompositeHistory({body,call,element:e,button,scopeId,parentAssessmentId,active=()=>true}){
 if(!active())return;
 if(typeof scopeId!=='string'||!scopeId||typeof parentAssessmentId!=='string'||!parentAssessmentId){body.append(e('p','父复核或空间无法核实。'));return;}
 body.append(e('h4','组合修改执行记录'),e('p','列表仅为保存的父引用候选；单独读取原生回执后才核实这一段关联。空页不是没有后代或完整处理链证明，新任务需刷新发现。','muted'));
 const notice=e('p'),rows=e('div'),details=e('section',undefined,'card');let generation=0,epoch=0,ticket=0,busy=false,after=null;
 const refresh=button('刷新组合执行关联',()=>load(true)),more=button('下一页组合执行关联',()=>load(false));more.hidden=true;body.append(refresh,notice,rows,more,details);
 async function load(reset){
  if(!active()||!reset&&(busy||after===null))return;
  if(reset){epoch++;after=null;rows.replaceChildren();more.hidden=true;}
  const g=++generation,ep=epoch,cursor=after;ticket++;details.replaceChildren();busy=true;more.disabled=true;notice.textContent='正在查找组合执行引用。';
  try{
   const v=await call('adjustment_composite_children_list',{parent_assessment_job_id:parentAssessmentId,limit:25,...(cursor?{after:cursor}:{})});
   if(!active()||g!==generation)return;
   if(!page(v,scopeId,parentAssessmentId,cursor))throw Error('INVALID');
   for(const row of v.items){const card=e('article',undefined,'card');card.append(e('p',`${row.id} · ${states[row.state]} · 尝试 ${row.attempts}/${row.max_attempts}`),e('p','保存引用匹配，父关联与执行效果尚未核实。'),button('读取组合执行回执 '+row.id,()=>{if(active()&&ep===epoch)return inspect(row.id);}));rows.append(card);}
   after=v.next_after;more.hidden=!v.has_more;notice.textContent=v.items.length?'已读取保存引用候选，未验证完整处理链。':'本页无有界保存引用，不代表没有关联任务。';
  }catch{if(active()&&g===generation){after=null;more.hidden=true;notice.textContent='组合执行关联读取失败或身份不匹配，未当作空列表。';}}
  finally{if(active()&&g===generation){busy=false;more.disabled=false;}}
 }
 async function inspect(id){
  if(!active())return;const g=generation,r=++ticket;details.replaceChildren(e('p','正在核对组合执行回执。'));
  try{
   const v=await call('adjustment_composite_get',{job_id:id});if(!active()||g!==generation||r!==ticket)return;
   if(!checked(v,scopeId,parentAssessmentId,id))throw Error('INVALID');
   details.replaceChildren(e('h4','组合执行 '+id),e('p',inputs[v.input_status]),e('p',results[v.result_state]));
   if(v.result_state==='available'){
    const fx=v.recorded_effects;
    details.append(e('p','这一段父关联及原生回执已核实，不代表完整处理链。'),e('p',v.recorded_state==='held'?'当时整批保留，未执行修改。':'当时整批处理完成。'),e('p',`历史记录：实体${fx.knowledge_changed?'曾修订':'未修订'}；标签${fx.labels_changed?'曾追加':'未追加'}；名称别名${fx.aliases_changed?'曾追加':'未追加'}。`));
    for(const i of v.items){details.append(e('p',`实体 ${i.target.id} · 原第 ${i.target.revision} 版 → 当时第 ${i.revision} 版 · ${i.changed?'当时已修订实体':'当时未修订实体'}`));for(const [key,label] of [['tag_change','标签'],['alias_change','名称别名']]){if(i[key])details.append(e('p',`${label} · 原第 ${i[key].previous_revision} 版 → 当时第 ${i[key].revision} 版 · 新增 ${i[key].added_count} 项`));}}
   }else details.append(e('p','父关联及执行效果尚未核实。'));
   details.append(e('p','历史记录不表示当前知识、标签、别名或执行资格；本次查看不修改知识。'));
  }catch{if(active()&&g===generation&&r===ticket)details.replaceChildren(e('p','组合执行回执读取失败或父关联不匹配，未显示历史效果。'));}
 }
 await load(true);
}
