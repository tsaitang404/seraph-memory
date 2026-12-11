import {renderSourceCompensation} from './source-compensation-ui.mjs';
/* Metadata-only cancellation and a separate explicit new-round request. */
const key=v=>typeof v==='string'&&v.length>0,sha=v=>typeof v==='string'&&/^[0-9a-f]{64}$/.test(v),flags=v=>['evidence_appended','confidence_changed','knowledge_accepted','model_called'].every(k=>v[k]===false);
const states={queued:'已排队',running:'处理中',retry_wait:'等待重试',succeeded:'已完成',failed:'失败',cancelled:'已取消',superseded:'输入已变化'};
export async function renderSourceDecisionLifecycle({body,call,element:e,button,active,scopeId,extensionId,jobId,adjudicationDigest,onBack,onKnowledgeChanged=()=>{},openKnowledge}){
 let serial=0;const live=t=>active()&&serial===t;
 const same=v=>v&&v.scope_id===scopeId&&v.extension_id===extensionId&&v.source_review_job_id===jobId;
 function back(t){return button('返回当前来源复核',()=>{if(live(t))return onBack();});}
 async function load(){
  if(!active())return;const t=++serial;body.replaceChildren(e('p','正在核对裁决撤回状态。'));
  try{const p=await call('evidence_source_adjudication_withdrawal_preview',{source_review_job_id:jobId});if(!live(t))return;
   if(!same(p)||p.schema!=='seraph.source-adjudication-withdrawal-preview/1'||p.adjudication_digest!==adjudicationDigest||!sha(p.preview_digest)||!key(p.adjudication_principal_id)||!key(p.decision_actor)||!flags(p)||p.read_only!==true||['actor_is_original_owner','withdrawn','compensation_required','executable'].some(k=>typeof p[k]!=='boolean')||p.actor_is_original_owner!==(p.decision_actor===p.adjudication_principal_id)||p.executable!==(p.actor_is_original_owner&&!p.withdrawn&&!p.compensation_required))throw Error('Invalid cancellation preview');
   body.replaceChildren(e('h3',p.withdrawn?'裁决已撤回':'核对裁决撤回'),e('p',p.compensation_required?'此来源已用于证据支持。补偿需要核对知识版本、评分及 L3 的影响；原报告与物理历史保留。':'原报告与裁决保留。撤回阻止尚未执行的证据追加；不会删除证据、修改评分或 L3。'),back(t));
   if(p.withdrawn){body.append(button('预览重新评估',()=>{if(live(t))return reevaluate();}));if(p.compensation_required)body.append(button('查看补偿回执',()=>compensate(t,false)));return;}
   if(p.compensation_required){body.append(e('p','此来源已有证据贡献，需要补偿撤回与知识暂停；不能仅撤回裁决。'),button('预览补偿撤回',()=>compensate(t,p.actor_is_original_owner)));return;}
   if(!p.actor_is_original_owner){body.append(e('p','只有原采纳管理员能撤回；不会借用其他身份。'));return;}
   form(t,{title:'确认撤回未消费裁决',label:'裁决撤回原因',confirm:'我确认撤回这次未消费裁决',tool:'evidence_source_adjudication_withdraw',args:{source_review_job_id:jobId,expected_digest:p.preview_digest,confirm_withdraw:true},validate:r=>same(r)&&r.schema==='seraph.source-adjudication-withdrawal-receipt/1'&&r.adjudication_digest===p.adjudication_digest&&sha(r.withdrawal_digest)&&r.withdrawn===true&&flags(r),success:load});
  }catch{if(live(t))body.replaceChildren(e('p','撤回状态读取失败或无权限；没有按“未撤回”继续操作。'),button('重新核对撤回状态',load),back(t));}
 }
 async function compensate(t,allowPreview){
  if(!live(t))return;const request=++serial;await renderSourceCompensation({body,call,element:e,button,active:()=>live(request),scopeId,extensionId,jobId,adjudicationDigest,onBack,allowPreview,onKnowledgeChanged,openKnowledge});
 }
 async function reevaluate(){
  if(!active())return;const t=++serial;body.replaceChildren(e('p','正在读取重新评估预览。'));
  try{const p=await call('evidence_source_review_reevaluation_preview',{source_review_job_id:jobId});if(!live(t))return;
   if(!same(p)||p.schema!=='seraph.source-review-reevaluation-preview/1'||p.adjudication_digest!==adjudicationDigest||![p.withdrawal_digest,p.source_binding_digest,p.preview_digest].every(sha)||!key(p.decision_actor)||!key(p.original_adoption_administrator)||typeof p.actor_is_original_owner!=='boolean'||p.actor_is_original_owner!==(p.decision_actor===p.original_adoption_administrator)||!(p.current_job_id===null||key(p.current_job_id))||!Number.isSafeInteger(p.rounds)||p.rounds<0||p.maximum_rounds!==16||p.rounds>16||p.read_only!==true||p.evidence_approved!==false||!flags(p)||typeof p.executable!=='boolean'||p.executable!==(p.actor_is_original_owner&&p.current_job_id===jobId&&p.rounds<p.maximum_rounds))throw Error('Invalid generation preview');
   body.replaceChildren(e('h3','重新评估预览'),e('p',`当前第 ${p.rounds} 轮 · 最多 ${p.maximum_rounds} 轮`),e('p','新一轮重新读取准确来源，再由独立角色裁决。原裁决保持撤回；请求不会调用模型、批准证据或提高评分。'),back(t));
   if(!p.executable){body.append(e('p',p.current_job_id!==jobId?'已有后续轮次或当前输入已变化，请返回查看当前来源复核。':!p.actor_is_original_owner?'需由原采纳管理员请求新轮次。':'已达到轮次上限，需要审核历史。'));return;}
   form(t,{title:'确认请求新一轮评估',label:'重新评估原因',confirm:'我确认创建独立的新一轮来源评估',tool:'evidence_source_review_reevaluate',args:{source_review_job_id:jobId,expected_digest:p.preview_digest,confirm_request:true},validate:r=>same(r)&&r.schema==='seraph.source-review-reevaluation-receipt/1'&&key(r.job_id)&&r.job_id!==jobId&&sha(r.generation_digest)&&r.state==='queued'&&r.created===true&&r.current_recheck_required===true&&r.evidence_approved===false&&flags(r),success:async r=>{
    if(!live(t))return;const progress=e('p','旧裁决保持撤回；正在核对新任务当前状态。');body.replaceChildren(e('h3','新一轮评估请求已记录'),progress,back(t));
    try{const status=await call('evidence_source_review_get',{job_id:r.job_id});if(!live(t))return;if(status?.schema!=='seraph.evidence-source-review-status/1'||status.job_id!==r.job_id||status.extension_id!==extensionId||status.binding_digest!==r.generation_digest||!Object.hasOwn(states,status.state)||typeof status.inputs_current!=='boolean'||status.read_only!==true||status.evidence_approved!==false||!flags(status))throw Error('Invalid fresh task');progress.textContent='旧裁决保持撤回；新任务当前状态已核对。';body.append(e('p',`新任务当前${states[status.state]}${status.inputs_current?'':' · 输入已失效'}。请返回来源复核查看后续处理。`));}
    catch{if(live(t)){progress.textContent='旧裁决保持撤回。';body.append(e('p','请求已记录，但当前任务状态尚未核实；请返回重新读取，不要重复创建。'));}}
   }});
  }catch{if(live(t))body.replaceChildren(e('p','重新评估预览未通过，可能策略已关闭、来源变化或权限不足；未创建新轮次。'),button('重新核对撤回状态',load),back(t));}
 }
 function form(t,c){
  const reason=e('textarea');reason.setAttribute('aria-label',c.label);const check=e('input');check.type='checkbox';const consent=e('label',c.confirm);consent.prepend(check);const status=e('p');body.append(e('label',c.label+'（请勿填写凭据）'),reason,consent,status);let args=null,busy=false,done=false;
  body.append(button(c.title,async()=>{
   if(!live(t)||busy||done)return;if(!check.checked||!reason.value.trim()){status.textContent='请填写原因并明确勾选确认。';return;}
   if(args&&reason.value!==args.reason){status.textContent='上次结果未核实，请保留首次原因原样重试或重新核对。';return;}
   args??={...c.args,reason:reason.value,operation_id:crypto.randomUUID()};busy=true;reason.disabled=true;check.disabled=true;
   try{const r=await call(c.tool,args);if(!live(t))return;if(!c.validate(r))throw Error('Invalid lifecycle receipt');done=true;await c.success(r);}
   catch{if(live(t))status.textContent='提交结果尚未核实。可原样重试同一请求，或重新核对当前状态；不会自动重试或创建替代任务。';}finally{busy=false;}
  }),button('重新核对撤回状态',()=>{if(live(t)&&!busy)return load();}));
 }
 await load();
}
export async function renderSourceReviewHistory({body,call,element:e,button,active,scopeId,extensionId,onInspect,onBack}){
 if(!active())return;body.replaceChildren(e('h3','来源复核历史'),e('p','只读历史登记，不表示当前可采用。分页可能没有匹配项，仍需继续加载才能查完当前历史。'));
 const rows=e('div'),status=e('p');body.append(rows,status);let after=0,through=null,busy=false,done=false;const seen=new Set();const more=button('继续读取来源历史',load);body.append(more,button('返回当前来源复核',()=>{if(active())return onBack();}));
 async function load(){
  if(!active()||busy||done)return;busy=true;more.disabled=true;
  try{const r=await call('evidence_source_review_history',{extension_id:extensionId,after_sequence:after,...(through===null?{}:{through_sequence:through}),limit:100});if(!active())return;
   if(r?.schema!=='seraph.source-review-history/1'||r.scope_id!==scopeId||r.extension_id!==extensionId||r.read_only!==true||r.current_state_checked!==false||r.model_called!==false||!Array.isArray(r.items)||r.items.length>100||!Number.isSafeInteger(r.scanned)||r.scanned<r.items.length||r.scanned>100||!Number.isSafeInteger(r.through_sequence)||r.through_sequence<after||through!==null&&r.through_sequence!==through||typeof r.has_more!=='boolean'||r.has_more!==(r.next_after!==null)||r.has_more&&(!Number.isSafeInteger(r.next_after)||r.next_after<=after||r.next_after>r.through_sequence||!r.scanned))throw Error('Invalid history');
   let previous=after;for(const item of r.items){if(!key(item.job_id)||seen.has(item.job_id)||!Object.hasOwn(states,item.state)||!Number.isSafeInteger(item.sequence)||item.sequence<=previous||item.sequence>r.through_sequence||r.has_more&&item.sequence>r.next_after)throw Error('Invalid history item');previous=item.sequence;}
   for(const item of r.items){seen.add(item.job_id);const row=e('article',undefined,'card');row.append(e('p',`来源复核 · ${states[item.state]}（历史登记）`),button('核对这次来源裁决',()=>{if(active())return onInspect(item.job_id);}));rows.append(row);}
   through=r.through_sequence;after=r.next_after;done=!r.has_more;more.hidden=done;status.textContent=done?`当前历史读取完成，共 ${seen.size} 次来源复核。`:`已找到 ${seen.size} 次来源复核，仍有历史未读取。`;
  }catch{if(active())status.textContent='历史读取失败；保留已读记录，未把失败当作没有历史。';}finally{busy=false;if(active())more.disabled=false;}
 }
 await load();
}
