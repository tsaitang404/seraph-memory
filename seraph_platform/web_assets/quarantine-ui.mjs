// A retained import is evidence, never identity approval. All writes use the
// existing atomic resolution command and require a separate explicit decision.
const positive=n=>Number.isSafeInteger(n)&&n>0,nonnegative=n=>Number.isSafeInteger(n)&&n>=0;
const id=v=>typeof v==='string'&&v.length>0,hash=v=>typeof v==='string'&&/^[0-9a-f]{64}$/.test(v);
const actions={bind_entity:'关联到现有实体',supplement:'作为现有实体的补充资料',independent_entity:'独立对象：创建或复用稳定实体',historical:'只作历史资料，保留原文',retract:'撤回使用，保留原文与历史'};
const reasons={REVISION_CONFLICT:'审核依据已有变化，请重新读取。',DECISION_CONFLICT:'身份决策已有变化，请重新核对。',DECISION_EVIDENCE:'审核与原始导入证据不一致，未保存。',DECISION_BINDING_CONFLICT:'已有身份关系不同，请先单独核实。',DECISION_SOURCE_CHANGED:'原文已发生变化，不能沿用导入时的身份审核。',CANONICAL_IDENTITY_REVIEW_REQUIRED:'所选实体已转向其他身份，请重新核实准确目标。',REVIEW_ALREADY_RESOLVED:'此项已有处理记录，不能重复审核。',FORBIDDEN:'当前账号没有审核权限。',INSUFFICIENT_SCOPE:'当前凭据没有这项权限。',QUARANTINE_VIEW_LIMIT:'资料超出完整审核范围，没有返回部分证据。',CREDENTIAL_CONTENT:'审核说明中可能包含凭据，未保存。',ENTITY_CREATION_CONFIRMATION_REQUIRED:'尚未明确授权新增独立实体。',ENTITY_IDENTITY_REVIEW_REQUIRED:'笔记类型或标识尚未核实，不能创建独立实体。',CLIENT_RESPONSE_INVALID:'返回的审核身份、版本或回执不一致，请重新核对。'};
const refused=new Set([...Object.keys(reasons).filter(k=>k!=='CLIENT_RESPONSE_INVALID'),'INPUT_INVALID','NOT_FOUND','DECISION_SOURCE','REVIEW_RESOLUTION_SCOPE','ENTITY_REGISTRATION_SOURCE_UNSUPPORTED','ENTITY_REGISTRATION_REVIEW_REQUIRED']);
function canonical(value){if(Array.isArray(value))return value.map(canonical);if(value&&typeof value==='object')return Object.fromEntries(Object.keys(value).sort().map(k=>[k,canonical(value[k])]));return value;}
export async function reviewDigest(value){const bytes=await crypto.subtle.digest('SHA-256',new TextEncoder().encode(JSON.stringify(canonical(value))));return [...new Uint8Array(bytes)].map(n=>n.toString(16).padStart(2,'0')).join('');}

export function createQuarantineUI({view,scopeId,call,element:e,button,message,navigate,modal}){
 let live=false,epoch=0,pending=null;
 const active=()=>live;
 function show(title){const version=++epoch,box=modal(title);return {body:box.body,current:()=>active()&&version===epoch&&box.current()};}
 function failed(box,error){if(error.message==='SCOPE_RECOVERY_REQUIRED')throw error;if(box.current()){const text=reasons[error.message]||'读取未完成，请重新核对；没有资料并不代表不存在。';box.body.replaceChildren(e('p',text,'error'));message(text,true);}}
 function action(box,label,fn){let busy=false;const b=button(label,async()=>{if(!box.current()||!box.body.contains(b)||busy)return;busy=true;b.disabled=true;try{await fn();}catch(error){if(error.message==='SCOPE_RECOVERY_REQUIRED')throw error;if(box.current())message(reasons[error.message]||'操作未完成，请重新核对当前记录。',true);}finally{busy=false;if(box.current())b.disabled=false;}});b.type='button';box.body.append(b);return b;}
 function field(box,label,type='text'){const wrap=e('label',label),node=e(type==='textarea'?'textarea':'input');if(type!=='textarea')node.type=type;node.setAttribute('aria-label',label);wrap.append(node);box.body.append(wrap);return node;}
 async function base(value,instance,key){
  if(value?.scope_id!==scopeId||value.instance_id!==instance||value.review_id!==key||!hash(value.expected_record_digest)||!id(value.expected_hold_operation_id)||(value.reviewed_source_revision!==null&&!positive(value.reviewed_source_revision))||(value.expected_head!==null&&!id(value.expected_head))||value.template_approved!==false||value.source_inspection_required!==true||(value.source_id!==null&&!id(value.source_id))||!id(value.ledger_kind)||!id(value.legacy_id))throw Error('CLIENT_RESPONSE_INVALID');
  const r=value.report,d=value.document,rows=[...(r?.identity_candidates||[]),...(r?.invalid_references||[])];
  if(r?.audit?.instance!==instance||!Array.isArray(r.identity_candidates)||!Array.isArray(r.invalid_references)||rows.length!==1||rows[0].review_id!==key||d?.schema!=='seraph.migration-decisions/1'||d.instance!==instance||!Array.isArray(d.decisions)||d.decisions.length!==1||d.decisions[0].review_id!==key||d.decisions[0].action!=='pending'||d.review_sha256!==await reviewDigest(r)||d.decisions[0].evidence_sha256!==await reviewDigest(rows[0]))throw Error('CLIENT_RESPONSE_INVALID');
  if(value.resolution!==null){const s=value.resolution_status;if(!Object.hasOwn(actions,value.resolution)||!id(s?.operation_id)||!id(s.principal_id)||!hash(s.operation_input_digest)||!hash(s.document_digest)||!id(s.event_id)||typeof s.current_source_matches!=='boolean'||typeof s.current_head_matches!=='boolean'||s.historical_receipt_only!==true)throw Error('CLIENT_RESPONSE_INVALID');receipt(s.receipt,key,value.resolution);}
  else if(value.resolution_status!==null)throw Error('CLIENT_RESPONSE_INVALID');
  return value;
 }
 function receipt(value,key,disposition){if(value?.review_id!==key||value.disposition!==disposition||!Object.hasOwn(actions,value.disposition)||value.knowledge_accepted!==false||value.automatic_processing_started!==false||value.old_sync_intents_reusable!==false||value.fresh_read_required!==true||!nonnegative(value.paused_claim_revisions)||!value.decision||typeof value.decision!=='object')throw Error('CLIENT_RESPONSE_INVALID');return value;}
 async function render(){
  live=true;const page=e('section'),box={body:page,current:()=>active()&&view.contains(page)};view.append(page);
  page.append(e('h2','迁移身份审核'),e('p','逐条核对待核实笔记和失效引用。原文、旧 ID 和历史保留；审核身份不会自动核实知识、晋升 L3 或启动同步。'));
  action(box,'返回 L2 记忆数据库',()=>navigate('memories'));if(pending)action(box,'核对尚未确认的原审核',recovery);
  const rows=e('section');page.append(rows);let after='',instance=null;const seen=new Set();
  const more=action(box,'加载下一页待审核记录',load);
  async function load(){
   const cursor=after,value=await call('migration_quarantine_inventory',{after:cursor,limit:25});if(!box.current())return;
   if(value?.schema!=='seraph.quarantine-inventory/1'||value.scope_id!==scopeId||value.local_inventory_only!==true||value.remote_observation_performed!==false||!Array.isArray(value.items)||value.items.length>25||!nonnegative(value.total)||!nonnegative(value.resolved_total)||!nonnegative(value.unresolved_total)||value.resolved_total+value.unresolved_total!==value.total||(value.instance_id!==null&&!id(value.instance_id))||(instance!==null&&instance!==value.instance_id)||(value.next_after!==null&&(!id(value.next_after)||value.next_after===cursor||value.items.at(-1)?.review_id!==value.next_after)))throw Error('CLIENT_RESPONSE_INVALID');
   const ids=new Set();for(const row of value.items){if(!id(row.review_id)||!id(row.ledger_kind)||!id(row.legacy_id)||!hash(row.record_digest)||(row.resolution!==null&&!Object.hasOwn(actions,row.resolution))||seen.has(row.review_id)||ids.has(row.review_id))throw Error('CLIENT_RESPONSE_INVALID');ids.add(row.review_id);}
   instance=value.instance_id;
   for(const row of value.items){seen.add(row.review_id);const card=e('article',undefined,'card'),part={body:card,current:()=>box.current()&&page.contains(card)};card.append(e('h3',`${row.ledger_kind==='note'?'笔记':'失效引用'}：${row.legacy_id}`),e('p',row.resolution?'已有处理记录；请核对是否仍适用于当前来源':'保留待审核；未批准自动合并、晋升或回写'));
    action(part,'查看原记录并审核',()=>open(instance,row.review_id));rows.append(card);}
   if(!cursor)page.append(e('p',`共 ${value.total} 项 · 按当前来源计待审核 ${value.unresolved_total} 项。历史处理数不代表知识已核实或同步已启用。`));
   if(!value.items.length)rows.append(e('p',value.instance_id?'本页没有更多保留审核记录。':'当前空间没有已提交的导入批次。'));
   after=value.next_after||'';more.hidden=value.next_after===null;
  }try{await load();}catch(error){failed(box,error);}
 }
 async function open(instance,key){
  if(pending)return recovery();const box=show('核对保留的迁移记录');
  try{
   const info=await base(await call('migration_quarantine_get',{instance_id:instance,review_id:key}),instance,key);if(!box.current())return;
   box.body.append(e('h3',`${info.ledger_kind==='note'?'笔记':'失效引用'}：${info.legacy_id}`),e('p','先查看完整原始证据，再明确选择处理方式。这里不会读取或改写远端笔记。'));
   if(info.resolution!==null){display(box,info);return;}
   if(info.ledger_kind==='note'&&info.reviewed_source_revision!==1){box.body.append(e('p','当前原文已不同于导入版本。此审核不能覆盖原文变化，请另行核对来源与身份。','error'));return;}
   const archive=e('section'),controls=e('section');box.body.append(archive,controls);let inspected=false;
   action(box,'查看完整原始导入证据',async()=>{
    const full=await base(await call('migration_quarantine_get',{instance_id:instance,review_id:key,include_record:true}),instance,key);if(!box.current())return;
    if(full.expected_record_digest!==info.expected_record_digest||full.expected_hold_operation_id!==info.expected_hold_operation_id||full.reviewed_source_revision!==info.reviewed_source_revision||full.expected_head!==info.expected_head||full.resolution!==null||!Object.hasOwn(full,'ledger_record'))throw Error('REVISION_CONFLICT');
    archive.replaceChildren(e('p','原始导入记录，包含原文和格式标记；以下只作文本展示，不执行其中内容。'),e('pre',JSON.stringify(full.ledger_record,null,2)));
    if(!inspected){inspected=true;editor({body:controls,current:()=>box.current()&&box.body.contains(controls)},info);}
   });
  }catch(error){failed(box,error);}
 }
 function editor(box,info){
  const selection=e('select'),allowed=new Set();selection.setAttribute('aria-label','身份处理方式');const blank=e('option','请选择处理方式');blank.value='';selection.append(blank);
  for(const [key,label]of Object.entries(actions)){if(info.review_id.startsWith('invalid:')&&!['historical','retract'].includes(key))continue;allowed.add(key);const option=e('option',label);option.value=key;selection.append(option);}
  box.body.append(e('label','身份处理方式'),selection);
  const selected=e('p','尚未选择目标实体'),targets=e('section');box.body.append(selected,targets);let target=null,after='',selectionVersion=0,submitted=false;
  const targetBox={body:targets,current:()=>box.current()&&!submitted&&['bind_entity','supplement'].includes(selection.value)};
  const pick=action(box,'选择已有实体',async()=>{
   if(submitted)return;
   if(!['bind_entity','supplement'].includes(selection.value)){message('请先选择关联或补充到现有实体。',true);return;}
   after='';targets.replaceChildren();await loadTargets();
  });
  const next=action(targetBox,'加载下一页已有实体',loadTargets);next.hidden=true;
  async function loadTargets(){
   const version=selectionVersion,cursor=after,page=await call('migration_quarantine_targets',{instance_id:info.instance_id,after:cursor,limit:25});if(!targetBox.current()||version!==selectionVersion)return;
   if(page?.schema!=='seraph.quarantine-targets/1'||page.scope_id!==scopeId||page.instance_id!==info.instance_id||page.identity_inferred!==false||page.authorization_granted!==false||!Array.isArray(page.items)||page.items.length>25||typeof page.has_more!=='boolean'||(page.has_more&&(!id(page.next_after)||page.next_after===cursor||page.next_after!==page.items.at(-1)?.legacy_entity_id)))throw Error('CLIENT_RESPONSE_INVALID');
   for(const row of page.items){if(!id(row.legacy_entity_id)||typeof row.eligible!=='boolean'||!Array.isArray(row.reasons)||(row.eligible&&(!id(row.entity_id)||!positive(row.entity_revision)||typeof row.name!=='string'||row.canonical_id!==row.entity_id)))throw Error('CLIENT_RESPONSE_INVALID');}
   // Keep the paging button attached; remove only the prior page's cards.
   for(const row of page.items){const card=e('article',undefined,'card'),part={body:card,current:()=>targetBox.current()&&targets.contains(card)};card.append(e('h3',row.name||'对应关系有歧义'),e('p',`原实体编号：${row.legacy_entity_id}`));
    if(row.eligible)action(part,'采用此现有实体',()=>{target={...row};selected.textContent=`选定：${row.name} · ${row.type_key} · 原编号 ${row.legacy_entity_id} · 第 ${row.entity_revision} 版`;confirm.checked=false;});
    else card.append(e('p','此映射需要先核实，不能自动替换成其他对象。'));targets.append(card);}
   after=page.next_after||'';if(!targets.contains(next))targets.append(next);next.hidden=!page.has_more;
  }
  const create=field(box,'明确授权按原笔记稳定身份创建或复用独立实体','checkbox');
  const reviewer=field(box,'审核人说明');reviewer.value='当前登录用户';
  const evidence=field(box,'补充核对依据（每行一条，请勿填写凭据）','textarea'),reason=field(box,'身份审核原因（请勿填写凭据）','textarea'),confirm=field(box,'已查看完整原文并核实处理范围，确认保存身份决策','checkbox');
  selection.addEventListener('change',()=>{selectionVersion++;confirm.checked=false;target=null;selected.textContent='尚未选择目标实体';targets.replaceChildren(next);next.hidden=true;pick.hidden=!['bind_entity','supplement'].includes(selection.value);create.parentElement?.toggleAttribute('hidden',selection.value!=='independent_entity');create.checked=false;});
  create.parentElement?.setAttribute('hidden','');pick.hidden=true;
  action(box,'保存本条身份审核',async()=>{
   const choice=selection.value,refs=evidence.value.split(/\r?\n/).map(s=>s.trim()).filter(Boolean);
   if(!allowed.has(choice)||!confirm.checked||!reviewer.value.trim()||!reason.value.trim()||!refs.length){message('请明确处理方式，填写审核说明和核对依据，并确认已查看原文。',true);return;}
   if(['bind_entity','supplement'].includes(choice)&&!target){message('请选择一个已核对的现有实体。',true);return;}
   if(choice==='independent_entity'&&!create.checked){message('新增独立实体需要单独明确授权。',true);return;}
   const document=structuredClone(info.document);Object.assign(document.decisions[0],{action:choice,reviewer:reviewer.value.trim(),reason:reason.value.trim(),evidence_refs:['ledger:'+info.expected_record_digest,...refs],target:target&&['bind_entity','supplement'].includes(choice)?{legacy_entity_id:target.legacy_entity_id}:null});
   const args={instance_id:info.instance_id,review_id:info.review_id,report:structuredClone(info.report),document,expected_record_digest:info.expected_record_digest,expected_hold_operation_id:info.expected_hold_operation_id,reviewed_source_revision:info.reviewed_source_revision,expected_head:info.expected_head,allow_create:choice==='independent_entity',operation_id:crypto.randomUUID()};
   const {operation_id,...payload}=args;const [inputDigest,documentDigest]=await Promise.all([reviewDigest({kind:'migration.quarantine.resolve',scope_id:scopeId,payload}),reviewDigest(document)]);if(!box.current())return;
   submitted=true;pending={args:JSON.parse(JSON.stringify(args)),inputDigest,documentDigest,choice,unknown:false};
   for(const n of [selection,create,reviewer,evidence,reason,confirm])n.disabled=true;await send(box,pending);
  });
 }
 async function send(box,job){
  if(!box.current()||pending!==job||job.busy)return;job.busy=true;
  try{const value=await call('migration_quarantine_resolve',job.args);receipt(value,job.args.review_id,job.choice);job.unknown=true;if(box.current())await check(box,job);}
  catch(error){if(pending!==job)return;if(error.message==='SCOPE_RECOVERY_REQUIRED'){job.unknown=true;throw error;}
   if(!job.unknown&&refused.has(error.message)){pending=null;if(box.current()){box.body.replaceChildren(e('p',reasons[error.message]||'本次审核被拒绝，请重新读取。','error'));action(box,'重新读取审核记录',()=>open(job.args.instance_id,job.args.review_id));}return;}
   job.unknown=true;if(box.current())await recovery();
  }finally{job.busy=false;}
 }
 async function check(box,job){
  const info=await base(await call('migration_quarantine_get',{instance_id:job.args.instance_id,review_id:job.args.review_id}),job.args.instance_id,job.args.review_id);if(!box.current()||pending!==job)return;
  const s=info.resolution_status;if(info.expected_record_digest!==job.args.expected_record_digest||info.expected_hold_operation_id!==job.args.expected_hold_operation_id||info.resolution!==job.choice||s?.operation_id!==job.args.operation_id||s.operation_input_digest!==job.inputDigest||s.document_digest!==job.documentDigest)throw Error('CLIENT_RESPONSE_INVALID');
  pending=null;display(box,info);message('本条身份审核已记录，知识核实、晋升和同步仍分别检查。');
 }
 async function recovery(){const box=show('核对原身份审核'),job=pending;if(!job)return;
  box.body.append(e('p','结果尚未核实。只读取原审核回执，或明确用同一请求重试；不会自动创建另一份审核。'),e('p',`操作编号：${job.args.operation_id}`));
  action(box,'只读核对原审核',async()=>{try{await check(box,job);}catch(error){if(error.message==='SCOPE_RECOVERY_REQUIRED')throw error;if(box.current())message('原审核回执尚未匹配。没有记录也不能证明在途请求已停止，请稍后核对。',true);}});
  action(box,'重试原审核请求',()=>send(box,job));
 }
 function display(box,info){
  box.body.replaceChildren(e('h3','身份审核历史回执'),e('p',`原记录：${info.legacy_id}`),e('p',`处理方式：${actions[info.resolution]}`),e('p','原文和历史完整保留；此回执不代表知识已核实、已晋升或已同步。'));
  const s=info.resolution_status;box.body.append(e('p',`操作编号：${s.operation_id}`));
  if(['historical','retract'].includes(info.resolution))box.body.append(e('p','这条资料只保留历史或已撤回使用，不会据此恢复知识检索或写回。'));
  if(!s.current_source_matches||!s.current_head_matches)box.body.append(e('p','来源或后续身份已变化，本记录只代表当时的审核，不能沿用为当前批准。','error'));
  action(box,'重新读取当前审核记录',()=>open(info.instance_id,info.review_id));
 }
 return {render,open,deactivate(){live=false;epoch++;},clear(){live=false;epoch++;pending=null;}};
}
