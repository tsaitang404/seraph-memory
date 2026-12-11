import {renderLinkCorrection} from './link-correction-ui.mjs';
// Historical extraction observations explain provenance, never confer trust.
export async function extractionOriginLabel(job,proposal){
 const saved=job.result?.evidence_origins;
 if(saved===undefined)return '未保存片段来源判断；不能从旧报告推断来源性质。';
 const invalid='片段来源记录不完整或引用不匹配，未采用这份历史判断。';
 if(saved?.schema!=='seraph.extraction-evidence-origins/1'||saved.source_id!==job.payload?.source_id||saved.source_revision!==job.payload?.source_revision||saved.verification_performed!==false||saved.promotion_performed!==false||saved.current_truth_assessed!==false||!Array.isArray(saved.items))return invalid;
 if(saved.items.some(r=>!Number.isSafeInteger(r?.ordinal)||r.ordinal<0)||new Set(saved.items.map(r=>r.ordinal)).size!==saved.items.length)return invalid;
 const origin=saved.items.find(r=>r.ordinal===proposal.ordinal)?.origin;
 if(!origin||origin.schema!=='seraph.cache-evidence-span/1'||origin.source_id!==saved.source_id||origin.source_revision!==saved.source_revision||!Number.isSafeInteger(origin.start)||!Number.isSafeInteger(origin.end)||origin.start<0||origin.end<=origin.start||origin.characters!==origin.end-origin.start||origin.characters!==Array.from(proposal.proposal?.evidence?.quote??'').length||!/^[a-f0-9]{64}$/.test(origin.quote_sha256)||origin.read_only!==true||origin.model_called!==false||origin.verification_performed!==false||origin.promotion_performed!==false)return invalid;
 const evidence=proposal.proposal?.evidence;
 if(origin.start!==evidence?.start||origin.end!==evidence?.end||typeof evidence?.quote!=='string')return invalid;
 let quoteHash;try{quoteHash=Array.from(new Uint8Array(await crypto.subtle.digest('SHA-256',new TextEncoder().encode(evidence.quote))),n=>n.toString(16).padStart(2,'0')).join('');}catch{return invalid;}
 if(quoteHash!==origin.quote_sha256)return invalid;
 const names={agent_append:'新增原文片段',source_text:'原始来源文本',model_derived:'摘要派生片段',mixed:'跨越原文与派生边界的混合片段',unresolved:'来源链尚无法确认'};
 const derived={agent_append:false,source_text:false,model_derived:true,mixed:null,unresolved:null};
 if(!Object.hasOwn(names,origin.span_origin)||origin.span_model_derived!==derived[origin.span_origin]||typeof origin.source_lineage_valid!=='boolean'||typeof origin.append_boundary_verified!=='boolean'||(origin.span_origin==='unresolved')===origin.source_lineage_valid||(['agent_append','mixed'].includes(origin.span_origin)&&!origin.append_boundary_verified))return invalid;
 return `提取时记录：${names[origin.span_origin]} · 原文第 ${origin.start+1}～${origin.end} 个字符。仅为历史来源判断，不代表当前已核实或可以晋升。`;
}
/* Saved proposal review; explicit digest-bound dismissal never grants trust. */
export async function renderExtractionReviews({body,call,element:e,button,active,scopeId,openKnowledge,onKnowledgeChanged}){
 const reasons={NEAR_DUPLICATE_SCAN_INCOMPLETE:'近似检查超出安全范围，保留原提案等待审核',ENTITY_ID_UNRESOLVED:'实体未解析：模型引用了未提供的实体 ID',NEAR_DUPLICATE:'与已有文本知识近似，等待确认',IDENTITY_AMBIGUOUS:'身份或有效时间与当前知识不一致'};
 body.append(e('p','这里只展示原任务保留的未入库提案。任务完成不等于全部入库；处理决定另行保存，原报告不会被改写。'));
 const notice=e('p'),rows=e('div'),more=button('加载更多保留提案',()=>load(false));let after,busy=false,pendingOnly=true;
 const filter=button('显示全部原报告',()=>{if(busy)return;pendingOnly=!pendingOnly;filter.textContent=pendingOnly?'显示全部原报告':'只看未处理提案';return load(true);});
 const refresh=button('刷新保留提案列表',()=>load(true));body.append(refresh,filter,notice,rows,more);more.hidden=true;
 const versions=new WeakMap();
 async function read(name,args,parent,validate){if(!active())return;const token=(versions.get(parent)||0)+1;versions.set(parent,token);parent.replaceChildren(e('p','正在读取归档记录。'));
  try{const result=await call(name,args);if(!active()||versions.get(parent)!==token)return;if(!validate(result))throw Error('Mismatched archive');parent.replaceChildren();return result;
  }catch{if(active()&&versions.get(parent)===token)parent.replaceChildren(e('p','记录读取失败或引用不匹配，请重试；旧内容未保留为最新结果。'));}
 }
 async function source(item,parent){const value=await read('source_get',{source_id:item.source_id,source_revision:item.source_revision},parent,r=>r?.source_id===item.source_id&&r.revision===item.source_revision&&typeof r.content==='string');if(value)parent.append(e('p','归档来源原文，不代表当前来源仍然有效或已核实。'),e('pre',value.content));}
 async function report(item,parent){const job=await read('extraction_get',{job_id:item.id},parent,r=>r?.id===item.id&&r.kind==='knowledge.extract'&&r.payload?.source_id===item.source_id&&r.payload.source_revision===item.source_revision&&Array.isArray(r.result?.review));if(!job)return;
  const records=await read('extraction_review_resolutions',{job_id:item.id},parent,r=>Array.isArray(r?.items)&&r.items.every(v=>v.job_id===item.id&&v.scope_id&&Number.isInteger(v.ordinal)&&['dismiss','link_existing'].includes(v.action)));if(!records)return;const version=versions.get(parent),current=()=>active()&&versions.get(parent)===version&&(typeof body.contains!=='function'||body.contains(parent));
  parent.append(e('p','原提取结果保持不变；以下处理记录不是置信度评估或 L3 晋升。'));
  for(const proposal of job.result.review){const section=e('article',undefined,'card'),data=proposal.proposal;
   section.append(e('h4',`提案 ${proposal.ordinal+1} · ${reasons[proposal.reason]||'其他保留原因'}`));
   if(data?.body){section.append(e('pre',data.body.text??''));if(data.body.predicate)section.append(e('p','关系：'+data.body.predicate));}
   if(data?.evidence?.quote)section.append(e('p','原提取引用片段'),e('pre',data.evidence.quote));
   const originLabel=await extractionOriginLabel(job,proposal);if(!current())return;section.append(e('p',originLabel,'muted'));
   for(const id of proposal.candidate_ids||[])section.append(button('查看近似知识 '+id,()=>{if(active())openKnowledge(id);}));
   const resolved=records.items.find(v=>v.ordinal===proposal.ordinal);if(resolved){const correction=e('div');section.append(e('p',`${resolved.action==='dismiss'?'已记录不采用':'已关联已有知识'} · 当前决定第 ${resolved.revision??'未知'} 版 · ${resolved.reason}`));if(resolved.action==='link_existing'&&typeof resolved.target_assertion_id==='string'&&Number.isSafeInteger(resolved.target_revision)&&resolved.target_revision>0)section.append(e('p',`关联目标 ${resolved.target_assertion_id} · 第 ${resolved.target_revision} 版`),button('查看关联时的知识版本',()=>{if(current())openKnowledge(resolved.target_assertion_id,resolved.target_revision);}));if(resolved.action==='link_existing'&&typeof resolved.target_assertion_id==='string'&&Number.isSafeInteger(resolved.target_revision)&&resolved.target_revision>0&&Number.isSafeInteger(resolved.revision)&&resolved.revision>0)section.append(button('误关联纠错：暂停知识',()=>renderLinkCorrection({parent:correction,call,element:e,button,current,scopeId,item,proposal,decision:resolved,openKnowledge,onKnowledgeChanged})),correction);if(resolved.action==='link_existing'&&typeof resolved.target_assertion_id==='string'&&Number.isSafeInteger(resolved.target_revision)&&resolved.target_revision>0)section.append(button('核对重开条件（需先撤回原贡献）',()=>{if(current())return decisionReview(item,proposal,correction,current,'reopen');}),correction);if(resolved.action==='dismiss')section.append(button('重新审核这条提案',()=>{if(current())return decisionReview(item,proposal,correction,current,'reopen');}),correction);}else{const decision=e('div');section.append(button('不采用这条提案',()=>{if(current())return decisionReview(item,proposal,decision,current,'dismiss');}),button('关联已有知识',()=>link(item,proposal,decision,current)),decision);}
   parent.append(section);
  }
  if(!job.result.review.length)parent.append(e('p','此保存结果没有保留提案，不代表已批准。'));
  const history=e('div');parent.append(button('查看处理历史',()=>historyPage(item,history,current)),history);
 }
 async function historyPage(item,parent,current,after){
  if(!current())return;const token=(versions.get(parent)||0)+1;versions.set(parent,token);parent.replaceChildren(e('p','正在读取处理历史。'));
  let result;try{result=await call('extraction_review_resolutions',{job_id:item.id,history_limit:25,...(after?{history_after:after}:{})});}catch{if(current()&&versions.get(parent)===token)parent.replaceChildren(e('p','历史读取失败，不能据此判断没有处理记录。'));return;}
  if(!current()||versions.get(parent)!==token)return;
  if(!Array.isArray(result?.history)||result.history.length>25||result.history.some(r=>r.job_id!==item.id||!Number.isInteger(r.ordinal)||r.ordinal<0||!Number.isSafeInteger(r.revision)||r.revision<1||!['dismiss','link_existing','reopen'].includes(r.action)||typeof r.reason!=='string')||typeof result.history_has_more!=='boolean'||(result.history_has_more&&!/^[0-9]{1,2}:[0-9]{1,19}$/.test(result.history_next_after))){parent.replaceChildren(e('p','历史记录或分页引用不匹配，请重新读取。'));return;}
  parent.replaceChildren(e('h4','处理历史'),e('p','按提案序号与版本分页，非时间排序。历史成功回执不代表当前状态；当前决定请重新查看提案。'));
  const names={dismiss:'不采用',link_existing:'关联已有知识',reopen:'重新审核'};
  for(const row of result.history)parent.append(e('p',`提案 ${row.ordinal+1} · 第 ${row.revision} 版 · ${names[row.action]}`),e('p',row.reason));
  if(!result.history.length)parent.append(e('p','此页没有处理历史，不代表知识已核实。'));
  if(result.history_has_more)parent.append(button('下一页处理历史',()=>historyPage(item,parent,current,result.history_next_after)));
 }
 function link(item,proposal,parent,current){
  if(!current())return;versions.set(parent,(versions.get(parent)||0)+1);parent.replaceChildren(e('p','只选择已有知识的稳定 ID；同名、近似文本或不同有效时间不会自动通过。'));
  const label=e('label','已有知识 ID'),target=e('input'),status=e('p');target.setAttribute('aria-label','已有知识 ID');label.append(target);parent.append(label,status,button('预览证据关联',()=>{if(!current())return;if(!target.value?.trim()){status.textContent='请填写已有知识 ID。';return;}return decisionReview(item,proposal,parent,current,'link_existing',target.value.trim());}));
 }
 async function decisionReview(item,proposal,parent,current,action,assertionId){
  if(!current())return;const token=(versions.get(parent)||0)+1;versions.set(parent,token);parent.replaceChildren(e('p','正在读取处理预览。'));
  let plan;try{plan=await call(action==='reopen'?'extraction_review_reopen_preview':'extraction_review_preview',{job_id:item.id,ordinal:proposal.ordinal,...(action==='reopen'?{}:{action}),...(action==='link_existing'?{assertion_id:assertionId}:{})});}catch{if(current()&&versions.get(parent)===token)parent.replaceChildren(e('p','处理预览读取失败，未提交决定。'));return;}
  if(!current()||versions.get(parent)!==token)return;
  if(plan?.job_id!==item.id||plan.ordinal!==proposal.ordinal||(action!=='reopen'&&plan.action!==action)||plan.read_only!==true||(action!=='reopen'&&plan.resolution_write_available!==true)||!Array.isArray(plan.blockers)||!/^[0-9a-f]{64}$/.test(plan.preview_digest)){parent.replaceChildren(e('p','处理预览不匹配，未提交决定。'));return;}
  if(action==='reopen'&&(!Number.isSafeInteger(plan.decision_revision)||plan.decision_revision<1||plan.decision?.revision!==plan.decision_revision)){parent.replaceChildren(e('p','原决定版本不匹配，未提交重开。'));return;}
  const linkedReopen=action==='reopen'&&plan.decision?.action==='link_existing';
  if(linkedReopen&&!plan.blockers.length){
   const proof=plan.linked_withdrawal;
   if(typeof scopeId!=='string'||!scopeId||proof?.schema!=='seraph.linked-proposal-withdrawal/1'||proof.status!=='verified'||proof.scope_id!==scopeId||proof.job_id!==item.id||proof.ordinal!==proposal.ordinal||proof.decision_revision!==plan.decision_revision||proof.source_id!==item.source_id||proof.source_revision!==item.source_revision||proof.assertion_id!==plan.decision.target_assertion_id||proof.assertion_revision!==plan.decision.target_revision||typeof proof.contribution_id!=='string'||!proof.contribution_id||!['single_version','inherited_versions'].includes(proof.withdrawal_kind)||!/^[0-9a-f]{64}$/.test(proof.withdrawal_fingerprint)||proof.read_only!==true||proof.permission_granted!==false){parent.replaceChildren(e('p','原关联贡献的撤回回执未核实，未提供重开确认。'));return;}
  }
  if(action==='link_existing'&&(plan.target?.assertion_id!==assertionId||!Number.isSafeInteger(plan.target.revision)||plan.target.revision<1||typeof plan.target.body?.text!=='string')){parent.replaceChildren(e('p','目标知识预览不匹配，未提交决定。'));return;}
  parent.replaceChildren(e('p',action==='reopen'?(linkedReopen?'拟记录：原贡献已有原生撤回回执，将重新审核此提案。撤回标记、原决定和理由保留，不会恢复证据、置信度或采信。':'拟记录：撤销不采用状态，重新审核此提案。原决定与理由继续保留，不删除证据、修改置信度或晋升。'):action==='dismiss'?'拟记录：不采用此提案。原报告和来源会保留，不删除知识或调整置信度；需要已有审核权限。':'拟记录：将原归档证据关联到以下已有知识版本。不会创建对象、修改正文、置信度或晋升 L3；需要已有审核权限。'),e('pre',plan.preview_digest));
  if(action==='reopen')parent.append(e('p',`原决定第 ${plan.decision_revision} 版 · ${plan.decision?.reason??''}`));
  if(action==='link_existing')parent.append(e('h4',`目标 ${plan.target.assertion_id} · 第 ${plan.target.revision} 版`),e('pre',plan.target.body.text));
  if(action==='link_existing'&&plan.endpoint_identity){
   parent.append(e('p','按当前身份路径比较，不改写原提案，也不代表实体已核实。'));
   const retained=plan.endpoint_identity.target_interpretation;
   if(retained?.assertion_id===plan.target.assertion_id&&retained.assertion_revision===plan.target.revision){
    for(const field of ['subject_id','object_entity_id']){
     const endpoint=retained.endpoints?.[field];
     if(endpoint?.pinned===true&&typeof endpoint.interpreted_entity_id==='string')
      parent.append(e('p',`目标第 ${plan.target.revision} 版保留的${field==='subject_id'?'主体':'对象'}：${endpoint.interpreted_entity_id}。当前别名映射不会替换这份历史解释。`));
    }
   }
   for(const part of ['proposal','target'])for(const field of ['subject_id','object_entity_id']){
    const value=plan.endpoint_identity[part]?.[field];
    if(typeof value?.requested_id==='string'&&typeof value.canonical_id==='string'&&value.requested_id!==value.canonical_id)
     parent.append(e('p',`${part==='proposal'?'原提案':'目标'}${field==='subject_id'?'主体':'对象'}：${value.requested_id} → ${value.canonical_id}`));
   }
  }
  if(plan.blockers.length){const names={TARGET_CANONICAL_REVISION_REQUIRED:'目标正文仍使用旧实体身份，请先明确修订目标，再重新预览。',CANONICAL_SELF_RELATION_REVIEW_REQUIRED:'当前身份归并会产生自关联，需先核对，不能自动关联证据。',ASSERTION_IDENTITY_AMBIGUOUS:'规范身份存在多个历史所有者，需先处理知识身份冲突。',ENTITY_ID_UNRESOLVED:'原提案含未解析实体，不能用指定目标替代身份核实。',ASSERTION_IDENTITY_MISMATCH:'原提案与目标的知识身份不同。',ASSERTION_CONDITIONS_MISMATCH:'知识类型或有效时间不一致。',SOURCE_REVIEW_REQUIRED:'来源谱系需要先复核。',MIGRATION_REVIEW_REQUIRED:'来源或目标仍处于迁移隔离。',PROPOSAL_ALREADY_RESOLVED:'该提案已有正式处理记录。',PROPOSAL_NOT_RESOLVED:'该提案尚未处理或已重新打开。',LINKED_EVIDENCE_REQUIRES_SEPARATE_REVIEW:'已关联证据需要另行核对，不能在此重开并假装撤销关联。'};parent.append(e('p','存在处理阻碍，未提交决定。'),...plan.blockers.map(code=>e('p',names[code]||'还有尚未解决的处理阻碍。')));return;}

  const label=e('label','处理理由'),reason=e('input'),status=e('p');reason.setAttribute('aria-label','处理理由');label.append(reason);parent.append(label,status);let args,busy=false,done=false;
  const confirm=button(action==='reopen'?'确认重新审核':action==='dismiss'?'确认记录不采用':'确认关联原证据',async()=>{
   if(!current()||versions.get(parent)!==token||busy||done)return;
   if(!args){if(!reason.value?.trim()){status.textContent='请填写处理理由。';return;}args={job_id:item.id,ordinal:proposal.ordinal,...(action==='reopen'?{confirm_reopen:true}:{action}),...(action==='link_existing'?{assertion_id:assertionId}:{}),preview_digest:plan.preview_digest,reason:reason.value.trim(),operation_id:crypto.randomUUID()};reason.disabled=true;}
   busy=true;confirm.disabled=true;
   try{const r=await call(action==='reopen'?'extraction_review_reopen':'extraction_review_resolve',structuredClone(args));if(!current()||versions.get(parent)!==token)return;
    if(r?.job_id!==item.id||r.ordinal!==proposal.ordinal||(action!=='reopen'&&(r.action!==action||r.resolution_applied!==true))||r.assessment_applied!==false||r.promoted!==false)throw Error('Unconfirmed receipt');
    if(action==='reopen'&&(r.resolution_reopened!==true||r.decision_revision!==plan.decision_revision+1||r.linked_evidence_removed!==false))throw Error('Unconfirmed reopen receipt');
    if(action==='link_existing'&&(r.linked_assertion?.assertion_id!==plan.target.assertion_id||r.linked_assertion.revision!==plan.target.revision||r.created_entities!==0||r.created_assertions!==0))throw Error('Unconfirmed linked receipt');
    done=true;confirm.hidden=true;status.textContent=action==='reopen'?'重开已记录，原决定保留。请重新读取当前状态；历史回执不代表之后的决定没有变化。':action==='dismiss'?'处理已记录：不采用；原报告和归档仍保留。请刷新列表更新统计。':'处理已记录：原证据已关联到指定已有知识版本；未创建对象或晋升。请刷新列表更新统计。';
   }catch(error){if(!current()||versions.get(parent)!==token)return;if(['REVISION_CONFLICT','REVIEW_REQUIRED','INSUFFICIENT_SCOPE','FORBIDDEN'].includes(error.message)){done=true;confirm.hidden=true;status.textContent='预览已变化、有阻碍或缺少审核权限。请重新查看提案与处理记录。';}else{status.textContent='处理结果尚未确认；可刷新处理记录，或原样重试，理由与操作标识保持不变。';confirm.textContent='重试原处理请求';}}
   finally{busy=false;if(current())confirm.disabled=done;}
  });parent.append(confirm);
 }
 async function load(reset){if(!active()||busy)return;busy=true;more.disabled=true;filter.disabled=true;refresh.disabled=true;if(reset){after=undefined;more.hidden=true;rows.replaceChildren();notice.textContent='正在读取保留提案列表。';}
  try{const result=await call('extraction_list',{needs_review:true,...(pendingOnly?{pending_review:true}:{}),state:'succeeded',limit:25,...(after?{after}:{})});if(!active())return;
   for(const item of result.items){const card=e('article',undefined,'card'),detail=e('div');card.append(e('h3',`提取任务 · ${item.id}`),e('p',`已入库 ${item.ingested_count} 条 · 原报告保留 ${item.review_count} 条提案 · 当前未处理 ${item.pending_review_count} 条`),e('p',`来源 ${item.source_id} · 第 ${item.source_revision} 版`),button('查看保留提案',()=>report(item,detail)),button('查看对应归档来源',()=>source(item,detail)),detail);rows.append(card);}
   after=result.next_after;more.hidden=!result.has_more;notice.textContent=rows.children.length?'按任务 ID 分页；未处理数量来自独立决定记录，不表示知识已核实。':'没有匹配的已保存保留提案；不代表全部知识已核实。';
  }catch{if(active())notice.textContent='保留提案列表读取失败，请重试；不代表没有待审核内容。';}
  finally{busy=false;if(active()){more.disabled=false;filter.disabled=false;refresh.disabled=false;}}
 }
 await load(true);
}
