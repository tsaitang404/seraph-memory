import {renderEvidencePropagation} from './evidence-propagation-ui.mjs';
/* Pause the exact linked target; never claim that shared evidence was unlinked. */
const states=new WeakMap(),positive=v=>Number.isSafeInteger(v)&&v>0;
export async function renderLinkCorrection({parent,call,element:e,button,current,scopeId,item,proposal,decision,openKnowledge,onKnowledgeChanged}){
 if(!current()||states.get(parent)?.submitted)return;
 const state={submitted:false};states.set(parent,state);const live=()=>current()&&states.get(parent)===state;
 parent.replaceChildren(e('p','正在读取误关联知识的暂停范围。'));
 let plan;
 try{plan=await call('extraction_link_correction_preview',{job_id:item.id,ordinal:proposal.ordinal});}catch{if(live())parent.replaceChildren(e('p','纠错预览读取失败，未提交暂停操作。'));return;}
 if(!live())return;
 if(plan?.schema!=='seraph.extraction-link-correction/1'||plan.job_id!==item.id||plan.ordinal!==proposal.ordinal||plan.decision_revision!==decision.revision||plan.source?.source_id!==item.source_id||plan.source.source_revision!==item.source_revision||plan.read_only!==true||plan.model_called!==false||plan.host_files_changed!==false||plan.linked_evidence_removed!==false||plan.proposal_reopened!==false||plan.knowledge_paused!==false||plan.evidence_ownership_proven!==false||!Array.isArray(plan.blockers)||!/^[0-9a-f]{64}$/.test(plan.preview_digest)){
  parent.replaceChildren(e('p','纠错预览或原关联版本不匹配，请重新读取提案。'));return;
 }
 parent.replaceChildren(e('h4','误关联纠错：暂停整条知识'),e('p','原关联决定和全部证据都会保留。本操作暂停这条知识的正常召回，其他正确支持也不会因此被删除；它不是解除某一条证据关联，也不判定事实为假。'));
 if(plan.blockers.length){const labels={PROPOSAL_NOT_LINKED:'当前提案已不再是原关联决定。',TARGET_REVISION_CHANGED:'目标已有新版本，请先核对当前知识。',SOURCE_USE_BLOCKED:'来源已停止使用，需要独立处理。',EVIDENCE_LINK_UNAVAILABLE:'原证据关系已不匹配。',TARGET_WITHDRAWN:'目标已撤回，无需在此暂停。',ACCEPTED_VERSION_DIFFERS:'当前采信的是其他版本，请先核对。'};parent.append(...plan.blockers.map(code=>e('p',labels[code]||'存在尚未解决的处理阻碍。')));
  const review=plan.inheritance_review,binding=plan.contribution_binding;
  if(review?.status==='unproven')parent.append(e('p','原贡献的继承范围尚未核实，未提供跨版本撤回入口。'));
  if(plan.blockers.includes('TARGET_REVISION_CHANGED')&&plan.target?.assertion_id===decision.target_assertion_id&&plan.target.revision===decision.target_revision&&plan.target.current_revision>decision.target_revision&&typeof scopeId==='string'&&scopeId&&review?.schema==='seraph.extraction-inheritance-review/1'&&review.status==='verified'&&review.scope_id===scopeId&&review.job_id===item.id&&review.ordinal===proposal.ordinal&&review.decision_revision===decision.revision&&review.assertion_id===decision.target_assertion_id&&review.original_revision===decision.target_revision&&review.source_id===item.source_id&&review.source_revision===item.source_revision&&review.read_only===true&&review.withdrawal_authorized===false&&review.proposal_reopened===false&&positive(review.derived_contributions)&&/^[0-9a-f]{64}$/.test(review.impact_digest)&&plan.contribution_binding_proven===true&&typeof review.contribution_id==='string'&&review.contribution_id&&binding?.contribution_id===review.contribution_id&&binding.job_id===item.id&&binding.ordinal===proposal.ordinal&&binding.decision_revision===decision.revision&&binding.kind==='extraction.review_link'&&binding.assertion_id===decision.target_assertion_id&&binding.assertion_revision===decision.target_revision&&binding.source_id===item.source_id&&binding.source_revision===item.source_revision){
   parent.append(e('p','这次原贡献已被后续版本继承。可另外核对并撤回这次贡献；原决定和提案不会自动重开，需要管理员权限。'),button('核对原始贡献的跨版本撤回',()=>{if(live())return renderEvidencePropagation({parent,call,element:e,button,current:live,scopeId,assertionId:review.assertion_id,contributionId:review.contribution_id,openKnowledge,onKnowledgeChanged});}));
  }
  return;}
 const target=plan.target,accepted=plan.acceptance;
 if(target?.assertion_id!==decision.target_assertion_id||target.revision!==decision.target_revision||target.current_revision!==target.revision||!positive(target.revision)||typeof target.body?.text!=='string'||!Array.isArray(target.evidence)||!target.evidence.some(ref=>ref?.source_id===plan.source.source_id&&ref.source_revision===plan.source.source_revision)||!positive(plan.review?.review_revision+1)||plan.review.assertion_id!==target.assertion_id||plan.review.assertion_revision!==target.revision||(accepted!==null&&(!positive(accepted?.revision)||!positive(accepted.accepted_revision)||!['accepted','disputed'].includes(accepted.status)||(accepted.status==='accepted'&&accepted.accepted_revision!==target.revision)))){
  parent.replaceChildren(e('p','目标知识、审核或采信版本不匹配，未提交暂停操作。'));return;
 }
 parent.append(e('p',`原决定第 ${plan.decision_revision} 版 · 目标 ${target.assertion_id} · 知识第 ${target.revision} 版`),e('pre',target.body.text),e('p',`保留 ${target.evidence.length} 条来源证据 · 审核第 ${plan.review.review_revision} 版`),e('p',accepted?.status==='accepted'?'将标记为待查实、清空处理置信度，并暂停当前采信；相关固定摘要会失效。':'将标记为待查实并进入查实队列，不创建新采信。'));
 const label=e('label','误关联纠错理由'),reason=e('input'),status=e('p');reason.maxLength=1500;reason.setAttribute('aria-label','误关联纠错理由');label.append(reason);parent.append(label,status);
 let frozen,busy=false,done=false;
 const confirm=button('确认暂停该知识并查实',async()=>{
  if(!live()||busy||done)return;
  if(!frozen){const why=reason.value?.trim();if(!why||[...why].length>1500){status.textContent='请填写 1–1500 字符的纠错理由。';return;}frozen={job_id:item.id,ordinal:proposal.ordinal,preview_digest:plan.preview_digest,reason:why,operation_id:crypto.randomUUID(),confirm_pause:true};reason.disabled=true;state.submitted=true;}
  busy=true;confirm.disabled=true;
  try{const r=await call('extraction_link_correction',structuredClone(frozen));if(!live())return;
   if(r?.job_id!==item.id||r.ordinal!==proposal.ordinal||r.decision_revision!==plan.decision_revision||r.assertion_id!==target.assertion_id||r.assertion_revision!==target.revision||r.correction_recorded!==true||r.knowledge_paused!==true||r.feedback_kind!=='uncertain'||r.linked_evidence_removed!==false||r.proposal_reopened!==false||r.created_entities!==0||r.created_assertions!==0||r.model_called!==false||r.promoted!==false||r.host_files_changed!==false||r.requires_refresh_before_reuse!==true||r.review?.assertion_id!==target.assertion_id||r.review.assertion_revision!==target.revision||r.review.status!=='needs_review'||r.review.confidence!==null||r.review.review_revision!==plan.review.review_revision+(plan.review.status==='needs_review'&&plan.review.selected_review_revision===plan.review.review_revision&&plan.review.confidence===null?0:1)||typeof r.feedback_id!=='string'||typeof r.verification_job_id!=='string')throw Error('Unconfirmed correction');
   if(accepted?.status==='accepted'?(r.acceptance_disputed?.assertion_id!==target.assertion_id||r.acceptance_disputed.accepted_revision!==target.revision||r.acceptance_disputed.acceptance_revision!==accepted.revision+1||r.acceptance_disputed.status!=='disputed'):r.acceptance_disputed!==null)throw Error('Unconfirmed acceptance pause');
   done=true;state.submitted=false;status.textContent='原暂停操作已记录，证据和原决定保留。请重新读取知识当前状态；历史回执不代表后续状态，也不表示查实已经完成。';parent.append(button('查看知识当前状态',()=>{if(live())openKnowledge(target.assertion_id);}));try{onKnowledgeChanged?.();}catch{status.textContent='原暂停操作已记录，证据和原决定保留。列表更新失败，请切换页面重新读取当前状态。';}
  }catch(error){if(!live())return;
   if(['REVISION_CONFLICT','REVIEW_REQUIRED','FORBIDDEN','INSUFFICIENT_SCOPE','NOT_FOUND','SOURCE_USE_BLOCKED','SCOPE_FROZEN','SCOPE_RECOVERY_REQUIRED','INPUT_INVALID','CREDENTIAL_CONTENT'].includes(error.message)){done=true;state.submitted=false;status.textContent='版本、来源或权限已变化，请重新读取纠错预览后操作。';}
   else{status.textContent='暂停结果尚未确认，请原样重试，保持同一理由和操作标识。';confirm.textContent='重试原暂停纠错请求';}
  }finally{busy=false;if(live())confirm.disabled=done;}
 });parent.append(confirm);
}
