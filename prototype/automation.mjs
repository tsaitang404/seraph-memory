import { PlatformError } from './model.mjs';
const fail=(code,message)=>{throw new PlatformError(code,message);};
export const policyDefaults={compress:true,extract:true,confidence:true,adjust:true,promote:true,compressAt:.8,verifyBelow:.65,adjustAt:.85,promoteAt:.95};
// Scores are policy scores, not calibrated probabilities. Model self-ratings never raise them.
export class MemoryAutomation {
  constructor(platform){this.platform=platform;this.policy={...policyDefaults};this.revision=1;this.tasks=new Map();this.assessments=new Map();}
  configure(values,expectedRevision){
    if(expectedRevision!==this.revision)fail('POLICY_CONFLICT','策略已变化，请重新读取。');
    const next={...this.policy,...values};
    if(Object.keys(values).some(k=>!Object.hasOwn(policyDefaults,k)))fail('POLICY_INVALID','未知策略字段。');
    for(const k of ['compress','extract','confidence','adjust','promote'])if(typeof next[k]!=='boolean')fail('POLICY_INVALID','自动开关必须为布尔值。');
    for(const k of ['compressAt','verifyBelow','adjustAt','promoteAt'])if(!Number.isFinite(next[k])||next[k]<0||next[k]>1)fail('POLICY_INVALID','阈值应在 0–1 之间。');
    if(next.compressAt<=0||next.verifyBelow>next.adjustAt||next.adjustAt>next.promoteAt)fail('POLICY_INVALID','应满足 查实阈值 ≤ 调整阈值 ≤ 晋升阈值；压缩阈值大于零。');
    this.policy=next;this.revision++;return {...next};
  }
  task(m,reason,actor,kind='verify'){
    const key=JSON.stringify([actor,m.id,m.revision,kind]);
    if(!this.tasks.has(key))this.tasks.set(key,{id:key,memoryId:m.id,expectedRevision:m.revision,scope:m.scope,actor,kind,reason,status:'pending'});
    return this.tasks.get(key);
  }
  pending(actor){this.platform.agent(actor);return [...this.tasks.values()].filter(t=>t.actor===actor&&t.status==='pending'&&this.platform.get(t.memoryId,actor).revision===t.expectedRevision).map(t=>structuredClone(t));}
  score(m){
    // One source repeated through summaries is one lineage; imported trust scores are ignored.
    const strong=new Set(m.evidence.filter(e=>e.strong).map(e=>e.lineage||e.text?.normalize('NFKC').trim()||e.id));
    const conflict=m.status==='disputed'||this.platform.processingReviews.get(m.id)?.needsReview;
    return {score:conflict?0:strong.size>=2?.97:strong.size===1?.85:.35,conflict,lineages:strong.size,revision:m.revision,reason:conflict?'争议或错误反馈':`独立已核实来源 ${strong.size} 个；不采用模型自评分`};
  }
  evaluate(id,actor){
    const p=this.platform,m=p.get(id,actor),assessment=this.score(m);
    if(this.policy.confidence)this.assessments.set(id,assessment);
    if(assessment.conflict||assessment.score<this.policy.verifyBelow){this.task(m,assessment.reason,actor);return {action:'verify',...assessment};}
    if(this.policy.promote&&!m.core&&assessment.score>=this.policy.promoteAt){
      if(!m.subject||!m.predicate||!m.target||![m.subject,m.target].every(id=>p.state.entities.some(e=>e.id===id))||p.state.memories.filter(x=>x.scope===m.scope&&x.subject===m.subject&&x.predicate===m.predicate&&x.target===m.target).length!==1){this.task(m,'缺少唯一实体和结构化关系',actor,'structure');return {action:'structure',...assessment};}
      if(m.status!=='confirmed')p.apply({operationId:`auto-confirm:${id}:${m.revision}`,memoryId:id,expectedRevision:m.revision,kind:'confirm',actor,data:{evidence:assessment.reason}});
      const current=p.get(id,actor);
      p.apply({operationId:`auto-promote:${id}:${current.revision}`,memoryId:id,expectedRevision:current.revision,kind:'promote',actor});
      return {action:'promoted',...assessment};
    }
    if(this.policy.adjust&&assessment.score>=this.policy.adjustAt)this.task(m,'等待模型或 Agent 提供实体/关系调整提案；无变化则保持原样',actor,'adjust');
    return {action:'retain',...assessment};
  }
  extract(id,actor){const p=this.platform,f=p.file(id,actor),existing=p.extractionRuns.find(r=>r.source.file_id===id&&r.source.revision===f.revision&&r.skill.version===f.processing.extract);if(existing)return structuredClone(existing);const data=p.extractionDraft(id,actor);const run=p.importExtraction(id,data,actor);p.extractionRuns.at(-1).executor='automatic-local-lines';return {...run,executor:'automatic-local-lines'};}
  run(actor){
    const p=this.platform,files=[];
    for(const f of p.fileList(actor)){
      if(this.policy.extract)files.push({fileId:f.id,extraction:this.extract(f.id,actor)});
      if(this.policy.compress&&f.automatic&&[...f.content].length>=f.capacity*this.policy.compressAt)p.summarizeFile(f.id,{mode:'automatic'},actor);
    }
    return {files,memories:p.list(actor).map(m=>({id:m.id,...this.evaluate(m.id,actor)})),tasks:this.pending(actor),executor:'local-prototype'};
  }
  report(taskId,{expectedRevision,evidence,verified},actor){
    const p=this.platform,t=this.tasks.get(taskId);
    if(!t||t.actor!==actor||t.status!=='pending'||t.kind!=='verify')fail('TASK_INVALID','没有可提交的查实任务。');
    const m=p.get(t.memoryId,actor);
    if(m.revision!==expectedRevision||t.expectedRevision!==expectedRevision)fail('REVISION_CONFLICT','知识已变化，请重新查实。');
    if(typeof verified!=='boolean'||!evidence?.trim())fail('EVIDENCE_REQUIRED','查实结果必须附可追溯证据。');
    p.apply({operationId:`verification:${taskId}`,memoryId:m.id,expectedRevision,kind:verified?'confirm':'dispute',actor,data:verified?{evidence}:{reason:evidence}});
    // Clear the hold only after a version-checked verification report; preserve history.
    const review=p.processingReviews.get(m.id);if(review&&verified)p.processingReviews.set(m.id,{...review,needsReview:false,revision:review.revision+1});
    t.status='completed';return this.evaluate(m.id,actor);
  }
  adjust(proposal,actor){
    const p=this.platform,m=p.get(proposal.memoryId,actor),assessment=this.score(m);
    if(m.revision!==proposal.expectedRevision)fail('REVISION_CONFLICT','知识版本已变化。');
    if(!this.policy.adjust||assessment.conflict||assessment.score<this.policy.adjustAt){this.task(m,'自动调整阈值未满足',actor);return {action:'verify'};}
    if(proposal.kind==='entity'){
      // A node can be shared by many assertions: evidence for one edge cannot authorize renaming it.
      if(m.subject!==proposal.entityId&&m.target!==proposal.entityId)fail('PROPOSAL_INVALID','提案实体与来源知识无关。');
      const links=p.state.memories.filter(x=>x.subject===proposal.entityId||x.target===proposal.entityId);
      if(!links.length||links.some(x=>!p.visible(x,actor)||this.score(x).score<this.policy.adjustAt||this.score(x).conflict))fail('ENTITY_REVIEW_REQUIRED','实体关联证据未全部达到调整阈值。');
      const before=p.editableEntity(proposal.entityId,actor);
      if(p.state.entities.some(e=>e.id!==before.id&&e.type===proposal.data.type&&e.name.normalize('NFKC').trim().toLowerCase()===proposal.data.name?.normalize('NFKC').trim().toLowerCase()))fail('IDENTITY_AMBIGUOUS','已有同名同类型实体，先查实身份，不新建或隐式合并。');
      return p.editEntity(before.id,proposal.data,actor);
    }
    if(proposal.data?.target&&!p.state.memories.some(x=>p.visible(x,actor)&&(x.subject===proposal.data.target||x.target===proposal.data.target)))fail('NOT_FOUND','目标实体不在当前可见范围。');
    if(proposal.kind!=='relation'||!m.relation)fail('PROPOSAL_INVALID','仅支持既有实体或关系的版本化调整。');
    const result=p.apply({operationId:proposal.operationId,memoryId:m.id,expectedRevision:m.revision,kind:'correct',actor,data:proposal.data});
    this.evaluate(m.id,actor);return result;
  }
}

export function automationView(platform,actor,{esc}){
 const a=platform.automation,p=a.policy;
 return `<div class="guide">自动策略 · 本页原型：本地提取与词项向量；真实模型执行器和后台任务尚未连接。阈值为证据策略分，不是概率。刷新后重置。</div><form id="automation-form" data-revision="${a.revision}"><section class="panel"><div class="panel-head"><h2>三层记忆自动策略</h2></div><div class="panel-body settings-fields">${Object.entries({compress:'L1 自动压缩（先归档）',extract:'L1 → L2 自动提取入库',confidence:'L2 自动评估置信度',adjust:'实体与关系自动调整',promote:'L2 → L3 自动晋升'}).map(([k,v])=>`<label><input type="checkbox" name="${k}" ${p[k]?'checked':''}> ${v}</label>`).join('')}${Object.entries({compressAt:'压缩容量阈值',verifyBelow:'低于此置信分交回 Agent 查实',adjustAt:'自动调整最低置信分',promoteAt:'自动晋升最低置信分'}).map(([k,v])=>`<label>${v}<input aria-label="${v}" type="number" name="${k}" min="0" max="1" step="0.01" value="${p[k]}" required></label>`).join('')}<p class="muted">独立已核实来源：0 个 0.35、1 个 0.85、2 个及以上 0.97；冲突 0。同一来源转述不累加。错误反馈、身份冲突始终查实；晋升还需唯一实体及结构化关系。自动调整等待有证据、明确 ID 与版本的模型或 Agent 提案，不凭空改名。</p><button class="button primary" type="submit">保存自动策略</button><button class="button" type="button" data-action="automation-run">运行本页自动流程</button><p id="automation-result" role="status"></p></div></section></form><section class="panel section-gap"><div class="panel-head"><h2>交回当前 Agent 的查实任务</h2></div><div class="panel-body"><p class="muted">共 ${a.pending(actor).length} 条，展示前 50 条；Agent 工具返回完整有效队列。</p>${a.pending(actor).slice(0,50).map(t=>`<p>${esc(t.memoryId)} · 第 ${t.expectedRevision} 版 · ${esc(t.kind)}<br>${esc(t.reason)}</p>`).join('')||'暂无待查实任务'}</div></section>`;
}
