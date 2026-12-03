/* Read-only task inspection. No claim, heartbeat, report or assessment commands. */
function queueAges(row,observed){
 const fields=['oldest_due_at','oldest_due_age_seconds','oldest_expired_lease_at','oldest_expired_lease_age_seconds'];
 if(fields.every(key=>row[key]===undefined))return null;
 for(const [at,age,count] of [[fields[0],fields[1],row.due_waiting],[fields[2],fields[3],row.expired_leases]]){
  if(count===0){if(row[at]!==null||row[age]!==null)throw Error('Invalid empty age');}
  else if(!Number.isFinite(row[at])||!Number.isFinite(row[age])||row[age]<0||row[at]>observed||row[age]!==observed-row[at])throw Error('Invalid queue age');
 }
 return row;
}
function duration(seconds){return seconds<1?'不足 1 秒':`${Math.floor(seconds)} 秒`;}
export async function renderVerificationSummary({body,call,element:e,button,active}){
 const box=e('section',undefined,'card'),result=e('div');let serial=0;
 box.append(e('h3','查实队列概况'),e('p','以下是保存的队列状态，不代表执行器在线。宿主本地待确认报告未被观察；任务完成不等于已采信。'),button('刷新查实队列概况',load),result);body.append(box);
 const labels={queued:'待领取',running:'租约运行中',retry_wait:'等待重试',succeeded:'任务完成',failed:'失败',cancelled:'已取消',superseded:'输入已失效'};
 async function load(){if(!active())return;const token=++serial;result.replaceChildren(e('p','正在读取查实队列概况。'));
  try{const value=await call('verification_summary',{});if(!active()||token!==serial)return;
   const integer=n=>Number.isSafeInteger(n)&&n>=0;
   if(!value||value.stored_counts_only!==true||value.current_inputs_checked!==false||value.executor_observed!==false||value.local_delivery_status!=='not_observed'||!Number.isFinite(value.observed_at))throw Error('Invalid summary');
   for(const stage of ['verify','adjudicate']){const row=value.stages?.[stage];if(!row||!integer(row.total)||!integer(row.due_waiting)||!integer(row.expired_leases)||Object.keys(row.counts??{}).length!==7||Object.keys(labels).some(k=>!integer(row.counts[k]))||Object.values(row.counts).reduce((a,b)=>a+b,0)!==row.total||row.due_waiting>row.counts.queued+row.counts.retry_wait||row.expired_leases>row.counts.running)throw Error('Invalid counts');queueAges(row,value.observed_at);}
   result.replaceChildren(e('p','读取时间：'+new Date(value.observed_at*1000).toLocaleString()));
   for(const [stage,title] of [['verify','Agent 查实'],['adjudicate','特权裁决']]){const row=value.stages[stage],section=e('article');section.append(e('h4',`${title} · 共 ${row.total} 项`));section.append(e('p',Object.entries(labels).map(([state,label])=>`${label}：${row.counts[state]}`).join(' · ')));section.append(e('p',`已到期等待：${row.due_waiting}；仍需核对输入与领取权限。`));if(row.expired_leases)section.append(e('p',`过期租约：${row.expired_leases}；未在本次读取中回收，不能据此判断宿主在线。`));
    if(queueAges(row,value.observed_at)){
     section.append(e('p',row.oldest_due_at===null?'当前无到期等待任务。':`最长等待：${duration(row.oldest_due_age_seconds)}（从可领取时刻起算）。`));
     section.append(e('p',row.oldest_expired_lease_at===null?'当前无过期租约。':`最久租约过期：${duration(row.oldest_expired_lease_age_seconds)}；尚未回收。`));
    }else section.append(e('p','接口未提供等待与租约过期时长。'));
    result.append(section);}
  }catch{if(active()&&token===serial)result.replaceChildren(e('p','查实队列概况读取失败，请重试；不代表没有任务。'));}
 }
 await load();
}

export async function renderVerificationTasks({body,call,element:e,button,active,assertionId,openKnowledge}){
 const states={queued:'待领取',running:'处理中',retry_wait:'等待重试',succeeded:'任务完成',failed:'任务失败',superseded:'输入已失效'};
 const reviewNames={unassessed:'未评估',verified:'已核实',needs_review:'待复核',rejected:'已否决'},outcomes={verified:'报告已核实',rejected:'报告否决',uncertain:'证据不足，尚待查实'},reasons={opposite_polarity_same_structured_claim:'同一主张存在正反说法',different_values_explicit_single_predicate:'单值关系出现不同取值'};
 body.append(e('p','任务完成不等于已采信。列表展示保存的状态；检查当前有效性不会领取或修改任务。'));
 const controls=e('div',undefined,'actions');body.append(controls);
 function choice(label,values){const wrap=e('label',label),select=e('select');select.setAttribute('aria-label',label);for(const [value,name] of Object.entries(values)){const option=e('option',name);option.value=value;select.append(option);}wrap.append(select);controls.append(wrap);return select;}
 const stage=choice('查实阶段',{'':'全部阶段',verify:'Agent 查实',adjudicate:'特权裁决'}),state=choice('任务状态',{'':'全部状态',...states});
 const requests=new WeakMap();
 const rows=e('div'),notice=e('p');body.append(notice,rows);let after,serial=0,busy=false,filters={};
 const more=button('加载更多查实任务',()=>load(false));more.hidden=true;
 controls.append(button('筛选查实任务',()=>load(true)));body.append(more);
 async function readDetail(name,item,parent,parameters={job_id:item.id}){
  if(!active())return null;
  const token=serial,request=(requests.get(parent)||0)+1;requests.set(parent,request);
  const current=()=>active()&&token===serial&&requests.get(parent)===request;
  parent.replaceChildren(e('p','正在读取，请勿将先前结果当作本次核验。'));
  try{const result=await call(name,parameters);return current()?result:null;}
  catch(error){if(!current())return null;parent.replaceChildren(e('p','读取失败，尚未获得本次结果，请重试。'));throw error;}
 }
 async function inspect(item,parent){const context=await readDetail('verification_context',item,parent);if(!context)return;parent.replaceChildren();parent.append(e('p',context.task_versions_current?'任务输入仍匹配当前记录；提交时仍须重新核对租约和版本。':'任务输入已变化，不能沿用该任务应用结论。'),e('p',`当前审核：${reviewNames[context.review.status]||'未知审核状态'} · 置信度 ${context.review.confidence??'未评估'}`));const conflicts=context.structural_conflicts;parent.append(e('p',`结构冲突候选 ${conflicts.conflicting_counterpart_count} 条${!conflicts.complete?' · 检查不完整':''}${conflicts.truncated?' · 已截断':''}${context.counterpart_snapshot_complete===false?' · 对方上下文不完整':''}。候选不是已核实矛盾。`));for(const conflict of conflicts.conflicts||[])parent.append(e('p',`${conflict.assertion_id} · 第 ${conflict.assertion_revision} 版 · ${reasons[conflict.reason]||'待核对的结构冲突'}`));}
 async function archivedEvidence(item,parent,ref){
  const source=await readDetail('source_get',item,parent,{source_id:ref.source_id,source_revision:ref.source_revision});if(!source)return;
  parent.replaceChildren();
  if(source.source_id!==ref.source_id||source.revision!==ref.source_revision||typeof source.content!=='string'){parent.append(e('p','来源响应与报告引用不匹配，未展示正文，请重新核实。'));return;}
  parent.append(e('h4','报告引用的归档来源'),e('p',`${ref.source_id} · 第 ${ref.source_revision} 版`),e('p','这里展示报告所引归档版本，不代表来源当前内容或事实已核实。'),e('pre',source.content),button('返回保存报告',()=>report(item,parent)));
 }
 function provenance(parent,model){
  if(!model||typeof model!=='object'||Array.isArray(model))return;
  const box=e('details',undefined,'verification-provenance');box.append(e('summary','模型与提示词版本'),e('p','版本信息由报告者声明；摘要校验不证明模型实际执行，也不代表已采信。'),e('p',`模型配置第 ${model.model_revision} 版 · 处理配方 ${model.recipe}`));
  if(model.skill)box.append(e('p',`固定提示词：${model.skill.skill_id} · 第 ${model.skill.revision} 版`));
  for(const [key,label] of [['instructions_sha256','组合提示词摘要'],['context_digest','读取上下文摘要']])if(model[key])box.append(e('p',label),e('code',String(model[key])));
  if(model.skill?.content_digest)box.append(e('p','Skill 内容摘要'),e('code',String(model.skill.content_digest)));
  parent.append(box);
 }
 async function report(item,parent){const job=await readDetail('verification_get',item,parent);if(!job)return;parent.replaceChildren();const result=job.result;if(!result){parent.append(e('p','尚无已保存的完成报告。'));return;}const submission=result.submission;if(!submission){parent.append(e('p','此任务未包含可展示的查实提案。'));return;}parent.append(e('p',`报告结论：${outcomes[submission.outcome]||'未知报告结论'} · 报告评分 ${submission.confidence}，不自动等于事实可信度。`),e('p',submission.reason),e('p',result.applied?'报告已应用审核；不表示自动晋升或结构冲突已解决。':'报告仅为提案，尚未应用审核。'));if(result.adjudication_job_id)parent.append(e('p','后续裁决任务：'+result.adjudication_job_id));provenance(parent,submission.model_provenance);if(submission.evidence?.length){parent.append(e('h4','报告引用证据'));submission.evidence.forEach((ref,index)=>parent.append(e('p',`${ref.source_id} · 来源第 ${ref.source_revision} 版`),button('查看报告证据 '+(index+1),()=>archivedEvidence(item,parent,ref))));}}
 async function load(reset){if(!active()||busy)return;busy=true;const token=++serial;more.disabled=true;try{if(reset){after=undefined;more.hidden=true;notice.textContent='正在读取任务列表。';filters={...(stage.value?{stage:stage.value}:{}),...(state.value?{state:state.value}:{})};rows.replaceChildren();}const result=await call('verification_list',{limit:25,...filters,...(assertionId?{assertion_id:assertionId}:{}),...(after?{after}:{})});if(!active()||token!==serial)return;for(const item of result.items){const card=e('article',undefined,'card'),detail=e('div');card.append(e('h3',item.kind==='knowledge.adjudicate'?'特权裁决':'Agent 查实'),e('p',`${states[item.state]||item.state} · ${item.id}`),e('p',`${item.assertion_id} · 知识第 ${item.assertion_revision} 版 · 已尝试 ${item.attempts} 次`));const actions=e('div',undefined,'actions');card.append(actions,detail);actions.append(button('查看关联知识',()=>{if(active())openKnowledge(item.assertion_id);}),button('检查当前有效性',()=>inspect(item,detail)),button('查看保存报告',()=>report(item,detail)));rows.append(card);}after=result.next_after;more.hidden=!result.has_more;notice.textContent=rows.children.length?'按任务 ID 分页，非时间排序；当前列表不是有效性核验结果。':'没有符合筛选条件的查实任务。';}catch(error){if(active()&&token===serial)notice.textContent='任务列表读取失败，请重试；不代表没有查实任务。';throw error;}finally{busy=false;if(active())more.disabled=false;}}
 await load(true);
}
