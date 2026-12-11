import {equalReviewValue as same} from './endpoint-review-selection-ui.mjs';
/* Existing imported notes and mappings. Browsing never observes or writes a note. */
import {createTriliumOnboardingUI} from './trilium-onboarding-ui.mjs';
const REASONS={MAPPING_NOT_CANONICAL:'笔记仍绑定变更前的实体',COMPONENT_IDENTITY_REVIEW_REQUIRED:'实体身份尚未核实',COMPONENT_TYPE_REVIEW_REQUIRED:'实体类型需要核对',COMPONENT_REVIEW_STALE:'实体或分组已有变化，原复核已失效',MULTIPLE_NOTES_REQUIRE_SELECTION:'有多篇竞争笔记，需要先明确保留关系',NOTE_REVIEW_MISSING:'现有笔记尚未完成复核',NOTE_BINDING_CHANGED:'笔记身份决策已有变化',CONNECTION_CHANGED:'连接配置已有变化',DECISION_EVIDENCE_UNAVAILABLE:'复核依据已失效或尚未独立核实',NATIVE_CONFIRMATION_REQUIRED:'缺少完整的原生确认记录',SYNCHRONIZATION_IN_FLIGHT:'仍有结果未明的交付',ACCEPTED_ENDPOINT_REVIEW_REQUIRED:'已采信知识仍引用变更前的实体',IDENTITY_REVIEW_NOT_REQUIRED:'当前笔记不需要身份复核',NOTE_BINDING_REVIEW_REQUIRED:'笔记绑定需要先核对',UNAVAILABLE_ACCEPTED_KNOWLEDGE:'已采信知识存在待核实内容'};
Object.assign(REASONS,{NOTE_SYNCHRONIZATION_PAUSED:'此笔记已明确暂停同步，可在逐笔记暂停中管理。',NOTE_PRESERVED_PAUSED:'这篇副笔记保留原内容并暂停同步',NOTE_SELECTION_INPUTS_CHANGED:'主笔记选择的依据已有变化，请重新核对',NOTE_SELECTION_IDENTITY_REVIEW_REQUIRED:'已保留人工修改，新的实体身份需要复核'});
const STATES={staged:'待发送',attempted:'已尝试，结果待核对',confirmed:'已有历史确认',cancelled:'已取消'};
const ERRORS={TRILIUM_HOST_READ_DISABLED:'服务端尚未启用笔记读取。',TRILIUM_DELIVERY_DISABLED:'服务端尚未启用笔记写入。',TRILIUM_IDENTITY_REVIEW_EXISTS:'已有待处理复核，请刷新并复用原记录。',TRILIUM_IDENTITY_REMOTE_CHANGED:'原笔记已有未同步修改，请先核对，当前未覆盖它。',IDENTITY_REVIEW_REQUIRED:'身份、依据或笔记关系仍需核对。',REVISION_CONFLICT:'资料已有变化，请刷新后重新复核。',TRILIUM_IDENTITY_REVIEW_NOT_CANCELLABLE:'已尝试的记录不能直接取消，请重新观察并核对。',INSUFFICIENT_SCOPE:'当前账号没有此操作所需权限。',FORBIDDEN:'当前账号没有此操作所需权限。'};
Object.assign(ERRORS,{TRILIUM_TEMPLATE_EXISTS:'这篇笔记已有同步内容，可选择“已有同步内容，检查后直接绑定”。',TRILIUM_TEMPLATE_MISSING:'这篇笔记尚无同步内容，请先准备接入计划。',TRILIUM_ADOPTION_EXISTS:'已有接入计划，请关闭并刷新已有笔记列表后复用。',TRILIUM_ADOPTION_STALE:'平台资料已有变化，请核对原计划，不要发送旧内容。',TRILIUM_ATTEMPT_UNRESOLVED:'先前交付结果尚未明确，请复用原计划并重新观察。',TRILIUM_BASELINE_MISMATCH:'笔记与平台的同步内容不一致，请先核对差异。',TRILIUM_WRITES_DISABLED:'现有连接未启用写入，请在插件配置核对。'});
export function createTriliumSyncUI({view,call,element:e,button,message,navigate}){
 let generation=0;const dialogs=new Set(),controls=new Set();let busy=null,latest=null;
 const active=g=>g===generation;
 function deactivate(){generation++;for(const d of dialogs){d.close();d.remove();}dialogs.clear();controls.clear();latest=null;}
 function modal(title,g){for(const old of dialogs){old.context.superseded=true;old.close();old.remove();}dialogs.clear();const d=e('dialog',undefined,'knowledge-dialog'),body=e('div'),box={body,superseded:false};box.current=()=>active(g)&&d.open&&!d.removed&&d.contains(body);box.current.owner=box;d.context=box;latest=box;dialogs.add(d);d.append(e('h2',title),body,button('关闭',()=>{d.close();d.remove();dialogs.delete(d);if(latest===box)latest=null;}));view.append(d);d.showModal();return box;}
 function updateBusy(){for(const row of controls)row.node.disabled=busy===generation||!row.current();}
 function action(parent,label,current,fn){const b=button(label,async()=>{if(!current()||!view.contains(b)||busy===generation)return;const ticket=generation;busy=ticket;updateBusy();try{await fn();}catch(error){if(error.message==='SCOPE_RECOVERY_REQUIRED')throw error;if(active(ticket)&&(current()||current.owner?.superseded&&latest?.current())){const text=ERRORS[error.message]||'操作未完成，请核对权限或刷新当前记录。';message(text,true);[...dialogs].filter(d=>d.open).at(-1)?.children[1]?.append(e('p',text,'error'));}}finally{if(busy===ticket)busy=null;updateBusy();}});controls.add({node:b,current});parent.append(b);updateBusy();return b;}
 function field(parent,label,type='text'){const l=e('label',label),n=e(type==='textarea'?'textarea':'input');if(type!=='textarea')n.type=type;n.setAttribute('aria-label',label);l.append(n);parent.append(l);return n;}
 const digest=v=>typeof v==='string'&&/^[0-9a-f]{64}$/.test(v);
 function requireReview(value,mapping){if(value?.mapping_id!==mapping||typeof value.review_id!=='string'||!digest(value.content_digest)||!Object.hasOwn(STATES,value.state))throw Error('CLIENT_RESPONSE_INVALID');return value;}
 async function render(){const g=++generation;const header=e('section',undefined,'card');header.append(e('h2','知识同步'),e('p','复用现有 Trilium 笔记。这里先核对身份和历史；查看页面不会连接笔记服务，也不会改动笔记。'));view.append(header);if(navigate)action(header,'插件配置',()=>active(g),()=>navigate('plugins'));
  action(header,'接入已有笔记',()=>active(g),()=>onboarding.open(g));
  if(navigate)action(header,'迁移身份审核',()=>active(g),()=>navigate('migration-review'));
  const rows=e('div');view.append(rows);let after='';const more=button('加载更多笔记',load);view.append(more);
  async function load(){if(!active(g))return;const result=await call('trilium_mapping_list',{after,limit:25});if(!active(g))return;if(!Array.isArray(result.items))throw Error('CLIENT_RESPONSE_INVALID');for(const item of result.items){const card=e('article',undefined,'card');card.append(e('h3',item.name),e('p',`笔记 ${item.note_id} · 映射第 ${item.mapping_revision} 版`));action(card,'同步状态与复核',()=>active(g),()=>detail(item.mapping_id,g));rows.append(card);}after=result.next_after||'';more.hidden=!result.has_more;if(!rows.children.length)rows.append(e('p','当前空间还没有已绑定的知识笔记。请在插件配置中核对现有绑定。'));}
  await load();
 }
 async function detail(mapping,g){const box=modal('同步状态与复核',g);let status;
  async function refresh(){const value=await call('trilium_sync_identity_status',{mapping_id:mapping});if(!box.current())return;if(value?.mapping_id!==mapping||!Number.isInteger(value.mapping_revision)||value.mapping_revision<1||typeof value.resume_eligible!=='boolean'||!Array.isArray(value.reasons))throw Error('CLIENT_RESPONSE_INVALID');status=value;box.body.replaceChildren(e('h3',value.resume_eligible?'身份条件已满足':'同步已暂停'),e('p',`笔记 ${value.note_id} · 映射第 ${value.mapping_revision} 版`),e('p','身份条件满足后，工作器仍需现有权限、服务开关和新观察；历史回执不代表此刻远端已同步。'));
   for(const reason of value.reasons)box.body.append(e('p',REASONS[reason]||'需要进一步核对当前同步条件'));
   if(value.note_role)box.body.append(e('p',value.note_role.mapping_role==='primary'?'当前角色：主同步笔记':value.note_role.mapping_role==='preserve_paused'?'当前角色：保留并暂停的副笔记':'当前笔记选择需要重新核对'));
   action(box.body,'刷新当前状态',box.current,refresh);action(box.body,'管理逐笔记暂停',box.current,()=>pause(status,g));action(box.body,'核对身份变更',box.current,()=>preview(status,g));action(box.body,'管理主同步笔记',box.current,()=>choices(status,g));
   const history=e('section');box.body.append(history);history.append(e('h3','复核记录'));let cursor=null;
   const more=button('加载更早复核',async()=>{if(box.current())await load();});history.append(more);
   async function load(){try{const result=await call('trilium_identity_review_list',{mapping_id:mapping,limit:25,...(cursor?{after:cursor}:{})});if(!box.current()||status!==value)return;for(const row of result.items){const line=e('section',undefined,'section-gap');line.append(e('p',STATES[row.state]||'待核对'));if(Number.isFinite(row.created_at))line.append(e('p',new Date(row.created_at*1000).toLocaleString(),'muted'));action(line,'查看这次复核',box.current,()=>review(row.review_id,mapping,g));history.append(line);}cursor=result.cursor;more.hidden=!result.has_more;if(!result.items.length&&!cursor)history.append(e('p','暂无复核记录。'));}catch(error){if(error.message==='SCOPE_RECOVERY_REQUIRED')throw error;if(box.current()){more.hidden=true;history.append(e('p','复核记录读取失败，可能需要管理员权限。'));}}}
   await load();
  }await refresh();
 }
 async function choices(status,g){
  const box=modal('管理主同步笔记',g),plan=await call('trilium_identity_review_preview',{mapping_id:status.mapping_id,expected_revision:status.mapping_revision});if(!box.current())return;
  if(plan?.mapping?.id!==status.mapping_id||plan.mapping.revision!==status.mapping_revision||typeof plan.canonical_entity_id!=='string'||typeof plan.mapping.instance_id!=='string')throw Error('CLIENT_RESPONSE_INVALID');
  const candidates=plan.note_selection?.candidates;
  if(!Array.isArray(candidates)||candidates.length<2){box.body.append(e('p','当前没有多篇竞争笔记，无需选择主笔记。'));return;}
  const ids=new Set();for(const row of candidates){if(typeof row.mapping_id!=='string'||!row.mapping_id||typeof row.note_id!=='string'||!row.note_id||!Number.isInteger(row.mapping_revision)||row.mapping_revision<1||ids.has(row.mapping_id))throw Error('CLIENT_RESPONSE_INVALID');ids.add(row.mapping_id);}
  const state=await call('trilium_note_selection_get',{canonical_entity_id:plan.canonical_entity_id,instance_id:plan.mapping.instance_id});if(!box.current())return;
  if(state?.canonical_entity_id!==plan.canonical_entity_id||state.instance_id!==plan.mapping.instance_id||!Number.isInteger(state.revision)||state.revision<0||(state.revision===0?state.selection!==null:state.selection?.revision!==state.revision||!['select','cancel'].includes(state.selection.action)))throw Error('CLIENT_RESPONSE_INVALID');
  box.body.append(e('p','请选择实际要同步的一篇现有笔记。其余笔记与历史原样保留并暂停，不合并正文、不删除笔记。保存选择不会发送改写，还需单独完成身份复核。'),e('p',state.selection?.action==='select'?`已记录主笔记：${candidates.find(row=>row.mapping_id===state.selection.preferred_mapping_id)?.note_id||'原选择需要重新核对'}`:'当前没有生效的主笔记选择'));
  for(const row of candidates){const card=e('section',undefined,'section-gap');card.append(e('p',`笔记 ${row.note_id} · 同步版本 ${row.mapping_revision}`));action(card,`设为主笔记：${row.note_id}`,box.current,()=>preview(status,g,{preferred:row.mapping_id,revision:state.revision,root:plan.canonical_entity_id,instance:plan.mapping.instance_id}));box.body.append(card);}
  if(state.selection?.action==='select'){
   const reason=field(box.body,'取消主笔记选择的原因','textarea'),checked=field(box.body,'确认取消选择，所有竞争笔记暂停','checkbox');let args=null;
   action(box.body,'取消主笔记选择',box.current,async()=>{if(!args){if(!checked.checked||!reason.value.trim()){message('请填写取消原因，并确认所有竞争笔记暂停。',true);return;}args={canonical_entity_id:plan.canonical_entity_id,instance_id:plan.mapping.instance_id,expected_selection_revision:state.revision,reason:reason.value.trim(),operation_id:crypto.randomUUID(),confirm_cancel:true};reason.disabled=checked.disabled=true;}
    const saved=await call('trilium_note_selection_cancel',args);if(!box.current())return;
    if(saved?.canonical_entity_id!==plan.canonical_entity_id||saved.instance_id!==plan.mapping.instance_id||saved.action!=='cancel'||saved.revision!==state.revision+1||saved.preferred_mapping_id!==null)throw Error('CLIENT_RESPONSE_INVALID');
    message('主笔记选择已取消，笔记和历史保留。');await detail(status.mapping_id,g);
   });
  }
 }
 function pauseState(value,mapping,version=null){
  if(value?.schema!=='seraph.trilium-sync-pause/1'||value.mapping_id!==mapping||!Number.isSafeInteger(value.mapping_revision)||value.mapping_revision<1||version!==null&&value.mapping_revision!==version||!Number.isSafeInteger(value.revision)||value.revision<0||typeof value.paused!=='boolean'||value.synchronization_enabled!==false||value.bindings_changed!==false||value.baselines_changed!==false||value.remote_observation_performed!==false||value.remote_attempts_cancelled!==false)throw Error('CLIENT_RESPONSE_INVALID');
  return value;
 }
 async function pause(status,g){const box=modal('逐笔记同步暂停',g),mapping=status.mapping_id;
  const value=await call('trilium_sync_pause_get',{mapping_id:mapping});if(!box.current())return;const state=pauseState(value,mapping,status.mapping_revision);
  box.body.append(e('h3',state.paused?'此笔记已暂停':'此笔记未设置单独暂停'),e('p',`笔记 ${status.note_id} · 映射第 ${state.mapping_revision} 版 · 暂停状态第 ${state.revision} 版`),e('p','只改变这篇既有笔记的本地同步暂停状态，保留原文、绑定、基线和历史。不发送远端请求，也不取消已经发出的请求。解除暂停仍需满足身份、权限和服务开关。'));
  action(box.body,'重新读取暂停状态',box.current,()=>pause(status,g));
  const reason=field(box.body,'暂停状态变更原因（请勿填写凭据）','textarea'),confirmed=field(box.body,'确认只改变这篇既有笔记的暂停状态','checkbox');let args=null;
  const submit=action(box.body,state.paused?'确认解除单独暂停':'确认暂停同步',box.current,async()=>{
   if(!args){if(!reason.value.trim()||!confirmed.checked){message('请填写原因并确认这篇笔记的范围。',true);return;}
    args=Object.freeze({mapping_id:mapping,expected_mapping_revision:state.mapping_revision,expected_pause_revision:state.revision,paused:!state.paused,reason:reason.value.trim(),operation_id:crypto.randomUUID(),confirm_change:true});reason.disabled=confirmed.disabled=true;}
   try{
    const saved=await call('trilium_sync_pause_set',args);if(!box.current())return;const {operation_id,...payload}=args;
    if(saved?.schema!=='seraph.trilium-sync-pause-command/1'||saved.mapping_id!==mapping||saved.operation_id!==operation_id||saved.revision!==state.revision+1||saved.paused!==args.paused||saved.synchronization_enabled!==false||saved.bindings_changed!==false||saved.baselines_changed!==false||saved.remote_observation_performed!==false||saved.remote_attempts_cancelled!==false||!same(saved.request,payload))throw Error('CLIENT_RESPONSE_INVALID');
    const current=pauseState(await call('trilium_sync_pause_get',{mapping_id:mapping}),mapping);if(!box.current())return;
    box.body.replaceChildren(e('h3',current.paused?'当前已暂停':'当前未设置单独暂停'),e('p','变更已有原生回执；当前状态已重新读取。没有发送或取消远端请求，其他同步检查继续生效。'));
    if(current.revision!==saved.revision)box.body.append(e('p','此操作之后暂停状态又有变化，请以当前读取结果为准。'));
    action(box.body,'返回同步状态',box.current,()=>detail(mapping,g));
   }catch(error){if(box.current())submit.textContent='重试原暂停状态操作';throw error;}
  });
 }
 async function preview(status,g,choice=null){const box=modal(choice?'确认主同步笔记':'核对现有笔记身份',g);const plan=await call('trilium_identity_review_preview',{mapping_id:status.mapping_id,expected_revision:status.mapping_revision,...(choice?{preferred_mapping_id:choice.preferred}:{})});if(!box.current())return;if(plan?.mapping?.id!==status.mapping_id||plan.mapping.revision!==status.mapping_revision||!digest(plan.plan_digest)||!Array.isArray(plan.blockers))throw Error('CLIENT_RESPONSE_INVALID');box.body.append(e('p','只复用这篇笔记与原映射，保留人工内容和附件链接；不会为本次复核创建另一篇笔记。'),e('p',`原实体：${plan.mapping.entity_id}`),e('p',`当前实体：${plan.canonical_entity_id}`));
  for(const reason of plan.blockers)box.body.append(e('p',REASONS[reason]||'当前变更尚未具备执行条件'));
  let config=null;
  if(choice){const selected=plan.note_selection?.candidates?.find(row=>row.mapping_id===choice.preferred&&row.proposed_role==='primary');if(plan.canonical_entity_id!==choice.root||plan.mapping.instance_id!==choice.instance||plan.note_selection?.preferred_mapping_id!==choice.preferred||!selected)throw Error('CLIENT_RESPONSE_INVALID');box.body.append(e('h3',`主笔记：${selected.note_id}`),e('p','其他笔记保留并暂停；选择不会改写远端或自动完成复核。'));if(plan.blockers.length!==1||plan.blockers[0]!=='MULTIPLE_NOTES_REQUIRE_SELECTION')return;}
  else{if(!plan.execution_available||plan.blockers.length)return;config=await call('trilium_connection_get',{instance_id:plan.mapping.instance_id});if(!box.current())return;if(config.instance_id!==plan.mapping.instance_id||!Number.isInteger(config.revision)||config.revision<1){box.body.append(e('p','请先核对现有笔记连接配置。'));return;}}
  const source=field(box.body,'复核依据的来源编号'),revision=field(box.body,'依据修订号','number'),reason=field(box.body,'复核原因（请勿填写凭据）','textarea'),checked=field(box.body,choice?'已确认主笔记，其他笔记保留并暂停':'已核对上述实体、笔记和独立依据','checkbox');revision.value='1';revision.min='1';let args=null;
  source.oninput=revision.oninput=()=>{if(!args)checked.checked=false;};
  const sources=e('section');box.body.append(sources);let after='',loaded=false;
  const more=action(sources,'选择已有依据',box.current,async()=>{
   if(args)return;
   const result=await call('trilium_identity_review_sources',{mapping_id:status.mapping_id,expected_revision:status.mapping_revision,after,limit:25});if(!box.current()||args)return;
   if(result?.mapping_id!==status.mapping_id||result.mapping_revision!==status.mapping_revision||!Array.isArray(result.items)||typeof result.has_more!=='boolean'||(result.has_more&&(typeof result.next_after!=='string'||!result.next_after||result.next_after===after)))throw Error('CLIENT_RESPONSE_INVALID');
   for(const row of result.items){if(typeof row.source_id!=='string'||!row.source_id||!Number.isInteger(row.source_revision)||row.source_revision<1||typeof row.eligible!=='boolean'||!Array.isArray(row.reasons))throw Error('CLIENT_RESPONSE_INVALID');}
   if(!loaded)sources.append(e('p','这里只列出本地来源编号与核实状态。选择不代表它证明了本次身份变更；保存时仍会重新核实。'));loaded=true;
   for(const row of result.items){const item=e('div');item.append(e('p',`${row.source_id} · 第 ${row.source_revision} 版 · ${row.eligible?'已核实的独立来源':'当前不满足复核条件'}`));
    const content=e('section');item.append(content);
    action(item,'查看依据原文',()=>box.current()&&!args,async()=>{
     content.replaceChildren();
     const value=await call('source_get',{source_id:row.source_id,source_revision:row.source_revision});if(!box.current()||args)return;
     if(value?.source_id!==row.source_id||value.revision!==row.source_revision||typeof value.content!=='string')throw Error('CLIENT_RESPONSE_INVALID');
     content.replaceChildren(e('p','这是指定修订的归档原文，不代表最新核实结果。请判断它是否直接支持本次实体与笔记身份变更。'),e('pre',value.content));
    });
    if(row.eligible)action(item,'采用此依据',()=>box.current()&&!args,()=>{source.value=row.source_id;revision.value=String(row.source_revision);checked.checked=false;message('已填入已有依据，请核对后重新确认。');});sources.append(item);}
   after=result.next_after||'';more.hidden=!result.has_more;more.textContent='加载更多依据';if(!result.items.length)sources.append(e('p','本页没有更多来源。'));
  });
  action(box.body,choice?'保存主笔记选择':'保存复核计划（只读观察笔记）',box.current,async()=>{if(!args){const ver=Number(revision.value);if(!checked.checked||!source.value.trim()||!reason.value.trim()||!Number.isInteger(ver)||ver<1){message('请填写依据、有效修订号和原因，并确认已核对。',true);return;}args={mapping_id:status.mapping_id,expected_revision:status.mapping_revision,decision_source_id:source.value.trim(),decision_source_revision:ver,reason:reason.value.trim(),operation_id:crypto.randomUUID(),...(choice?{preferred_mapping_id:choice.preferred,preview_digest:plan.plan_digest,expected_selection_revision:choice.revision,confirm_selection:true}:{plan_digest:plan.plan_digest,configuration_revision:config.revision})};for(const n of [source,revision,reason,checked])n.disabled=true;}
   if(choice){const saved=await call('trilium_note_selection_select',args);if(!box.current())return;if(saved?.canonical_entity_id!==choice.root||saved.instance_id!==choice.instance||saved.action!=='select'||saved.revision!==choice.revision+1||saved.preferred_mapping_id!==choice.preferred||saved.synchronization_resumed!==false)throw Error('CLIENT_RESPONSE_INVALID');message('主笔记选择已保存，尚未同步。请对主笔记单独核对身份。');await detail(choice.preferred,g);return;}
   const saved=await call('trilium_identity_review_stage',args);if(!box.current())return;if(typeof saved?.review_id!=='string'||saved.mapping_id!==status.mapping_id||saved.state!=='staged'||!digest(saved.content_digest))throw Error('CLIENT_RESPONSE_INVALID');message('复核计划已保存，尚未发送。');await review(saved.review_id,status.mapping_id,g);
  });box.body.append(e('p','提交结果不明确时，再点一次会复用同一请求；也可关闭后刷新复核记录。'));
 }
 async function review(id,mapping,g){const box=modal('现有复核记录',g);const value=await call('trilium_identity_review_get',{review_id:id});if(!box.current())return;requireReview(value,mapping);if(value.review_id!==id)throw Error('CLIENT_RESPONSE_INVALID');box.body.append(e('h3',STATES[value.state]),e('p',`原实体：${value.original_entity_id}`),e('p',`目标实体：${value.canonical_entity_id}`),e('p','确认只记录当次观察；当前同步资格须另行核对。'));
  const refresh=()=>detail(mapping,g);action(box.body,'核对当前同步资格',box.current,refresh);
  const submit=(name,args)=>async()=>{const result=await call(name,args);if(!box.current())return;if(result?.review_id!==id)throw Error('CLIENT_RESPONSE_INVALID');message(result.state==='confirmed'?'已取得确认记录，请核对当前同步资格。':result.state==='cancelled'?'已取消未发送复核，历史保留。':result.state==='conflict'?'笔记已有变化，未覆盖，请核对。':'结果仍需核对，不会自动重发。');await review(id,mapping,g);};
  if(value.state==='staged'){const check=field(box.body,'确认将这次变更发送到原笔记','checkbox');const args={review_id:id,expected_content_digest:value.content_digest,operation_id:crypto.randomUUID()};action(box.body,'发送到原笔记',box.current,async()=>{if(!check.checked){message('请先确认发送范围。',true);return;}check.disabled=true;await submit('trilium_identity_review_send',args)();});const reason=field(box.body,'取消原因','textarea');let cancel=null;action(box.body,'取消未发送复核',box.current,async()=>{if(!cancel){if(!reason.value.trim()){message('请填写取消原因。',true);return;}cancel={review_id:id,expected_content_digest:value.content_digest,reason:reason.value.trim(),operation_id:crypto.randomUUID()};reason.disabled=true;}await submit('trilium_identity_review_cancel',cancel)();});}
  if(value.state==='attempted'){box.body.append(e('p','先前请求的结果尚需核对。这里只重新观察，不再次发送，也不能直接取消。'));const args={review_id:id,expected_content_digest:value.content_digest,operation_id:crypto.randomUUID()};action(box.body,'重新观察并核对',box.current,submit('trilium_identity_review_confirm',args));}
 }
 const onboarding=createTriliumOnboardingUI({call,element:e,action,field,modal,message,detail,digest,navigate});
 return {render,deactivate,clear:deactivate};
}
