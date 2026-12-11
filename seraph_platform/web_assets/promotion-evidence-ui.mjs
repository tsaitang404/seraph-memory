const reasons={REVIEW_REQUIRED:'尚未完成本版知识审核',CONFIDENCE_BELOW_THRESHOLD:'置信度未达到阈值',ENTITY_IDENTITY_UNVERIFIED:'实体身份尚未核实',INDEPENDENT_EVIDENCE_REQUIRED:'独立来源不足',NOT_YET_VALID:'尚未到生效时间',STRUCTURE_REQUIRED:'尚未整理为结构化知识',EXPIRED:'知识已过有效期',ENDPOINT_REVIEW_INACTIVE:'关联身份的审核依据已失效',CANONICAL_IDENTITY_REVIEW_REQUIRED:'规范身份仍需审核',CONFLICT_CHECK_INCOMPLETE:'冲突检查尚未完成',STRUCTURAL_CONFLICT:'存在需要核实的关系冲突',NOT_REVIEWED_EVIDENCE:'尚未纳入本版知识审核',STALE_SOURCE:'引用的来源版本已有变化',SOURCE_UNVERIFIED:'来源尚未核实或存在争议',MIGRATION_SOURCE_WITHDRAWN:'迁移来源已停止采信',MODEL_DERIVED_SOURCE:'摘要派生内容不能作为独立原始证据',INVALID_SOURCE_ANCESTRY:'来源链存在无效或被暂停的记录',CACHE_SPAN_PROOF_UNPROVEN:'追加片段的当前证据链不完整',CACHE_SPAN_PROOF_LIMIT:'证据检查超出范围限制，尚不能确认'};
export const promotionReasonText=reason=>reasons[reason]||'仍有条件需要核实';
const integer=(value,min=0)=>Number.isSafeInteger(value)&&value>=min;
const key=value=>typeof value==='string'&&value.length>0&&value.length<=200;
const sha=value=>typeof value==='string'&&/^[0-9a-f]{64}$/.test(value);
function proofValid(p,row){
 if(!p||!key(p.contribution_id)||!key(p.job_id)||!integer(p.ordinal)||p.ordinal>99||p.source_id!==row.source_id||p.source_revision!==row.source_revision||!integer(p.start)||!integer(p.end,1)||p.start>=p.end||!sha(p.quote_sha256)||!sha(p.proof_digest)||!key(p.origin_source_id)||!integer(p.origin_source_revision,1))return false;
 if(Object.hasOwn(p,'producer_kind')!==Object.hasOwn(p,'decision_revision'))return false;
 return !Object.hasOwn(p,'producer_kind')||(['extraction.auto','extraction.review_link'].includes(p.producer_kind)&&integer(p.decision_revision)&&((p.producer_kind==='extraction.auto')===(p.decision_revision===0)));
}
export function describePromotionEvidence(report,{id,revision,currentRevision,reviewRevision,references=[]}){
 if(report?.assertion_id!==id||report.assertion_revision!==revision||!integer(report.current_revision,revision)||(currentRevision!==undefined&&report.current_revision!==currentRevision)||(integer(reviewRevision)&&report.review_revision!==reviewRevision))return {valid:false,message:'知识或审核版本已变化，请重新打开详情。'};
 if(typeof report.ready!=='boolean'||typeof report.enabled!=='boolean'||!Array.isArray(report.reasons)||!report.reasons.every(r=>typeof r==='string')||!integer(report.independent_sources)||!Array.isArray(report.eligible_sources)||!Array.isArray(report.excluded_sources)||!Array.isArray(report.groups)||!Array.isArray(references))return {valid:false,message:'来源明细不完整，请重新读取；尚未确认当前依据。'};
 const rows=report.eligible_sources,ids=rows.map(r=>r?.source_id);
 if(new Set(ids).size!==ids.length||rows.some(r=>!key(r?.source_id)||!integer(r.source_revision,1)||(Object.hasOwn(r,'span_proof')&&!proofValid(r.span_proof,r)))||report.excluded_sources.some(r=>!key(r?.source_id)||typeof r.reason!=='string'))return {valid:false,message:'来源或片段证明不匹配，未展示本次依据。'};
 const grouped=report.groups.flat();
 if(report.independent_sources!==report.groups.length||report.groups.some(g=>!Array.isArray(g)||!g.length||g.some(id=>!key(id)))||grouped.length!==ids.length||new Set(grouped).size!==grouped.length||grouped.some(id=>!ids.includes(id)))return {valid:false,message:'来源分组不完整，不能据此判断独立证据数量。'};
 function label(row){const matches=references.map((r,i)=>({r,index:i+1})).filter(({r})=>r.source_id===row.source_id&&(!integer(row.source_revision,1)||r.source_revision===row.source_revision));
  if(matches.length===1){const {r,index}=matches[0],preview=typeof r.preview==='string'?Array.from(r.preview).slice(0,70).join('').replace(/\s+/g,' '):'';return `来源 ${index}${preview?'：'+preview:''}`;}
  return matches.length>1?'同一来源的多个引用版本':'来源明细已变化，请重新打开详情查看原文';
 }
 const eligible=rows.map(row=>{const p=row.span_proof;return {source_id:row.source_id,label:label(row),version:row.source_revision,
  method:!p?'本次来源条件满足':p.producer_kind==='extraction.review_link'?`追加片段 · 人工关联（决定 ${p.decision_revision}）`:p.producer_kind==='extraction.auto'?'追加片段 · 自动提取':'追加片段 · 历史证明格式',
  position:p?`原文第 ${p.start+1}～${p.end} 个字符 · 原始记录第 ${p.origin_source_revision} 版`:null};});
 return {valid:true,ready:report.ready,enabled:report.enabled,independent:report.independent_sources,
  conditions:report.reasons.map(promotionReasonText),eligible,excluded:report.excluded_sources.map(row=>({label:label(row),reason:promotionReasonText(row.reason)})),
  groups:report.groups.map(g=>g.map(id=>eligible.find(row=>row.source_id===id).label))};
}
export function renderPromotionEvidence({parent,report,element,showConditions=true,...context}){
 const model=describePromotionEvidence(report,context),section=element('section',undefined,'promotion-evidence');parent.append(section);
 section.append(element('h3','当前晋升依据'));
 if(!model.valid){section.append(element('p',model.message,'error'));return model;}
 if(showConditions){section.append(element('p',!model.enabled?'自动晋升已关闭。':model.ready?'本次检查的条件已满足。':'本次仍有条件未满足。'));for(const reason of model.conditions)section.append(element('p',reason,'muted'));}
 section.append(element('p',`纳入 ${model.eligible.length} 份来源，合并为 ${model.independent} 个独立组。`),element('p','这是当前条件检查，不代表已经采信；提交时仍会重新核对。','muted'));
 model.groups.forEach((group,index)=>section.append(element('p',`独立组 ${index+1}：${group.join('；')}`,'muted')));
 for(const row of model.eligible){const item=element('details');item.append(element('summary',`${row.label} · 来源第 ${row.version} 版`),element('p',row.method));if(row.position)item.append(element('p',row.position),element('p','仅该追加片段参与本次检查，旧摘要没有因此成为独立原始证据。','muted'));section.append(item);}
 if(model.excluded.length)section.append(element('h4','本次未采用的来源'));
 for(const row of model.excluded)section.append(element('p',`${row.label}：${row.reason}`,'muted'));
 return model;
}
