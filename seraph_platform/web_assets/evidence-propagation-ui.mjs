/* Explicit cross-version confirmation with native scope and receipt checks. */
const states=new WeakMap(),positive=x=>Number.isSafeInteger(x)&&x>0,nonnegative=x=>Number.isSafeInteger(x)&&x>=0;
const terminal=new Set(['REVISION_CONFLICT','REVIEW_REQUIRED','FORBIDDEN','INSUFFICIENT_SCOPE','NOT_FOUND','SCOPE_FROZEN','SCOPE_RECOVERY_REQUIRED','SOURCE_USE_BLOCKED','INPUT_INVALID','CREDENTIAL_CONTENT','EVIDENCE_WITHDRAWAL_REUSED','OPERATION_REUSED']);
function validPlan(p,scope,assertion,contribution){
 const impact=p?.inheritance_impact,base=p?.base;
 if(p?.schema!=='seraph.evidence-propagation-preview/1'||p.scope_id!==scope||p.contribution_id!==contribution||p.read_only!==true||p.model_called!==false||p.physical_edges_deleted!==0||!Array.isArray(p.blockers)||!p.blockers.every(b=>typeof b==='string')||p.executable!==(p.blockers.length===0)||typeof p.pause_acceptance!=='boolean'||!/^[0-9a-f]{64}$/.test(p.preview_digest))return false;
 if(base?.schema!=='seraph.evidence-withdrawal/1'||base?.scope_id!==scope||base.contribution?.id!==contribution||base.contribution.assertion_id!==assertion||!positive(base.current_assertion_revision)||impact?.schema!=='seraph.evidence-inheritance-impact/1'||impact.scope_id!==scope||impact.contribution_id!==contribution||impact.scan_complete!==true||impact.read_only!==true||!positive(impact.derived_contributions)||!Array.isArray(impact.edges)||!impact.edges.length||impact.edges.length>1000||!impact.edges.every(e=>e&&typeof e==='object'))return false;
 const c=base.contribution;
 if(!positive(c.assertion_revision)||c.assertion_revision>base.current_assertion_revision||typeof c.source_id!=='string'||!c.source_id||!positive(c.source_revision))return false;
 const edges=new Set(),affected=new Set();
 for(const e of impact.edges){
  if(e.source_id!==c.source_id||e.source_revision!==c.source_revision||e.assertion_id!==assertion||!positive(e.assertion_revision)||typeof e.source_id!=='string'||!e.source_id||!positive(e.source_revision)||!nonnegative(e.active_original_roots_before)||!nonnegative(e.active_original_roots_after)||e.active_original_roots_after>e.active_original_roots_before||e.edge_active_before!==(e.active_original_roots_before>0)||e.edge_active_after!==(e.active_original_roots_after>0))return false;
  const key=JSON.stringify([e.assertion_revision,e.source_id,e.source_revision]);if(edges.has(key))return false;edges.add(key);
  if(e.active_original_roots_before>e.active_original_roots_after)affected.add(e.assertion_revision);
 }
 if(!Array.isArray(p.targets)||!p.targets.length||p.targets.length>1000||!p.targets.every(t=>t&&typeof t==='object')||new Set(p.targets.map(t=>t.assertion_revision)).size!==p.targets.length||p.targets.length!==affected.size)return false;
 const reviewHead=p.targets[0].review?.review_revision;
 for(const t of p.targets)if(t.review?.review_revision!==reviewHead||!['unassessed','verified','rejected','needs_review'].includes(t.review?.status)||!(t.review?.confidence===null||(typeof t.review?.confidence==='number'&&Number.isFinite(t.review.confidence)&&t.review.confidence>=0&&t.review.confidence<=1))||!affected.has(t.assertion_revision)||t.assertion_revision>base.current_assertion_revision||t.review?.assertion_id!==assertion||t.review.assertion_revision!==t.assertion_revision||!nonnegative(t.review.review_revision)||!nonnegative(t.review.selected_review_revision)||t.review.selected_review_revision>t.review.review_revision||t.queue_verification!==(t.assertion_revision===base.current_assertion_revision))return false;
 const a=base.acceptance;
 if(a!==null&&(!positive(a?.accepted_revision)||!positive(a.revision)||!['accepted','disputed','retracted'].includes(a.status)))return false;
 return p.pause_acceptance===Boolean(a?.status==='accepted'&&affected.has(a.accepted_revision));
}
function validReceipt(r,p,scope,assertion,contribution){
 if(r?.schema!=='seraph.evidence-propagation-receipt/1'||r.scope_id!==scope||r.contribution_id!==contribution||r.assertion_id!==assertion||r.withdrawn!==true||r.physical_edges_deleted!==0||r.model_called!==false||!Array.isArray(r.holds)||r.holds.length!==p.targets.length||!r.holds.every(h=>h&&typeof h==='object')||new Set(r.holds.map(h=>h.assertion_revision)).size!==r.holds.length||new Set(r.holds.map(h=>h.feedback_id)).size!==r.holds.length)return false;
 let head=p.targets[0].review.review_revision;
 for(const h of [...r.holds].sort((a,b)=>a.assertion_revision-b.assertion_revision)){
  const t=p.targets.find(t=>t.assertion_revision===h.assertion_revision);
  if(!t||typeof h.feedback_id!=='string'||!h.feedback_id||!positive(h.review_revision)||h.status!=='needs_review'||h.confidence!==null||h.historical_reconciliation_required!==!t.queue_verification)return false;
  if(t.queue_verification?(typeof h.verification_job_id!=='string'||!h.verification_job_id):h.verification_job_id!==null)return false;
  // Holds are serialized across one assertion-wide review stream. A selected
  // historical hold may reuse its own revision, otherwise a new head is added.
  const expected=t.review.status==='needs_review'&&t.review.confidence===null&&(!t.queue_verification||t.review.selected_review_revision===head)?t.review.selected_review_revision:++head;
  if(h.review_revision!==expected)return false;
 }
 const a=p.base.acceptance,d=r.acceptance_disputed;
 return p.pause_acceptance?d?.assertion_id===assertion&&d.accepted_revision===a.accepted_revision&&d.acceptance_revision===a.revision+1&&d.status==='disputed':d===null;
}
export async function renderEvidencePropagation({parent,call,element:e,button,current,scopeId,assertionId,contributionId,operationId=()=>crypto.randomUUID(),onKnowledgeChanged,openKnowledge}){
 if(!current()||states.get(parent)?.frozen)return;
 const state={};states.set(parent,state);const live=()=>current()&&states.get(parent)===state;
 parent.replaceChildren(e('h3','跨版本证据撤回'),e('p','正在核对原始贡献、继承版本和采信范围…'));
 let p;
 try{p=structuredClone(await call('evidence_propagation_preview',{contribution_id:contributionId}));}catch{if(live())parent.replaceChildren(e('p','影响范围读取失败或权限不足，未提交撤回。'));return;}
 if(!live())return;
 if(!validPlan(p,scopeId,assertionId,contributionId)){parent.replaceChildren(e('p','跨版本影响计划不完整或身份不匹配，未提供确认操作。'));return;}
 parent.replaceChildren(e('h3','核对跨版本撤回范围'),e('p','仅撤回这次原始贡献。实体、原文、物理关联和历史保留；独立支持不会被删除。'));
 const list=e('ul');
 for(const t of [...p.targets].sort((a,b)=>a.assertion_revision-b.assertion_revision)){
  const counts=p.inheritance_impact.edges.filter(x=>x.assertion_revision===t.assertion_revision).map(x=>`${x.active_original_roots_before} → ${x.active_original_roots_after}`).join('；');
  list.append(e('li',`知识第 ${t.assertion_revision} 版：本来源原始贡献 ${counts}；清空置信度，${t.queue_verification?'进入新的查实任务':'保留历史待复核，不自动建立查实任务'}。`));
 }
 parent.append(list,e('p',p.pause_acceptance?`将暂停 L3 第 ${p.base.acceptance.accepted_revision} 版采信。`:'其他版本的采信保持不变。'));
 if(!p.executable){parent.append(e('p','存在尚未解决的来源、生产者或审核阻碍，请重新核对。'));return;}
 const reason=e('textarea'),label=e('label','撤回依据（请勿填写凭据）'),status=e('p');reason.maxLength=1500;reason.setAttribute('aria-label','跨版本撤回依据');label.append(reason);parent.append(label,status);
 let busy=false,done=false;
 const confirm=button('确认撤回原始贡献并暂停受影响版本',async()=>{
  if(!live()||busy||done)return;
  if(!state.frozen){
   const why=reason.value?.trim();if(!why||[...why].length>1500){status.textContent='请填写 1–1500 字符的撤回依据。';return;}
   state.frozen={contribution_id:contributionId,preview_digest:p.preview_digest,reason:why,operation_id:operationId(),confirm_withdraw:true};reason.disabled=true;
  }
  busy=true;confirm.disabled=true;
  try{
   const r=await call('evidence_propagation_apply',structuredClone(state.frozen));if(!live())return;
   if(!validReceipt(r,p,scopeId,assertionId,contributionId))throw Error('Unconfirmed propagation receipt');
   done=true;state.frozen=null;confirm.hidden=true;status.textContent='原请求已记录，受影响版本已暂停待查实，历史与独立支持保留。请重新读取当前状态；回执不代表查实完成。';
   if(openKnowledge)parent.append(button('查看知识当前状态',()=>{if(live())return openKnowledge(assertionId);}));
   try{onKnowledgeChanged?.();}catch{status.textContent+=' 列表更新失败，请重新进入页面读取。';}
  }catch(error){
   if(!live())return;
   if(terminal.has(error.message)){done=true;state.frozen=null;confirm.hidden=true;status.textContent='版本、来源或权限已变化，请重新读取完整影响；此页不再重试旧操作。';}
   else{status.textContent='结果尚未确认，请保留窗口原样重试；保持同一操作标识、依据和影响计划。';confirm.textContent='重试原跨版本撤回请求';}
  }finally{busy=false;if(live())confirm.disabled=done;}
 });parent.append(confirm);
}
