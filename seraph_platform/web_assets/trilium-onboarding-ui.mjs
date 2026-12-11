/* Existing imported notes only; inventory and plan status never perform I/O. */
export function createTriliumOnboardingUI({call,element:e,action,field,modal,message,detail,digest,navigate}){
 const phases={staged:'接入计划已保存，尚未发送',attempted:'先前交付结果待核对',confirmed:'已取得接入确认',cancelled:'接入计划已取消'};
 const reasons={NOTE_BINDING_REVIEW_REQUIRED:'笔记与实体的对应关系需要先核对',TRILIUM_IDENTITY_REVIEW_REQUIRED:'实体或现有笔记身份需要复核'};
 async function open(g){
  const box=modal('接入已有笔记',g),rows=e('div');box.body.append(e('p','这里只列出已导入本地的现有笔记。先复用已有绑定或接入计划；不会搜索、创建远端笔记，也不会根据标题猜测实体。'),rows);let after='';
  const more=action(box.body,'加载更多已有笔记',box.current,load);
  async function load(){
   const page=await call('trilium_note_inventory',{after,limit:25});if(!box.current())return;
   if(!Array.isArray(page?.items)||typeof page.has_more!=='boolean'||(page.has_more&&(typeof page.next_after!=='string'||!page.next_after||page.next_after===after)))throw Error('CLIENT_RESPONSE_INVALID');
   for(const row of page.items){if(typeof row.note_id!=='string'||typeof row.instance_id!=='string'||typeof row.title!=='string'||!['available','mapped','existing_plan','needs_review'].includes(row.state)||!Array.isArray(row.existing_mappings))throw Error('CLIENT_RESPONSE_INVALID');}
   for(const row of page.items){const card=e('section',undefined,'card');card.append(e('h3',row.title),e('p',`笔记 ${row.note_id}`),e('p',row.entity_name?`对应实体：${row.entity_name}`:'对应实体尚需核对'));
    if(row.state==='mapped'){for(const existing of row.existing_mappings){if(typeof existing.mapping_id!=='string'||typeof existing.note_id!=='string')throw Error('CLIENT_RESPONSE_INVALID');action(card,`查看现有同步：${existing.note_id}`,box.current,()=>detail(existing.mapping_id,g));}}
    else if(row.state==='existing_plan'){const existing=row.existing_adoption;if(typeof existing?.adoption_id!=='string'||typeof existing.note_id!=='string'||typeof existing.entity_id!=='string')throw Error('CLIENT_RESPONSE_INVALID');action(card,'复用已有接入计划',box.current,()=>status(existing.adoption_id,g,{instance_id:row.instance_id,note_id:existing.note_id,entity_id:existing.entity_id}));}
    else if(row.state==='available'){if(typeof row.entity_id!=='string')throw Error('CLIENT_RESPONSE_INVALID');action(card,`检查并接入：${row.title}`,box.current,()=>prepare(row,g));}
    else{for(const reason of row.reason_codes||[])card.append(e('p',reasons[reason]||'当前身份条件需要先核实，不能直接接入'));if(navigate&&row.disposition==='quarantined')action(card,'查看迁移身份审核',box.current,()=>navigate('migration-review'));}
    rows.append(card);
   }
   after=page.next_after||'';more.hidden=!page.has_more;if(!rows.children.length)rows.append(e('p','当前没有已导入的笔记。请先核对现有笔记来源与身份映射。'));
  }
  await load();
 }
 async function prepare(row,g){
  const box=modal('检查现有笔记',g),config=await call('trilium_connection_get',{instance_id:row.instance_id});if(!box.current())return;
  if(config?.instance_id!==row.instance_id||!Number.isInteger(config.revision)||config.revision<1)throw Error('CLIENT_RESPONSE_INVALID');
  box.body.append(e('h3',row.title),e('p',`对应实体：${row.entity_name||row.entity_id}`),e('p','准备接入只读取这篇现有笔记、保留完整原文并保存计划；发送仍需下一步确认。如果笔记已有同步内容，可以检查内容一致后直接建立本地绑定，不改写远端。'));
  const reason=field(box.body,'接入原因（请勿填写凭据）','textarea'),checked=field(box.body,'确认将这篇现有笔记接入对应实体','checkbox');let args=null;
  function inputs(){if(!args){if(!checked.checked||!reason.value.trim()){message('请填写接入原因，并确认笔记与对应实体。',true);return null;}args={instance_id:row.instance_id,note_id:row.note_id,entity_id:row.entity_id,configuration_revision:config.revision,reason:reason.value.trim()};reason.disabled=checked.disabled=true;}return args;}
  let stage=null,bind=null;
  action(box.body,'准备接入计划（只读检查）',box.current,async()=>{
   const input=inputs();if(!input)return;if(!stage)stage={...input,operation_id:crypto.randomUUID()};
   const result=await call('trilium_adoption_stage',stage);if(!box.current())return;
   if(typeof result?.adoption_id!=='string'||result.state!=='staged'||result.remote_write_sent!==false)throw Error('CLIENT_RESPONSE_INVALID');
   message('接入计划已保存，尚未发送。');await status(result.adoption_id,g,row);
  });
  action(box.body,'已有同步内容，检查后直接绑定',box.current,async()=>{
   const input=inputs();if(!input)return;if(!bind)bind={...input,operation_id:crypto.randomUUID()};
   const result=await call('trilium_note_bind_observed',bind);if(!box.current())return;
   if(typeof result?.mapping_id!=='string'||result.remote_write_sent!==false)throw Error('CLIENT_RESPONSE_INVALID');
   message('已核对现有内容并建立本地绑定，未改写笔记。');await detail(result.mapping_id,g);
  });
  box.body.append(e('p','请求结果不明确时，再次点击会复用原请求；也可关闭并刷新列表，复用已保存的计划。'));
 }
 async function status(id,g,expected){
  const box=modal('现有接入计划',g),value=await call('trilium_adoption_status',{adoption_id:id});if(!box.current())return;
  if(value?.adoption_id!==id||value.instance_id!==expected.instance_id||value.note_id!==expected.note_id||value.entity_id!==expected.entity_id||!Object.hasOwn(phases,value.state)||!digest(value.content_digest))throw Error('CLIENT_RESPONSE_INVALID');
  box.body.append(e('h3',phases[value.state]),e('p',`笔记 ${value.note_id}`),e('p','确认记录保留历史，不代表此刻远端已同步。查看此状态不会访问笔记服务。'));
  const archive=e('section');box.body.append(archive);
  action(box.body,'查看保存前后的完整内容',box.current,async()=>{
   archive.replaceChildren();const content=await call('trilium_adoption_get',{adoption_id:id});if(!box.current())return;
   if(content?.id!==id||content.content_digest!==value.content_digest||content.note_id!==expected.note_id||content.entity_id!==expected.entity_id||content.instance_id!==expected.instance_id||typeof content.expected_content!=='string'||typeof content.target_content!=='string')throw Error('CLIENT_RESPONSE_INVALID');
   archive.append(e('p','以下按完整归档原样显示，包含笔记的格式标记。'),e('h4','原笔记'),e('pre',content.expected_content),e('h4','拟发送内容'),e('pre',content.target_content));
  });
  action(box.body,'刷新接入状态',box.current,()=>status(id,g,expected));
  const submit=(name,args)=>async()=>{
   let result;try{result=await call(name,args);}catch(error){if(box.current())await status(id,g,expected);throw error;}
   if(!box.current())return;if(result?.adoption_id!==id||!['confirmed','expected_present','conflict'].includes(result.state))throw Error('CLIENT_RESPONSE_INVALID');
   message(result.state==='confirmed'?'已取得接入确认，可查看当前同步状态。':result.state==='conflict'?'笔记已有变化，未覆盖，请核对原计划。':'结果仍需核对，不会自动重发。');await status(id,g,expected);
  };
  if(value.state==='confirmed'){if(typeof value.mapping_id!=='string')throw Error('CLIENT_RESPONSE_INVALID');action(box.body,'查看接入后的同步状态',box.current,()=>detail(value.mapping_id,g));}
  if(value.state==='staged'){
   const checked=field(box.body,'确认保留完整原文并写入同步内容','checkbox'),send={adoption_id:id,operation_id:crypto.randomUUID()};
   action(box.body,'发送到这篇现有笔记',box.current,async()=>{if(!checked.checked){message('请先确认保留原文和发送范围。',true);return;}checked.disabled=true;await submit('trilium_adoption_send',send)();});
   const reason=field(box.body,'取消接入计划的原因','textarea'),cancelCheck=field(box.body,'确认取消未发送的接入计划','checkbox');let cancel=null;
   action(box.body,'取消未发送的接入计划',box.current,async()=>{if(!cancel){if(!reason.value.trim()||!cancelCheck.checked){message('请填写取消原因并确认。',true);return;}cancel={adoption_id:id,expected_content_digest:value.content_digest,reason:reason.value.trim(),operation_id:crypto.randomUUID()};reason.disabled=cancelCheck.disabled=true;}
    const result=await call('trilium_adoption_cancel',cancel);if(!box.current())return;if(result?.adoption_id!==id||result.state!=='cancelled')throw Error('CLIENT_RESPONSE_INVALID');message('未发送的接入计划已取消，原笔记保留。');await status(id,g,expected);
   });
  }
  if(value.state==='attempted'){box.body.append(e('p','先前交付的结果尚不明确。这里只重新观察，不再次发送，也不能直接取消。'));action(box.body,'重新观察接入结果',box.current,submit('trilium_adoption_confirm',{adoption_id:id,operation_id:crypto.randomUUID()}));}
 }
 return {open};
}
