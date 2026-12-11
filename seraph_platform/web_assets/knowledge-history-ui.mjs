/* Read-only composite execution history; references and effects are separate proofs. */
const states={queued:'排队中',running:'领取处理中',retry_wait:'等待重试',succeeded:'阶段任务完成（存储状态）',failed:'失败',cancelled:'已取消',superseded:'已失效'};
const inputs={current:'当前输入仍有效，不代表可以再次执行',stale:'原输入已失效，仅作历史查看',unavailable:'当前输入无法核实',unsupported:'历史格式暂不支持'};
const results={available:'原生历史回执已核实',not_saved:'尚无保存结果',unavailable:'保存结果无法核实',unsupported:'历史结果格式暂不支持'};
const integer=v=>Number.isSafeInteger(v)&&v>=0;
function meta(v,scope){return v&&typeof v.id==='string'&&v.id&&v.scope_id===scope&&v.kind==='knowledge.adjust-revision'&&[null,'seraph.adjustment-knowledge-task/1','seraph.adjustment-knowledge-task/2'].includes(v.format)&&Object.hasOwn(states,v.state)&&integer(v.attempts)&&integer(v.max_attempts)&&v.max_attempts>0&&typeof v.stored_result_present==='boolean';}
function page(v,scope,parent,after){
 if(v?.schema!=='seraph.adjustment-knowledge-children/1'||v.scope_id!==scope||v.parent_assessment_job_id!==parent||v.relation!=='stored_parent_reference'||v.relation_verified!==false||v.current_inputs_checked!==false||v.complete_graph_proven!==false||v.coverage!=='bounded_valid_json_text_references'||v.excluded_payloads!=='oversized_invalid_or_nontext_references'||v.read_only!==true||v.automatic_write_authorized!==false||v.ordering!=='id_ascending'||!Array.isArray(v.items)||v.items.length>25||typeof v.has_more!=='boolean'||v.has_more!==(v.next_after!==null))return false;
 let previous=after||'';for(const row of v.items){if(!meta(row,scope)||row.id<=previous)return false;previous=row.id;}
 return !v.has_more||(v.items.length===25&&v.next_after===previous);
}
function checkedLegacy(v,scope,parent,id){
 if(v?.schema!=='seraph.adjustment-knowledge-detail/1'||!meta(v.task,scope)||![null,'seraph.adjustment-knowledge-task/1'].includes(v.task.format)||v.task.id!==id||v.read_only!==true||v.model_called!==false||v.knowledge_changed!==false||v.automatic_write_authorized!==false||v.complete_graph_proven!==false||v.verification_completion_proven!==false||v.acceptance_changed!==false||!Object.hasOwn(inputs,v.input_status)||!Object.hasOwn(results,v.result_state)||!Array.isArray(v.items)||v.items.length>20)return false;
 if(v.parent_assessment_job_id!==null&&v.parent_assessment_job_id!==parent)return false;
 if(v.result_state==='available'){
  if(v.task.state!=='succeeded'||!v.task.stored_result_present||v.task.format!=='seraph.adjustment-knowledge-task/1'||v.input_status==='unsupported'||v.reason!==null||v.parent_assessment_job_id!==parent||v.parent_reference_verified!==true||!['candidates_created','held','no_change'].includes(v.recorded_state))return false;
  const fx=v.recorded_effects,fields=['knowledge_changed','candidate_creation_only','independent_review_required','confidence_transferred','acceptance_changed','model_called'];
  if(!fx||typeof fx!=='object'||Object.keys(fx).sort().join('|')!==fields.sort().join('|')||fields.some(k=>typeof fx[k]!=='boolean')||fx.candidate_creation_only!==true||fx.independent_review_required!==true||fx.confidence_transferred||fx.acceptance_changed||fx.model_called)return false;
  const ids=new Set(),jobs=new Set();for(const i of v.items){
   if(i.target?.kind!=='assertion'||typeof i.target.id!=='string'||!i.target.id||ids.has(i.target.id)||!integer(i.target.revision)||i.target.revision<1||!integer(i.revision)||i.revision!==i.target.revision+1||!integer(i.review_revision)||i.review_revision<1||i.review_status!=='needs_review'||i.confidence!==null||typeof i.verification_job_id!=='string'||!i.verification_job_id||jobs.has(i.verification_job_id)||!integer(i.evidence_count)||i.evidence_count<1||i.evidence_count>10)return false;
   ids.add(i.target.id);jobs.add(i.verification_job_id);
  }
  return fx.knowledge_changed===Boolean(v.items.length)&&(v.recorded_state==='candidates_created')===Boolean(v.items.length);
 }
 if(v.items.length||v.recorded_effects!==null||v.recorded_state!==null||v.parent_reference_verified!==false)return false;
 if(v.result_state==='not_saved')return v.parent_assessment_job_id===parent&&v.reason===null&&!v.task.stored_result_present&&v.input_status!=='unsupported';
 return v.parent_assessment_job_id===null&&(v.result_state==='unavailable'?['STAGE_INTEGRITY','RECORD_BUDGET'].includes(v.reason):v.reason==='FORMAT_UNSUPPORTED'&&v.input_status==='unsupported');
}
function checked(v,scope,parent,id){
 if(v?.schema!=='seraph.adjustment-knowledge-detail/2')return checkedLegacy(v,scope,parent,id);
 if(v.task?.format!=='seraph.adjustment-knowledge-task/2'||!Array.isArray(v.entity_items)||v.entity_items.length>20||!Array.isArray(v.items)||v.items.length+v.entity_items.length>20)return false;
 const projected={...v,schema:'seraph.adjustment-knowledge-detail/1',task:{...v.task,format:'seraph.adjustment-knowledge-task/1'}};
 if(v.result_state==='available'){
  if(!['completed','held'].includes(v.recorded_state))return false;
  const fx=v.recorded_effects,fields=['knowledge_changed','candidate_creation_only','independent_review_required','confidence_transferred','acceptance_changed','model_called','entity_metadata_changed','entity_revisions_changed','labels_changed','aliases_changed','candidate_revisions_created'];
  if(!fx||typeof fx!=='object'||Object.keys(fx).sort().join('|')!==fields.sort().join('|')||fields.some(k=>typeof fx[k]!=='boolean')||fx.candidate_creation_only!==false)return false;
  const ids=new Set();let revisions=false,tags=false,aliases=false;
  for(const i of v.entity_items){
   if(i.target?.kind!=='entity'||typeof i.target.id!=='string'||!i.target.id||ids.has(i.target.id)||!integer(i.target.revision)||i.target.revision<1||!integer(i.revision)||![i.target.revision,i.target.revision+1,i.target.revision+2].includes(i.revision)||typeof i.changed!=='boolean'||i.changed!==(i.revision>i.target.revision))return false;
   ids.add(i.target.id);revisions||=i.changed;
   for(const key of ['tag_change','alias_change']){
    if(!Object.hasOwn(i,key))continue;const part=i[key];
    if(!part||typeof part.changed!=='boolean'||!integer(part.previous_revision)||!integer(part.revision)||!integer(part.added_count)||part.added_count>32||part.changed!==(part.added_count>0)||part.revision!==part.previous_revision+Number(part.changed))return false;
    if(key==='tag_change')tags||=part.changed;else aliases||=part.changed;
   }
  }
  if(v.recorded_state==='held'&&(v.items.length||v.entity_items.length))return false;
  if(fx.entity_revisions_changed!==revisions||fx.labels_changed!==tags||fx.aliases_changed!==aliases||fx.entity_metadata_changed!==(revisions||tags||aliases)||fx.candidate_revisions_created!==Boolean(v.items.length)||fx.knowledge_changed!==(fx.entity_metadata_changed||fx.candidate_revisions_created))return false;
  projected.recorded_state=v.recorded_state==='held'?'held':v.items.length?'candidates_created':'no_change';
  projected.recorded_effects={knowledge_changed:Boolean(v.items.length),candidate_creation_only:true,...Object.fromEntries(['independent_review_required','confidence_transferred','acceptance_changed','model_called'].map(k=>[k,fx[k]]))};
 }else if(v.entity_items.length)return false;
 return checkedLegacy(projected,scope,parent,id);
}
export async function renderKnowledgeHistory({body,call,element:e,button,scopeId,parentAssessmentId,active=()=>true}){
 if(!active())return;
 if(typeof scopeId!=='string'||!scopeId||typeof parentAssessmentId!=='string'||!parentAssessmentId){body.append(e('p','父复核或空间无法核实。'));return;}
 body.append(e('h4','知识候选创建记录'),e('p','列表仅为保存的父引用候选；单独读取原生回执后才核实这一段关联。空页不是没有后代或完整处理链证明，新任务需刷新发现。','muted'));
 const notice=e('p'),rows=e('div'),details=e('section',undefined,'card');let generation=0,epoch=0,ticket=0,busy=false,after=null;
 const refresh=button('刷新候选创建关联',()=>load(true)),more=button('下一页候选创建关联',()=>load(false));more.hidden=true;body.append(refresh,notice,rows,more,details);
 async function load(reset){
  if(!active()||!reset&&(busy||after===null))return;
  if(reset){epoch++;after=null;rows.replaceChildren();more.hidden=true;}
  const g=++generation,ep=epoch,cursor=after;ticket++;details.replaceChildren();busy=true;more.disabled=true;notice.textContent='正在查找候选创建引用。';
  try{
   const v=await call('adjustment_knowledge_children_list',{parent_assessment_job_id:parentAssessmentId,limit:25,...(cursor?{after:cursor}:{})});
   if(!active()||g!==generation)return;
   if(!page(v,scopeId,parentAssessmentId,cursor))throw Error('INVALID');
   for(const row of v.items){const card=e('article',undefined,'card');card.append(e('p',`${row.id} · ${states[row.state]} · 尝试 ${row.attempts}/${row.max_attempts}`),e('p','保存引用匹配，父关联与执行效果尚未核实。'),button((row.format==='seraph.adjustment-knowledge-task/2'?'读取混合调整回执 ':'读取候选创建回执 ')+row.id,()=>{if(active()&&ep===epoch)return inspect(row.id);}));rows.append(card);}
   after=v.next_after;more.hidden=!v.has_more;notice.textContent=v.items.length?'已读取保存引用候选，未验证完整处理链。':'本页无有界保存引用，不代表没有关联任务。';
  }catch{if(active()&&g===generation){after=null;more.hidden=true;notice.textContent='候选创建关联读取失败或身份不匹配，未当作空列表。';}}
  finally{if(active()&&g===generation){busy=false;more.disabled=false;}}
 }
 async function inspect(id){
  if(!active())return;const g=generation,r=++ticket;details.replaceChildren(e('p','正在核对候选创建回执。'));
  try{
   const v=await call('adjustment_knowledge_get',{job_id:id});if(!active()||g!==generation||r!==ticket)return;
   if(!checked(v,scopeId,parentAssessmentId,id))throw Error('INVALID');
   const mixed=v.schema==='seraph.adjustment-knowledge-detail/2';
   details.replaceChildren(e('h4',(mixed?'混合调整 ':'候选创建 ')+id),e('p',inputs[v.input_status]),e('p',results[v.result_state]));
   if(v.result_state==='available'){
    if(mixed){
     details.append(e('p','这一段父关联及原生混合事务回执已核实，不代表查实完成或完整处理链。'),e('p',v.recorded_state==='held'?'当时整批保留，未修改实体或创建候选。':'当时实体元数据与候选的提交结果分别列示；新候选仍需独立查实。'));
     for(const i of v.entity_items){
      details.append(e('p',`实体 ${i.target.id} · 原第 ${i.target.revision} 版 → 第 ${i.revision} 版${i.changed?'':'（正文未新增版本）'}`));
      for(const [key,label]of [['tag_change','标签'],['alias_change','别名']])if(i[key])details.append(e('p',`${label}修订 ${i[key].previous_revision} → ${i[key].revision} · 追加 ${i[key].added_count} 项`));
     }
     if(!v.items.length)details.append(e('p','当时没有创建 L2 候选。'));
     details.append(e('p','历史混合结果：未继承原置信度，未更改 L3 采信。'));
    }else{
    details.append(e('p','这一段父关联及原生创建回执已核实，不代表查实完成或完整处理链。'),e('p',v.recorded_state==='held'?'当时整批保留，未创建候选。':v.recorded_state==='no_change'?'当时没有需要创建的候选。':'当时已创建 L2 候选，仍需独立查实。'),e('p','历史创建结果：未继承原置信度，未更改 L3 采信。'));
    }
    for(const i of v.items){
     const status=e('section',undefined,'card');let statusTicket=0;
     const acceptance=e('section',undefined,'card');let acceptanceTicket=0;
     details.append(button('核对 L3 存储采信 '+i.target.id,async()=>{if(!active()||g!==generation||r!==ticket)return;const t=++acceptanceTicket;await renderCandidateAcceptance({body:acceptance,call,element:e,button,scopeId,assertionId:i.target.id,candidateRevision:i.revision,active:()=>active()&&g===generation&&r===ticket&&t===acceptanceTicket});}),acceptance);
     details.append(e('p',`断言 ${i.target.id} · 原第 ${i.target.revision} 版 → 候选第 ${i.revision} 版`),e('p',`创建时待核实 · 无置信度 · ${i.evidence_count} 项证据 · 查实任务 ${i.verification_job_id}`),button('读取关联查实状态 '+i.verification_job_id,async()=>{
      if(!active()||g!==generation||r!==ticket)return;const t=++statusTicket;status.replaceChildren(e('p','正在读取关联查实任务。'));
      const current=()=>active()&&g===generation&&r===ticket&&t===statusTicket;
      try{
       const job=await call('verification_get',{job_id:i.verification_job_id});if(!current())return;
       if(job?.id!==i.verification_job_id||job.scope_id!==scopeId||job.kind!=='knowledge.verify'||job.payload?.assertion_id!==i.target.id||job.payload.assertion_revision!==i.revision||job.payload.review_revision!==i.review_revision||!Object.hasOwn(states,job.state)||!integer(job.attempts)||!integer(job.max_attempts)||job.max_attempts<1||job.max_attempts>100||job.attempts>job.max_attempts||!Object.hasOwn(job,'result')||(job.result!==null&&(typeof job.result!=='object'||Array.isArray(job.result))))throw Error('INVALID');
       status.replaceChildren(e('h4','关联查实任务 '+job.id),e('p',`保存状态：${states[job.state]} · 尝试 ${job.attempts}/${job.max_attempts}`),e('p',job.result===null?'尚无保存报告。':'已有保存报告；请单独核对报告归属和后续裁决。'),e('p','状态读取未检查当前输入、执行器或 L3 采信，任务完成不等于事实已核实。'));
       const report=e('section',undefined,'card');let reportTicket=0;
       status.append(button('核对原生报告 '+job.id,async()=>{if(!current())return;const t=++reportTicket;await renderCandidateReport({body:report,call,element:e,button,scopeId,jobId:job.id,assertionId:i.target.id,assertionRevision:i.revision,reviewRevision:i.review_revision,active:()=>current()&&t===reportTicket});}),report);
      }catch{if(current())status.replaceChildren(e('p','关联查实状态读取失败或任务版本不匹配，未显示结论。'));}
     }),status);
    }
   }else details.append(e('p','父关联及执行效果尚未核实。'));
   details.append(e('p','创建时状态不表示当前查实结果或 L3 采信；本次查看不修改知识。'));
  }catch{if(active()&&g===generation&&r===ticket)details.replaceChildren(e('p','候选创建回执读取失败或父关联不匹配，未显示历史效果。'));}
 }
 await load(true);
}

export async function renderCandidateReport({body,call,element:e,button,scopeId,jobId,assertionId,assertionRevision,reviewRevision,active,expectedKind='knowledge.verify'}){
 if(!active())return;body.replaceChildren(e('p','正在核对原生报告归属。'));
 try{
  const v=await call('verification_report_get',{job_id:jobId});if(!active())return;
  if(v?.schema!=='seraph.verification-report-detail/1'||v.scope_id!==scopeId||v.job_id!==jobId||v.kind!==expectedKind||!Object.hasOwn(states,v.stored_state)||v.read_only!==true||['adjudication_reference_verified','current_inputs_checked','factual_truth_proven','acceptance_proven','model_called','knowledge_changed'].some(k=>v[k]!==false))throw Error('INVALID');
  const target=v.assertion_id===assertionId&&v.assertion_revision===assertionRevision&&v.review_revision===reviewRevision;
  if(v.proof_state==='verified'){
   if(expectedKind==='knowledge.adjudicate'&&v.recorded_assessment_applied!==true)throw Error('INVALID');
   const outcome={verified:'报告认为已核实',rejected:'报告认为应否决',uncertain:'报告认为证据不足'};
   if(!target||v.stored_state!=='succeeded'||v.reason!==null||v.completion_verified!==true||!Object.hasOwn(outcome,v.outcome)||!Number.isFinite(v.reported_confidence)||v.reported_confidence<0||v.reported_confidence>1||typeof v.recorded_assessment_applied!=='boolean'||(v.recorded_assessment_applied?v.adjudication_job_id!==null:typeof v.adjudication_job_id!=='string'||!v.adjudication_job_id))throw Error('INVALID');
   body.replaceChildren(e('h4','原生报告归属已核实'),e('p',`${outcome[v.outcome]} · 历史报告评分 ${v.reported_confidence}`),e('p',v.recorded_assessment_applied?'保存报告记录审核曾应用；请单独核对当前审核。':'本报告仅为查实提案，未应用审核。'));
   if(v.adjudication_job_id)body.append(e('p','保存的后续裁决引用（请单独核对关联）：'+v.adjudication_job_id));
   if(v.recorded_assessment_applied&&button){
    const review=e('section',undefined,'card');let serial=0;
    body.append(button('核对当前审核 '+jobId,async()=>{if(!active())return;const t=++serial;await renderCandidateAssessment({body:review,call,element:e,scopeId,jobId,assertionId,assertionRevision,reviewRevision,active:()=>active()&&t===serial});}),review);
   }
   if(v.recorded_assessment_applied&&button){
    const cause=e('section',undefined,'card');let serial=0;
    body.append(button('核对本报告的自动采信关联 '+jobId,async()=>{if(!active())return;const t=++serial;await renderCandidateCause({body:cause,call,element:e,scopeId,jobId,assertionId,assertionRevision,reviewRevision,active:()=>active()&&t===serial});}),cause);
   }
   if(v.adjudication_job_id&&button){
    const link=e('section',undefined,'card');let serial=0;
    body.append(button('核对裁决创建关联 '+v.adjudication_job_id,async()=>{if(!active())return;const t=++serial;await renderCandidateFollowup({body:link,call,element:e,button,scopeId,parentId:jobId,childId:v.adjudication_job_id,assertionId,assertionRevision,reviewRevision,active:()=>active()&&t===serial});}),link);
   }
  }else{
   if(v.completion_verified!==false||['outcome','reported_confidence','recorded_assessment_applied','adjudication_job_id'].some(k=>v[k]!==null))throw Error('INVALID');
   const messages={not_saved:'尚无保存报告，未显示结论。',unbound:'旧报告缺少原生绑定，未显示结论。',unavailable:'报告记录超限或完整性异常，未显示结论。'};
   if(!Object.hasOwn(messages,v.proof_state)||(v.proof_state!=='unavailable'&&!target)||(v.proof_state==='not_saved'&&(v.reason!==null||v.stored_state==='succeeded'))||(v.proof_state==='unbound'&&(v.reason!=='LEGACY_UNBOUND'||v.stored_state!=='succeeded'))||(v.proof_state==='unavailable'&&!['RECORD_BUDGET','RECORD_INTEGRITY'].includes(v.reason)))throw Error('INVALID');
   body.replaceChildren(e('p',messages[v.proof_state]));
  }
  body.append(e('p','回执仅证明报告归属，不证明模型实际执行、事实正确或当前 L3 采信。'));
 }catch{if(active())body.replaceChildren(e('p','原生报告核对失败或候选版本不匹配，未显示报告结论。'));}
}

async function renderCandidateFollowup({body,call,element:e,button,scopeId,parentId,childId,assertionId,assertionRevision,reviewRevision,active}){
 if(!active())return;body.replaceChildren(e('p','正在核对裁决创建关联。'));
 try{
  const v=await call('verification_followup_get',{parent_job_id:parentId});if(!active())return;
  if(v?.schema!=='seraph.verification-followup-detail/1'||v.scope_id!==scopeId||v.parent_job_id!==parentId||v.read_only!==true||['adjudication_completion_verified','current_inputs_checked','factual_truth_proven','acceptance_proven','model_called','knowledge_changed'].some(k=>v[k]!==false))throw Error('INVALID');
  if(v.proof_state==='verified'){
   if(v.reason!==null||v.creation_link_verified!==true||v.adjudication_job_id!==childId||v.assertion_id!==assertionId||v.assertion_revision!==assertionRevision||v.review_revision!==reviewRevision||!Object.hasOwn(states,v.adjudication_stored_state))throw Error('INVALID');
   body.replaceChildren(e('h4','裁决创建关联已核实'),e('p',`裁决 ${childId} · 保存状态：${states[v.adjudication_stored_state]}`),e('p','创建关联不代表裁决完成或当前 L3 采信。'));
   const report=e('section',undefined,'card');let serial=0;
   body.append(button('核对裁决原生报告 '+childId,async()=>{if(!active())return;const t=++serial;await renderCandidateReport({body:report,call,element:e,button,scopeId,jobId:childId,assertionId,assertionRevision,reviewRevision,expectedKind:'knowledge.adjudicate',active:()=>active()&&t===serial});}),report);
  }else{
   const reasons={not_saved:null,not_applicable:null,unbound:'LEGACY_UNBOUND'};
   if(v.creation_link_verified!==false||['adjudication_job_id','adjudication_stored_state','assertion_id','assertion_revision','review_revision'].some(k=>v[k]!==null)||(v.proof_state==='unavailable'?!['RECORD_BUDGET','RECORD_INTEGRITY'].includes(v.reason):!Object.hasOwn(reasons,v.proof_state)||v.reason!==reasons[v.proof_state]))throw Error('INVALID');
   body.replaceChildren(e('p','裁决创建关联尚未核实，未提供裁决报告入口。'));
  }
 }catch{if(active())body.replaceChildren(e('p','裁决关联核对失败或版本不匹配，未提供裁决报告入口。'));}
}

async function renderCandidateAssessment({body,call,element:e,scopeId,jobId,assertionId,assertionRevision,reviewRevision,active}){
 if(!active())return;body.replaceChildren(e('p','正在核对原审核与当前版本。'));
 try{
  const v=await call('verification_assessment_get',{job_id:jobId});if(!active())return;
  if(v?.schema!=='seraph.verification-assessment-detail/1'||v.scope_id!==scopeId||v.job_id!==jobId||v.read_only!==true||v.current_review_selection_only!==true||['model_called','knowledge_changed','acceptance_proven','factual_truth_proven'].some(k=>v[k]!==false))throw Error('INVALID');
  if(v.proof_state==='verified'){
   const s=v.snapshot,names={verified:'已核实',rejected:'已否决',needs_review:'待复核',unassessed:'未评估'},score=n=>typeof n==='number'&&Number.isFinite(n)&&n>=0&&n<=1;
   if(!s||v.reason!==null||s.job_id!==jobId||s.assertion_id!==assertionId||s.assertion_revision!==assertionRevision||s.assessment_review_revision!==reviewRevision+1||!integer(s.returned_review_revision)||s.returned_review_revision<s.assessment_review_revision||!Object.hasOwn(names,s.assessment_status)||s.assessment_status==='unassessed'||!score(s.assessment_confidence)||!integer(s.current_assertion_revision)||s.current_assertion_revision<1||!integer(s.current_selected_review_revision)||!Object.hasOwn(names,s.current_review_status)||!(s.current_review_confidence===null||score(s.current_review_confidence))||s.assessment_operation_verified!==true||['current_source_validity_checked','acceptance_proven','factual_truth_proven'].some(k=>s[k]!==false)||s.assessment_is_latest!==(s.current_assertion_revision===assertionRevision&&s.current_selected_review_revision===s.assessment_review_revision)||(s.current_selected_review_revision===0&&(s.current_review_status!=='unassessed'||s.current_review_confidence!==null))||(s.assessment_is_latest&&(s.current_review_status!==s.assessment_status||s.current_review_confidence!==s.assessment_confidence)))throw Error('INVALID');
   body.replaceChildren(e('h4','原审核操作归属已核实'),e('p',`原审核第 ${s.assessment_review_revision} 版：${names[s.assessment_status]} · 当时评分 ${s.assessment_confidence}`),e('p',`当前断言第 ${s.current_assertion_revision} 版 · 选中审核第 ${s.current_selected_review_revision} 版：${names[s.current_review_status]} · 评分 ${s.current_review_confidence??'未评估'}`),e('p',s.assessment_is_latest?'原审核仍是当前版本所选审核。':'当前版本或审核已变化，原评分不能作为当前审核。'),e('p','这里核对存储中的审核选择，未检查当前来源有效性，也不证明 L3 采信。'));
  }else{
   const reasons={not_saved:null,not_applied:null,unbound:'LEGACY_UNBOUND'};
   if(v.snapshot!==null||(v.proof_state==='unavailable'?!['RECORD_BUDGET','RECORD_INTEGRITY'].includes(v.reason):!Object.hasOwn(reasons,v.proof_state)||v.reason!==reasons[v.proof_state]))throw Error('INVALID');
   body.replaceChildren(e('p','原审核关联尚未核实，未展示当前审核评分。'));
  }
 }catch{if(active())body.replaceChildren(e('p','审核关联读取失败或版本不匹配，未展示当前审核评分。'));}
}

async function renderCandidateAcceptance({body,call,element:e,button,scopeId,assertionId,candidateRevision,active}){
 if(!active())return;body.replaceChildren(e('p','正在核对 L3 存储采信操作。'));
 try{
  const v=await call('acceptance_proof_get',{assertion_id:assertionId});if(!active())return;
  if(v?.schema!=='seraph.acceptance-operation-detail/1'||v.scope_id!==scopeId||v.assertion_id!==assertionId||v.read_only!==true||v.stored_operation_only!==true||['effective_acceptance_checked','factual_truth_proven','model_called','knowledge_changed'].some(k=>v[k]!==false)||!integer(v.current_assertion_revision)||v.current_assertion_revision<candidateRevision)throw Error('INVALID');
  if(v.proof_state==='verified'){
   const names={accepted:'存储为已采信',disputed:'存储为有争议',retracted:'存储为已撤回'};
   if(v.reason!==null||v.acceptance_operation_verified!==true||!Object.hasOwn(names,v.status)||!integer(v.acceptance_revision)||v.acceptance_revision<1||!integer(v.accepted_assertion_revision)||v.accepted_assertion_revision<1||v.accepted_assertion_revision>v.current_assertion_revision||v.accepted_version_is_current!==(v.accepted_assertion_revision===v.current_assertion_revision))throw Error('INVALID');
   body.replaceChildren(e('h4','L3 存储操作归属已核实'),e('p',`${names[v.status]} · 采信修订第 ${v.acceptance_revision} 版 · 指向断言第 ${v.accepted_assertion_revision} 版`),e('p',`当前 L2 断言第 ${v.current_assertion_revision} 版；${v.accepted_version_is_current?'L3 指向当前 L2 版本。':'L3 指向较旧版本，未将新候选自动视为已采信。'}`));
   const eligibility=e('section',undefined,'card');let serial=0;
   body.append(button('检查当前自动策略 '+assertionId,async()=>{if(!active())return;const t=++serial;await renderCandidateEligibility({body:eligibility,call,element:e,scopeId,assertionId,acceptanceRevision:v.acceptance_revision,targetRevision:v.accepted_assertion_revision,minimumCurrentRevision:v.current_assertion_revision,decisionStatus:v.status,active:()=>active()&&t===serial});}),eligibility);
  }else{
   if(v.acceptance_operation_verified!==false||v.accepted_version_is_current!==false||['acceptance_revision','accepted_assertion_revision','status'].some(k=>v[k]!==null))throw Error('INVALID');
   const messages={not_recorded:'尚无存储采信决定。',unbound:'旧采信记录缺少原生绑定，未展示决定。',unavailable:'采信记录超限或完整性异常，未展示决定。'};
   if(!Object.hasOwn(messages,v.proof_state)||(v.proof_state==='unavailable'?!['RECORD_BUDGET','RECORD_INTEGRITY'].includes(v.reason):v.reason!==null))throw Error('INVALID');
   body.replaceChildren(e('p',messages[v.proof_state]));
  }
  body.append(e('p','这里只核对存储操作；请单独检查当前自动策略，不证明事实正确或当前可供采信。'));
 }catch{if(active())body.replaceChildren(e('p','L3 存储采信读取失败或版本不匹配，未展示决定。'));}
}

async function renderCandidateEligibility({body,call,element:e,scopeId,assertionId,acceptanceRevision,targetRevision,minimumCurrentRevision,decisionStatus,active}){
 if(!active())return;body.replaceChildren(e('p','正在检查当前自动策略资格。'));
 try{
  const v=await call('acceptance_eligibility_get',{assertion_id:assertionId});if(!active())return;
  if(v?.schema!=='seraph.acceptance-policy-eligibility/1'||v.scope_id!==scopeId||v.assertion_id!==assertionId||v.read_only!==true||['model_called','knowledge_changed','retrieval_acceptance_verified','promotion_cause_proven','factual_truth_proven'].some(k=>v[k]!==false)||!Number.isFinite(v.checked_at)||!integer(v.current_assertion_revision)||v.current_assertion_revision<minimumCurrentRevision)throw Error('INVALID');
  if(v.acceptance_proof_state!=='verified'||v.acceptance_revision!==acceptanceRevision||v.accepted_assertion_revision!==targetRevision||v.decision_status!==decisionStatus){body.replaceChildren(e('p','采信决定已变化或无法核实，请重新读取 L3 存储采信。'));return;}
  const fields=['policy_revision','verification_policy_revision','automatic_promotion_enabled','guarded_policy_ready','effective_min_confidence','independent_sources'];
  if(['qualified','blocked'].includes(v.state)){
   if(v.reason!==null||v.eligibility_checked!==true||!integer(v.policy_revision)||!integer(v.verification_policy_revision)||!integer(v.independent_sources)||typeof v.automatic_promotion_enabled!=='boolean'||typeof v.guarded_policy_ready!=='boolean'||!Number.isFinite(v.effective_min_confidence)||v.effective_min_confidence<0||v.effective_min_confidence>1||!['accepted','disputed','retracted'].includes(v.decision_status)||!Array.isArray(v.reasons)||v.reasons.length>66||v.reasons.some(r=>typeof r!=='string'||!/^[A-Z0-9_]{1,80}$/.test(r))||JSON.stringify(v.reasons)!==JSON.stringify([...new Set(v.reasons)].sort()))throw Error('INVALID');
   const native=v.reasons.filter(r=>!['AUTOMATIC_PROMOTION_DISABLED','STORED_DECISION_NOT_ACCEPTED'].includes(r));
   if(v.reasons.includes('AUTOMATIC_PROMOTION_DISABLED')===v.automatic_promotion_enabled||v.reasons.includes('STORED_DECISION_NOT_ACCEPTED')!==(v.decision_status!=='accepted')||Boolean(native.length)===v.guarded_policy_ready||(v.state==='qualified')!==!v.reasons.length)throw Error('INVALID');
   body.replaceChildren(e('h4',v.state==='qualified'?'当前自动策略条件满足':'当前自动策略条件未满足'),e('p',`检查时间：${new Date(v.checked_at*1000).toLocaleString()} · 指向断言第 ${targetRevision} 版`),e('p',`晋升策略第 ${v.policy_revision} 版 · 核实策略第 ${v.verification_policy_revision} 版 · 阈值 ${v.effective_min_confidence} · 独立来源 ${v.independent_sources} 项`),e('p',`自动晋升${v.automatic_promotion_enabled?'已启用':'已暂停'}；原生证据等条件${v.guarded_policy_ready?'满足':'未满足'}。`));
   const labels={CONFIDENCE_BELOW_THRESHOLD:'审核评分低于当前阈值',REVIEW_REQUIRED:'需要核实审核',INDEPENDENT_EVIDENCE_REQUIRED:'独立证据不足',AUTOMATIC_PROMOTION_DISABLED:'自动晋升已暂停',STORED_DECISION_NOT_ACCEPTED:'当前存储决定不是已采信',EXPIRED:'已过有效期',NOT_YET_VALID:'尚未到生效时间'};
   for(const reason of v.reasons)body.append(e('p',labels[reason]||reason));
  }else{
   if(v.state!=='unavailable'||v.reason!=='CHECK_UNAVAILABLE'||v.eligibility_checked!==false||!Array.isArray(v.reasons)||v.reasons.length||fields.some(k=>v[k]!==null))throw Error('INVALID');
   body.replaceChildren(e('p','本次自动策略检查不可用，未视为条件满足。'));
  }
  body.append(e('p','只检查此刻的自动策略，不改变人工采信，也不证明实际检索结果、事实正确或本裁决导致此次采信。'));
 }catch{if(active())body.replaceChildren(e('p','自动策略检查读取失败或结果矛盾，未显示资格结论。'));}
}

async function renderCandidateCause({body,call,element:e,scopeId,jobId,assertionId,assertionRevision,reviewRevision,active}){
 if(!active())return;body.replaceChildren(e('p','正在核对本报告与当前自动采信的原生关联。'));
 try{
  const v=await call('promotion_cause_get',{job_id:jobId});if(!active())return;
  if(v?.schema!=='seraph.promotion-cause-detail/1'||v.scope_id!==scopeId||v.job_id!==jobId||v.read_only!==true||['current_eligibility_checked','complete_graph_proven','factual_truth_proven','model_called','knowledge_changed'].some(k=>v[k]!==false))throw Error('INVALID');
  if(v.proof_state==='verified'){
   const p=v.link;
   if(v.reason!==null||!p||p.job_id!==jobId||p.assertion_id!==assertionId||p.assertion_revision!==assertionRevision||p.review_revision!==reviewRevision+1||!integer(p.acceptance_revision)||p.acceptance_revision<1||p.causal_binding_verified!==true||p.current_eligibility_checked!==false||p.factual_truth_proven!==false)throw Error('INVALID');
   body.replaceChildren(e('h4','本报告至当前自动采信的事务关联已核实'),e('p',`本报告原审核第 ${p.review_revision} 版 → 自动采信修订第 ${p.acceptance_revision} 版 · 断言第 ${p.assertion_revision} 版`),e('p','原生事务使用这份报告对应的准确审核生成当前存储自动采信；未据时间或名称推断。'));
  }else{
   const messages={not_proven:'当前自动采信关联尚未证明。',not_saved:'尚无保存报告，未证明自动采信关联。',not_applied:'本报告未应用审核，未证明自动采信关联。',unbound:'历史记录缺少原生绑定，未证明自动采信关联。',unavailable:'记录超限或完整性异常，未证明自动采信关联。'};
   const reasons={not_proven:'CURRENT_LINK_NOT_PROVEN',not_saved:null,not_applied:null,unbound:'LEGACY_UNBOUND'};
   if(v.link!==null||!Object.hasOwn(messages,v.proof_state)||(v.proof_state==='unavailable'?!['RECORD_BUDGET','RECORD_INTEGRITY'].includes(v.reason):v.reason!==reasons[v.proof_state]))throw Error('INVALID');
   body.replaceChildren(e('p',messages[v.proof_state]),e('p','未证明当前关联，不等于历史上从未有关联。'));
  }
  body.append(e('p','本次不检查当前资格，也不证明模型实际执行、事实正确或完整处理链。'));
 }catch{if(active())body.replaceChildren(e('p','自动采信关联核对失败或报告版本不匹配，未展示因果结论。'));}
}
