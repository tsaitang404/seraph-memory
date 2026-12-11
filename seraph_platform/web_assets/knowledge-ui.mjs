import {renderEndpointDependencies,describeEndpointDependencies} from './knowledge-admission-ui.mjs';
import {renderEvidenceReviews} from './evidence-review-ui.mjs';
import {renderEvidenceContributions} from './evidence-ui.mjs';
import {renderHybridSearch} from './hybrid-search-ui.mjs';
import {renderVectorIndexStatus} from './vector-status-ui.mjs';
import {renderExtractionReviews} from './extraction-ui.mjs';
import {renderVerificationTasks} from './verification-ui.mjs';
import {renderHistoricalReviews} from './historical-review-ui.mjs';
import {prepareWithdrawal} from './knowledge-withdrawal.mjs';
import {prepareEntityNameAliases} from './entity-name-aliases.mjs';
import {prepareKnowledgeLock} from './knowledge-lock-session.mjs';
import {renderAdjustmentTasks} from './adjustment-tasks-ui.mjs';
import {graphView,mountGraph} from './graph-view.mjs';
import {GraphWorkspace,overviewView} from './graph-scope.mjs';
import {encodeLayout,decodeLayout,reconcileLayoutRegions} from './layout-storage.mjs';
import {createGraphContributions} from './plugin-contributions.mjs';
import {createEntityMergeUI} from './entity-merge-ui.mjs';
import {createEntitySplitUI} from './entity-split-ui.mjs';
import {createEntityAliasSplitUI} from './entity-alias-split-ui.mjs';
import {createQuarantineUI} from './quarantine-ui.mjs';
import {renderPromotionEvidence,promotionReasonText} from './promotion-evidence-ui.mjs';

export function createKnowledgeUI({view,call,request,element,button,message,navigate,scopeId}){
 const pluginActions=createGraphContributions({button,navigate});
 const esc=value=>String(value??'').replace(/[&<>"']/g,c=>({'&':'&amp;','<':'&lt;','>':'&gt;','"':'&quot;',"'":'&#39;'}[c]));
 const reviewNames={unassessed:'未评估',verified:'已核实',needs_review:'待复核',rejected:'已否决'};
 const kinds={all:'所有知识类型',fact:'事实',preference:'偏好',constraint:'约束',procedure:'过程',decision:'决策',hypothesis:'假设'};
 const state={query:'',kind:'all',status:'all',confidence:'',after:'',pages:[],includeCandidates:true,filter:'',offset:0};
 let detailRead=0,ownedForm=null;
 let workspace=null,graph=null,controller=null,layoutRevision=0,layoutTimer=null,pendingLayout=null,saving=false,blockedSave=false,overview=false,active=false,lastLayoutSignature='',generation=0;
 const dialog=()=>document.querySelector('#knowledge-dialog');
 function box(title,description,parent=view){const node=element('section',undefined,'panel section-gap');const head=element('div',undefined,'panel-head');head.append(element('h2',title));node.append(head);if(description)node.append(element('p',description,'panel-body muted'));parent.append(node);return node;}
 function select(values,value){const input=element('select');for(const [id,name]of Object.entries(values)){const option=element('option',name);option.value=id;input.append(option);}input.value=value;return input;}
 function field(parent,label,input){const node=element('label',label);node.append(input);parent.append(node);return input;}
 function input(value='',type='text'){const node=element('input');node.type=type;node.value=String(value??'');return node;}
 function form(title,saveLabel,submit){const serial=generation;let inFlight=false;const d=dialog();if(d.open)d.close();d.replaceChildren();const f=element('form');f.append(element('h2',title));const fields=element('div'),error=element('p',undefined,'error'),controls=element('div',undefined,'actions');f.append(fields,error,controls);d.append(f);ownedForm=f;const close=button('关闭',()=>d.close());close.type='button';controls.append(close);if(submit){const save=element('button',saveLabel,'primary');save.type='submit';controls.prepend(save);f.addEventListener('submit',async e=>{e.preventDefault();if(inFlight||serial!==generation||!d.open||!d.contains(f))return;inFlight=true;save.disabled=true;error.textContent='';try{await submit();if(d.contains(f))d.close();}catch(e){if(serial===generation&&d.open&&d.contains(f))error.textContent=errorText(e.message);}finally{inFlight=false;if(d.contains(f))save.disabled=false;}});}else f.addEventListener('submit',e=>e.preventDefault());d.showModal();return fields;}
 function errorText(code){const lockErrors={CLIENT_LOCK_REASON_REQUIRED:'请填写锁修改原因。',CLIENT_LOCK_RELEASE_CONFIRM:'请明确勾选确认后再解除已有锁。',CLIENT_LOCK_REQUEST_FAILED:'锁修改结果未能核实，请保持首次状态和原因不变重试，或重新读取核对。'};if(lockErrors[code])return lockErrors[code];const aliasErrors={CLIENT_ALIAS_INPUT_INVALID:'请填写修改原因；每行一个名称，最多128个，每个最多200字符。',CLIENT_ALIAS_CLEAR_CONFIRM:'请勾选确认后再清空现有名称别名。',CLIENT_RETRY_CHANGED:'原操作结果尚待核对，请保持首次内容和原因不变重试；如需修改，请关闭后重新读取。',CLIENT_ALIAS_REQUEST_FAILED:'请求结果未能核实，请保持内容和原因不变重试，或关闭后重新读取。',CLIENT_VIEW_INACTIVE:'当前编辑窗口已失效，请重新打开。',SOURCE_USE_BLOCKED:'相关来源已停止使用，请先核对来源状态。'};if(aliasErrors[code])return aliasErrors[code];return ({REVISION_CONFLICT:'内容已被另一处修改，请关闭后重新打开，原修改不会被覆盖。',MIGRATION_REVIEW_REQUIRED:'该条仍有迁移审核隔离，请先完成来源和身份审核。',IDENTITY_AMBIGUOUS:'修改后的身份与另一条知识重复，请先核实，不会创建副本。',REVIEW_REQUIRED:'该版本正在等待复核，不能直接晋升。',FORBIDDEN:'当前账号没有这项操作权限。',CREDENTIAL_CONTENT:'检测到可能的凭据内容，已阻止保存。',CANONICAL_ID_REVIEW_REQUIRED:'请先核对原端点与规范对象，并确认保存新版本。',IDENTITY_REVIEW_REQUIRED:'规范对象形成自指关系，请核对并调整端点后再保存。',ASSERTION_IDENTITY_LIMIT:'身份引用超出完整核对范围，未保存，请先完成身份审核。',PROPERTY_TYPE_INVALID:'请选择有效的属性类型。',PROPERTY_VALUE_INVALID:'属性值与所选类型不匹配，请填写有效的数字、布尔值或 JSON。',ENTITY_SELECTION_REQUIRED:'请选择已经存在的目标实体。',OBJECT_SHAPE_INVALID:'请选择关联实体或属性值。',CLIENT_RESPONSE_INVALID:'保存结果无法核实，请重新读取详情核对。'})[code]||('操作未完成：'+code);}
 async function refreshEditedWindow(fields,request,refresh,success){
  const expectedGeneration=generation+1;
  const ownsWindow=()=>generation===expectedGeneration&&request===detailRead&&dialog().open&&dialog().contains(fields);
  try{const refreshed=await refresh();if(refreshed&&ownsWindow())message(success);}
  catch{if(ownsWindow())message('修改已保存，视图刷新失败，请重新读取核对。',true);}
 }
 async function knowledgeSearch(defaultLayer){const serial=generation;const body=form('知识检索：关键词与向量');renderHybridSearch({body,call,element,button,scopeId,defaultLayer,openKnowledge:details,active:()=>serial===generation&&dialog().open&&dialog().contains(body)});}
 async function extractionReviews(){const serial=generation;const body=form('提取保留提案与证据');await renderExtractionReviews({body,call,element,button,scopeId,openKnowledge:details,onKnowledgeChanged:()=>{if(serial===generation)view.replaceChildren(element('p','知识状态已变化，请重新读取列表。'),button('重新读取知识列表',()=>{if(serial!==generation)return;dialog().close();return renderL2();}));},active:()=>serial===generation&&dialog().open&&dialog().contains(body)});}
 async function evidenceReviews(){const serial=generation;const body=form('待审来源与证据复核');await renderEvidenceReviews({body,call,element,button,scopeId,openKnowledge:details,active:()=>serial===generation&&dialog().open&&dialog().contains(body),onKnowledgeChanged:()=>{if(serial===generation)message('知识状态已变化，请重新读取知识列表核对。');}});}
 async function verificationTasks(assertionId){const serial=generation;const body=form('查实任务与报告');await renderVerificationTasks({body,call,element,button,assertionId,openKnowledge:details,active:()=>serial===generation&&dialog().open&&dialog().contains(body)});}
 async function historicalReviews(assertionId){const serial=generation;const body=form('历史复核与采信恢复');await renderHistoricalReviews({body,call,element,button,assertionId,active:()=>serial===generation&&dialog().open&&dialog().contains(body)});}
 async function contributions(id,revision){const serial=generation,request=++detailRead,body=form('证据贡献与撤回');await renderEvidenceContributions({parent:body,call,element,button,current:()=>serial===generation&&request===detailRead&&dialog().open&&dialog().contains(body),scopeId,assertionId:id,revision,openKnowledge:details,onKnowledgeChanged:()=>{if(serial===generation)view.replaceChildren(element('p','知识状态已变化，请重新读取列表或图谱。'),button('重新读取当前页面',()=>{if(serial!==generation)return;dialog().close();return active?loadGraph():renderL2();}));}});}
 async function details(id,revision){
  const serial=generation,request=++detailRead,body=form('知识详情与证据');body.append(element('p','正在读取知识详情。'));
  const current=()=>serial===generation&&request===detailRead&&dialog().open&&dialog().contains(body);
  let data;try{data=await call('knowledge_detail',{assertion_id:id,...(revision?{assertion_revision:revision}:{})});}catch{if(current())body.replaceChildren(element('p','知识详情读取失败，请重新打开；未获得当前结果。'));return;}
  if(!current())return;
  if(data?.record?.assertion_id!==id||(revision&&data.record.revision!==revision)||(data.review?.assertion_revision!==undefined&&data.review.assertion_revision!==data.record.revision)){body.replaceChildren(element('p','返回的知识或审核版本不匹配，请重新打开。'));return;}
  body.replaceChildren();
  body.append(button('自动修改锁',()=>{if(current())return lockEditor('assertion',id);}));
  body.append(button('自动调整提案任务',()=>{if(current())return adjustmentTasks('assertion',id);}));
  if(Number.isInteger(data.record.current_revision)&&data.record.revision!==data.record.current_revision)body.append(element('p',`当前 L2 已是第 ${data.record.current_revision} 版；以下是第 ${data.record.revision} 版归档及该版本的最新审核，不表示当前知识有效。`));
  renderEndpointDependencies({parent:body,value:data.endpoint_dependencies,id,revision:data.record.revision,protectedContent:data.protected_content,element});
  body.append(button('贡献记录与撤回',()=>{if(current())return contributions(id,data.record.revision);}));
  const evidencePanel=element('div');let readingEvidence=false;
  const inspectEvidence=button('查看当前晋升依据',async()=>{
   if(readingEvidence||!current())return;readingEvidence=true;inspectEvidence.disabled=true;evidencePanel.replaceChildren(element('p','正在核对当前来源和晋升条件。'));
   try{const report=await call('promotion_check',{assertion_id:id,assertion_revision:data.record.revision});if(!current())return;evidencePanel.replaceChildren();renderPromotionEvidence({parent:evidencePanel,report,element,id,revision:data.record.revision,currentRevision:data.record.current_revision,reviewRevision:data.review.selected_review_revision??data.review.review_revision,references:data.evidence});}
   catch{if(current())evidencePanel.replaceChildren(element('p','晋升依据读取失败，尚未确认当前状态，请重试。'));}
   finally{readingEvidence=false;if(current())inspectEvidence.disabled=false;}
  });
  if(data.protected_content||data.record.content_suppressed)evidencePanel.append(element('p','内容已受保护，请先核对来源，不能直接判断晋升依据。','muted'));
  else body.append(inspectEvidence);
  body.append(evidencePanel);
  body.append(button('查看该知识历史复核',()=>{if(current())return historicalReviews(id);}),button('查看该知识查实任务',()=>{if(current())return verificationTasks(id);}),element('pre',data.record.body.text),element('p',`${id} · 第 ${data.record.revision} 版 · 已记录评估：${reviewNames[data.review.status]} · 已记录置信度 ${data.review.confidence??'未评估'}`));
  if(data.acceptance){const a=data.acceptance,names={accepted:'已接受',disputed:'有争议',retracted:'已撤回'};
   body.append(element('p',Number.isSafeInteger(a.accepted_revision)&&a.accepted_revision>0&&Object.hasOwn(names,a.status)
    ?`采信记录：知识第 ${a.accepted_revision} 版 · ${names[a.status]}（存储记录，非当前可用性证明）。`:'采信记录不完整，请重新读取核对。','muted'));
  }
  for(const ref of data.evidence){const section=element('details');section.append(element('summary',`${ref.system} · 来源第 ${ref.source_revision} 版${ref.current_revision!==ref.source_revision?'（已有更新）':''}`),element('pre',ref.preview));
   section.append(button('查看完整来源',async()=>{
    if(!current())return;const sourceRequest=++detailRead,b=form('来源原文');b.append(element('p','正在读取归档来源。'));
    const sourceCurrent=()=>serial===generation&&sourceRequest===detailRead&&dialog().open&&dialog().contains(b);
    try{const source=await call('source_get',{source_id:ref.source_id,source_revision:ref.source_revision});if(!sourceCurrent())return;
     if(source?.source_id!==ref.source_id||source.revision!==ref.source_revision||typeof source.content!=='string'){b.replaceChildren(element('p','返回来源与引用版本不匹配，未展示正文。'));return;}
     b.replaceChildren(element('p','归档来源原文，不代表当前仍然有效。'),element('pre',source.content));
    }catch{if(sourceCurrent())b.replaceChildren(element('p','来源读取失败，请重新打开；未获得原文。'));}
   }));body.append(section);
  }
  body.append(element('h3','修订历史'));for(const item of data.history){const row=element('div',undefined,'toolbar');row.append(element('p',`第 ${item.revision} 版 · ${item.reason}`));if(Number.isSafeInteger(item.revision)&&item.revision>0)row.append(button(`查看第 ${item.revision} 版的证据`,()=>{if(current())return details(id,item.revision);}));body.append(row);}
  body.append(element('h3','接受与撤回历史'));for(const item of data.acceptance_history||[])body.append(element('p',`第 ${item.revision} 次 · ${item.status==='retracted'?'已撤回':item.status==='accepted'?'已接受':'有争议'} · 知识第 ${item.accepted_revision} 版 · ${item.reason}`));
  if(data.held)body.append(element('p','迁移待审核，禁止直接修订和晋升。','error'));
 }

 async function withdrawKnowledge(id){const serial=generation,request=++detailRead;let fields=form('撤回这条知识');fields.append(element('p','正在读取撤回影响范围。'));const currentDialog=()=>serial===generation&&request===detailRead&&dialog().open&&dialog().contains(fields);let session;try{session=await prepareWithdrawal(call,id);}catch(e){if(currentDialog())fields.replaceChildren(element('p',errorText(e.message)));return;}if(!currentDialog())return;const p=session.plan;if(p.already_retracted){message('该知识已撤回，来源与历史仍保留。');return;}let reason,confirm;fields=form('撤回这条知识','确认撤回',async()=>{if(!confirm.checked)throw Error('请确认已核对影响范围');if(!reason.value.trim())throw Error('请填写撤回原因');reason.disabled=true;const result=await session.submit(reason.value);if(!currentDialog())return;await refreshEditedWindow(fields,request,renderL2,result.current_state_is_retracted?'知识已撤回，停止 L2/L3 正常检索，来源与历史保留。':'已取得原操作回执，但当前状态已改变，请重新核对详情。');});fields.append(element('p',`L2 当前第 ${p.assertion_revision} 版 · L3 接受版 ${p.accepted_revision??'无'}。撤回覆盖这条知识身份的全部版本。`));const jobs=Object.values(p.impact.active_jobs).reduce((a,b)=>a+b,0);fields.append(element('p',`当前可见影响：${p.impact.known_evidence_refs} 份来源引用，${p.impact.related_entities} 个关联实体，${p.impact.stored_vectors} 条存储向量，${jobs} 个直接后台任务。`));fields.append(element('p','停止正常检索并使相关任务失效；已发出的模型请求无法取消。来源、历史、实体、Agent 文件、外部笔记和备份不会因此删除。','muted'));reason=field(fields,'撤回原因（请勿填写凭据）',element('textarea'));reason.required=true;confirm=field(fields,'我已核对影响范围，确认撤回该知识',input('','checkbox'));confirm.required=true;fields.append(element('p','提交结果不明确时，可用同一原因再次提交；修改原因需要关闭并重新预览。','muted'));}
 async function feedback(id){return reviewEditor(id,false);}
 async function assess(id){return reviewEditor(id,true);}
 async function reviewEditor(id,assessment){
  const serial=generation,request=++detailRead;
  let fields=form(assessment?'评估处理置信度':'反馈处理结果');fields.append(element('p','正在读取知识与版本。'));
  const currentDialog=()=>serial===generation&&request===detailRead&&dialog().open&&dialog().contains(fields);
  let data;try{data=await call('knowledge_detail',{assertion_id:id});}
  catch{if(currentDialog())fields.replaceChildren(element('p','知识读取失败，请重新打开。'));return;}
  if(!currentDialog())return;
  const record=data?.record,review=data?.review;
  const validReview=r=>r?.assertion_id===id&&r.assertion_revision===record?.revision&&Number.isInteger(r.review_revision)&&r.review_revision>=0&&Object.hasOwn(reviewNames,r.status)&&(r.confidence===null||(typeof r.confidence==='number'&&Number.isFinite(r.confidence)&&r.confidence>=0&&r.confidence<=1));
  if(record?.assertion_id!==id||!Number.isInteger(record.revision)||record.revision<1||record.revision!==record.current_revision||!validReview(review)||typeof data.protected_content!=='boolean'||typeof record.body?.text!=='string'||!Array.isArray(data.evidence)){
   fields.replaceChildren(element('p','返回的知识身份、版本或审核状态不匹配，请重新打开核对。'));return;
  }
  if(assessment&&(data.protected_content||record.content_suppressed)){
   fields.replaceChildren(element('p','知识内容已隐藏，请先核对来源，不能直接评估。'));return;
  }
  let kind,reason,confidence,status;const choices=[],op=crypto.randomUUID();
  fields=form(assessment?'评估处理置信度':'反馈处理结果',assessment?'保存评估':'提交反馈',async()=>{
   if(!currentDialog())return;
   if(!reason.value.trim())throw Error('请填写依据');
   let args={assertion_id:id,assertion_revision:record.revision,reason:reason.value,operation_id:op};
   if(assessment){
    const evidence=choices.filter(e=>e.input.checked&&!e.input.disabled).map(e=>({source_id:e.ref.source_id,source_revision:e.ref.source_revision}));
    if(!evidence.length)throw Error('请选择已检查的当前来源证据');
    const score=Number(confidence.value);if(confidence.value.trim()===''||!Number.isFinite(score)||score<0||score>1)throw Error('请填写 0–1 的置信度');
    args={...args,expected_review_revision:review.review_revision,status:status.value,confidence:score,evidence};
   }else args.kind=kind.value;
   const saved=await call(assessment?'knowledge_assess':'knowledge_feedback',args);
   if(!currentDialog())return;
   const receipt=assessment?saved:saved?.review;
   if(!validReview(receipt)||receipt.review_revision<review.review_revision||(assessment&&receipt.review_revision<=review.review_revision)||(!assessment&&(typeof saved.feedback_id!=='string'||!saved.feedback_id)))throw Error('CLIENT_RESPONSE_INVALID');
   await refreshEditedWindow(fields,request,renderL2,assessment?'评估已保存；自动晋升仍受策略与证据校验约束，请在列表核对 L3 接受版。':'反馈已保存。负面反馈会进入复核，有帮助的反馈不会提高置信度。');
  });
  fields.append(element('p',data.protected_content||record.content_suppressed?'知识内容已隐藏。':record.body.text));
  if(assessment){
   fields.append(element('p','依据已检查的当前证据评估；符合自动晋升策略时可能更新 L3。','muted'));
   status=field(fields,'处理状态',select({needs_review:'待复核',verified:'已核实',rejected:'已否决'},review.status==='unassessed'?'needs_review':review.status));
   confidence=field(fields,'置信度（0–1）',input(review.confidence??'','number'));Object.assign(confidence,{min:'0',max:'1',step:'0.01',required:true});
   for(const ref of data.evidence){
    const check=input('','checkbox');check.checked=false;
    check.disabled=typeof ref.source_id!=='string'||!ref.source_id||!Number.isInteger(ref.source_revision)||ref.source_revision<1||ref.current_revision!==ref.source_revision;
    field(fields,`${ref.system} · 第 ${ref.source_revision} 版${check.disabled?'（来源不可用于当前评估）':''}`,check);
    fields.append(element('pre',ref.preview));choices.push({input:check,ref});
   }
  }else kind=field(fields,'反馈类型',select({uncertain:'需要查实',wrong:'内容有误',helpful:'有帮助'},'uncertain'));
  reason=field(fields,assessment?'评估依据':'反馈依据',element('textarea'));reason.required=true;
 }
 async function promote(id){
  const serial=generation,request=++detailRead;
  let fields=form('L2 → L3 晋升检查');fields.append(element('p','正在读取知识与晋升条件。'));
  const currentDialog=()=>serial===generation&&request===detailRead&&dialog().open&&dialog().contains(fields);
  let data,report;
  try{
   data=await call('knowledge_detail',{assertion_id:id});if(!currentDialog())return;
   const r=data?.record,c=data?.acceptance;
   if(r?.assertion_id!==id||!Number.isInteger(r.revision)||r.revision<1||r.revision!==r.current_revision||typeof data.protected_content!=='boolean'||typeof data.held!=='boolean'||typeof r.body?.text!=='string'||(c!=null&&(!Number.isInteger(c.revision)||c.revision<1)))throw Error('CLIENT_RESPONSE_INVALID');
   if(data.protected_content||data.held||r.content_suppressed){fields.replaceChildren(element('p','当前知识处于保护或审核隔离状态，不能直接晋升。'));return;}
   report=await call('promotion_check',{assertion_id:id,assertion_revision:r.revision});
  }catch(e){if(currentDialog())fields.replaceChildren(element('p',errorText(e.message)));return;}
  if(!currentDialog())return;
  const validReport=r=>r?.assertion_id===id&&Number.isInteger(r.assertion_revision)&&r.assertion_revision>=1&&r.current_revision===data.record.revision&&typeof r.ready==='boolean'&&typeof r.enabled==='boolean'&&Array.isArray(r.reasons)&&r.reasons.every(x=>typeof x==='string')&&Number.isInteger(r.independent_sources)&&r.independent_sources>=0;
  if(!validReport(report)||report.assertion_revision!==data.record.revision){fields.replaceChildren(element('p','晋升报告的身份或版本不匹配，请重新检查。'));return;}
  if(!report.ready||!report.enabled){fields.replaceChildren(element('p','当前不能晋升，保留现有审核规则与阈值。'));for(const reason of report.reasons)fields.append(element('p',promotionReasonText(reason)));renderPromotionEvidence({parent:fields,report,element,id,revision:data.record.revision,currentRevision:data.record.current_revision,reviewRevision:data.review.selected_review_revision??data.review.review_revision,references:data.evidence,showConditions:false});return;}
  const op=crypto.randomUUID();
  fields=form('L2 → L3 晋升检查','确认晋升到 L3',async()=>{
   if(!currentDialog())return;
   const result=await call('knowledge_promote',{assertion_id:id,expected_assertion_revision:data.record.revision,expected_acceptance_revision:data.acceptance?.revision||0,operation_id:op});
   if(!currentDialog())return;
   if(!validReport(result?.report)||!['accepted','unchanged','blocked','disabled','manual_hold','disputed'].includes(result.action))throw Error('CLIENT_RESPONSE_INVALID');
   if(result.action==='unchanged'&&(!result.report.ready||result.report.assertion_revision!==data.record.revision))throw Error('CLIENT_RESPONSE_INVALID');
   if(result.action==='accepted'&&(!result.report.ready||result.report.assertion_revision!==data.record.revision||result.acceptance?.assertion_id!==id||result.acceptance?.accepted_revision!==data.record.revision||result.acceptance?.status!=='accepted'||!Number.isInteger(result.acceptance?.acceptance_revision)||result.acceptance.acceptance_revision<1))throw Error('CLIENT_RESPONSE_INVALID');
   const label={accepted:'已晋升到 L3。',unchanged:'当前版本已经是 L3 接受版。',blocked:'条件已变化，当前未晋升，请重新检查。',disabled:'自动晋升策略已关闭，未晋升。',manual_hold:'知识已被人工暂停，未晋升。',disputed:'原 L3 接受版已进入争议状态，请核对证据。'}[result.action];
   await refreshEditedWindow(fields,request,renderL2,label);
  });
  fields.append(element('p',data.record.body.text),element('p',`当前满足策略，独立来源 ${report.independent_sources} 个。提交时将重新检查全部条件，并复用同一知识身份。`));
  renderPromotionEvidence({parent:fields,report,element,id,revision:data.record.revision,currentRevision:data.record.current_revision,reviewRevision:data.review.selected_review_revision??data.review.review_revision,references:data.evidence,showConditions:false});
 }
 async function editKnowledge(id,layer='L2',selectedRevision){
  const serial=generation,request=++detailRead;
  let fields=form(layer==='L3'?'修改长期知识（L3）':'修正候选知识（L2）');fields.append(element('p','正在读取知识与版本。'));
  const currentDialog=()=>serial===generation&&request===detailRead&&dialog().open&&dialog().contains(fields);
  let data;
  try{data=await call('knowledge_detail',{assertion_id:id,...(selectedRevision!==undefined?{assertion_revision:selectedRevision}:{})});}
  catch{if(currentDialog())fields.replaceChildren(element('p','知识读取失败，请重新打开；未获得当前结果。'));return;}
  if(!currentDialog())return;
  const record=data?.record,acceptance=data?.acceptance;
  if(!['L2','L3'].includes(layer)||record?.assertion_id!==id||!Number.isInteger(record.revision)||record.revision<1||!Number.isInteger(record.current_revision)||record.current_revision<record.revision||record.revision!==(selectedRevision??record.current_revision)||typeof data.protected_content!=='boolean'||typeof data.held!=='boolean'||data.review?.assertion_revision!==record.revision||
    (acceptance!=null&&(!Number.isInteger(acceptance.revision)||acceptance.revision<1||!Number.isInteger(acceptance.accepted_revision)||acceptance.accepted_revision<1||acceptance.accepted_revision>record.current_revision||!['accepted','disputed','retracted'].includes(acceptance.status)))){
   fields.replaceChildren(element('p','返回的知识身份、版本或审核状态不匹配，请重新打开核对。'));return;
  }
  const blocked=record.content_suppressed?'来源已停止使用，不能将隐藏内容保存为新版本。':data.protected_content?'该知识受凭据内容保护，不能将已隐藏的显示文本保存为新版本。':data.held?'该知识仍待迁移审核，保存会被拒绝。':record.revision!==record.current_revision?'当前查看历史版，请核对 L2 新候选版后再修改。':layer==='L3'&&(!acceptance||acceptance.status!=='accepted'||acceptance.accepted_revision!==record.revision)?'当前 L3 接受版与知识版本不一致，请重新核对后修改。':null;
  if(blocked){fields.replaceChildren(element('p',blocked,'error'));return;}
  const original=record.body;
  if(!original||typeof original.text!=='string'||!Object.hasOwn(kinds,original.kind)||original.kind==='all'){
   fields.replaceChildren(element('p','知识正文格式不完整，请重新读取核对。'));return;
  }
  let choices=graph;
  if(!choices){try{choices=await call('knowledge_graph',{include_candidates:true});}catch{if(currentDialog())fields.replaceChildren(element('p','实体列表读取失败，请重新打开核对。'));return;}}
  if(!currentDialog())return;
  if(!Array.isArray(choices?.nodes)||choices.nodes.length>10000||choices.nodes.some(n=>!n||typeof n.id!=='string'||!n.id||typeof n.name!=='string'||typeof n.type!=='string'||(n.current_canonical_id!==undefined&&(typeof n.current_canonical_id!=='string'||!n.current_canonical_id)))||new Set(choices.nodes.map(n=>n.id)).size!==choices.nodes.length){fields.replaceChildren(element('p','返回的实体列表格式不匹配，请重新读取核对。'));return;}
  const nodeIds=new Set(choices.nodes.map(n=>n.id)),aliasOwners=new Map();let aliasCount=0,invalidAliases=false;
  for(const node of choices.nodes){
   if(node.alias_entity_ids===undefined)continue;
   if(!Array.isArray(node.alias_entity_ids)||node.alias_entity_ids.length>10000){invalidAliases=true;break;}
   for(const alias of node.alias_entity_ids){if(typeof alias!=='string'||!alias||nodeIds.has(alias)||aliasOwners.has(alias)||++aliasCount>10000){invalidAliases=true;break;}aliasOwners.set(alias,node);}
   if(invalidAliases)break;
  }
  if(invalidAliases){fields.replaceChildren(element('p','返回的原 ID 对应关系不完整或有歧义，请刷新后核对。'));return;}
  const endpointFields=['subject_id','object_entity_id'].filter(field=>Object.hasOwn(original,field)),retained={};
  const interpretation=data.identity_interpretation;
  if(interpretation!=null){
   if(interpretation.assertion_id!==id||interpretation.assertion_revision!==record.revision||!interpretation.endpoints||typeof interpretation.endpoints!=='object'||Array.isArray(interpretation.endpoints)||Object.keys(interpretation.endpoints).some(field=>!endpointFields.includes(field))||endpointFields.some(field=>{
    const value=interpretation.endpoints[field];return !value||typeof value.pinned!=='boolean'||value.stored_entity_id!==original[field]||typeof value.interpreted_entity_id!=='string'||!value.interpreted_entity_id;
   })){fields.replaceChildren(element('p','保留含义与当前正文或版本不匹配，请重新读取核对。'));return;}
   for(const field of endpointFields)if(interpretation.endpoints[field].pinned)retained[field]=interpretation.endpoints[field];
  }
  const byId=new Map(choices.nodes.map(node=>[node.id,node]));
  const currentId=id=>aliasOwners.get(id)?.id||byId.get(id)?.current_canonical_id||id;
  const currentName=id=>byId.get(currentId(id))?.name||currentId(id);
  const originalEndpoints=[...new Set(endpointFields.map(field=>original[field]))];
  if(endpointFields.some(field=>!nodeIds.has(original[field])&&!aliasOwners.has(original[field])&&!retained[field])){fields.replaceChildren(element('p','当前实体列表不包含这条关系的端点，请刷新图谱后核对。'));return;}
  const redirectedEndpoints=originalEndpoints.filter(value=>currentId(value)!==value);
  graph=choices;
  let text,reason,evidence,kind,structured,subject,predicate,target,property,objectKind,propertyType,canonicalConsent;const op=crypto.randomUUID();
  fields=form(layer==='L3'?'修改长期知识（L3）':'修正候选知识（L2）','保存新版本',async()=>{
   if(!currentDialog())return;
   const body={...original,text:text.value,kind:kind.value};
   if(structured.checked){
    body.subject_id=subject.value;body.predicate=predicate.value;
    if(objectKind.value==='property'){
     const type=propertyType.value;if(!['string','number','boolean','json'].includes(type))throw Error('PROPERTY_TYPE_INVALID');
     let value=property.value;try{if(type!=='string')value=JSON.parse(property.value,(_key,value)=>{if(typeof value==='number'&&!Number.isFinite(value))throw Error('PROPERTY_VALUE_INVALID');return value;});}catch{throw Error('PROPERTY_VALUE_INVALID');}
     if((type==='number'&&(typeof value!=='number'||!Number.isFinite(value)))||(type==='boolean'&&typeof value!=='boolean'))throw Error('PROPERTY_VALUE_INVALID');
     body.object_value={type,value};delete body.object_entity_id;
    }else if(objectKind.value==='entity'){
     if(!target.value)throw Error('ENTITY_SELECTION_REQUIRED');body.object_entity_id=target.value;delete body.object_value;
    }else throw Error('OBJECT_SHAPE_INVALID');
   }
   else for(const key of ['subject_id','predicate','object_entity_id','object_value'])delete body[key];
   const changedIdentity=key=>!(retained[key]&&body[key]===original[key])&&currentId(body[key])!==body[key];
   if(['subject_id','object_entity_id'].some(key=>Object.hasOwn(body,key)&&changedIdentity(key))&&!canonicalConsent?.checked)throw Error('CANONICAL_ID_REVIEW_REQUIRED');
   const expected_entity_ids=Object.fromEntries(['subject_id','object_entity_id'].filter(key=>Object.hasOwn(body,key)).map(key=>[key,retained[key]&&body[key]===original[key]?retained[key].interpreted_entity_id:currentId(body[key])]));
   const saved=await call('knowledge_edit',{assertion_id:id,body,expected_entity_ids,evidence_text:evidence.value,expected_assertion_revision:record.current_revision,expected_acceptance_revision:acceptance?.revision||0,layer,reason:reason.value,operation_id:op});
   if(!currentDialog())return;
   if(saved?.assertion_id!==id||saved.layer!==layer||!Number.isInteger(saved.revision)||saved.revision!==record.current_revision+1)throw Error('CLIENT_RESPONSE_INVALID');
   await refreshEditedWindow(fields,request,active?loadGraph:renderL2,'已保存新版本，原文、依据和历史均保留。');
  });
  renderEndpointDependencies({parent:fields,value:data.endpoint_dependencies,id,revision:record.revision,protectedContent:data.protected_content,element});
  fields.append(element('p',layer==='L3'?'直接修改同一条已接受知识，并保留版本历史。':'此操作生成 L2 新候选版；已有 L3 接受版不会被覆盖。','muted'));
  for(const [field,value]of Object.entries(retained))fields.append(element('p',`${field==='subject_id'?'主体':'目标'}保留含义：${byId.get(value.interpreted_entity_id)?.name||value.interpreted_entity_id}。只改文字或保持原选项时沿用该含义；选择其他对象才更新该端点。`));
  if(redirectedEndpoints.length||choices.nodes.some(node=>node.current_canonical_id&&node.current_canonical_id!==node.id)){
   fields.append(element('p','未固定或主动更换的端点使用当前对象；保持固定端点时不重新解析其含义。'));
   for(const id of redirectedEndpoints)fields.append(element('p',`原 ID ${id} → 规范对象 ${currentName(id)}（${currentId(id)}）`));
   canonicalConsent=field(fields,'我已核对原端点与规范对象，确认保存新版本',input('','checkbox'));
  }
  text=field(fields,'知识内容',element('textarea'));text.value=original.text;text.required=true;
  kind=field(fields,'知识类型',select(Object.fromEntries(Object.entries(kinds).filter(([key])=>key!=='all')),original.kind));
  structured=field(fields,'包含结构化对象与关系',input('','checkbox'));structured.checked=Boolean(original.subject_id);
  const options={'':'请选择既有实体',...Object.fromEntries(choices.nodes.map(n=>[n.id,`${n.name} · ${n.type}${n.current_canonical_id&&n.current_canonical_id!==n.id?'（新引用使用 '+currentName(n.id)+'）':''}`])),...Object.fromEntries(redirectedEndpoints.map(id=>[id,`原 ID ${id} → ${currentName(id)}`]))};
  const endpointOptions=key=>retained[key]?{...options,[original[key]]:`保留含义：${byId.get(retained[key].interpreted_entity_id)?.name||retained[key].interpreted_entity_id}`} : options;
  subject=field(fields,'主体对象',select(endpointOptions('subject_id'),original.subject_id||''));predicate=field(fields,'关系类型',input(original.predicate||''));
  objectKind=field(fields,'对象形式',select({entity:'关联既有实体',property:'属性值'},original.object_value?'property':'entity'));
  target=field(fields,'目标对象',select(endpointOptions('object_entity_id'),original.object_entity_id||''));
  propertyType=field(fields,'属性类型',select({string:'文本',number:'数字',boolean:'布尔值',json:'JSON'},original.object_value?.type||'string'));
  property=field(fields,'属性值',element('textarea'));property.value=original.object_value?(typeof original.object_value.value==='string'?original.object_value.value:JSON.stringify(original.object_value.value)):'';
  const syncObjectControls=()=>{
   const enabled=structured.checked,entity=enabled&&objectKind.value==='entity',value=enabled&&objectKind.value==='property';
   for(const control of [subject,predicate,objectKind]){control.disabled=!enabled;control.closest('label').hidden=!enabled;}
   subject.required=enabled;predicate.required=enabled;target.required=entity;
   for(const [control,shown] of [[target,entity],[propertyType,value],[property,value]]){control.disabled=!shown;control.closest('label').hidden=!shown;}
   property.placeholder={string:'输入文本',number:'例如 42 或 3.14',boolean:'true 或 false',json:'输入有效 JSON'}[propertyType.value]||'';
  };
  objectKind.addEventListener('change',syncObjectControls);propertyType.addEventListener('change',syncObjectControls);structured.addEventListener('change',syncObjectControls);syncObjectControls();
  evidence=field(fields,'修订依据原文（完整留档）',element('textarea'));evidence.required=true;reason=field(fields,'修改原因',input());reason.required=true;
 }

 async function entityEditor(id){
  const serial=generation,request=++detailRead;
  let fields=form('编辑实体与标签');fields.append(element('p','正在读取实体与标签。'));
  const currentDialog=()=>serial===generation&&request===detailRead&&dialog().open&&dialog().contains(fields);
  const validEntity=value=>value?.entity_id===id&&Number.isInteger(value.revision)&&value.revision>0&&value.revision===value.current_revision&&typeof value.name==='string'&&typeof value.description==='string'&&typeof value.type_key==='string';
  const validTags=value=>value?.entity_id===id&&Number.isInteger(value.revision)&&value.revision>=0&&Array.isArray(value.tags)&&value.tags.length<=32&&value.tags.every(tag=>typeof tag==='string');
  let current,tags;
  try{
   current=await call('entity_get',{entity_id:id});if(!currentDialog())return;
   tags=await call('graph_tags_get',{entity_id:id});if(!currentDialog())return;
  }catch{if(currentDialog())fields.replaceChildren(element('p','实体或标签读取失败，请重新打开；未获得当前结果。'));return;}
  if(!validEntity(current)||!validTags(tags)){fields.replaceChildren(element('p','返回的实体或标签身份、版本不匹配，请重新打开核对。'));return;}
  let name,description,type,label,reason;const op=crypto.randomUUID();
  fields=form('编辑实体与标签','保存',async()=>{
   if(!currentDialog())return;
   const saved=await call('graph_entity_edit',{entity_id:id,name:name.value,description:description.value,type_key:type.value,tags:label.value.split(/[,，\n]/).map(t=>t.trim()).filter(Boolean),expected_revision:current.current_revision,expected_tags_revision:tags.revision,reason:reason.value,operation_id:op});
   if(!currentDialog())return;
   if(!validEntity(saved?.entity)||!validTags(saved?.tags)||saved.entity.current_revision<current.current_revision||saved.tags.revision<tags.revision)throw Error('CLIENT_RESPONSE_INVALID');
   await refreshEditedWindow(fields,request,loadGraph,'实体及标签已保存，身份和既有关系保持不变。');
  });
  name=field(fields,'名称',input(current.name));name.required=true;type=field(fields,'实体类型',input(current.type_key));type.required=true;
  description=field(fields,'说明',element('textarea'));description.value=current.description;
  fields.append(element('p','实体类型自动作为分组依据；额外标签在下方维护，不改变实体身份。','muted'));
  label=field(fields,'额外标签（逗号或换行分隔，可同时属于多个区域）',element('textarea'));label.value=tags.tags.join(', ');
  reason=field(fields,'修改依据',input());reason.required=true;
  fields.append(button('名称别名',()=>{if(currentDialog())return nameAliasEditor(id);}));
  fields.append(button('自动修改锁',()=>{if(currentDialog())return lockEditor('entity',id);}));
  fields.append(button('自动调整提案任务',()=>{if(currentDialog())return adjustmentTasks('entity',id);}));
  fields.append(button('合并此实体',()=>{if(currentDialog())return mergeUI.open(id);}));
 fields.append(button('拆分此实体的知识',()=>{if(currentDialog())return splitUI.open(id);}));
 fields.append(button('解除此实体的别名',()=>{if(currentDialog())return aliasSplitUI.open(id);}));
 }

 async function nameAliasEditor(id){
  const serial=generation,request=++detailRead;
  let fields=form('名称别名');fields.append(element('p','正在读取名称别名及其独立版本。'));
  const current=()=>serial===generation&&request===detailRead&&dialog().open&&dialog().contains(fields);
  let session;
  try{session=await prepareEntityNameAliases(call,id,{active:current});}
  catch{if(current())fields.replaceChildren(element('p','名称别名读取失败，未取得可编辑版本；请重新打开核对。'));return;}
  if(!current())return;
  let names,reason,confirm;
  fields=form('名称别名','保存名称别名',async()=>{
   if(!current())return;
   const values=names.value.split(/\r?\n/).map(n=>n.trim()).filter(Boolean);
   // The session freezes the first actual payload; uncertain retries cannot change it.
   const result=await session.submit({aliases:values,reason:reason.value,confirmClear:confirm.checked});
   if(!current())return;
   const summary=result.current_state==='same'?'名称别名已保存，当前版本已核对。':result.current_state==='changed'?'原操作已完成，但名称别名已有后续修改，请重新打开核对。':'名称别名已保存，但当前状态读取失败，请重新打开核对。';
   message(summary,result.current_state!=='same');
  });
  fields.append(element('p',`名称别名独立第 ${session.snapshot.revision} 版。仅用于检索提示，同名不证明身份，不会合并实体或改变关系、标签及知识采信。`,'muted'));
  names=field(fields,'名称别名（每行一个，最多 128 个）',element('textarea'));names.value=session.snapshot.aliases.map(a=>a.display_alias).join('\n');
  reason=field(fields,'修改原因',input());reason.required=true;
  confirm=field(fields,'确认清空全部现有名称别名',input('','checkbox'));
  fields.append(element('p','清空已有列表时必须勾选确认。结果未知时请保持内容和原因不变再次提交；关闭窗口后应先重新读取核对。','muted'));
 }

 async function adjustmentTasks(targetKind,targetId){
  const serial=generation,request=++detailRead,body=form('自动调整提案任务');
  await renderAdjustmentTasks({body,call,element,button,scopeId,targetKind,targetId,active:()=>serial===generation&&request===detailRead&&dialog().open&&dialog().contains(body)});
 }

 async function lockEditor(targetKind,targetId){
  const serial=generation,request=++detailRead;let fields=form('自动修改锁');fields.append(element('p','正在读取当前锁；读取失败不能视为未锁定。'));
  const current=()=>serial===generation&&request===detailRead&&dialog().open&&dialog().contains(fields);
  let session;try{session=await prepareKnowledgeLock(call,{scopeId,targetKind,targetId},{active:current});}
  catch{if(current())fields.replaceChildren(element('p','当前锁读取失败，未取得可编辑版本，请重新打开核对。'));return;}
  if(!current())return;let locked,reason,confirm;
  fields=form('自动修改锁','保存自动修改锁',async()=>{
   if(!current())return;
   const result=await session.submit({locked:locked.checked,reason:reason.value,confirmRelease:confirm.checked});
   if(!current())return;
   message(result.current_state==='same'?`自动修改锁已保存，当前${result.locked?'已锁定':'已解除'}。`:result.current_state==='changed'?'原操作已完成，但锁已有后续修改，请重新打开核对。':'锁修改已保存，但当前状态读取失败，请重新打开核对。',result.current_state!=='same');
  });
  fields.append(element('p',`${targetKind==='entity'?'实体':'知识'}的锁第 ${session.snapshot.revision} 版，当前${session.snapshot.locked?'已锁定':'未锁定'}。锁随对象身份保留，不随内容修订消失。`));
  fields.append(element('p','当前锁约束自动调整中的说明润色、标签和名称别名追加。查实、置信度评估、索引与晋升仍按各自策略处理；手动编辑和访问权限保持原规则，已发出的模型请求无法取消。保存或解除需要已有管理员权限。','muted'));
  if(session.snapshot.reason)fields.append(element('p','当前锁依据：'+session.snapshot.reason));
  locked=field(fields,'禁止自动修改此对象',input('','checkbox'));locked.checked=session.snapshot.locked;locked.setAttribute('aria-label','禁止自动修改此对象');
  reason=field(fields,'锁修改原因',input());reason.required=true;reason.setAttribute('aria-label','锁修改原因');
  confirm=field(fields,'确认解除自动修改锁',input('','checkbox'));confirm.setAttribute('aria-label','确认解除自动修改锁');
  fields.append(element('p','解除已有锁须勾选确认。结果未知时保持首次状态和原因不变重试；关闭后先重新读取，不依据历史回执判断当前状态。','muted'));
 }

 async function renderL2(){const serial=++generation;active=false;view.replaceChildren();const intro=box('短期知识与处理过程','查看断言、来源和索引，进行反馈、置信度评估及晋升。L2 修订与 L3 接受版分别保留。');intro.append(button('待审来源与证据复核',evidenceReviews),button('自动调整提案任务',()=>adjustmentTasks()),button('知识检索',()=>knowledgeSearch('L2')),button('查实任务与报告',()=>verificationTasks()),button('历史复核与采信恢复',()=>historicalReviews()),button('提取保留提案',extractionReviews),button('实体合并',()=>mergeUI.open()),button('拆分知识归属',()=>splitUI.open()),button('拆分与撤销记录',()=>splitUI.history()),button('解除实体别名',()=>aliasSplitUI.open()),button('别名拆分记录',()=>aliasSplitUI.history()),button('迁移身份审核',()=>navigate('migration-review')),button('合并与撤销记录',()=>mergeUI.history()));const vectorPanel=element('section',undefined,'panel section-gap');view.append(vectorPanel);renderVectorIndexStatus({parent:vectorPanel,call,scopeId,element,button,active:()=>serial===generation&&!active});const filters=element('form',undefined,'toolbar');const q=input(state.query);q.placeholder='按知识内容查找';q.setAttribute('aria-label','搜索 L2 知识');const kind=select(kinds,state.kind),status=select({all:'所有处理状态',...reviewNames},state.status),confidence=input(state.confidence,'number');kind.setAttribute('aria-label','知识类型筛选');status.setAttribute('aria-label','处理状态筛选');confidence.setAttribute('aria-label','最低置信度');confidence.placeholder='最低置信度';confidence.min=0;confidence.max=1;confidence.step=.01;const search=element('button','筛选','primary');search.type='submit';filters.append(q,kind,status,confidence,search);view.append(filters);filters.addEventListener('submit',e=>{e.preventDefault();Object.assign(state,{query:q.value,kind:kind.value,status:status.value,confidence:confidence.value,after:'',pages:[]});renderL2().catch(e=>message(errorText(e.message),true));});const data=await call('knowledge_list',{query:state.query,kind:state.kind,status:state.status,min_confidence:state.confidence===''?null:Number(state.confidence),after:state.after,limit:25});if(serial!==generation||active)return;intro.append(element('p',`当前筛选 ${data.total} 条知识。`,'panel-body'));const table=element('table',undefined,'data-table');const head=element('thead'),tr=element('tr');for(const label of ['知识与证据','所在层','处理状态','操作'])tr.append(element('th',label));head.append(tr);table.append(head);const body=element('tbody');for(const item of data.items){const row=element('tr'),knowledge=element('td'),layer=element('td'),review=element('td'),actions=element('td');knowledge.append(element('div',item.body.text.slice(0,260)+(item.body.text.length>260?'…':''),'memory-title'),element('p',`${kinds[item.body.kind]} · 第 ${item.revision} 版 · ${item.evidence_count} 份证据`,'muted'));if(item.held)knowledge.append(element('span','迁移待审核','pill amber'));layer.append(element('span','L2','pill'));if(item.acceptance_status==='retracted')layer.append(element('span','已撤回 · 仅审计','pill amber'));if(item.acceptance_status==='accepted')layer.append(element('span',`L3 采信记录 · 第 ${item.accepted_revision} 版`,'pill'));renderEndpointDependencies({parent:review,value:item.endpoint_dependencies,id:item.assertion_id,revision:item.revision,protectedContent:item.protected_content,element,compact:true});review.append(element('div',`已记录评估：${reviewNames[item.review.status]}`),element('p',`已记录置信度：${item.review.confidence??'未评估'} · ${item.indexed?'当前索引已生成':'索引待生成'}`,'muted'));const buttons=element('div',undefined,'actions');buttons.append(button('详情与证据',()=>details(item.assertion_id)),button('反馈',()=>feedback(item.assertion_id)),button('置信度',()=>assess(item.assertion_id)),button('修正候选',()=>editKnowledge(item.assertion_id)));if(item.acceptance_status!=='retracted'&&!item.held)buttons.append(button('晋升检查',()=>promote(item.assertion_id)),button('撤回知识',()=>withdrawKnowledge(item.assertion_id)));if(item.acceptance_status==='accepted')buttons.append(button('查看 L3',()=>details(item.assertion_id,item.accepted_revision)));actions.append(buttons);row.append(knowledge,layer,review,actions);body.append(row);}table.append(body);const wrap=element('div',undefined,'panel table-wrap');wrap.append(table);view.append(wrap);if(!data.items.length)view.append(element('p','没有符合条件的知识。'));const pager=element('div',undefined,'toolbar');const previous=button('上一页',async()=>{state.after=state.pages.pop()||'';await renderL2();});previous.disabled=!state.pages.length;const next=button('下一页',async()=>{state.pages.push(state.after);state.after=data.next_after;await renderL2();});next.disabled=!data.next_after;pager.append(previous,element('span',`第 ${state.pages.length+1} 页`),next);view.append(pager);return true;}
 async function saveLayout(){if(!workspace||blockedSave)return;const next=encodeLayout(workspace);if(JSON.stringify(next)===lastLayoutSignature&&!pendingLayout)return;pendingLayout=next;clearTimeout(layoutTimer);layoutTimer=setTimeout(flushLayout,500);}
 async function flushLayout(){if(saving||!pendingLayout||blockedSave)return;saving=true;const document=pendingLayout;pendingLayout=null;const op=crypto.randomUUID();try{const saved=await call('graph_view_set',{document,expected_revision:layoutRevision,operation_id:op});layoutRevision=saved.revision;lastLayoutSignature=JSON.stringify(document);workspace.layoutStorageMessage='分组显示、位置、大小和节点布局已保存到平台。';}catch(e){blockedSave=true;workspace.layoutStorageMessage=errorText(e.message)+' 布局仍保留在本页，请重新加载后核对。';}finally{saving=false;const status=documentNode('#layout-save-status');if(status)status.textContent=workspace.layoutStorageMessage;if(pendingLayout&&!blockedSave)flushLayout();}}
 const documentNode=selector=>document.querySelector(selector);
 async function loadGraph(){const serial=++generation;active=true;const loaded=await call('knowledge_graph',{include_candidates:state.includeCandidates});if(serial!==generation||!active)return;graph=loaded;if(!workspace){const saved=await call('graph_view_get');if(serial!==generation||!active)return;workspace=new GraphWorkspace();workspace.storageTarget='platform';layoutRevision=saved.revision;lastLayoutSignature=saved.value?JSON.stringify(saved.value):'';if(saved.value){const layout=decodeLayout(JSON.stringify(saved.value),{nodeIds:new Set(graph.nodes.map(n=>n.id)),tags:new Set(graph.nodes.flatMap(n=>n.tags)),preserveUnknown:true});workspace.layout=layout.layout;workspace.positions=new Map(layout.positions.map(p=>[p.id,{x:p.x,y:p.y}]));workspace.viewport=layout.viewport;workspace.retainedLayoutRegions=new Map(layout.regions.map(r=>[r.tag,r]));reconcileLayoutRegions(workspace,new Set(graph.nodes.flatMap(n=>n.tags)));}workspace.saveLayout=saveLayout;workspace.layoutStorageMessage=saved.value?'已恢复平台保存的布局。':'拖动节点或标签区域后自动保存。';}drawGraph();return true;}
 function drawGraph(){reconcileLayoutRegions(workspace,new Set(graph.nodes.flatMap(n=>n.tags)));active=true;view.replaceChildren();const options=element('div',undefined,'toolbar');const check=input('','checkbox');check.checked=state.includeCandidates;const label=element('label','显示 L2 候选关系');label.prepend(check);options.append(label,button('知识检索',()=>knowledgeSearch('L3')),button('查看实体列表',()=>navigate('entities')),button('实体合并',()=>mergeUI.open()),button('拆分知识归属',()=>splitUI.open()),button('拆分与撤销记录',()=>splitUI.history()),button('解除实体别名',()=>aliasSplitUI.open()),button('别名拆分记录',()=>aliasSplitUI.history()),button('迁移身份审核',()=>navigate('migration-review')),button('合并与撤销记录',()=>mergeUI.history()),button('刷新线上数据',loadGraph),button('整体关系总览',async()=>{overview=!overview;drawGraph();}));const pluginGeneration=generation;check.addEventListener('change',()=>{state.includeCandidates=check.checked;state.offset=0;loadGraph().catch(e=>message(errorText(e.message),true));});view.append(options);pluginActions.mount(options,()=>active&&generation===pluginGeneration&&view.contains(options));view.append(element('p',`实体 ${graph.nodes.length} 个 · 已接受关系 ${graph.accepted_relationships} 条 · 当前投影关系 ${graph.edges.length} 条。候选关系仍属于 L2，展示不会晋升。${graph.truncated?'结果超出范围上限，当前不是完整图谱。':''}`,'muted'));const adapter={state:{entities:graph.nodes},graphEntities:()=>graph.nodes,graph:()=>graph.edges,pluginHost:{contributions:()=>[]}};const heading=(title,description,actions)=>`<p class="muted">${esc(description)}</p>${actions}`;const htmlButton=(action,id,label,primary=false,extra='')=>`<button data-action="${esc(action)}" data-id="${esc(id)}" class="${primary?'primary':''}" ${extra}>${esc(label)}</button>`;const badge=text=>`<span class="pill">${esc(text)}</span>`;const stage=element('div');stage.innerHTML=graphView(adapter,null,{esc,heading,button:htmlButton,badge,filter:state.filter,offset:state.offset,includeUnreviewed:state.includeCandidates,workspace,edgeAdmission:edge=>describeEndpointDependencies(edge.endpoint_dependencies,{id:edge.assertion_id,revision:edge.revision})});stage.querySelectorAll('a[href="#plugins"]').forEach(a=>a.addEventListener('click',e=>{e.preventDefault();navigate('plugins');}));view.append(stage);if(overview){const section=element('div');const scoped=workspace.query(graph.nodes,graph.edges,state.filter);section.innerHTML=overviewView(scoped.available.filter(e=>scoped.nodeIds.has(e.id)),scoped.matching,{esc,button:htmlButton,includeUnlinked:true});view.append(section);}controller=mountGraph(workspace);stage.addEventListener('click',async e=>{const target=e.target.closest('[data-action]');if(!target)return;const action=target.dataset.action,id=target.dataset.id;try{if(action==='edit-entity')return await entityEditor(id);if(action==='correct'){const edge=graph.edges.find(v=>v.id===id);return await editKnowledge(edge.assertion_id,edge.layer,edge.revision);}if(action==='graph-auto-layout'){workspace.layout='auto';for(const node of graph.nodes)workspace.positions.delete(node.id);}else if(action==='graph-manual-layout')workspace.layout='manual';else if(action==='previous-page')state.offset=Math.max(0,state.offset-workspace.limit);else if(action==='next-page')state.offset+=workspace.limit;else if(action==='graph-select-page'){workspace.select([...stage.querySelectorAll('.kg-node')].map(n=>n.dataset.id));}else if(action==='graph-select-range')workspace.select([...workspace.query(graph.nodes,graph.edges,state.filter).nodeIds]);else if(action==='graph-clear-selection')workspace.selected.clear();else if(action==='graph-zoom-in')return controller.zoom(1.2);else if(action==='graph-zoom-out')return controller.zoom(1/1.2);else if(action==='graph-fit')return controller.reset();else return;drawGraph();saveLayout();}catch(error){message(errorText(error.message),true);}});view.querySelectorAll('[data-action=graph-overview-expand]').forEach(b=>b.addEventListener('click',()=>{workspace.type=b.dataset.id;state.offset=0;overview=false;drawGraph();}));view.querySelector('[data-action=graph-overview-close]')?.addEventListener('click',()=>{overview=false;drawGraph();});stage.querySelectorAll('[data-graph-setting]').forEach(control=>control.addEventListener('change',()=>{workspace[control.dataset.graphSetting]=control.dataset.graphSetting==='limit'?Number(control.value):control.value;state.offset=0;drawGraph();}));stage.querySelectorAll('[data-tag-region]').forEach(control=>control.addEventListener('change',()=>{workspace.tagRegions.setVisible(control.dataset.tagRegion,control.checked);drawGraph();saveLayout();}));stage.querySelectorAll('[data-region-radius]').forEach(control=>{const apply=()=>{const current=workspace.tagRegions.regions.get(control.dataset.regionRadius);if(current?.radius===Number(control.value))return;workspace.tagRegions.resize(control.dataset.regionRadius,Number(control.value),workspace.regionMembers,workspace.positions);drawGraph();saveLayout();};control.addEventListener('change',apply);control.addEventListener('keydown',e=>{if(e.key==='Enter'){e.preventDefault();apply();}});});const search=stage.querySelector('#memory-search');const applySearch=()=>{if(state.filter===search.value)return;state.filter=search.value;state.offset=0;drawGraph();};search?.addEventListener('change',applySearch);search?.addEventListener('keydown',e=>{if(e.key==='Enter'){e.preventDefault();applySearch();}});search?.after(button('筛选图谱',applySearch));stage.querySelector('.region-display-settings')?.addEventListener('toggle',e=>{workspace.regionSettingsOpen=e.target.open;});}
 const quarantineUI=createQuarantineUI({view,call,scopeId,element,button,message,navigate,modal(title){const serial=generation,request=++detailRead,body=form(title);return {body,current:()=>serial===generation&&request===detailRead&&dialog().open&&dialog().contains(body)};}});
 const mergeUI=createEntityMergeUI({call,request,scopeId,element,button,message,navigate,modal(title){const serial=generation,request=++detailRead,body=form(title);return {body,current:()=>serial===generation&&request===detailRead&&dialog().open&&dialog().contains(body)};}});
 const splitUI=createEntitySplitUI({call,request,scopeId,element,button,message,navigate,modal(title){const serial=generation,request=++detailRead,body=form(title);return {body,current:()=>serial===generation&&request===detailRead&&dialog().open&&dialog().contains(body)};}});
 const aliasSplitUI=createEntityAliasSplitUI({call,request,scopeId,element,button,message,navigate,modal(title){const serial=generation,request=++detailRead,body=form(title);return {body,current:()=>serial===generation&&request===detailRead&&dialog().open&&dialog().contains(body)};}});
 return {renderQuarantine(){generation++;active=false;view.replaceChildren();return quarantineUI.render();},openMerge:mergeUI.open,mergeHistory:mergeUI.history,openSplit:splitUI.open,splitHistory:splitUI.history,openAliasSplit:aliasSplitUI.open,aliasSplitHistory:aliasSplitUI.history,renderL2,renderGraph:loadGraph,setPluginManifests:items=>pluginActions.update(items),deactivate(){quarantineUI.deactivate();mergeUI.deactivate();splitUI.deactivate();pluginActions.unmount();active=false;generation++;if(ownedForm){const d=dialog();if(d?.open&&d.contains(ownedForm))d.close();}},clear(){quarantineUI.clear();mergeUI.clear();splitUI.clear();pluginActions.clear();generation++;active=false;graph=null;workspace=null;clearTimeout(layoutTimer);pendingLayout=null;layoutRevision=0;blockedSave=false;const d=dialog();if(d?.open)d.close();d?.replaceChildren();ownedForm=null;}};
}
