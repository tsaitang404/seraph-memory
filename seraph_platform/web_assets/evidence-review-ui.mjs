import {renderSourceDecisionLifecycle,renderSourceReviewHistory} from './source-decision-lifecycle.mjs';
/* Native pending-source review. Text stays text; approval and append are separate writes. */
const positive=v=>Number.isSafeInteger(v)&&v>0,key=v=>typeof v==='string'&&v.length>0,sha=v=>typeof v==='string'&&/^[0-9a-f]{64}$/.test(v);
const states={pending_evidence:'待复核来源',active_support:'已加入活动支持',held:'当前暂停'};
const jobs={queued:'已排队',running:'处理中',retry_wait:'等待重试',succeeded:'评估完成',failed:'评估失败',cancelled:'已取消',superseded:'输入已变化'};
const verdicts={supports:'支持',contradicts:'反驳',insufficient:'依据不足'};
function assessment(v){return v===null||(v&&key(v.job_id)&&Object.hasOwn(jobs,v.state)&&Number.isSafeInteger(v.attempts)&&v.attempts>=0&&typeof v.inputs_current==='boolean'&&typeof v.stored_result_present==='boolean'&&v.evidence_approved===false&&v.read_only===true&&(v.observation===null||(v.inputs_current&&v.state==='succeeded'&&v.stored_result_present&&Object.hasOwn(verdicts,v.observation.verdict)&&key(v.observation.reason)&&Array.isArray(v.observation.quotes)&&v.observation.quotes.length<=10&&v.observation.quotes.every(key))));}
export async function renderAgentSourceReview({parent,call,element:e,active,extensionId,sourceId,sourceRevision,button,onAdjudication}){
 if(!active())return;parent.replaceChildren(e('p','正在读取 Agent 来源复核。'));
 try{const r=await call('evidence_source_review_current',{extension_id:extensionId});if(!active())return;
  if(r===null){parent.replaceChildren(e('p','当前输入尚无 Agent 来源复核任务；读取不会创建任务。'));return;}
  if(r?.schema!=='seraph.evidence-source-review-status/1'||r.extension_id!==extensionId||(sourceId!==undefined&&r.source_id!==sourceId)||(sourceRevision!==undefined&&r.source_revision!==sourceRevision)||!key(r.job_id)||!key(r.assertion_id)||!positive(r.assertion_revision)||!key(r.source_id)||!positive(r.source_revision)||!Object.hasOwn(jobs,r.state)||!Number.isSafeInteger(r.attempts)||r.attempts<0||!Number.isSafeInteger(r.fencing_token)||r.fencing_token<0||!sha(r.binding_digest)||r.read_only!==true||typeof r.inputs_current!=='boolean'||typeof r.stored_result_present!=='boolean'||['evidence_approved','evidence_appended','confidence_changed','knowledge_accepted','model_called'].some(k=>r[k]!==false)||!(r.observation===null||(r.inputs_current&&r.stored_result_present&&r.state==='succeeded'&&Object.hasOwn(verdicts,r.observation.verdict)&&key(r.observation.reason)&&Array.isArray(r.observation.quotes)&&r.observation.quotes.length<=10&&r.observation.quotes.every(key))))throw Error('Invalid Agent source review');
  parent.replaceChildren(e('h4','Agent 来源复核（独立观察）'),e('p',`${jobs[r.state]} · 已尝试 ${r.attempts} 次 · ${r.inputs_current?'输入当前有效':'输入已变化'}`),e('p','这份观察不覆盖原模型观察，不证明来源真实或独立，不批准证据、不修改评分。'));
  if(r.observation){parent.append(e('p',`Agent 判断：${verdicts[r.observation.verdict]}`),e('p',r.observation.reason));for(const quote of r.observation.quotes)parent.append(e('blockquote',quote));}
  if(r.inputs_current&&r.state==='succeeded'&&typeof button==='function'&&typeof onAdjudication==='function')parent.append(button('查看独立裁决',()=>{if(active())return onAdjudication(r);}));
 }catch{if(active())parent.replaceChildren(e('p','Agent 来源复核未能读取，可能策略已关闭、输入已变化或权限不足；未当作没有任务。'));}
}
export async function renderEvidenceReviews({body,call,element:e,button,active,scopeId,openKnowledge,onKnowledgeChanged=()=>{}}){
 let generation=0;
 const live=t=>active()&&t===generation;
 async function list(){
  if(!active())return;const t=++generation;body.replaceChildren(e('h3','待审来源与证据复核'),e('p','登记记录保留历史；列表不表示来源当前有效，也不表示证据已获批准。请逐条读取当前状态。'));
  const rows=e('div'),status=e('p');body.append(rows,status);let after=null,busy=false,done=false;const seen=new Set();
  const more=button('加载更多待审来源',load);body.append(more);
  async function load(){if(!live(t)||busy||done)return;busy=true;more.disabled=true;
   try{const r=await call('evidence_review_list',{limit:25,...(after?{after_id:after}:{})});if(!live(t))return;
    if(r?.read_only!==true||r.current_state_checked!==false||!Array.isArray(r.items)||r.items.length>25||typeof r.has_more!=='boolean'||r.has_more!==(r.next_after!==null)||(r.has_more&&(!r.items.length||r.next_after!==r.items.at(-1).extension_id)))throw Error('Invalid page');
    let previous=after??'';for(const item of r.items){if(!key(item.extension_id)||item.extension_id<=previous||seen.has(item.extension_id)||!key(item.assertion_id)||!positive(item.assertion_revision)||!key(item.source_id)||!positive(item.source_revision)||item.state!=='pending'||item.accepted_support!==false||typeof item.source_current!=='boolean')throw Error('Invalid row');previous=item.extension_id;}
    for(const item of r.items){seen.add(item.extension_id);const row=e('article',undefined,'card');row.append(e('p',`知识 ${item.assertion_id} · 第 ${item.assertion_revision} 版`),e('p',`来源 ${item.source_id} · 第 ${item.source_revision} 版`),button('查看来源复核',()=>{if(live(t))return detail(item.extension_id);}));rows.append(row);}
    after=r.next_after;done=!r.has_more;more.hidden=done;status.textContent=seen.size?`已加载 ${seen.size} 条登记；当前状态需逐条核对。`:'尚无来源复核登记。';
   }catch{if(live(t))status.textContent='来源复核列表读取失败；现有记录保留，请重试。';}finally{busy=false;if(live(t))more.disabled=false;}
  }await load();
 }
 async function detail(id){
  if(!active())return;const t=++generation;body.replaceChildren(e('p','正在读取当前来源复核。'));let d;
  try{d=await call('evidence_review_get',{extension_id:id});if(!live(t))return;
   if(d?.extension_id!==id||!key(d.assertion_id)||!positive(d.assertion_revision)||!key(d.source_id)||!positive(d.source_revision)||!key(d.adoption_id)||!Object.hasOwn(states,d.state)||d.read_only!==true||d.knowledge_accepted!==false||['source_current','source_lineage_usable','content_suppressed','routing_current','source_support_active'].some(k=>typeof d[k]!=='boolean')||d.source_support_active!==(d.state==='active_support')||!assessment(d.assessment)||(d.content_suppressed&&d.assessment!==null)||(d.state!=='held'&&(!d.source_lineage_usable||d.content_suppressed||!d.routing_current)))throw Error('Invalid review');
  }catch{if(live(t))body.replaceChildren(e('p','当前复核读取失败或权限不足；未提交任何操作。'),button('返回来源登记',list));return;}
  body.replaceChildren(e('h3',states[d.state]),e('p',`知识 ${d.assertion_id} · 第 ${d.assertion_revision} 版`),e('p',`来源 ${d.source_id} · 第 ${d.source_revision} 版${d.source_current?'':' · 历史来源版本'}`),e('p','加入支持不证明来源真实或独立，不提高置信度，也不等于 L3 采信。'));
  body.append(button('返回来源登记',list),button('重新核对当前复核',()=>{if(live(t))return detail(id);}));
  if(typeof openKnowledge==='function')body.append(button('查看对应知识',()=>{if(live(t))return openKnowledge(d.assertion_id,d.assertion_revision);}));
  if(d.content_suppressed||!d.source_lineage_usable)body.append(e('p','来源或祖先状态不允许使用；原文与观察已隐藏，不能批准追加。'));
  else{
   const source=e('div');body.append(source);let reading=false;
   body.append(button('读取准确来源原文',async()=>{if(!live(t)||reading)return;reading=true;source.replaceChildren();try{const value=await call('source_get',{source_id:d.source_id,source_revision:d.source_revision});if(!live(t))return;if(value?.source_id!==d.source_id||value.revision!==d.source_revision||typeof value.content!=='string')throw Error('Invalid source');source.append(e('pre',value.content));}catch{if(live(t))source.replaceChildren(e('p','来源当前不可读取；未使用其他版本替代。'));}finally{reading=false;}}));
  }
  body.append(button('批准记录与续办',()=>{if(live(t))return approvals(d);}));
  body.append(button('来源复核历史',()=>{if(live(t))return history(d);}));
  const a=d.assessment;if(a){body.append(e('p',`${jobs[a.state]} · 已尝试 ${a.attempts} 次${a.inputs_current?'':' · 输入已失效'}`));if(a.observation){body.append(e('h4',`模型观察：${verdicts[a.observation.verdict]}（尚未批准）`),e('p',a.observation.reason));for(const quote of a.observation.quotes)body.append(e('blockquote',quote));}}
  if(a?.observation&&a.observation.verdict!=='supports'){const agentPanel=e('div');body.append(button('查看 Agent 来源复核',()=>{if(live(t))return renderAgentSourceReview({parent:agentPanel,call,element:e,active:()=>live(t),extensionId:id,sourceId:d.source_id,sourceRevision:d.source_revision,button,onAdjudication:r=>adjudicate(r,d)});}),agentPanel);}
  if(d.state==='held')body.append(e('p','当前来源、路由或知识状态存在阻碍；请先核实，不能继续追加。'));
  if(d.state==='pending_evidence'&&a?.inputs_current&&a.state==='succeeded'&&a.observation?.verdict==='supports')body.append(button('准备人工批准',()=>{if(live(t))return prepare(d,a.job_id);}));
 }
 async function adjudicate(agent,d){
  if(!active())return;const t=++generation;body.replaceChildren(e('p','正在核对独立裁决。'));const identity={source_review_job_id:agent.job_id};let saved,p,context;
  try{
   saved=await call('evidence_source_adjudication_get',identity);if(!live(t))return;
   if(saved!==null){
    if(saved?.schema!=='seraph.source-adjudication-status/1'||saved.scope_id!==scopeId||saved.source_review_job_id!==agent.job_id||saved.extension_id!==d.extension_id||!key(saved.adjudication_principal_id)||!key(saved.adjudication_operation_id)||!sha(saved.adjudication_digest)||saved.read_only!==true||saved.adjudication_recorded!==true||['evidence_approved','evidence_appended','confidence_changed','knowledge_accepted','model_called'].some(k=>saved[k]!==false)||['inputs_current','issuer_authority_current','eligible_for_preparation'].some(k=>typeof saved[k]!=='boolean')||!(saved.observation===null||(saved.inputs_current&&saved.issuer_authority_current&&Object.hasOwn(verdicts,saved.observation.verdict)&&key(saved.observation.reason)&&Array.isArray(saved.observation.quotes)&&saved.observation.quotes.length<=10&&saved.observation.quotes.every(key)))||saved.eligible_for_preparation!==(saved.inputs_current&&saved.issuer_authority_current&&saved.observation!==null&&saved.observation.verdict==='supports'))throw Error('Invalid source decision');
    body.replaceChildren(e('h3','已保存的独立裁决'),e('p','裁决没有批准或追加证据，评分和 L3 未改变。'));
    if(saved.observation){body.append(e('p',`裁决：${verdicts[saved.observation.verdict]}`),e('p',saved.observation.reason));for(const quote of saved.observation.quotes)body.append(e('blockquote',quote));}
    else body.append(e('p','输入或裁决者权限已变化，裁决正文暂不可用。请重新核对当前来源状态。'));
    if(saved.eligible_for_preparation)body.append(button('按裁决准备批准',()=>{if(live(t))return prepare(d,agent.job_id);}));
    body.append(button('撤回或重新评估',()=>{if(live(t))return lifecycle(agent,d,saved);}));
    body.append(button('返回当前来源复核',()=>{if(live(t))return detail(d.extension_id);}));return;
   }
   if(!agent.observation){body.replaceChildren(e('p','这次来源复核尚无已保存裁决；请返回查看当前任务。'),button('返回当前来源复核',()=>{if(live(t))return detail(d.extension_id);}));return;}
   p=await call('evidence_source_adjudication_preview',identity);if(!live(t))return;
   context=await call('evidence_source_review_context',{job_id:agent.job_id});if(!live(t))return;
   if(p?.schema!=='seraph.source-adjudication-preview/1'||p.scope_id!==scopeId||p.source_review_job_id!==agent.job_id||p.extension_id!==d.extension_id||p.assertion_id!==d.assertion_id||p.assertion_revision!==d.assertion_revision||p.source_id!==d.source_id||p.source_revision!==d.source_revision||p.binding_digest!==agent.binding_digest||p.completion_digest!==agent.completion_digest||p.reported_by!==agent.reported_by||!key(p.decision_actor)||!key(p.original_adoption_administrator)||!sha(p.preview_digest)||p.read_only!==true||p.reporter_known!==(p.reported_by!==null)||p.actor_distinct!==(p.reported_by!==null&&p.reported_by!==p.decision_actor)||p.actor_is_original_owner!==(p.decision_actor===p.original_adoption_administrator)||context?.schema!=='seraph.evidence-source-review-context/1'||context.job_id!==agent.job_id||context.binding_digest!==p.binding_digest||context.source?.source_id!==d.source_id||context.source.source_revision!==d.source_revision||typeof context.source.content!=='string'||typeof context.canonical?.body?.text!=='string'||context.pending_source_accepted!==false||context.task_versions_current!==true)throw Error('Invalid decision context');
  }catch{if(live(t))body.replaceChildren(e('p','裁决当前输入或权限未能核实；没有记录裁决。'),button('返回当前来源复核',()=>detail(d.extension_id)));return;}
  body.replaceChildren(e('h3','独立裁决来源支持'),e('p','裁决只选择此来源的支持关系，不证明真实或独立，不修改知识评分；追加仍需另行批准和当前原生校验。'),e('h4','当前知识'),e('pre',context.canonical.body.text),e('h4','准确待审来源'),e('pre',context.source.content));
  for(const [label,o] of [['原模型观察',context.prior_observation],['Agent 来源观察',agent.observation]]){body.append(e('h4',label),e('p',verdicts[o.verdict]),e('p',o.reason));for(const quote of o.quotes)body.append(e('blockquote',quote));}
  body.append(button('返回当前来源复核',()=>{if(live(t))return detail(d.extension_id);}));
  if(!p.reporter_known||!p.actor_distinct||!p.actor_is_original_owner){body.append(e('p','需由不同于已知报告者的原采纳管理员裁决；不会猜测旧记录的报告身份或借用其他身份。'));return;}
  const verdict=e('select');verdict.setAttribute('aria-label','来源独立裁决结论');for(const v of ['insufficient','supports','contradicts']){const option=e('option',verdicts[v]);option.value=v;verdict.append(option);}verdict.value='insufficient';
  const quote=e('textarea');quote.setAttribute('aria-label','裁决引用的准确原文');const reason=e('textarea');reason.setAttribute('aria-label','来源裁决原因');const label=e('label','我已独立检查来源和两份观察，确认记录裁决'),check=e('input');check.type='checkbox';label.prepend(check);const status=e('p');body.append(verdict,e('label','引用的准确原文（支持或反驳时必填）'),quote,e('label','裁决原因（请勿填写凭据）'),reason,label,status);let args=null,busy=false,done=false;
  body.append(button('确认记录来源裁决',async()=>{
   if(!live(t)||busy||done)return;
   if(!check.checked||!reason.value.trim()||verdict.value!=='insufficient'&&!quote.value.trim()){status.textContent='请填写原因、必要的准确引文并明确勾选确认。';return;}
   const proposed={...identity,expected_digest:p.preview_digest,verdict:verdict.value,quotes:quote.value.trim()?[quote.value.trim()]:[],reason:reason.value,confirm_decide:true};
   if(args&&JSON.stringify({...args,operation_id:null})!==JSON.stringify({...proposed,operation_id:null})){status.textContent='上次结果尚待核对，请保留首次结论、引文和原因原样重试，或重新读取裁决。';return;}
   args??={...proposed,operation_id:crypto.randomUUID()};busy=true;
   try{const r=await call('evidence_source_adjudicate',args);if(!live(t))return;if(r?.schema!=='seraph.source-adjudication-receipt/1'||r.scope_id!==scopeId||r.source_review_job_id!==agent.job_id||r.extension_id!==d.extension_id||r.adjudication_principal_id!==p.decision_actor||!key(r.adjudication_operation_id)||!sha(r.adjudication_digest)||r.verdict!==args.verdict||r.adjudication_recorded!==true||r.current_recheck_required!==true||['evidence_approved','evidence_appended','confidence_changed','knowledge_accepted','model_called'].some(k=>r[k]!==false))throw Error('Invalid source decision receipt');done=true;await adjudicate(agent,d);}
   catch{if(live(t))status.textContent='裁决结果尚未核实，请保留首次内容原样重试，或读取已保存裁决；未据此批准证据。';}finally{busy=false;}
  }),button('重新读取已保存裁决',()=>{if(live(t)&&!busy)return adjudicate(agent,d);}));
 }
 async function lifecycle(agent,d,saved){
  if(!active())return;const t=++generation;await renderSourceDecisionLifecycle({body,call,element:e,button,active:()=>live(t),scopeId,extensionId:d.extension_id,jobId:agent.job_id,adjudicationDigest:saved.adjudication_digest,onKnowledgeChanged,openKnowledge,onBack:()=>detail(d.extension_id)});
 }
 async function history(d){
  if(!active())return;const t=++generation;await renderSourceReviewHistory({body,call,element:e,button,active:()=>live(t),scopeId,extensionId:d.extension_id,onBack:()=>detail(d.extension_id),onInspect:job_id=>adjudicate({job_id},d)});
 }
 async function approvals(d){
  if(!active())return;const t=++generation;body.replaceChildren(e('h3','已保存的批准记录'),e('p','原批准由平台持久保存；此列表不代表现在仍可追加。续办会检查当前输入和原批准者权限，不创建另一份批准。'),button('返回来源复核',()=>{if(live(t))return detail(d.extension_id);}));
  const rows=e('div'),status=e('p'),selected=e('div');body.append(rows,status,selected);let after=null,busy=false,done=false,read=0;const seen=new Set();const more=button('加载更多批准记录',load);body.append(more);
  async function inspect(item){
   if(!live(t))return;const request=++read;selected.replaceChildren(e('p','正在核对原批准。'));
   try{const r=await call('evidence_review_approval_get',{extension_id:d.extension_id,approval_principal_id:item.approval_principal_id,approval_operation_id:item.approval_operation_id});if(!live(t)||request!==read)return;
    if(r?.schema!=='seraph.evidence-approval-status/1'||r.scope_id!==scopeId||r.extension_id!==d.extension_id||r.approval_principal_id!==item.approval_principal_id||r.approval_operation_id!==item.approval_operation_id||r.assertion_id!==item.assertion_id||r.assertion_revision!==item.assertion_revision||r.source_id!==d.source_id||r.source_revision!==d.source_revision||r.adoption_id!==d.adoption_id||!key(r.job_id)||!sha(r.preparation_digest)||!(r.approval_digest===null||sha(r.approval_digest))||r.read_only!==true||r.apply_recheck_required!==true||r.knowledge_accepted!==false||['inputs_current','issuer_authority_current','content_suppressed','source_support_active','actual_adoption_administrator','eligible_for_apply'].some(k=>typeof r[k]!=='boolean')||(r.content_suppressed&&r.approval_digest!==null)||(r.eligible_for_apply&&(!r.inputs_current||!r.issuer_authority_current||r.content_suppressed||r.source_support_active||!r.actual_adoption_administrator||r.approval_digest===null)))throw Error('Invalid approval status');
    selected.replaceChildren(e('h4','原批准当前状态'),e('p',r.source_support_active?'此来源当前已加入活动支持，无需再次追加。':r.content_suppressed?'来源当前不可用，不能继续。':!r.inputs_current?'原批准输入已变化，不能用旧批准继续。':!r.issuer_authority_current?'原批准者权限已变化，不能继续。':!r.actual_adoption_administrator?'需由原采纳管理员继续，不能借用其他身份。':'当前原批准可进入追加确认；提交时仍会重新核对权限与输入。'));
    if(r.eligible_for_apply)selected.append(button('继续追加这次批准',()=>{if(live(t)&&request===read)append(r,r);}));
   }catch{if(live(t)&&request===read)selected.replaceChildren(e('p','原批准读取失败或已无权限；没有创建另一份批准或追加证据。'));}
  }
  async function load(){if(!live(t)||busy||done)return;busy=true;more.disabled=true;
   try{const r=await call('evidence_review_approval_list',{extension_id:d.extension_id,limit:25,...(after?{after_principal_id:after.approval_principal_id,after_operation_id:after.approval_operation_id}:{})});if(!live(t))return;
    if(r?.schema!=='seraph.evidence-approval-list/1'||r.scope_id!==scopeId||r.extension_id!==d.extension_id||r.read_only!==true||r.current_state_checked!==false||!Array.isArray(r.items)||r.items.length>25||typeof r.has_more!=='boolean'||r.has_more!==(r.next_after!==null))throw Error('Invalid approval page');
    let previous=after?[after.approval_principal_id,after.approval_operation_id]:null;
    for(const item of r.items){const pair=[item.approval_principal_id,item.approval_operation_id];if(!pair.every(key)||!key(item.assertion_id)||!positive(item.assertion_revision)||seen.has(JSON.stringify(pair))||(previous&&(pair[0]<previous[0]||(pair[0]===previous[0]&&pair[1]<=previous[1]))))throw Error('Invalid approval identity');previous=pair;}
    if(r.has_more&&(!r.items.length||r.next_after?.approval_principal_id!==previous[0]||r.next_after?.approval_operation_id!==previous[1]))throw Error('Invalid approval cursor');
    for(const item of r.items){seen.add(JSON.stringify([item.approval_principal_id,item.approval_operation_id]));const row=e('article',undefined,'card');row.append(e('p',`知识 ${item.assertion_id} · 第 ${item.assertion_revision} 版`),e('p',`批准者 ${item.approval_principal_id} · 原批准 ${item.approval_operation_id}`),button('核对这次批准',()=>{if(live(t))return inspect(item);}));rows.append(row);}
    after=r.next_after;done=!r.has_more;more.hidden=done;status.textContent=seen.size?`已加载 ${seen.size} 条原批准；请核对当前状态。`:'尚无已保存的原批准。';
   }catch{if(live(t))status.textContent='批准记录读取失败，请重试；未把失败当作没有批准。';}finally{busy=false;if(live(t))more.disabled=false;}
  }
  await load();
 }
 async function prepare(d,job){
  if(!active())return;const t=++generation;body.replaceChildren(e('p','正在绑定准确来源和当前知识。'));let p;
  try{p=await call('evidence_review_prepare',{extension_id:d.extension_id,job_id:job});if(!live(t))return;
   if(p?.schema!=='seraph.evidence-review-preparation/1'||p.scope_id!==scopeId||p.extension_id!==d.extension_id||p.job_id!==job||p.assertion_id!==d.assertion_id||p.assertion_revision!==d.assertion_revision||p.source_id!==d.source_id||p.source_revision!==d.source_revision||p.adoption_id!==d.adoption_id||!sha(p.preparation_digest)||p.read_only!==true||p.approval_required!==true||p.evidence_appended!==false||p.source_truth_proven!==false||p.independence_proven!==false)throw Error('Invalid preparation');
  }catch{if(live(t))body.replaceChildren(e('p','准备未通过，可能输入已变化或权限不足；未批准证据。'),button('重新核对当前复核',()=>detail(d.extension_id)));return;}
  body.replaceChildren(e('h3','人工批准准确来源'),e('p',`知识 ${p.assertion_id} · 第 ${p.assertion_revision} 版；来源 ${p.source_id} · 第 ${p.source_revision} 版。`),e('p','请先检查原文与知识含义。支持观察不是事实证明；批准只记录声明，下一步仍需单独确认追加。'));
  const label=e('label','我已检查准确来源、知识版本和支持关系'),check=e('input');check.type='checkbox';label.prepend(check);const reason=e('textarea');reason.setAttribute('aria-label','证据批准原因');const status=e('p');body.append(label,e('label','批准原因（请勿填写凭据）'),reason,status);
  let args=null,busy=false,approved=null;
  body.append(button('返回来源复核',()=>{if(live(t)&&!busy)return detail(d.extension_id);}),button('确认记录批准',async()=>{
   if(!live(t)||busy||approved)return;
   if(!check.checked||!reason.value.trim()){status.textContent='请填写原因并明确勾选检查确认。';return;}
   if(args&&args.reason!==reason.value){status.textContent='上次结果尚待核对，请保留首次原因原样重试，或返回重新核对。';return;}
   args??={extension_id:p.extension_id,job_id:job,preparation_digest:p.preparation_digest,reason:reason.value,operation_id:crypto.randomUUID(),confirm_approve:true};busy=true;
   try{const r=await call('evidence_review_approve',args);if(!live(t))return;
    if(r?.schema!=='seraph.evidence-review-approval/1'||r.scope_id!==scopeId||r.extension_id!==p.extension_id||r.assertion_id!==p.assertion_id||r.assertion_revision!==p.assertion_revision||r.source_id!==p.source_id||r.source_revision!==p.source_revision||r.preparation_digest!==p.preparation_digest||!key(r.approval_principal_id)||!key(r.approval_operation_id)||!sha(r.approval_digest)||r.approval_recorded!==true||r.evidence_appended!==false||r.knowledge_accepted!==false||r.current_recheck_required!==true)throw Error('Invalid approval');
    approved=r;append(p,r);
   }catch{if(live(t))status.textContent='批准结果尚未核实。不要改动原因；可原样重试同一请求。批准不代表证据已追加。';}finally{busy=false;}
  }));
 }
 function append(p,approved){
  if(!active())return;const t=++generation;body.replaceChildren(e('h3','批准已记录，证据尚未追加'),e('p',`知识 ${p.assertion_id} · 第 ${p.assertion_revision} 版；来源 ${p.source_id} · 第 ${p.source_revision} 版。`),e('p','追加会重新核对原批准、当前权限和路由，并原子登记证据。不会提高评分或晋升 L3。'));
  const label=e('label','确认将此来源追加到这条知识'),check=e('input');check.type='checkbox';label.prepend(check);const reason=e('textarea');reason.setAttribute('aria-label','证据追加原因');const status=e('p');body.append(label,e('label','追加原因（请勿填写凭据）'),reason,status);let args=null,busy=false,done=false;
  body.append(button('确认追加证据',async()=>{
   if(!live(t)||busy||done)return;if(!check.checked||!reason.value.trim()){status.textContent='请填写追加原因并勾选确认。';return;}
   if(args&&args.reason!==reason.value){status.textContent='上次追加结果尚待核对，请保留首次原因原样重试。';return;}
   args??={approval_principal_id:approved.approval_principal_id,approval_operation_id:approved.approval_operation_id,reason:reason.value,operation_id:crypto.randomUUID(),confirm_apply:true};busy=true;
   try{const r=await call('evidence_review_apply',args);if(!live(t))return;
    if(r?.schema!=='seraph.coalescence-extension-apply/1'||r.scope_id!==scopeId||r.extension_id!==p.extension_id||r.assertion_id!==p.assertion_id||r.assertion_revision!==p.assertion_revision||r.adoption_id!==p.adoption_id||!positive(r.adoption_state_revision)||!key(r.contribution_id)||!key(r.registration_operation_id)||!sha(r.inventory_digest)||r.evidence_appended!==true||r.routing_revalidated!==true||r.current_recheck_required!==true||['knowledge_accepted','confidence_transferred','acceptance_transferred','independent_support_created'].some(k=>r[k]!==false))throw Error('Invalid append');
    done=true;status.textContent='追加回执已保存；请重新核对当前支持状态。评分和 L3 采信未改变。';onKnowledgeChanged();body.append(button('重新核对当前复核',()=>{if(live(t))return detail(p.extension_id);}));
   }catch{if(live(t))status.textContent='追加结果尚未核实。请保留首次原因原样重试同一请求，或重新读取当前复核核实；不要重复创建批准。';}finally{busy=false;}
  }),button('重新核对当前复核',()=>{if(live(t)&&!busy)return detail(p.extension_id);}));
 }
 await list();
}
