import {renderKnowledgeHistory} from './knowledge-history-ui.mjs';
import {renderCompositeHistory} from './composite-history-ui.mjs';
import {renderEntityChangeHistory} from './entity-change-history-ui.mjs';
/* Read-only per-hop inspection. Stored references never imply a verified chain. */
const queueStates={queued:'排队中',running:'领取处理中',retry_wait:'等待重试',succeeded:'阶段任务完成（存储状态）',failed:'阶段任务失败',cancelled:'已取消',superseded:'旧任务已失效'};
const inputStates={current:'当前输入仍有效，不表示可执行',stale:'原输入已变化，以下仅为历史记录',unavailable:'当前输入无法核实',unsupported:'历史格式暂不支持'};
const resultStates={available:'历史结果已核对',not_saved:'尚无保存结果',suppressed:'来源受保护，复核观察不显示',unavailable:'历史结果暂不可核实',unsupported:'历史格式保留，暂不采用'};
const verdicts={supported:'有证据支持',unsupported:'未获证据支持',uncertain:'支持程度不确定'};
const meanings={equivalent:'原意等价',changed:'含义有变化',uncertain:'原意无法确定'};
const holdReasons={ADJUSTMENT_DISABLED:'自动调整已关闭',THRESHOLD_ORDER:'阈值顺序不满足',MANUAL_LOCK:'人工锁阻止自动调整',ACTION_WORKFLOW_REQUIRED:'需走原生审核流程',ACTION_DISABLED:'该动作开关已关闭',SEMANTIC_SUPPORT_REQUIRED:'需独立证据支持',MEANING_EQUIVALENCE_REQUIRED:'未确认原意等价',NATIVE_REVIEW_REQUIRED:'需原生事实审核',MANUAL_OR_ACCEPTANCE_HOLD:'存在人工或采信保留',NATIVE_ELIGIBILITY_REQUIRED:'原生资格不满足',CONFIDENCE_BELOW_THRESHOLD:'原生置信度低于阈值',REVIEWED_ORIGINAL_EVIDENCE_REQUIRED:'需经审核的原始证据',TAG_CAPACITY_OR_FORMAT:'标签格式或容量不满足',ALIAS_CAPACITY_OR_FORMAT:'名称别名格式或容量不满足'};
const key=v=>typeof v==='string'&&v.length>0;
const count=v=>Number.isSafeInteger(v)&&v>=0;
function meta(v,scope,phase){return v&&key(v.id)&&v.scope_id===scope&&v.kind===(phase==='assessment'?'knowledge.adjust-assess':'knowledge.adjust-execute')&&Object.hasOwn(queueStates,v.state)&&count(v.attempts)&&count(v.max_attempts)&&v.max_attempts>0&&typeof v.stored_result_present==='boolean';}
function links(v,scope,parentKind,parentId,after){
 const phase=parentKind==='plan'?'assessment':'execution';
 if(v?.schema!=='seraph.adjustment-children/1'||v.scope_id!==scope||v.parent_kind!==parentKind||v.parent_job_id!==parentId||v.child_phase!==phase||v.read_only!==true||v.automatic_write_authorized!==false||v.relation!=='stored_parent_reference'||v.relation_verified!==false||v.current_inputs_checked!==false||v.complete_graph_proven!==false||v.coverage!=='bounded_valid_json_text_references'||v.excluded_payloads!=='oversized_invalid_or_nontext_references'||v.ordering!=='id_ascending'||!Array.isArray(v.items)||v.items.length>25||typeof v.has_more!=='boolean'||v.has_more!==(v.next_after!==null))return false;
 let previous=after||'';for(const row of v.items){if(!meta(row,scope,phase)||row.id<=previous)return false;previous=row.id;}
 return !v.has_more||(v.items.length===25&&v.next_after===previous);
}
function checked(v,scope,id,phase,parentId,rootPlanId){
 if(v?.read_only!==true||v.model_called!==false||v.knowledge_changed!==false||v.automatic_write_authorized!==false||!meta(v.task,scope,phase)||v.task.id!==id||!Object.hasOwn(inputStates,v.input_status)||!Object.hasOwn(resultStates,v.result_state))return false;
 const parent=phase==='assessment'?v.parent_plan_job_id:v.parent_assessment_job_id;
 if(parent!==null&&parent!==parentId)return false;
 if(phase==='assessment'){
  if(v.schema!=='seraph.adjustment-assessment-detail/1'||!Array.isArray(v.observations)||v.observations.length>50)return false;
  if(v.result_state!=='available'){
   if(v.observations.length)return false;
   if(v.result_state==='not_saved')return parent===parentId&&!v.task.stored_result_present&&v.reason===null&&v.input_status!=='unsupported';
   if(v.result_state==='unsupported')return parent===null&&v.input_status==='unsupported'&&v.reason==='FORMAT_UNSUPPORTED';
   if(v.result_state==='suppressed')return parent===null&&v.input_status==='unavailable'&&v.reason==='SOURCE_STOPPED';
   return ['RECORD_BUDGET','PARENT_PLAN_UNAVAILABLE','STAGE_INTEGRITY'].includes(v.reason);
  }
  return parent===parentId&&v.task.state==='succeeded'&&v.task.stored_result_present&&v.reason===null&&v.input_status!=='unsupported'&&v.observations.every((o,i)=>o.change_index===i&&Object.hasOwn(verdicts,o.verdict)&&Object.hasOwn(meanings,o.meaning)&&count(o.evidence_count)&&o.evidence_count<=10&&(o.verdict!=='supported'||o.evidence_count>0));
 }
 if(v.schema!=='seraph.adjustment-execution-detail/1'||v.result_state==='suppressed'||!Object.hasOwn(resultStates,v.parent_assessment_state)||v.parent_plan_job_id!==null&&!key(v.parent_plan_job_id)||rootPlanId&&v.parent_plan_job_id!==null&&v.parent_plan_job_id!==rootPlanId||!Array.isArray(v.dispositions)||v.dispositions.length>20)return false;
 if(v.parent_assessment_state==='available'&&!key(v.parent_plan_job_id)||v.parent_assessment_state!=='available'&&v.parent_plan_job_id!==null)return false;
 if(v.result_state!=='available'){
  if(v.dispositions.length||v.recorded_effects!==null)return false;
  if(v.result_state==='not_saved')return parent===parentId&&!v.task.stored_result_present&&v.reason===null&&v.input_status!=='unsupported';
  if(v.result_state==='unsupported')return parent===null&&v.input_status==='unsupported'&&v.reason==='FORMAT_UNSUPPORTED';
  return ['RECORD_BUDGET','STAGE_INTEGRITY'].includes(v.reason);
 }
 const effects=v.recorded_effects,rows=v.dispositions;
 if(parent!==parentId||v.task.state!=='succeeded'||!v.task.stored_result_present||v.reason!==null||v.input_status==='unsupported'||!effects||Object.keys(effects).sort().join('|')!=='aliases_changed|knowledge_changed|labels_changed'||Object.values(effects).some(x=>typeof x!=='boolean'))return false;
 for(const [i,r] of rows.entries()){
  if(r.change_index!==i||!r.target||!['entity','assertion'].includes(r.target.kind)||!key(r.target.id)||!count(r.target.revision)||r.target.revision<1||!['applied','held','no_change'].includes(r.action)||!count(r.tags_added_count)||r.tags_added_count>32||!count(r.aliases_added_count)||r.aliases_added_count>32)return false;
  if(r.written_revision!==null&&(!count(r.written_revision)||r.written_revision!==r.target.revision+1))return false;
  const changed=r.written_revision!==null||r.tags_added_count>0||r.aliases_added_count>0;
  if(r.action==='applied'){if(!changed||r.target.kind!=='entity'||r.reason!==null)return false;}
  else if(changed||(r.action==='held'? !Object.hasOwn(holdReasons,r.reason):r.reason!==null))return false;
 }
 return effects.knowledge_changed===rows.some(r=>r.written_revision!==null)&&effects.labels_changed===rows.some(r=>r.tags_added_count>0)&&effects.aliases_changed===rows.some(r=>r.aliases_added_count>0);
}

export async function renderAdjustmentStages({body,call,element:e,button,scopeId,parentKind,parentJobId,rootPlanId,active=()=>true}){
 if(!active())return;
 if(!key(scopeId)||!['plan','assessment'].includes(parentKind)||!key(parentJobId)){body.append(e('p','阶段父任务或空间无法核实。'));return;}
 const phase=parentKind==='plan'?'assessment':'execution',phaseLabel=phase==='assessment'?'独立复核':'执行';
 body.append(e('h4',phaseLabel+'任务'),e('p','先按保存的父引用查找，再单独读取原生结果核对。无效、超限或非文本引用不在查询覆盖内；空页不证明没有关联任务。各页不是冻结快照，新任务需刷新发现。','muted'));
 const notice=e('p'),rows=e('div'),detail=e('section',undefined,'card');let generation=0,ticket=0,epoch=0,busy=false,after=null;
 const refresh=button('刷新'+phaseLabel+'关联',()=>load(true)),more=button('下一页'+phaseLabel+'关联',()=>load(false));more.hidden=true;body.append(refresh,notice,rows,more,detail);
 async function load(reset){
  if(!active()||!reset&&(busy||after===null))return;
  if(reset){epoch++;after=null;rows.replaceChildren();more.hidden=true;}
  const g=++generation,ep=epoch,cursor=after;ticket++;detail.replaceChildren();busy=true;more.disabled=true;notice.textContent='正在查找保存的父引用。';
  try{
   const value=await call('adjustment_children_list',{parent_kind:parentKind,parent_job_id:parentJobId,limit:25,...(cursor?{after:cursor}:{})});
   if(!active()||g!==generation)return;
   if(!links(value,scopeId,parentKind,parentJobId,cursor))throw Error('CLIENT_RESPONSE_INVALID');
   for(const row of value.items){const card=e('article',undefined,'card');card.append(e('p',`${phaseLabel} ${row.id} · ${queueStates[row.state]} · 尝试 ${row.attempts}/${row.max_attempts}`),e('p','保存引用匹配，尚未核对父关联与结果。','muted'),button((phase==='assessment'?'读取复核结果 ':'读取执行回执 ')+row.id,()=>{if(active()&&ep===epoch)return inspect(row.id);}));rows.append(card);}
   after=value.next_after;more.hidden=!value.has_more;notice.textContent=value.items.length?'本页为保存引用候选，不代表整条处理链已验证。':'本页没有有界保存引用，不代表没有关联任务或处理已经完成。';
  }catch{if(active()&&g===generation)notice.textContent='阶段关联读取失败或父引用不匹配，请重新读取；未当作空列表。';}
  finally{if(active()&&g===generation){busy=false;more.disabled=false;}}
 }
 async function inspect(id){
  if(!active())return;const g=generation,r=++ticket,current=()=>active()&&g===generation&&r===ticket;detail.replaceChildren(e('p','正在核对阶段原生结果。'));
  try{
   const value=await call(phase==='assessment'?'adjustment_assessment_get':'adjustment_execution_get',{job_id:id});
   if(!current())return;
   if(!checked(value,scopeId,id,phase,parentJobId,rootPlanId))throw Error('CLIENT_RESPONSE_INVALID');
   const parent=phase==='assessment'?value.parent_plan_job_id:value.parent_assessment_job_id;
   const verified=parent===parentJobId&&['available','not_saved'].includes(value.result_state);
   detail.replaceChildren(e('h4',phaseLabel+' '+id),e('p',verified?'当前这一段父关联已核对；不是完整处理链或执行权限证明。':'当前父关联尚无法核实，仅保留独立任务状态。'),e('p',inputStates[value.input_status]),e('p',resultStates[value.result_state]));
   if(phase==='assessment'){
    const entityHistory=e('section',undefined,'card');let entityTicket=0;
    detail.append(button('查看改名与改类型执行任务',async()=>{if(!current())return;const serial=++entityTicket;entityHistory.replaceChildren(button('收起实体执行记录',()=>{entityTicket++;entityHistory.replaceChildren();}));await renderEntityChangeHistory({body:entityHistory,call,element:e,button,scopeId,parentAssessmentId:id,active:()=>current()&&serial===entityTicket});}),entityHistory);

    const compositeHistory=e('section',undefined,'card');let compositeTicket=0;
    detail.append(button('查看组合修改执行任务',async()=>{if(!current())return;const serial=++compositeTicket;compositeHistory.replaceChildren(button('收起组合执行记录',()=>{compositeTicket++;compositeHistory.replaceChildren();}));await renderCompositeHistory({body:compositeHistory,call,element:e,button,scopeId,parentAssessmentId:id,active:()=>current()&&serial===compositeTicket});}),compositeHistory);

    const knowledgeHistory=e('section',undefined,'card');let knowledgeTicket=0;
    detail.append(button('查看知识候选创建任务',async()=>{if(!current())return;const serial=++knowledgeTicket;knowledgeHistory.replaceChildren(button('收起候选创建记录',()=>{knowledgeTicket++;knowledgeHistory.replaceChildren();}));await renderKnowledgeHistory({body:knowledgeHistory,call,element:e,button,scopeId,parentAssessmentId:id,active:()=>current()&&serial===knowledgeTicket});}),knowledgeHistory);

    detail.append(e('p','复核是模型观察，不是事实置信度、知识批准或执行结果。','muted'));
    for(const item of value.observations)detail.append(e('p',`建议 ${item.change_index+1}：${verdicts[item.verdict]}；${meanings[item.meaning]}；${item.evidence_count} 项证据引用。`));
    let childTicket=0;const child=e('section');detail.append(button('查找执行任务',()=>{if(!current())return;const c=++childTicket;child.replaceChildren();return renderAdjustmentStages({body:child,call,element:e,button,scopeId,parentKind:'assessment',parentJobId:id,rootPlanId:rootPlanId||parentJobId,active:()=>current()&&c===childTicket});}),child);
   }else{
    detail.append(e('p','父复核：'+resultStates[value.parent_assessment_state]));
    if(value.parent_plan_job_id===null)detail.append(e('p','当前无法核对到上游规划，不能确认整条链。','muted'));
    if(value.result_state==='available'){
     const fx=value.recorded_effects;detail.append(e('p',`原生回执记录：知识${fx.knowledge_changed?'曾修改':'未修改'}，标签${fx.labels_changed?'曾追加':'未追加'}，名称别名${fx.aliases_changed?'曾追加':'未追加'}。`),e('p','这是当时的效果，不代表当前正文、当前资格或可以再次执行；本次读取不修改知识。','muted'));
     for(const item of value.dispositions)detail.append(e('p',`建议 ${item.change_index+1} · ${item.action==='applied'?'当时已执行':item.action==='held'?'当时保留处理':'无变化'}${item.reason?'：'+holdReasons[item.reason]:''}${item.written_revision!==null?' · 写入第 '+item.written_revision+' 版':''} · 新增标签 ${item.tags_added_count}，名称别名 ${item.aliases_added_count}`));
    }
   }
  }catch{if(current())detail.replaceChildren(e('p','阶段结果、身份或父关联无法核实，未显示观察和执行效果。'));}
 }
 await load(true);
}
