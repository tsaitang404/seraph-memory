import {splitCanonical} from './entity-split-ui.mjs';
const PLAN='seraph.entity-split-alias-plan/1',UNDO_PLAN='seraph.entity-split-alias-compensation-plan/1';
const APPLY='seraph.entity-split-alias-command/1',UNDO='seraph.entity-split-alias-compensation-command/1';
const SCOPE='alias_identity_partition_preserve_existing_knowledge';
const id=v=>typeof v==='string'&&v.length>0,positive=v=>Number.isSafeInteger(v)&&v>0,nonnegative=v=>Number.isSafeInteger(v)&&v>=0;
const hash=v=>typeof v==='string'&&/^[0-9a-f]{64}$/.test(v),equal=(a,b)=>splitCanonical(a)===splitCanonical(b);
const copy=v=>JSON.parse(JSON.stringify(v));
const errors={SPLIT_NO_ACTIVE_ALIAS:'此对象没有可解除的别名。知识归属更正请使用“拆分此实体的知识”。',REVISION_CONFLICT:'资料已有变化，请重新核对完整范围。',SPLIT_IDENTITY_REVIEW_REQUIRED:'审核依据与当前完整分区不匹配，或尚未独立核实。',SPLIT_ALIAS_REFERENCE_REVIEW_REQUIRED:'存在尚未支持的引用或可恢复任务。',SPLIT_NOTE_FENCING_REQUIRED:'关联笔记尚未明确保留并暂停，或暂停状态已有变化。',SPLIT_IDENTITY_DECISION_REVIEW_REQUIRED:'还需要独立核实完整身份分区。',SPLIT_KNOWLEDGE_DISPOSITION_REQUIRED:'请完整核对所有受影响知识的保留方式。',SPLIT_ALIAS_RELEASE_REQUIRED:'请选择需要解除的直接别名关系。',SPLIT_PLAN_LIMIT:'本次完整范围超出处理上限，尚不能执行。',SPLIT_NO_KNOWLEDGE_CHANGES:'当前没有需要保留解释的知识，此分支尚未开放。',SPLIT_ALIAS_PRESERVATION_REQUIRED:'本次只支持保留已有知识解释。',SPLIT_ENTITY_IDENTITY_REVIEW_REQUIRED:'部分对象身份尚未核实。',ALIAS_PARTITION_STATE_CHANGED:'解除后已有数据变更，旧撤销不能覆盖后续工作。',ALIAS_PARTITION_CHECKPOINT_REQUIRED:'旧记录缺少完整撤销检查点。',CLIENT_RESPONSE_INVALID:'返回的范围、版本或回执不匹配。',FORBIDDEN:'当前账号没有这项权限。',INSUFFICIENT_SCOPE:'当前凭据没有这项权限。',NOT_FOUND:'当前记录不可用。'};
const rejected=new Set(['REVISION_CONFLICT','SPLIT_REVIEW_REQUIRED','SPLIT_IDENTITY_REVIEW_REQUIRED','INPUT_INVALID','FORBIDDEN','INSUFFICIENT_SCOPE','NOT_FOUND','OPERATION_REUSED','CREDENTIAL_CONTENT','REVIEW_CONFIRMATION_REQUIRED','ALIAS_PARTITION_COMPENSATION_BLOCKED']);
const NOTE_CHOICE='保留全部关联笔记的原绑定和内容，并暂停同步（撤销后仍暂停）';
function invalid(){throw Error('CLIENT_RESPONSE_INVALID');}
function inspectNotes(p,args,members){
 const n=p.note_obligations,preserve=args.preserve_notes===true;
 if(args.preserve_notes!==undefined&&typeof args.preserve_notes!=='boolean'||n?.schema!=='seraph.alias-partition-note-obligations/1'||!Array.isArray(n.notes)||n.notes.length>128||n.notes_checked!==n.notes.length||n.preservation_confirmed!==preserve||n.execution_supported!==preserve||n.projection_complete!==!!args.decisions||!hash(n.fingerprint)||!hash(n.original_inventory_fingerprint)||n.note_rebinding_required!==false||n.identity_projection_only!==true||['write_fences_installed','bindings_changed','baselines_changed','notes_deleted','primary_chosen','synchronization_resumed','remote_observation_performed','authorization_granted'].some(k=>n[k]!==false))invalid();
 const seen=new Set(),targets=new Set(),projected=new Map((p.projected_groups||[]).flatMap(g=>g.member_ids.map(key=>[key,g.canonical_entity_id])));
 for(const note of n.notes){if(!note||typeof note!=='object'||Array.isArray(note))invalid();const pair=splitCanonical([note.instance_id,note.note_id]);
  if(!id(note.mapping_id)||seen.has(note.mapping_id)||targets.has(pair)||!id(note.instance_id)||!id(note.note_id)||!members.has(note.entity_id)||!positive(note.mapping_revision)||!nonnegative(note.pause_revision)||typeof note.current_pause_active!=='boolean'||typeof note.current_sync_write_blocked!=='boolean'||!hash(note.current_pause_state_digest)||!hash(note.current_identity_status_digest)||['document_json','remote_revision','manual_hash'].some(k=>!hash(note.baseline_fingerprints?.[k]))||note.binding_event_id!==null&&!id(note.binding_event_id)||!id(note.current_canonical_entity_id)||!members.has(note.current_canonical_entity_id)||note.current_pause_active&&note.pause_revision===0||note.current_canonical_entity_id!==members.get(note.entity_id).current_canonical_id||note.disposition!==(preserve?'preserve_paused':'undecided')||note.required_disposition!=='retain_original_binding_and_pause'||note.planned_write_fence_required!==true)invalid();
  if(args.decisions?(note.projected_canonical_entity_id!==projected.get(note.entity_id)||note.identity_will_change!==(note.current_canonical_entity_id!==note.projected_canonical_entity_id)):(note.projected_canonical_entity_id!==null||note.identity_will_change!==null))invalid();
  seen.add(note.mapping_id);targets.add(pair);
 }
 if(p.execution_available&&n.notes.length&&!preserve)invalid();
}
export function inspectAliasPlan(p,args,scope){
 if(p?.schema!==PLAN||p.scope_id!==scope||p.execution_scope!==SCOPE||!hash(p.plan_digest)||!hash(p.core_plan_digest)||p.authorization_granted!==false||p.full_split_complete!==false||p.explicit_confirmation_required!==true||!Array.isArray(p.blockers)||!p.blockers.every(id)||p.execution_available!==(p.blockers.length===0)||p.public_write_available!==p.execution_available||!Array.isArray(p.members)||!p.members.length||p.members.length>1024||new Set(p.members.map(m=>m.entity_id)).size!==p.members.length)invalid();
 const members=new Map(p.members.map(m=>[m.entity_id,m]));
 if(!members.has(args.source_entity_id)||members.get(args.source_entity_id).entity_revision!==args.expected_source_revision||p.members.some(m=>!id(m.entity_id)||!positive(m.entity_revision)||!nonnegative(m.redirect_revision)||!hash(m.key_inventory_fingerprint)||typeof p.entity_names?.[m.entity_id]!=='string'||m.direct_target_id!==null&&!members.has(m.direct_target_id)))invalid();
 if(!Array.isArray(p.normalized_targets)||!p.normalized_targets.length||p.normalized_targets.length>64||new Set(p.normalized_targets.map(t=>t.entity_id)).size!==p.normalized_targets.length||p.normalized_targets.some(t=>t.entity_id===args.source_entity_id||!members.has(t.entity_id)||members.get(t.entity_id).entity_revision!==t.expected_revision)||args.targets&&!equal(args.targets,p.normalized_targets))invalid();
 if(!Array.isArray(p.decisions)||!Array.isArray(p.historical_impact?.revisions)||typeof p.historical_impact.projection_complete!=='boolean'||p.historical_impact.projection_complete!==!!args.decisions||p.historical_impact.revisions.length>1000||!Array.isArray(p.knowledge_disposition?.plans))invalid();
 if(!args.decisions&&p.projected_groups!==null)invalid();
 const revisions=p.historical_impact.revisions,keys=revisions.map(r=>splitCanonical([r.assertion_id,r.revision]));
 if(new Set(keys).size!==keys.length||revisions.some(r=>!id(r.assertion_id)||!positive(r.revision)||!hash(r.body_fingerprint)||(p.historical_impact.projection_complete?typeof r.canonical_interpretation_changes!=='boolean':r.canonical_interpretation_changes!==null)||r.acceptance_head_revision!==null&&!nonnegative(r.acceptance_head_revision)))invalid();
 if(args.decisions){if(p.decisions.length!==members.size||args.decisions.length!==members.size||!equal([...args.decisions].sort((a,b)=>a.entity_id.localeCompare(b.entity_id)),p.decisions))invalid();
  const choices=new Map(p.decisions.map(d=>[d.entity_id,d]));if(choices.size!==members.size)invalid();
  for(const [key,m] of members){const d=choices.get(key);if(!d||d.expected_entity_revision!==m.entity_revision||d.expected_redirect_revision!==m.redirect_revision||d.expected_keys_fingerprint!==m.key_inventory_fingerprint||!['retain_redirect_edge','release_alias'].includes(d.action)||d.action==='release_alias'&&m.direct_target_id===null)invalid();}
  if(!Array.isArray(p.projected_groups))invalid();const projected=new Map();for(const group of p.projected_groups){if(!id(group.canonical_entity_id)||!Array.isArray(group.member_ids)||!group.member_ids.includes(group.canonical_entity_id))invalid();for(const key of group.member_ids){if(projected.has(key)||!members.has(key))invalid();projected.set(key,group.canonical_entity_id);}}
  if(projected.size!==members.size)invalid();for(const key of members.keys()){let root=key;const seen=new Set();while(choices.get(root).action!=='release_alias'&&members.get(root).direct_target_id!==null){if(seen.has(root)||seen.size>=32)invalid();seen.add(root);root=members.get(root).direct_target_id;}if(projected.get(key)!==root)invalid();}
 }
 if(p.execution_available&&(p.identity_review?.reviewed!==true||p.knowledge_disposition.decisions_complete!==true||!args.knowledge_dispositions||(p.knowledge_disposition.plans.length===0&&p.identity_only!==true)||p.knowledge_disposition.plans.length!==revisions.filter(r=>r.canonical_interpretation_changes).length||p.knowledge_disposition.plans.some(k=>k.action!=='preserve_current_interpretation')||!equal(args.knowledge_dispositions.map(k=>[k.assertion_id,k.assertion_revision]).sort(),p.knowledge_disposition.plans.map(k=>[k.assertion_id,k.assertion_revision]).sort())))invalid();
 inspectNotes(p,args,members);
 return p;
}

export function createEntityAliasSplitUI({call,request,scopeId,element:e,button,modal,message}){
 let epoch=0,pending=null;
 // The injected account/scope session owns scope_id and checks navigation both
 // before dispatch and after replies. Do not bypass or duplicate that envelope.
 const invoke=(name,args)=>call(name,args);
 const show=title=>{const token=++epoch,box=modal(title);return {body:box.body,current:()=>token===epoch&&box.current()};};
 function action(box,label,fn){let busy=false;const b=button(label,async()=>{if(busy||!box.current()||!box.body.contains(b))return;busy=true;b.disabled=true;try{await fn();}catch(error){if(error.message==='SCOPE_RECOVERY_REQUIRED')throw error;if(box.current())message(errors[error.message]||'操作未完成，请核对当前资料。',true);}finally{busy=false;if(box.current())b.disabled=false;}});b.type='button';box.body.append(b);return b;}
 function field(box,label,type='text'){const wrap=e('label',label),node=e(['textarea','select'].includes(type)?type:'input');if(!['textarea','select'].includes(type))node.type=type;node.setAttribute('aria-label',label);wrap.append(node);box.body.append(wrap);return node;}
 async function protect(box,fn,retry=null){try{return await fn();}catch(error){if(error.message==='SCOPE_RECOVERY_REQUIRED')throw error;if(box.current()){box.body.append(e('p',errors[error.message]||'读取未完成，请重新核对。','error'));message(errors[error.message]||'读取未完成，请重新核对。',true);if(retry)action(box,'重新核对审核来源',retry);action(box,'查看别名拆分记录',history);}}}
 function blockers(box,p){for(const code of p.blockers)box.body.append(e('p',errors[code]||'还有未完成的审核条件，暂不能执行。','muted'));}
 function noteOverview(box,p){const notes=p.note_obligations.notes;if(!notes.length)return;
  box.body.append(e('h3',`关联笔记 · ${notes.length} 篇`),e('p',p.note_obligations.preservation_confirmed?'全部笔记保留原绑定、正文和同步基线；拆分时暂停同步，撤销后仍暂停。':'需明确保留并暂停全部关联笔记，才可执行拆分。','notice'));
  for(const n of notes){const card=e('article',undefined,'history-row');card.append(e('h3',n.note_id),e('p',`笔记库：${n.instance_id} · 原绑定：${p.entity_names[n.entity_id]}`),e('p',`当前规范对象：${p.entity_names[n.current_canonical_entity_id]}`),e('p',`拆分后规范对象：${n.projected_canonical_entity_id===null?'尚未选择完整分组':p.entity_names[n.projected_canonical_entity_id]}`),e('p',`当前显式暂停：${n.current_pause_active?'是':'否'} · 绑定与同步基线保持不变`));box.body.append(card);}
 }
 function overview(box,p){box.body.append(e('p','解除的是别名身份关系。已有知识仍保留原解释、评分和 L3 接受记录；不会自动分配给新对象。','notice'));
  noteOverview(box,p);
  for(const group of p.projected_groups||[]){const card=e('article',undefined,'history-row');card.append(e('h3',`分组：${p.entity_names[group.canonical_entity_id]}`));for(const key of group.member_ids)card.append(e('p',`${p.entity_names[key]} · ${key}`));box.body.append(card);}
  if(p.historical_impact.projection_complete&&!p.historical_impact.revisions.some(r=>r.canonical_interpretation_changes))box.body.append(e('p','完整盘点未发现需要改变解释的知识版本，已有知识保持不变。','notice'));
  for(const r of p.historical_impact.revisions.filter(r=>r.canonical_interpretation_changes)){const card=e('article',undefined,'history-row');card.append(e('h3',`保留知识 ${r.assertion_id} · 第 ${r.revision} 版`),e('p',`${r.current?'当前 L2':'历史版本'}${r.currently_accepted?' · L3 已采信':''} · 保留原解释`));
   for(const endpoint of r.endpoints||[])card.append(e('p',`${endpoint.field==='subject_id'?'主体':'关联对象'}保留为：${p.entity_names[endpoint.before_canonical_id]||endpoint.before_canonical_id}（原记录：${p.entity_names[endpoint.stored_entity_id]||endpoint.stored_entity_id}）`));
   action({body:card,current:()=>box.current()&&box.body.contains(card)},'查看这条知识',async()=>{const v=await invoke('knowledge_detail',{assertion_id:r.assertion_id,assertion_revision:r.revision});if(!box.current()||!box.body.contains(card))return;if(v?.record?.assertion_id!==r.assertion_id||v.record.revision!==r.revision||typeof v.record.body?.text!=='string')invalid();card.append(e(v.protected_content?'p':'pre',v.protected_content?'来源受保护，不能用于本次核实。':v.record.body.text));});box.body.append(card);}
 }
 async function open(seed=null){if(pending)return recovery();const box=show('解除实体别名');
  if(!seed){let after='',busy=false;const seen=new Set();const next=action(box,'继续读取对象',load);async function load(){if(busy)return;busy=true;try{const page=await request('/api/entities?scope='+encodeURIComponent(scopeId)+'&after='+encodeURIComponent(after));if(!box.current())return;if(!Array.isArray(page?.items)||page.items.length>50||page.items.some(v=>!id(v.id)||typeof v.name!=='string'||!positive(v.current_revision))||page.next_after!==null&&!id(page.next_after))invalid();for(const v of page.items){if(seen.has(v.id))invalid();seen.add(v.id);action(box,v.name,()=>open(v.id));}if(page.next_after===after)invalid();after=page.next_after;next.hidden=!after;}finally{busy=false;}}await protect(box,load);return;}
  return protect(box,async()=>{
  const entity=await invoke('entity_get',{entity_id:seed});if(!box.current())return;if(entity?.entity_id!==seed||!positive(entity.current_revision))invalid();
  const base={source_entity_id:seed,expected_source_revision:entity.current_revision};const p=inspectAliasPlan(await invoke('entity_split_alias_preview',base),base,scopeId);if(!box.current())return;
  noteOverview(box,p);
  box.body.append(e('p','逐一选择保留或解除直接别名关系；子别名会跟随原父对象一起归组。'));
  const inputs=[];for(const m of p.members){const card=e('article',undefined,'history-row'),part={body:card,current:()=>box.current()&&box.body.contains(card)};card.append(e('h3',p.entity_names[m.entity_id]),e('p',m.direct_target_id?`当前指向：${p.entity_names[m.direct_target_id]}`:'当前为独立对象'));
   const native=field(part,`别名处置 ${m.entity_id}`,'select');
   for(const [value,label] of [['retain_redirect_edge','保留当前直接关系'],...(m.direct_target_id?[['release_alias','解除这条别名关系']]:[])]){const option=e('option',label);option.value=value;native.append(option);}native.value='retain_redirect_edge';inputs.push({member:m,input:native});box.body.append(card);}
  const preserve=field(box,'保留全部已有知识的原解释、评分和 L3 记录','checkbox');
  const preserveNotes=p.note_obligations.notes.length?field(box,NOTE_CHOICE,'checkbox'):null;
  action(box,'检查别名分组',async()=>{if(!preserve.checked||!inputs.some(v=>v.input.value==='release_alias')){message('请选择至少一条别名，并确认保留已有知识。',true);return;}
   if(preserveNotes&&!preserveNotes.checked){message('请确认保留并暂停全部关联笔记。',true);return;}
   message('');
   const args={...base,targets:p.normalized_targets,decisions:inputs.map(({member:m,input})=>({entity_id:m.entity_id,expected_entity_revision:m.entity_revision,expected_redirect_revision:m.redirect_revision,expected_keys_fingerprint:m.key_inventory_fingerprint,action:input.value})).sort((a,b)=>a.entity_id.localeCompare(b.entity_id))};
   if(preserveNotes)args.preserve_notes=true;
   const projected=inspectAliasPlan(await invoke('entity_split_alias_preview',args),args,scopeId);if(!box.current())return;
   args.knowledge_dispositions=projected.historical_impact.revisions.filter(r=>r.canonical_interpretation_changes).map(r=>({assertion_id:r.assertion_id,assertion_revision:r.revision,expected_body_fingerprint:r.body_fingerprint,expected_acceptance_revision:r.acceptance_head_revision||0,action:'preserve_current_interpretation'}));await review(args);});});
 }
 async function review(args){const box=show('核对别名拆分依据');return protect(box,async()=>{const p=inspectAliasPlan(await invoke('entity_split_alias_preview',args),args,scopeId);if(!box.current())return;overview(box,p);blockers(box,p);
  const template=p.identity_review?.review_template;if(template){const details=e('details'),summary=e('summary','查看完整身份审核模板');details.append(summary,e('pre',JSON.stringify(template,null,2)));box.body.append(details);}
  box.body.append(e('p','使用已独立核实、与完整模板匹配的现有来源。复制模板不代表完成审核。','muted'));
  const source=field(box,'独立身份审核来源编号'),version=field(box,'审核来源版本','number');source.value=args.decision_source_id||'';version.value=String(args.decision_source_revision||1);
  if(p.execution_available){source.disabled=true;version.disabled=true;action(box,'继续确认解除别名',()=>confirm(copy(args),p));}
  else action(box,'核对独立审核依据',async()=>{const key=source.value.trim(),v=Number(version.value);if(!key||!positive(v)){message('请填写现有来源编号和版本。',true);return;}await review({...args,decision_source_id:key,decision_source_revision:v});});
 },()=>{const {decision_source_id,decision_source_revision,...base}=args;return review(base);});
 }
 function inspectRecord(record,request,undo=false,context=null){const expected=Object.fromEntries(Object.entries(request).filter(([k])=>k!=='operation_id'));
  if(record?.schema!==(undo?UNDO:APPLY)||record.scope_id!==scopeId||record.operation_id!==request.operation_id||!id(record.principal_id)||!equal(record.request,expected)||record.history_retained!==true||record.knowledge_reassigned!==false||record.registration_keys_changed!==false||record.identity_attestations_transferred!==false||record.full_split_complete!==false||record.execution_scope!==SCOPE||!positive(undo?record.aliases_restored:record.aliases_released))invalid();
  if(!undo&&(record.aliases_released!==request.decisions.filter(d=>d.action==='release_alias').length||record.preserved_versions!==request.knowledge_dispositions.length||context&&!equal(record.projected_groups,context.projected_groups)))invalid();
  if(!undo&&request.preserve_notes===true||record.notes_preserved!==undefined||context?.notes_preserved!==undefined){if(!nonnegative(record.notes_preserved)||record.notes_preserved>128||record.synchronization_resumed!==false||context?.notes_preserved!==undefined&&record.notes_preserved!==context.notes_preserved)invalid();}
  if(!undo&&request.preserve_notes!==true&&record.notes_preserved!==undefined)invalid();
  if(undo&&context&&record.aliases_restored!==context.aliases)invalid();return record;
 }
 async function submit(box,name,args,undo=false,context=null){if(pending)return;const ticket=pending={name,args:copy(args),undo,context:copy(context)};try{const record=inspectRecord(await invoke(name,ticket.args),ticket.args,undo,ticket.context);if(pending===ticket)pending=null;if(box.current())receipt(record);}catch(error){if(rejected.has(error.message)){if(pending===ticket)pending=null;throw error;}if(box.current())recovery();}}
 function confirm(args,p){const box=show('确认解除别名');overview(box,p);const reason=field(box,'解除别名原因（请勿填写凭据）','textarea'),check=field(box,'已核对全部分组及历史知识保留范围','checkbox');
  action(box,'确认解除别名',async()=>{if(!reason.value.trim()||!check.checked){message('请填写原因并确认完整范围。',true);return;}await submit(box,'entity_split_alias_apply',{...args,plan_digest:p.plan_digest,reason:reason.value.trim(),operation_id:crypto.randomUUID(),confirm_release:true},false,{projected_groups:p.projected_groups,...(args.preserve_notes?{notes_preserved:p.note_obligations.notes_checked}:{})});});
 }
 function recovery(){const ticket=pending,box=show('核对别名操作结果');if(!ticket){box.body.append(e('p','没有待核对请求。'));return;}box.body.append(e('p','结果尚未确认。先读取同一操作的回执，避免重复处置。','notice'),e('p',ticket.args.operation_id));
  action(box,'读取本次操作回执',async()=>{const value=await invoke('entity_split_alias_get',{operation_id:ticket.args.operation_id});if(!box.current())return;if(value?.historical_record_only!==true||value.current_eligibility_checked!==false||value.authorization_granted!==false)invalid();const record=inspectRecord(value.record,ticket.args,ticket.undo,ticket.context);if(pending===ticket)pending=null;receipt(record);});
  action(box,'按原请求重试',async()=>{if(pending!==ticket)return;try{const record=inspectRecord(await invoke(ticket.name,ticket.args),ticket.args,ticket.undo,ticket.context);if(pending===ticket)pending=null;if(box.current())receipt(record);}catch(error){if(rejected.has(error.message)){pending=null;throw error;}if(box.current())message('仍未确认结果，请继续读取原回执。',true);}});
 }
 function receipt(record){const box=show(record.schema===APPLY?'别名已解除 · 历史记录':'原别名关系已恢复 · 历史记录');box.body.append(e('p',record.schema===APPLY?`已解除 ${record.aliases_released} 条别名，已有知识解释和 L3 保留。`:`已恢复 ${record.aliases_restored} 条原直接关系，释放记录和知识锚保留。`),e('p','这是历史结果，撤销资格需要重新核对。','muted'));
  if(record.notes_preserved!==undefined)box.body.append(e('p',`本次保留 ${record.notes_preserved} 篇关联笔记的原绑定、内容和基线；操作没有恢复同步，撤销后仍保留暂停。此为历史结果，当前暂停状态需另行核对。`,'notice'));
  if(record.schema===APPLY)action(box,'核对别名撤销条件',()=>undoReview(record));action(box,'查看别名拆分记录',history);
 }
 async function undoReview(record){const box=show('核对别名撤销条件'),args={original_operation_id:record.operation_id,original_principal_id:record.principal_id};return protect(box,async()=>{const p=await invoke('entity_split_alias_compensation_preview',args);if(!box.current())return;
  if(p?.schema!==UNDO_PLAN||p.scope_id!==scopeId||p.original_operation_id!==record.operation_id||p.original_principal_id!==record.principal_id||p.authorization_granted!==false||!hash(p.plan_digest)||!Array.isArray(p.blockers)||p.execution_available!==(p.blockers.length===0)||!Array.isArray(p.restorations))invalid();
  blockers(box,p);if(!p.execution_available)return;box.body.append(e('p','恢复原直接别名关系；知识解释、评分、接受记录和历史均保留。当前空间的数据变化，以及全局身份、权限或结构变化，会使旧计划失效；旧回执仍可能受其他空间活动影响。','notice'));
  if(record.notes_preserved!==undefined)box.body.append(e('p',`保留 ${record.notes_preserved} 篇笔记的暂停；本次撤销不会自动恢复同步。`,'notice'));
  for(const r of p.restorations){if(!id(r.source_id)||!id(r.target_id)||!positive(r.expected_redirect_revision))invalid();box.body.append(e('p',`${r.source_id} → ${r.target_id}`));}
  const reason=field(box,'恢复原别名关系的原因','textarea'),check=field(box,'确认恢复完整原始别名关系','checkbox');action(box,'确认恢复原别名关系',async()=>{if(!reason.value.trim()||!check.checked){message('请填写原因并确认全部恢复关系。',true);return;}await submit(box,'entity_split_alias_compensate',{...args,plan_digest:p.plan_digest,reason:reason.value.trim(),operation_id:crypto.randomUUID(),confirm_compensation:true},true,{aliases:p.restorations.length,...(record.notes_preserved!==undefined?{notes_preserved:record.notes_preserved}:{})});});});
 }
 async function history(){const box=show('别名拆分与撤销记录');let after='',busy=false;const seen=new Set();box.body.append(e('p','读取已核验的原生历史；列表不会代替当前撤销检查。','muted'));const next=action(box,'继续读取别名记录',load);
  async function load(){if(busy)return;busy=true;try{const page=await invoke('entity_split_alias_list',{after,limit:25});if(!box.current())return;if(page?.historical_record_only!==true||page.authorization_granted!==false||!Array.isArray(page.items)||page.items.length>25||typeof page.has_more!=='boolean'||page.has_more&&!id(page.next_after)||!page.has_more&&page.next_after!==null)invalid();
   for(const r of page.items){if(!id(r.principal_id)||!id(r.operation_id)||!r.request)invalid();inspectRecord(r,{...r.request,operation_id:r.operation_id},r.schema===UNDO);const key=splitCanonical([r.principal_id,r.operation_id]);if(seen.has(key))invalid();seen.add(key);const card=e('article',undefined,'history-row'),part={body:card,current:()=>box.current()&&box.body.contains(card)};card.append(e('h3',r.schema===APPLY?'解除别名':'恢复原别名关系'),e('p',r.operation_id));action(part,'查看这次别名操作',()=>receipt(r));box.body.append(card);}if(page.next_after===after&&page.has_more)invalid();after=page.next_after;next.hidden=!page.has_more;
  }finally{busy=false;}}await protect(box,load);
 }
 return {open,history};
}
