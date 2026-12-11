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
 const states={queued:'待领取',running:'处理中',retry_wait:'等待重试',succeeded:'任务完成',failed:'任务失败',cancelled:'已取消',superseded:'输入已失效'};
 const reviewNames={unassessed:'未评估',verified:'已核实',needs_review:'待复核',rejected:'已否决'},outcomes={verified:'报告已核实',rejected:'报告否决',uncertain:'证据不足，尚待查实'},reasons={opposite_polarity_same_structured_claim:'同一主张存在正反说法',different_values_explicit_single_predicate:'单值关系出现不同取值'};
 body.append(e('p','任务完成不等于已采信。列表展示保存的状态；检查当前有效性不会领取或修改任务。'));
 const controls=e('div',undefined,'actions');body.append(controls);
 function choice(label,values){const wrap=e('label',label),select=e('select');select.setAttribute('aria-label',label);for(const [value,name] of Object.entries(values)){const option=e('option',name);option.value=value;select.append(option);}wrap.append(select);controls.append(wrap);return select;}
 const stage=choice('查实阶段',{'':'全部阶段',verify:'Agent 查实',adjudicate:'特权裁决'}),state=choice('任务状态',{'':'全部状态',...states});
 const requests=new WeakMap(),cards=new WeakMap();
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
 function matchingTask(job,item){
  const p=job?.payload;
  return job?.id===item.id&&job.kind===item.kind&&p?.assertion_id===item.assertion_id&&p.assertion_revision===item.assertion_revision
   &&(item.review_revision===undefined||p.review_revision===item.review_revision)
   &&Object.hasOwn(job,'result')&&(job.result===null||(job.result&&typeof job.result==='object'&&!Array.isArray(job.result)))
   &&Object.hasOwn(states,job.state)&&Number.isSafeInteger(job.attempts)&&job.attempts>=0
   &&Number.isSafeInteger(job.max_attempts)&&job.max_attempts>=1&&job.max_attempts<=100&&job.attempts<=job.max_attempts;
 }
 function updateCard(item,job){const card=cards.get(item);if(card){card.status.textContent=`${states[job.state]} · ${item.id}`;card.attempts.textContent=`${item.assertion_id} · 知识第 ${item.assertion_revision} 版 · 已尝试 ${job.attempts} 次`;}}
 async function report(item,parent){
  const job=await readDetail('verification_get',item,parent);if(!job)return;parent.replaceChildren();
  if(!matchingTask(job,item)){parent.append(e('p','任务或知识版本引用不匹配，未展示这份报告，请重新读取。'));return;}
  updateCard(item,job);
  parent.append(e('p',`保存状态：${states[job.state]} · 尝试 ${job.attempts}/${job.max_attempts}`));
  const result=job.result;
  if(!result){
   const errors={ADJUDICATION_UNCERTAIN:'裁决结果仍不确定，未应用本轮审核。',ADJUDICATION_CONFIDENCE_LOW:'裁决评分未达到查实阈值，未应用本轮审核。',EVALUATOR_FAILED:'评估未完成，未产生本轮审核结果。',TASK_INPUT_CHANGED:'任务输入已变化，不能沿用旧任务结论。'};
   if(job.error_code)parent.append(e('p',errors[job.error_code]||'任务未完成，请核对当前有效性或宿主状态。'));
   if(job.state==='failed'&&job.attempts>=job.max_attempts)parent.append(e('p','本任务尝试预算已耗尽，等待后续处理；不会因此把候选当作已核实。'));
   parent.append(e('p','尚无已保存的完成报告。'));
   if(job.state==='failed')parent.append(button('核对恢复条件',()=>resumePreview(item,parent)));
   return;
  }
  const submission=result.submission;
  if(job.state!=='succeeded'||typeof result.applied!=='boolean'||!submission||!Object.hasOwn(outcomes,submission.outcome)
    ||!Number.isFinite(submission.confidence)||submission.confidence<0||submission.confidence>1||typeof submission.reason!=='string'
    ||(Object.hasOwn(submission,'apply_assessment')&&submission.apply_assessment!==result.applied)){
   parent.append(e('p','报告记录不完整或状态不匹配，尚不能确认审核是否应用。'));return;
  }
  const refs=submission.evidence,review=result.review;
  if((refs!==undefined&&(!Array.isArray(refs)||!refs.length||refs.length>98||refs.some(ref=>!ref||typeof ref.source_id!=='string'||!ref.source_id||!Number.isSafeInteger(ref.source_revision)||ref.source_revision<1)))
    ||(result.applied&&(!review||review.assertion_id!==item.assertion_id||review.assertion_revision!==item.assertion_revision
      ||!Number.isSafeInteger(review.review_revision)||review.review_revision<1||!Number.isSafeInteger(job.payload.review_revision)||review.review_revision<=job.payload.review_revision
      ||!['verified','needs_review','rejected'].includes(review.status)||!(review.status==='needs_review'&&review.confidence===null)&&(!Number.isFinite(review.confidence)||review.confidence<0||review.confidence>1)))){
   parent.append(e('p','审核结果或证据引用不匹配，未将本报告展示为已确认审核。'));return;
  }
  parent.append(e('p',`报告结论：${outcomes[submission.outcome]} · 报告评分 ${submission.confidence}，不自动等于事实可信度。`),e('p',submission.reason),e('p',result.applied?'报告已应用审核（保存记录）；不代表当前知识仍已核实，也不等于 L3 采信。':'报告仅为提案，尚未应用审核。'));
  if(result.adjudication_job_id)parent.append(e('p','后续裁决任务：'+result.adjudication_job_id));
  provenance(parent,submission.model_provenance);
  if(Array.isArray(submission.evidence)&&submission.evidence.length){parent.append(e('h4','报告引用证据'));submission.evidence.forEach((ref,index)=>parent.append(e('p',`${ref.source_id} · 来源第 ${ref.source_revision} 版`),button('查看报告证据 '+(index+1),()=>archivedEvidence(item,parent,ref))));}
 }
 async function resumePreview(item,parent){
  const job=await readDetail('verification_get',item,parent);if(!job)return;
  const page=serial,token=requests.get(parent),current=()=>active()&&page===serial&&requests.get(parent)===token;
  if(matchingTask(job,item))updateCard(item,job);
  const failed=matchingTask(job,item)&&job.state==='failed'&&job.result===null&&job.completion_digest===null&&job.lease_until===null
   &&Number.isSafeInteger(job.fencing_token)&&job.fencing_token>0&&/^[0-9a-f]{64}$/.test(job.input_digest)&&job.max_attempts<100
   &&Number.isFinite(job.updated_at)&&(job.error_code===null||typeof job.error_code==='string')&&(job.retry_digest===null||/^[0-9a-f]{64}$/.test(job.retry_digest));
  if(!failed){parent.replaceChildren(e('p','任务已变化、没有可追加预算或已存在结果，请刷新当前状态。'));return;}
  let capabilities,context;
  try{[capabilities,context]=await Promise.all([call('memory_capabilities',{}),call('verification_context',{job_id:item.id})]);}
  catch{if(current())parent.replaceChildren(e('p','恢复条件尚未核实，未修改任务，请重新核对。'));return;}
  if(!current())return;parent.replaceChildren();
  const permissions=capabilities?.permissions_authorized_now;
  if(!permissions||!['read','write','work','accept'].every(key=>permissions[key]===true)||!Array.isArray(capabilities?.groups?.verification)||!capabilities.groups.verification.some(tool=>tool?.name==='verification_resume')){
   parent.append(e('p','当前身份没有恢复任务所需的完整权限，未修改任务。'));return;
  }
  if(context?.job_id!==job.id||context.state!=='failed'||context.task_versions_current!==true||context.assertion?.assertion_id!==job.payload.assertion_id
    ||context.assertion.current_revision!==job.payload.assertion_revision||context.review?.review_revision!==job.payload.review_revision){
   parent.append(e('p','知识、证据或策略已变化，不能强行恢复旧任务，请检查当前知识。'));return;
  }
  const maximum=Math.min(10,100-job.max_attempts),budget=e('input'),reason=e('textarea'),summary=e('p'),status=e('p');
  budget.type='number';budget.min='1';budget.max=String(maximum);budget.step='1';budget.value=String(Math.min(3,maximum));budget.setAttribute('aria-label','追加尝试预算');
  reason.maxLength=1500;reason.setAttribute('aria-label','恢复理由');
  const budgetLabel=e('label','追加尝试预算'),reasonLabel=e('label','恢复理由');budgetLabel.append(budget);reasonLabel.append(reason);
  const update=()=>{const n=Number(budget.value);summary.textContent=Number.isSafeInteger(n)&&n>=1&&n<=maximum?`保留已用 ${job.attempts} 次，上限从 ${job.max_attempts} 次增至 ${job.max_attempts+n} 次；继续使用原任务。`:`请输入 1～${maximum} 次追加预算。`;};budget.oninput=update;update();
  parent.append(e('h4','确认恢复原任务'),e('p','本操作只追加明确预算，不重置累计次数，不启动模型，也不应用审核。'),budgetLabel,reasonLabel,summary,status);
  let args,busy=false,done=false;
  const confirm=button('确认追加预算并恢复任务',async()=>{
   if(!current()||busy||done)return;
   if(!args){const n=Number(budget.value),why=reason.value?.trim();if(!Number.isSafeInteger(n)||n<1||n>maximum||!why||why.length>1500){status.textContent='请填写有效追加预算和恢复理由。';return;}
    args={job_id:job.id,expected_fencing_token:job.fencing_token,expected_input_digest:job.input_digest,additional_attempts:n,reason:why,confirm_resume:true,operation_id:crypto.randomUUID()};budget.disabled=true;reason.disabled=true;}
   busy=true;confirm.disabled=true;
   try{const value=await call('verification_resume',structuredClone(args));if(!current())return;
    if(value?.schema!=='seraph.verification-resume/1'||value.job_id!==job.id||value.kind!==job.kind||value.state!=='queued'||value.input_digest!==job.input_digest
      ||value.attempts!==job.attempts||value.previous_max_attempts!==job.max_attempts||value.max_attempts!==job.max_attempts+args.additional_attempts
      ||value.previous_fencing_token!==job.fencing_token||value.fencing_token!==job.fencing_token+1||!Number.isFinite(value.run_after)
      ||value.previous_error_code!==job.error_code||value.previous_retry_digest!==job.retry_digest||value.previous_updated_at!==job.updated_at
      ||value.reason!==args.reason||value.resumed!==true||value.attempts_preserved!==true||value.knowledge_changed!==false||value.model_called!==false)throw Error('UNCONFIRMED_RECEIPT');
    done=true;confirm.hidden=true;status.textContent='预算追加回执已确认，累计次数和原失败记录保留；请刷新读取任务当前状态。';
    parent.append(button('刷新任务状态',()=>{if(current())return report(item,parent);}));
   }catch(error){if(!current())return;
    if(['REVISION_CONFLICT','VERIFICATION_RESUME_BLOCKED','VERIFICATION_BUDGET_LIMIT','FORBIDDEN','INSUFFICIENT_SCOPE','NOT_FOUND','CREDENTIAL_CONTENT','INPUT_INVALID','CONFIRMATION_REQUIRED'].includes(error.message)){
     done=true;confirm.hidden=true;status.textContent='任务、权限或输入条件已变化，恢复未获确认，请重新核对。';if(error.message==='CREDENTIAL_CONTENT')reason.value='';
     parent.append(button('重新核对恢复条件',()=>{if(current())return resumePreview(item,parent);}));
    }else{status.textContent='恢复结果尚未确认；可原样重试本次请求，请勿重复追加新预算。';confirm.textContent='原样重试恢复请求';}
   }finally{busy=false;if(current())confirm.disabled=done;}
  });parent.append(confirm);
 }
 function triggerLabel(item){
  if(item.trigger==='initial_extraction_review/v1')return item.kind==='knowledge.adjudicate'?'首次查实链路 · 后续裁决':'新提取候选 · 首次查实（入队不生成评分）';
  return item.trigger==='structural_conflict/v1'?'结构关系冲突':item.trigger==='review_request'||item.trigger===undefined?'反馈或审核请求':'其他已保存请求';
 }
 async function load(reset){if(!active()||busy)return;busy=true;const token=++serial;more.disabled=true;try{if(reset){after=undefined;more.hidden=true;notice.textContent='正在读取任务列表。';filters={...(stage.value?{stage:stage.value}:{}),...(state.value?{state:state.value}:{})};rows.replaceChildren();}const result=await call('verification_list',{limit:25,...filters,...(assertionId?{assertion_id:assertionId}:{}),...(after?{after}:{})});if(!active()||token!==serial)return;for(const item of result.items){const card=e('article',undefined,'card'),detail=e('div'),savedState=e('p',`${states[item.state]||'未知保存状态'} · ${item.id}`),attempts=e('p',`${item.assertion_id} · 知识第 ${item.assertion_revision} 版 · 已尝试 ${item.attempts} 次`);cards.set(item,{status:savedState,attempts});card.append(e('h3',item.kind==='knowledge.adjudicate'?'特权裁决':'Agent 查实'),savedState,e('p',triggerLabel(item),'muted'),attempts);const actions=e('div',undefined,'actions');card.append(actions,detail);actions.append(button('查看关联知识',()=>{if(active())openKnowledge(item.assertion_id);}),button('检查当前有效性',()=>inspect(item,detail)),button('查看保存报告',()=>report(item,detail)));rows.append(card);}after=result.next_after;more.hidden=!result.has_more;notice.textContent=rows.children.length?'按任务 ID 分页，非时间排序；当前列表不是有效性核验结果。':'没有符合筛选条件的查实任务。';}catch(error){if(active()&&token===serial)notice.textContent='任务列表读取失败，请重试；不代表没有查实任务。';throw error;}finally{busy=false;if(active())more.disabled=false;}}
 await load(true);
}
