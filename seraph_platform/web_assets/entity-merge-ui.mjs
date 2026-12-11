// Identity changes use the existing reviewed commands; this page never resolves
// identity from a name or stores mutation requests in browser storage.
import {equalReviewValue,validEndpointReferences,freezeEndpointReferences,renderEndpointReviewSelection} from './endpoint-review-selection-ui.mjs';
const APPLY='seraph.entity-merge-command/1',UNDO='seraph.entity-merge-compensation-command/1';
const positive=n=>Number.isSafeInteger(n)&&n>0;
const count=n=>Number.isSafeInteger(n)&&n>=0;
const id=s=>typeof s==='string'&&s.length>0;
const digest=s=>typeof s==='string'&&/^[0-9a-f]{64}$/.test(s);
function retainedIdentityFacts(plan){
 const r=plan.identity_fact_retention;if(r===undefined)return 0;
 const keys=['schema','items','snapshot_digest','registration_equivalence_only','original_endpoints_retained','original_keys_retained','candidate_versions_created','acceptance_transferred','merge_authorized'];
 if(!r||Array.isArray(r)||typeof r!=='object'||Object.keys(r).length!==keys.length||keys.some(k=>!Object.hasOwn(r,k))||r.schema!=='seraph.identity-fact-retention/1'||!digest(r.snapshot_digest)||r.registration_equivalence_only!==true||r.original_endpoints_retained!==true||r.original_keys_retained!==true||r.candidate_versions_created!==false||r.acceptance_transferred!==false||r.merge_authorized!==false||!Array.isArray(r.items)||!r.items.length||r.items.length>1000)throw Error('CLIENT_RESPONSE_INVALID');
 const seen=new Set();for(const item of r.items){
  if(!item||Array.isArray(item)||Object.keys(item).sort().join(',')!=='assertion_id,current_revision,versions_retained'||!id(item.assertion_id)||item.assertion_id.length>200||!positive(item.current_revision)||item.versions_retained!==item.current_revision||seen.has(item.assertion_id))throw Error('CLIENT_RESPONSE_INVALID');seen.add(item.assertion_id);
  const versions=plan.assertion_revisions.filter(v=>v.assertion_id===item.assertion_id);
  if(versions.length!==item.versions_retained||new Set(versions.map(v=>v.revision)).size!==versions.length||versions.some(v=>!positive(v.revision)||v.revision>item.current_revision||!Array.isArray(v.projection_roles)||v.projection_roles.length)||versions.filter(v=>v.current===true&&v.revision===item.current_revision).length!==1)throw Error('CLIENT_RESPONSE_INVALID');
 }
 return r.items.length;
}
const same=equalReviewValue;
const payload=args=>Object.fromEntries(Object.entries(args).filter(([key])=>key!=='operation_id'));
const names={
 IDENTITY_PROOF_REVIEW_REQUIRED:'实体身份尚未核实',ENTITY_TYPE_MISMATCH:'两个实体的类型不同',
 DOMAIN_IDENTITY_REVIEW_REQUIRED:'域名身份不同，需要先核实',COMPONENT_DOMAIN_IDENTITY_REVIEW_REQUIRED:'关联对象中存在不同域名',
 COMPONENT_TYPE_REVIEW_REQUIRED:'关联对象的类型尚未统一',COMPONENT_IDENTITY_PROOF_REVIEW_REQUIRED:'关联对象的身份尚未核实',
 INVALID_DOMAIN_KEY:'域名标识无效',SAME_CANONICAL_IDENTITY:'两个对象已经属于同一身份',CANONICAL_ENDPOINT_REQUIRED:'请先核对当前规范对象',
 ASSERTION_IDENTITY_COLLISION:'合并后会出现知识身份冲突',SELF_RELATION_REVIEW_REQUIRED:'合并后会形成需要核实的自指关系',
 ASSERTION_BODY_REVIEW_REQUIRED:'知识结构需要先核实',TRILIUM_MAPPING_CONFLICT:'存在多篇笔记，须确认全部保留并暂停',
 NOTE_PRESERVATION_CONFIRMATION_REQUIRED:'须确认竞争笔记全部保留并暂停',MERGE_SCOPE_UNSUPPORTED:'当前资料包含尚未支持的引用，不能合并',
 SCOPE_REFERENCE_REVIEW_REQUIRED:'资料引用合同需要先核实',SYNCHRONIZATION_IN_FLIGHT:'存在未完成的同步交付',
 SYNC_IDENTITY_IN_FLIGHT:'请先核实未完成的远端交付',MERGE_APPLY_REVISION_LIMIT:'知识版本数量超出当前执行范围',
 REVISION_CONFLICT:'资料已有变化，请重新检查',COMPENSATION_UNSUPPORTED:'后续变更尚未满足撤销条件',
 SOURCE_USE_BLOCKED:'原始依据已停止使用',IDENTITY_REVIEW_REQUIRED:'身份或独立依据需要先核实',
 MERGE_PREVIEW_LIMIT:'资料超出完整核对范围，未返回部分计划',FORBIDDEN:'当前账号没有这项权限',
 CURRENT_INTERPRETATION_COPY_REVIEW_REQUIRED:'当前固定端点需要逐条知识审核',RETAINED_KEY_OWNERSHIP_REVIEW_REQUIRED:'固定历史含义和身份键需要明确保留',
 INTERPRETATION_REVIEW_REQUIRED:'审核来源与当前知识、含义或目标不匹配，请重新核对',INTERPRETATION_REVIEW_LIMIT:'审核来源超出完整核对范围',
 OTHER_ENDPOINT_NORMALIZATION_REVIEW_REQUIRED:'另一个端点的别名变化需要单独核对',
 INSUFFICIENT_SCOPE:'当前登录凭据没有这项权限',NOT_FOUND:'当前记录不可用',
 CLIENT_RESPONSE_INVALID:'返回的身份、版本或回执不匹配，请重新核对',CREDENTIAL_CONTENT:'原因中可能含有凭据，未保存',
};
const refused=new Set(['REVISION_CONFLICT','IDENTITY_REVIEW_REQUIRED','INTERPRETATION_REVIEW_REQUIRED','INTERPRETATION_REVIEW_LIMIT','MERGE_SCOPE_UNSUPPORTED','INSUFFICIENT_SCOPE','FORBIDDEN','NOT_FOUND','INPUT_INVALID','CREDENTIAL_CONTENT','REVIEW_CONFIRMATION_REQUIRED','COMPENSATION_UNSUPPORTED','SYNC_IDENTITY_IN_FLIGHT','SOURCE_USE_BLOCKED','MERGE_PREVIEW_LIMIT']);

export function createEntityMergeUI({call,request,scopeId,element:e,button,modal,message,navigate}){
 let epoch=0,pending=null;
 function show(title){const ticket=++epoch,box=modal(title);return {body:box.body,current:()=>ticket===epoch&&box.current()};}
 function field(box,label,type='text'){
  const wrap=e('label',label),node=e(type==='textarea'?'textarea':'input');if(type!=='textarea')node.type=type;
  node.setAttribute('aria-label',label);wrap.append(node);box.body.append(wrap);return node;
 }
 function action(box,label,fn){
  let busy=false;
  const b=button(label,async()=>{if(!box.current()||!box.body.contains(b)||busy)return;busy=true;b.disabled=true;
   try{await fn();}catch(error){if(error.message==='SCOPE_RECOVERY_REQUIRED')throw error;if(box.current())message(names[error.message]||'操作未完成，请重新核对。',true);}
   finally{busy=false;if(box.current())b.disabled=false;}});b.type='button';box.body.append(b);return b;
 }
 function failed(box,error){if(error.message==='SCOPE_RECOVERY_REQUIRED')throw error;if(box.current()){const text=names[error.message]||'读取未完成，请重新打开核对。';box.body.replaceChildren(e('p',text,'error'));message(text,true);}}
 function entity(value,key){if(value?.entity_id!==key||!positive(value.revision)||value.revision!==value.current_revision||typeof value.name!=='string'||typeof value.type_key!=='string')throw Error('CLIENT_RESPONSE_INVALID');return value;}
 function record(value){
  if(![APPLY,UNDO].includes(value?.schema)||value.scope_id!==scopeId||!id(value.operation_id)||!id(value.principal_id)||!id(value.source_id)||!id(value.target_id)||value.source_id===value.target_id||!value.request||typeof value.request!=='object'||!id(value.request.reason)||!id(value.native_operation_id)||!count(value.assertions_revised)||value.history_retained!==true||value.accepted_revisions_transferred!==false||value.synchronization_resumed!==false)throw Error('CLIENT_RESPONSE_INVALID');
  const r=value.request;
  if(Object.hasOwn(r,'endpoint_reviews')&&!validEndpointReferences(r.endpoint_reviews))throw Error('CLIENT_RESPONSE_INVALID');
  if(value.schema===APPLY){if(value.identity_merge_applied!==true||value.full_merge_complete!==false||!count(value.notes_preserved)||r.source_entity_id!==value.source_id||r.target_entity_id!==value.target_id||!positive(r.expected_source_revision)||!positive(r.expected_target_revision)||!digest(r.plan_digest)||!id(r.decision_source_id)||!positive(r.decision_source_revision)||r.decision!=='same_real_entity'||r.confirm_merge!==true||typeof r.preserve_competing_notes!=='boolean')throw Error('CLIENT_RESPONSE_INVALID');}
  else if(value.compensation_applied!==true||value.full_split_complete!==false||r.confirm_compensation!==true||!id(r.original_operation_id)||!id(r.original_principal_id)||!digest(r.plan_digest))throw Error('CLIENT_RESPONSE_INVALID');
  return value;
 }
 function publicRecord(value,operation,principal){
  if(value?.historical_record_only!==true||value.current_eligibility_checked!==false||value.authorization_granted!==false)throw Error('CLIENT_RESPONSE_INVALID');
  const r=record(value.record);if(r.operation_id!==operation||(principal&&r.principal_id!==principal))throw Error('CLIENT_RESPONSE_INVALID');return r;
 }
 function validMerge(plan,source,target,preserve){
  if(plan?.schema!=='seraph.entity-merge-preview/1'||plan.application_contract!=='seraph.entity-merge-application-plan/1'||plan.scope_id!==scopeId||plan.source?.entity_id!==source.entity_id||plan.source.revision!==source.revision||plan.target?.entity_id!==target.entity_id||plan.target.revision!==target.revision||plan.preserve_competing_notes!==preserve||!digest(plan.plan_digest)||!digest(plan.core_plan_digest)||!Array.isArray(plan.blockers)||!plan.blockers.every(id)||typeof plan.execution_available!=='boolean'||plan.execution_available!==(plan.blockers.length===0)||plan.authorization_granted!==false||plan.remote_observation_performed!==false||plan.accepted_revisions_transferred!==false||plan.independent_decision_evidence_required!==true||plan.explicit_confirmation_required!==true||!Array.isArray(plan.assertion_revisions))throw Error('CLIENT_RESPONSE_INVALID');
  const p=plan.note_preservation;
  if(p?.schema!=='seraph.entity-merge-note-preservation/1'||!Array.isArray(p.notes)||p.notes.length>128||p.notes_checked!==p.notes.length||typeof p.requires_confirmation!=='boolean'||p.synchronization_resumed!==false||p.notes_rewritten!==false||p.notes_deleted!==false||p.primary_chosen!==false||p.remote_observation_performed!==false||p.authorization_granted!==false||!digest(p.fingerprint)||p.notes.some(r=>!id(r.mapping_id)||!id(r.note_id)||!id(r.entity_id)||!id(r.instance_id)||!positive(r.mapping_revision)||r.proposed_role!=='preserve_paused')||new Set(p.notes.map(r=>r.mapping_id)).size!==p.notes.length||(p.requires_confirmation&&!preserve&&plan.execution_available))throw Error('CLIENT_RESPONSE_INVALID');
  retainedIdentityFacts(plan);return plan;
 }
 async function open(seed=null){
  if(pending)return recovery();
  const box=show('合并现有实体');let source=null,target=null,after='',page=0;
  box.body.append(e('p','选择代表同一真实对象的两个现有实体。保留对象作为今后的规范身份，原 ID、证据、笔记和历史仍保留。'));
  const picked=e('p'),rows=e('section'),status=e('p');box.body.append(picked);
  const preserve=field(box,'竞争笔记全部保留并暂停同步','checkbox');box.body.append(rows,status);
  const paint=()=>picked.textContent=`待合并对象：${source?.name||'未选择'}；保留对象：${target?.name||'未选择'}`;paint();
  try{
  if(seed){source=entity(await call('entity_get',{entity_id:seed}),seed);if(!box.current())return;paint();}
  const next=action(box,'加载下一页实体',()=>load());
  async function load(){
   const cursor=after,data=await request('/api/entities?scope='+encodeURIComponent(scopeId)+'&after='+encodeURIComponent(cursor));if(!box.current())return;
   if(!Array.isArray(data?.items)||data.items.length>50||data.items.some(r=>!id(r.id)||!positive(r.current_revision)||typeof r.name!=='string'||typeof r.type_key!=='string')||new Set(data.items.map(r=>r.id)).size!==data.items.length||(data.next_after!==null&&(!id(data.next_after)||data.next_after!==data.items.at(-1)?.id||data.next_after===cursor)))throw Error('CLIENT_RESPONSE_INVALID');
   rows.replaceChildren();page++;status.textContent=`现有实体第 ${page} 页；这里只展示当前页，不按名称判断身份。`;
   for(const row of data.items){const card=e('article',undefined,'card'),part={body:card,current:()=>box.current()&&box.body.contains(card)};card.append(e('h3',row.name),e('p',`${row.type_key} · 第 ${row.current_revision} 版`),e('p',row.id,'muted'));
    action(part,'设为待合并对象',()=>{source={entity_id:row.id,name:row.name};paint();});action(part,'设为保留对象',()=>{target={entity_id:row.id,name:row.name};paint();});rows.append(card);}
   after=data.next_after;next.hidden=!after;
  }
  action(box,'读取合并影响',async()=>{if(!source||!target||source.entity_id===target.entity_id){message('请选择两个不同的现有实体，并核对保留方向。',true);return;}await preview(source.entity_id,target.entity_id,preserve.checked);});
  action(box,'合并与撤销记录',history);await load();
  }catch(error){failed(box,error);}
 }
 async function preview(sourceId,targetId,preserve,endpointReviews,draftReviews=endpointReviews){
  if(endpointReviews!==undefined)endpointReviews=freezeEndpointReferences(endpointReviews);
  const box=show('核对实体合并影响');box.body.append(e('p','正在读取当前实体和完整影响。'));
  try{
  const source=entity(await call('entity_get',{entity_id:sourceId}),sourceId);if(!box.current())return;
  const target=entity(await call('entity_get',{entity_id:targetId}),targetId);if(!box.current())return;
  const plan=await call('entity_merge_preview',{source_entity_id:sourceId,target_entity_id:targetId,expected_source_revision:source.revision,expected_target_revision:target.revision,preserve_competing_notes:preserve,...(endpointReviews!==undefined?{endpoint_reviews:endpointReviews}:{})});if(!box.current())return;validMerge(plan,source,target,preserve);
  box.body.replaceChildren(e('h3',`${source.name} → ${target.name}`),e('p',`待合并：${sourceId} · 第 ${source.revision} 版`),e('p',`保留：${targetId} · 第 ${target.revision} 版`),e('p',`涉及 ${plan.assertion_revisions.length} 份知识版本（包含历史），${plan.note_preservation.notes_checked} 篇已映射笔记。`),e('p','原 ID、来源和历史保留；新知识版本不会继承旧的置信度或 L3 审批。笔记全部保留并暂停，不自动选主或发送同步。'));
  const retained=retainedIdentityFacts(plan);if(retained)box.body.append(e('p',`保留 ${retained} 条身份声明，保持原登记关系，不生成指向自己的关系。`));
  for(const note of plan.note_preservation.notes)box.body.append(e('p',`保留并暂停：${note.note_id} · ${note.instance_id} · 同步第 ${note.mapping_revision} 版`));
  for(const blocker of plan.blockers)box.body.append(e('p',names[blocker]||'当前引用或身份条件尚未满足，不能合并。','error'));
  let submit=null;
  const reviews=renderEndpointReviewSelection({box,plan,scopeId,target,selected:endpointReviews,drafts:draftReviews,e,field,action,call,message,
   onDirty:()=>{if(submit)submit.disabled=true;},recheck:refs=>preview(sourceId,targetId,preserve,refs)});
  if(!plan.execution_available){if(plan.note_preservation.requires_confirmation&&!preserve)action(box,'保留全部笔记并重新检查',()=>preview(sourceId,targetId,true));action(box,'重新选择实体',open);return;}
  let evidence=null;
  const evidenceId=field(box,'已有合并依据编号'),version=field(box,'依据版本','number');version.value='1';version.min='1';
  const sourceBody=e('section');box.body.append(sourceBody);
  const reason=field(box,'合并原因（请勿填写凭据）','textarea'),confirmed=field(box,'已核对方向、依据和笔记保留范围，确认是同一真实对象','checkbox');
  evidenceId.oninput=version.oninput=()=>{evidence=null;confirmed.checked=false;sourceBody.replaceChildren();};
  action(box,'读取依据原文与核实状态',async()=>{
   const key=evidenceId.value.trim(),revision=Number(version.value);if(!key||!positive(revision)){message('请填写已有依据编号和有效版本。',true);return;}
   evidence=null;confirmed.checked=false;sourceBody.replaceChildren();
   const body=await call('source_get',{source_id:key,source_revision:revision});if(!box.current()||key!==evidenceId.value.trim()||revision!==Number(version.value))return;
   const proof=await call('source_attestation_get',{source_id:key});if(!box.current()||key!==evidenceId.value.trim()||revision!==Number(version.value))return;
   if(body?.source_id!==key||body.revision!==revision||typeof body.content!=='string'||proof?.source_id!==key||!positive(proof.current_source_revision)||typeof proof.lineage?.model_derived!=='boolean'||typeof proof.lineage?.invalid_ancestor!=='boolean')throw Error('CLIENT_RESPONSE_INVALID');
   sourceBody.append(e('pre',body.content));
   if(proof.status!=='verified'||proof.source_revision!==revision||proof.current_source_revision!==revision||proof.lineage.model_derived||proof.lineage.invalid_ancestor){sourceBody.append(e('p','此依据当前未满足独立核实条件，不能用于合并。'));return;}
   evidence={source_id:key,revision};sourceBody.append(e('p','这是已核实的独立来源，仍须判断原文是否直接证明这两个实体是同一对象。保存时平台会再次核实。'));
  });
  submit=action(box,'确认合并实体',async()=>{
   if(!reviews.current()){message('逐条审核选择已有变化，请先重新核对。',true);return;}
   if(!evidence||evidence.source_id!==evidenceId.value.trim()||evidence.revision!==Number(version.value)||!confirmed.checked||!reason.value.trim()){message('请先读取独立依据、填写原因，并明确确认合并范围。',true);return;}
   pending={kind:APPLY,unknown:false,sourceId,targetId,args:Object.freeze({source_entity_id:sourceId,target_entity_id:targetId,expected_source_revision:source.revision,expected_target_revision:target.revision,plan_digest:plan.plan_digest,decision_source_id:evidence.source_id,decision_source_revision:evidence.revision,decision:'same_real_entity',reason:reason.value.trim(),operation_id:crypto.randomUUID(),confirm_merge:true,preserve_competing_notes:preserve,...(endpointReviews!==undefined?{endpoint_reviews:endpointReviews}:{})})};
   for(const n of [evidenceId,version,reason,confirmed,...reviews.controls])n.disabled=true;await send(box,pending);
  });
  }catch(error){failed(box,error);if(box.current())action(box,'返回并修改审核来源',()=>preview(sourceId,targetId,preserve,undefined,draftReviews));}
 }
 async function send(box,job){
  if(!box.current()||pending!==job||job.busy)return;job.busy=true;
  try{
   const value=record(await call(job.kind===APPLY?'entity_merge_apply':'entity_merge_compensate',job.args));
   if(value.operation_id!==job.args.operation_id||value.schema!==job.kind||!same(value.request,payload(job.args))||value.source_id!==job.sourceId||value.target_id!==job.targetId)throw Error('CLIENT_RESPONSE_INVALID');
   job.unknown=true;
   // Even a late successful response stays pending until the current page can
   // perform an explicit read-back; it never reopens a closed dialog.
   if(!box.current())return;await check(box,job);
  }catch(error){
   if(pending!==job)return;
   if(error.message==='SCOPE_RECOVERY_REQUIRED'){job.unknown=true;throw error;}
   if(!job.unknown&&refused.has(error.message)){pending=null;if(box.current()){box.body.replaceChildren(e('p',names[error.message]||'请求被拒绝，未应用这次操作。','error'));action(box,'重新检查',()=>job.kind===APPLY?preview(job.sourceId,job.targetId,job.args.preserve_competing_notes):openRecord(job.args.original_operation_id,job.args.original_principal_id));}return;}
   job.unknown=true;if(box.current())await recovery();
  }finally{job.busy=false;}
 }
 async function check(box,job){
  if(!box.current()||pending!==job)return;
  const value=await call('entity_merge_get',{operation_id:job.args.operation_id});if(!box.current()||pending!==job)return;
  const r=publicRecord(value,job.args.operation_id);
  if(r.schema!==job.kind||!same(r.request,payload(job.args))||r.source_id!==job.sourceId||r.target_id!==job.targetId)throw Error('CLIENT_RESPONSE_INVALID');
  pending=null;displayRecord(box,r);message(job.kind===APPLY?'合并操作已记录，笔记仍暂停同步。':'撤销操作已记录，历史和旧审批保留。');
 }
 async function recovery(){
  const box=show('核对原实体操作'),job=pending;if(!job)return history();
  box.body.append(e('p','提交结果尚未核实。这里只读取原回执，或在明确点击后用同一请求重试，不会另起一次操作。'),e('p',`操作编号：${job.args.operation_id}`),e('p',`原方向：${job.sourceId} → ${job.targetId}`));
  action(box,'只读核对原操作',async()=>{try{await check(box,job);}catch(error){if(error.message==='SCOPE_RECOVERY_REQUIRED')throw error;if(box.current())message('尚未核实原回执；没有记录也不能证明请求已停止。原请求仍保留，可稍后核对。',true);}});
  action(box,'重试原实体操作',()=>send(box,job));action(box,'查看已有操作记录',history);
 }
 function displayRecord(box,r){
  box.body.replaceChildren(e('h3',r.schema===APPLY?'合并历史回执':'撤销历史回执'),e('p',`操作编号：${r.operation_id}`),e('p',`${r.source_id} → ${r.target_id}`),e('p',r.request.reason),e('p',`新增 ${r.assertions_revised} 份知识修订；原证据、ID 和历史保留。`),e('p','这是已记录操作的历史回执，不代表当前身份未被后来修改，也不证明当前可以撤销或同步。'));
  action(box,'核对当前实体身份',async()=>{
   const rows=[];for(const key of [r.source_id,r.target_id]){const value=await call('entity_resolve',{entity_id:key});if(!box.current())return;if(value?.schema!=='seraph.entity-resolution/1'||value.requested_id!==key||!id(value.canonical_id)||!positive(value.canonical_revision)||value.identity_verification_transferred!==false||value.snapshot_only!==true)throw Error('CLIENT_RESPONSE_INVALID');rows.push(value);}
   for(const value of rows)box.body.append(e('p',`当前观察：${value.requested_id} → ${value.canonical_id} · 第 ${value.canonical_revision} 版`));
  });
  if(r.schema===APPLY)action(box,'检查撤销条件',()=>compensation(r));
  action(box,'合并与撤销记录',history);if(navigate)action(box,'查看知识同步',()=>navigate('trilium-sync'));
 }
 async function openRecord(operation,principal){const box=show('读取实体操作记录');try{const value=await call('entity_merge_get',{operation_id:operation,original_principal_id:principal});if(!box.current())return;displayRecord(box,publicRecord(value,operation,principal));}catch(error){failed(box,error);}}
 async function history(){
  const box=show('合并与撤销记录'),rows=e('section');box.body.append(e('p','读取当前空间的原生操作回执，不访问远端笔记。'),rows);let after='';const seen=new Set();
  if(pending)action(box,'核对尚未确认的原操作',recovery);
  const next=action(box,'加载下一页记录',load);
  async function load(){
   const cursor=after,value=await call('entity_merge_list',{after:cursor,limit:25});if(!box.current())return;
   if(!Array.isArray(value?.items)||value.items.length>25||value.historical_record_only!==true||value.authorization_granted!==false||typeof value.has_more!=='boolean'||(value.has_more&&(!id(value.next_after)||value.next_after===cursor))||(!value.has_more&&value.next_after!==null))throw Error('CLIENT_RESPONSE_INVALID');
   const pageIds=new Set();for(const item of value.items){record(item);const key=JSON.stringify([item.principal_id,item.operation_id]);if(seen.has(key)||pageIds.has(key))throw Error('CLIENT_RESPONSE_INVALID');pageIds.add(key);}
   for(const item of value.items){seen.add(JSON.stringify([item.principal_id,item.operation_id]));const card=e('article',undefined,'card'),part={body:card,current:()=>box.current()&&box.body.contains(card)};card.append(e('h3',item.schema===APPLY?'合并实体':'撤销合并'),e('p',`${item.source_id} → ${item.target_id}`),e('p',item.request.reason));action(part,'查看操作记录',()=>openRecord(item.operation_id,item.principal_id));rows.append(card);}
   if(!value.items.length)rows.append(e('p','本页没有更多操作记录。'));after=value.next_after||'';next.hidden=!value.has_more;
  }try{await load();}catch(error){failed(box,error);}
 }
 async function compensation(original){
  if(pending)return recovery();
  const box=show('核对撤销合并条件'),args={original_operation_id:original.operation_id,original_principal_id:original.principal_id};
  try{
  const plan=await call('entity_merge_compensation_preview',args);if(!box.current())return;
  if(plan?.schema!=='seraph.entity-merge-compensation-plan/1'||plan.scope_id!==scopeId||plan.original_operation_id!==original.operation_id||plan.original_principal_id!==original.principal_id||plan.source_id!==original.source_id||plan.target_id!==original.target_id||!digest(plan.plan_digest)||!Array.isArray(plan.blockers)||!plan.blockers.every(id)||typeof plan.execution_available!=='boolean'||plan.execution_available!==(plan.blockers.length===0)||plan.full_split_complete!==false||plan.accepted_revisions_transferred!==false||plan.authorization_granted!==false||plan.remote_observation_performed!==false||(plan.execution_available&&(!count(plan.assertions_to_revise)||!digest(plan.native_receipt_digest)||!digest(plan.current_guard_digest))))throw Error('CLIENT_RESPONSE_INVALID');
  box.body.append(e('p',`原合并：${original.source_id} → ${original.target_id}`),e('p','撤销会追加补偿版本，保留全部历史与旧审批。它不会恢复数据库旧快照，不覆盖后来更正，也不会自动恢复笔记同步。'));
  for(const blocker of plan.blockers)box.body.append(e('p',names[blocker]||'当前仍有需要核实的后续变更，不能撤销。','error'));
  if(!plan.execution_available){action(box,'重新检查撤销条件',()=>compensation(original));return;}
  box.body.append(e('p',`需要追加 ${plan.assertions_to_revise} 份知识修订。`));
  const reason=field(box,'撤销合并原因（请勿填写凭据）','textarea'),confirmed=field(box,'已核对后续变更，确认追加撤销修订','checkbox');
  action(box,'确认撤销合并',async()=>{
   if(!confirmed.checked||!reason.value.trim()){message('请填写撤销原因，并确认已核对后续变更。',true);return;}
   pending={kind:UNDO,unknown:false,sourceId:original.source_id,targetId:original.target_id,args:Object.freeze({...args,plan_digest:plan.plan_digest,reason:reason.value.trim(),operation_id:crypto.randomUUID(),confirm_compensation:true})};
   reason.disabled=confirmed.disabled=true;await send(box,pending);
  });
  }catch(error){failed(box,error);}
 }
 return {open,history,deactivate(){epoch++;},clear(){epoch++;pending=null;}};
}
