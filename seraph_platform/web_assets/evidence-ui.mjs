import {renderEvidencePropagation} from './evidence-propagation-ui.mjs';
/* Exact contribution audit and explicit withdrawal. No evidence or reason HTML. */
const states=new WeakMap(),positive=v=>Number.isSafeInteger(v)&&v>0;
const producerNames={'extraction.auto':'自动提取','extraction.review_link':'提案关联'};
const blockers={INHERITED_EVIDENCE_RUNTIME_REQUIRED:'这份原始证据已被后续版本继承；请通过完整影响预览核对后，再撤回受影响版本。',PRODUCER_UNPROVEN:'历史记录或平台写入尚无准确任务绑定，请通过审核处理。',CONTRIBUTION_WITHDRAWN:'这次贡献已经撤回。',TARGET_REVISION_CHANGED:'知识已有新修订，请核对当前版本。',SOURCE_USE_BLOCKED:'来源已停止使用。',TARGET_WITHDRAWN:'整条知识已撤回。',ACCEPTED_VERSION_DIFFERS:'当前采信的是另一版本。',PRODUCER_NOT_COMPLETED:'原任务状态不允许撤回。',PRODUCER_DECISION_CHANGED:'原关联决定已变化。',EVIDENCE_SCAN_LIMIT:'共享贡献超出完整核对上限，不能据此撤回。'};
const terminal=new Set(['REVISION_CONFLICT','REVIEW_REQUIRED','FORBIDDEN','INSUFFICIENT_SCOPE','NOT_FOUND','SCOPE_FROZEN','SCOPE_RECOVERY_REQUIRED','SOURCE_USE_BLOCKED','INPUT_INVALID','CREDENTIAL_CONTENT','EVIDENCE_WITHDRAWAL_REUSED','OPERATION_REUSED']);
function validInheritance(value,version){
 if(value===undefined||value===null)return true;
 if(value.schema!=='seraph.evidence-contribution-inheritance/1'||value.independent_support_proven!==false||value.source_eligibility_checked!==false)return false;
 if(value.status==='unproven')return typeof value.reason_code==='string'&&value.reason_code.length>0&&value.reason_code.length<=128&&value.original_root_count===null&&value.effective_root_count===null&&value.original_attribution_known===null&&value.original_assertion_revisions===null;
 return value.status==='verified'&&positive(value.original_root_count)&&value.original_root_count<=1000&&Number.isSafeInteger(value.effective_root_count)&&value.effective_root_count>=0&&value.effective_root_count<=value.original_root_count&&typeof value.original_attribution_known==='boolean'&&Array.isArray(value.original_assertion_revisions)&&value.original_assertion_revisions.length>0&&value.original_assertion_revisions.length<=1000&&value.original_assertion_revisions.every(v=>positive(v)&&v<version)&&new Set(value.original_assertion_revisions).size===value.original_assertion_revisions.length;
}
export async function renderEvidenceContributions({parent,call,element:e,button,current,scopeId,assertionId,revision,openKnowledge,onKnowledgeChanged}){
 if(!current()||states.get(parent)?.submitted)return;
 const state={submitted:false};states.set(parent,state);const live=()=>current()&&states.get(parent)===state;
 parent.replaceChildren(e('h3','证据贡献记录'),e('p','同一来源可由多个任务共同支持。撤回一次贡献会暂停相关知识待查实；其他贡献、原文和历史仍保留。'));
 const rows=e('div'),status=e('p');parent.append(rows,status);let after=0,busy=false,finished=false,ancestryUnproven=false,unknownOriginal=false;
 const more=button('加载更多贡献',load);parent.append(more);
 async function load(){
  if(!live()||busy||finished)return;busy=true;more.disabled=true;
  try{const r=await call('evidence_contributions_get',{assertion_id:assertionId,assertion_revision:revision,after_sequence:after,limit:25});if(!live())return;
   if(r?.schema!=='seraph.evidence-contributions/1'||r.assertion_id!==assertionId||r.assertion_revision!==revision||r.read_only!==true||!Array.isArray(r.items)||r.items.length>25||typeof r.has_unknown_attribution!=='boolean'||typeof r.has_unrecorded_evidence!=='boolean'||typeof r.has_more!=='boolean'||(r.has_more&&(!positive(r.next_after_sequence)||r.next_after_sequence<=after||r.items.at(-1)?.sequence!==r.next_after_sequence)))throw Error('Invalid ledger');
   let last=after;const ids=new Set();for(const item of r.items){if(!positive(item?.sequence)||item.sequence<=last||typeof item.contribution_id!=='string'||!item.contribution_id||ids.has(item.contribution_id)||typeof item.source_id!=='string'||!positive(item.source_revision)||typeof item.withdrawn!=='boolean'||typeof item.attribution_known!=='boolean'||![null,true,false].includes(item.edge_added))throw Error('Invalid contribution');last=item.sequence;ids.add(item.contribution_id);
    if(!validInheritance(item.inheritance,revision))throw Error('Invalid inherited attribution');
    if(item.producer!==null&&(!producerNames[item.producer?.kind]||typeof item.producer.job_id!=='string'||!Number.isSafeInteger(item.producer.ordinal)||item.producer.ordinal<0||(item.producer.kind==='extraction.auto'?item.producer.decision_revision!==null:!positive(item.producer.decision_revision))))throw Error('Invalid producer');}
   for(const item of r.items){const section=e('section',undefined,'panel section-gap');section.append(e('h4',item.inheritance?(item.inheritance.status==='verified'?'继承贡献 · 不新增独立支持':'继承记录 · 待核实'):item.producer?producerNames[item.producer.kind]:item.attribution_known?'平台写入 · 任务未绑定':'历史贡献 · 归属待核实'),e('p',`来源 ${item.source_id} · 第 ${item.source_revision} 版`),e('p',item.withdrawn?'这次贡献已撤回 · 保留审计':item.edge_added===true?'当时新增了证据关联':item.edge_added===false?'当时复用了已有证据关联':'历史插入情况未知'));
    if(item.inheritance){
     const inherited=item.inheritance;
     section.append(e('p',item.attribution_known?'本次写入可追溯；这不代表原始贡献归属已核实。':'本次写入归属待核实。'));
     if(inherited.status==='unproven'){ancestryUnproven=true;section.append(e('p','继承链未完成校验，原始贡献计数未知，不能当作独立支持。'));}
     else{
      unknownOriginal ||= !inherited.original_attribution_known;
      section.append(e('p',`原始贡献 ${inherited.original_root_count} 条；继承规则下仍支持本贡献的根 ${inherited.effective_root_count} 条。`),e('p',inherited.original_attribution_known?'原始贡献归属可追溯；不代表来源仍可用或知识已核实。':'原始贡献包含归属待核实记录；新版本不会补出未知身份。'));
      if(!inherited.effective_root_count)section.append(e('p','此继承贡献目前没有有效原始支持；原文与历史仍保留。'));
      if(typeof openKnowledge==='function')for(const version of inherited.original_assertion_revisions.slice(0,10))section.append(button(`查看原始贡献所在第 ${version} 版`,()=>{if(live())return openKnowledge(assertionId,version);}));
      if(inherited.original_assertion_revisions.length>10)section.append(e('p','另有原始贡献版本，请在知识修订历史中查看。'));
     }
    }
    if(item.producer)section.append(e('p',`任务 ${item.producer.job_id} · 第 ${item.producer.ordinal+1} 条${item.producer.decision_revision?' · 决定第 '+item.producer.decision_revision+' 版':''}`));
    if(item.producer&&!item.withdrawn&&!item.inheritance)section.append(button('预览撤回这次贡献',()=>{if(live())return renderEvidenceWithdrawal({parent,call,element:e,button,current,scopeId,assertionId,revision,item,openKnowledge,onKnowledgeChanged});}));rows.append(section);}
   status.textContent=ancestryUnproven?'已加载记录含未核实继承链，不能据此认定独立支持或有效证据。':unknownOriginal?'已加载继承记录含归属不明的原始贡献；摘要不代表全部账本或来源可用性。':r.has_unknown_attribution||r.has_unrecorded_evidence?'存在归属不明或尚无贡献账本的证据，保守保留其支持。':'贡献记录不代表独立来源数，也不自动提高置信度。';
   finished=!r.has_more;after=r.next_after_sequence??last;more.hidden=finished;if(!rows.children.length)status.textContent='此修订尚无贡献账本；不能据此认定它没有原始证据。';
  }catch{if(live()){status.textContent='贡献记录读取失败或版本不匹配，请原样重试；未提交撤回。';more.textContent='重试读取贡献';}}
  finally{busy=false;if(live())more.disabled=false;}
 }
 await load();
}

export async function renderEvidenceWithdrawal({parent,call,element:e,button,current,scopeId,assertionId,revision,item,openKnowledge,onKnowledgeChanged}){
 if(!current()||states.get(parent)?.submitted)return;
 const state={submitted:false};states.set(parent,state);const live=()=>current()&&states.get(parent)===state;
 parent.replaceChildren(e('p','正在核对这次贡献与共享支持。'));let plan;
 try{plan=await call('evidence_withdrawal_preview',{contribution_id:item.contribution_id});}catch{if(live())parent.replaceChildren(e('p','撤回预览读取失败或权限不足，未提交操作。'));return;}
 if(!live())return;
 const c=plan?.contribution,impact=plan?.edge_impact;
 if(plan?.schema!=='seraph.evidence-withdrawal/1'||c?.id!==item.contribution_id||c.assertion_id!==assertionId||c.assertion_revision!==revision||c.source_id!==item.source_id||c.source_revision!==item.source_revision||c.kind!==item.producer?.kind||c.job_id!==item.producer?.job_id||c.ordinal!==item.producer?.ordinal||c.decision_revision!==(item.producer?.decision_revision??0)||plan.read_only!==true||plan.model_called!==false||plan.physical_edges_deleted!==0||!Array.isArray(plan.blockers)||typeof plan.executable!=='boolean'||!/^[0-9a-f]{64}$/.test(plan.preview_digest)||impact?.contribution_id!==item.contribution_id||impact.assertion_id!==assertionId||impact.assertion_revision!==revision||impact.source_id!==item.source_id||impact.source_revision!==item.source_revision||typeof impact.scan_complete!=='boolean'){
  parent.replaceChildren(e('p','撤回预览与原贡献不匹配，请重新读取记录。'));return;
 }
 parent.replaceChildren(e('h3','撤回这次证据贡献'),e('p',`来源第 ${c.source_revision} 版 · 知识第 ${revision} 版`));
 if(plan.blockers.length||!plan.executable){parent.append(...plan.blockers.map(code=>e('p',blockers[code]||'存在尚未解决的撤回阻碍。')));if(!plan.blockers.length)parent.append(e('p','当前不允许撤回，请重新读取记录。'));if(typeof scopeId==='string'&&scopeId&&plan.scope_id===scopeId&&plan.blockers.includes('INHERITED_EVIDENCE_RUNTIME_REQUIRED'))parent.append(button('查看跨版本完整影响',()=>{if(live())return renderEvidencePropagation({parent,call,element:e,button,current:live,scopeId,assertionId,contributionId:item.contribution_id,openKnowledge,onKnowledgeChanged});}));return;}
 const accepted=plan.acceptance,review=plan.review;
 if(!impact.scan_complete||!Number.isSafeInteger(impact.other_active_contributions)||impact.other_active_contributions<0||plan.edge_active_after!==(impact.other_active_contributions>0)||plan.current_assertion_revision!==revision||c.withdrawn!==null||plan.knowledge_will_pause!==true||review?.assertion_id!==assertionId||review.assertion_revision!==revision||!Number.isSafeInteger(review.review_revision)||review.review_revision<0||(accepted!==null&&(!positive(accepted?.revision)||!positive(accepted.accepted_revision)||!['accepted','disputed'].includes(accepted.status)||(accepted.status==='accepted'&&accepted.accepted_revision!==revision)))){
  parent.replaceChildren(e('p','有效证据、审核或采信版本不匹配，未提交撤回。'));return;
 }
 parent.append(e('p',plan.edge_active_after?`同一证据仍有 ${impact.other_active_contributions} 次有效贡献，关联会保留。`:'这是该证据最后一次有效贡献，撤回后该关联退出检索和晋升。'),e('p','知识将进入待查实，处理置信度清空；若有当前采信，将暂停。原始证据、其他贡献和任务报告保留。'));
 const label=e('label','撤回依据（请勿填写凭据）'),reason=e('textarea'),status=e('p');reason.maxLength=1500;reason.setAttribute('aria-label','撤回贡献依据');label.append(reason);parent.append(label,status);
 let frozen,busy=false,done=false;
 const confirm=button('确认撤回这次贡献并查实',async()=>{
  if(!live()||busy||done)return;
  if(!frozen){const why=reason.value?.trim();if(!why||[...why].length>1500){status.textContent='请填写 1–1500 字符的撤回依据。';return;}frozen={contribution_id:c.id,preview_digest:plan.preview_digest,reason:why,operation_id:crypto.randomUUID(),confirm_withdraw:true};reason.disabled=true;state.submitted=true;}
  busy=true;confirm.disabled=true;
  try{const r=await call('evidence_withdrawal_apply',structuredClone(frozen));if(!live())return;
   if(r?.contribution_id!==c.id||r.assertion_id!==assertionId||r.assertion_revision!==revision||r.withdrawn!==true||r.edge_active!==plan.edge_active_after||r.physical_edges_deleted!==0||r.knowledge_paused!==true||r.model_called!==false||r.requires_refresh_before_reuse!==true||r.feedback?.review?.assertion_id!==assertionId||r.feedback.review.assertion_revision!==revision||r.feedback.review.status!=='needs_review'||r.feedback.review.confidence!==null||r.feedback.review.review_revision!==review.review_revision+(review.status==='needs_review'&&review.selected_review_revision===review.review_revision&&review.confidence===null?0:1)||typeof r.feedback.feedback_id!=='string'||typeof r.feedback.verification_job_id!=='string')throw Error('Unconfirmed receipt');
   if(accepted?.status==='accepted'?(r.acceptance_disputed?.assertion_id!==assertionId||r.acceptance_disputed.accepted_revision!==revision||r.acceptance_disputed.acceptance_revision!==accepted.revision+1||r.acceptance_disputed.status!=='disputed'):r.acceptance_disputed!==null)throw Error('Unconfirmed acceptance');
   done=true;state.submitted=false;status.textContent='原撤回请求已记录，原始证据和历史保留。请刷新知识状态；历史回执不代表查实完成或当前已重新采信。';parent.append(button('查看知识当前状态',()=>{if(live())return openKnowledge(assertionId);}));try{onKnowledgeChanged?.();}catch{status.textContent+=' 列表更新失败，请重新进入页面读取。';}
  }catch(error){if(!live())return;if(terminal.has(error.message)){done=true;state.submitted=false;status.textContent='版本、来源或权限已变化，请重新读取预览；本页不再重试旧操作。';}else{status.textContent='撤回结果尚未确认，请保留此窗口原样重试，保持同一依据和操作标识。';confirm.textContent='重试原撤回请求';}}
  finally{busy=false;if(live())confirm.disabled=done;}
 });parent.append(confirm);
}
