/* Existing owner-only maintenance. Every mutation is explicit and replay-safe. */
export async function renderLexicalMaintenance({body,call,element:e,button,active,scopeId}){
 const section=e('section',undefined,'card');body.append(section);section.append(e('h2','搜索索引维护'),e('p','维护搜索加速数据，不修改原始知识。保存策略不启动服务，也不启用索引检索；关闭只停止新策略入队，不取消已批准任务。'));
 const field=(label,value,type='text')=>{const l=e('label',label),n=e('input');n.type=type;n.value=value;n.setAttribute('aria-label',label);l.append(n);section.append(l);return n;};
 const label=e('label','按已保存策略维护索引'),enabled=e('input');enabled.type='checkbox';enabled.setAttribute('aria-label','按已保存策略维护索引');label.append(enabled);section.append(label);
 const interval=field('索引维护最短入队间隔（秒）',300,'number');interval.min=0;interval.max=86400;
 const reason=field('索引策略修改或任务恢复理由','');reason.maxLength=1500;
 const state=e('p'),status=e('p'),jobs=e('div'),preview=e('div');let base=null,original,serial=0,snapshotVersion=0,reading=false,locked=false;
 const controls=[enabled,interval,reason],actions=[];const lock=v=>{locked=v;for(const n of controls)n.disabled=v;for(const n of actions)n.disabled=v;};
 const invalidate=()=>{serial++;preview.replaceChildren();};for(const n of controls)n.addEventListener('input',()=>{if(!locked)invalidate();});
 const reload=button('读取索引维护状态',load);
 function prepare(tool,args,description){
  if(!active()||locked||base===null)return;invalidate();const token=serial;
  preview.append(e('p',description),e('p','确认后仅记录本次请求；排队不会启动维护进程，历史成功收据也不代表当前索引健康。'));
  const frozen={...structuredClone(args),operation_id:crypto.randomUUID()};let busy=false,done=false;
  const confirm=button('确认索引维护请求',async()=>{
   if(!active()||token!==serial||busy||done)return;lock(true);reload.disabled=true;busy=true;confirm.disabled=true;
   try{const result=await call(tool,structuredClone(frozen));if(!active()||token!==serial)return;
    const valid=tool==='lexical_policy_configure'?result?.revision===frozen.expected_revision+1&&result.policy_recorded===true&&result.worker_started===false&&result.retrieval_enabled===false&&JSON.stringify(result.values)===JSON.stringify(frozen.values):typeof result?.id==='string'&&result.scope_id===scopeId&&result.kind==='index.lexical.v1'&&['queued','running','retry_wait','succeeded','failed','cancelled','superseded'].includes(result.state)&&['refresh','rebuild'].includes(result.payload?.mode)&&(tool==='lexical_maintenance_enqueue'?result.payload.mode===frozen.mode:result.id===frozen.job_id&&result.fencing_token===frozen.expected_fencing_token+1);
    if(!valid)throw Error('Unconfirmed request');done=true;base=null;reload.disabled=false;
    status.textContent='本次请求已有回执；请读取最新状态核实。回执可能来自历史操作，不证明维护进程运行或索引当前可用。';
   }catch(error){if(!active()||token!==serial)return;
    if(['REVISION_CONFLICT','STALE_LEASE','FORBIDDEN','INSUFFICIENT_SCOPE','NOT_FOUND','SCOPE_FROZEN','SCOPE_RECOVERY_REQUIRED','INPUT_INVALID','CREDENTIAL_CONTENT','LEXICAL_INDEX_SCOPE','LEXICAL_INDEX_TRACKING','LEXICAL_INDEX_WORKSPACE','LEXICAL_INDEX_ANCHOR','SCOPE_ROLLED_BACK','LEXICAL_INDEX_ANCHOR_UNCONFIGURED','LEXICAL_INDEX_GENERATION','LEXICAL_INDEX_JOB_STATE','LEXICAL_INDEX_REQUEST'].includes(error.message)){
     done=true;base=null;reload.disabled=false;status.textContent='状态已变化、内容不合规或权限不足。请重新读取后核对，未覆盖新状态。';
    }else{status.textContent='结果尚未确认，请保持原请求重试，不要另建任务。';confirm.textContent='重试原索引维护请求';}
   }finally{busy=false;if(active())confirm.disabled=done;}
  });preview.append(confirm);
 }
 const save=button('预览索引维护策略',()=>{
  if(!active()||locked||base===null)return;const values={enabled:enabled.checked,min_interval_seconds:Number(interval.value)},why=reason.value.trim();
  if(!String(interval.value).trim()||!Number.isSafeInteger(values.min_interval_seconds)||values.min_interval_seconds<0||values.min_interval_seconds>86400||!why){status.textContent='请填写修改理由及 0–86400 秒的间隔。';return;}
  if(JSON.stringify(values)===JSON.stringify(original)){status.textContent='策略没有变化，无需保存。';return;}
  prepare('lexical_policy_configure',{values,expected_revision:base,reason:why},`拟${values.enabled?'开启':'关闭'}自动入队 · 最短间隔 ${values.min_interval_seconds} 秒 · 基于第 ${base} 版。理由：${why}`);
 });actions.push(save);
 for(const [mode,title] of [['refresh','排队增量维护'],['rebuild','排队完整重建']]){
  const b=button(title,()=>prepare('lexical_maintenance_enqueue',{mode},mode==='rebuild'?'完整重建会扫描原始知识，必要时修复派生搜索记录。已有同代次任务会复用；仍需维护进程执行。':'只排入当前代次的维护任务，复用已有私有队列入口。首次请求将绑定当前既有空间，不创建新空间。'));
  actions.push(b);section.append(b);
 }
 section.append(reload,state,save,status,jobs,preview);
 function validSnapshot(r){return r?.schema==='seraph.lexical-maintenance/1'&&r.scope_id===scopeId&&r.read_only===true&&r.worker_observed===false&&typeof r.retrieval_enabled==='boolean'&&typeof r.anchor_configured==='boolean'&&typeof r.checkpoint_current==='boolean'&&r.jobs_limit===25&&typeof r.job_list_complete==='boolean'&&Array.isArray(r.jobs)&&r.jobs.length<=25&&r.jobs.every(j=>typeof j.job_id==='string'&&Number.isSafeInteger(j.fencing_token)&&j.fencing_token>=0&&typeof j.provenance_verified==='boolean'&&['queued','running','retry_wait','succeeded','failed','cancelled','superseded'].includes(j.state)&&(!j.provenance_verified||['refresh','rebuild'].includes(j.mode)));}
 async function load(){
  if(!active()||reading)return;reading=true;snapshotVersion++;invalidate();const token=serial;const snapshot=snapshotVersion;base=null;lock(true);reload.disabled=true;state.textContent='正在读取索引维护设置与任务。';
  try{const [r,s]=await Promise.all([call('lexical_policy_get',{}),call('lexical_maintenance_inspect',{})]);if(!active()||token!==serial)return;
   if(r?.schema!=='seraph.lexical-policy/1'||r.scope_id!==scopeId||r.read_only!==true||!Number.isSafeInteger(r.revision)||r.revision<0||typeof r.values?.enabled!=='boolean'||!Number.isSafeInteger(r.values.min_interval_seconds)||r.values.min_interval_seconds<0||r.values.min_interval_seconds>86400||!validSnapshot(s))throw Error('Invalid maintenance state');
   base=r.revision;original={enabled:r.values.enabled,min_interval_seconds:r.values.min_interval_seconds};enabled.checked=original.enabled;interval.value=original.min_interval_seconds;reason.value='';jobs.replaceChildren();
   state.textContent=`读取时策略第 ${base} 版 · 自动入队${original.enabled?'开启':'关闭'} · 索引检查点${s.checkpoint_current?'当前一致（并非新完整性审计）':'未就绪，继续原始数据检索'}。本服务${s.retrieval_enabled?'已显式允许索引候选加速；未就绪、短词或范围超限时仍完整扫描':'尚未启用索引候选加速'}。尚未验证维护进程是否运行。`;
   lock(false);save.disabled=!s.anchor_configured;enabled.disabled=!s.anchor_configured;interval.disabled=!s.anchor_configured;
   status.textContent=s.anchor_configured?'只有显式选择已保存策略的维护进程才遵守此开关和间隔。':'尚未绑定维护入口；可先明确排队，在当前既有私有空间绑定入口。';
   if(!s.job_list_complete)jobs.append(e('p','仅展示最近 25 项任务，列表不代表完整历史。'));
   for(const n of actions.splice(3))n.disabled=true;
   for(const j of s.jobs){
    const row=e('article');row.append(e('p',`${j.mode==='rebuild'?'完整重建':j.mode==='refresh'?'增量维护':'来源未核实'} · ${({queued:'已排队',running:'执行中',retry_wait:'等待重试',succeeded:'历史完成',failed:'失败',cancelled:'已取消',superseded:'输入已变化'})[j.state]} · ${j.job_id.slice(0,8)}`));jobs.append(row);
    if(!j.provenance_verified)continue;
    const tool=j.state==='failed'?'lexical_maintenance_restart_failed':j.state==='succeeded'&&j.mode==='rebuild'&&!s.checkpoint_current?'lexical_maintenance_recover_completed':null;
    if(tool){const b=button(j.state==='failed'?'预览重试原维护任务':'预览恢复原重建任务',()=>{
     if(!active()||snapshot!==snapshotVersion)return;if(!reason.value.trim()){status.textContent='请先填写任务恢复理由。';return;}
     prepare(tool,{job_id:j.job_id,expected_fencing_token:j.fencing_token,reason:reason.value.trim()},`复用原任务 ${j.job_id}，服务器会核对原任务与当前输入版本；输入已变化时拒绝恢复。`);
    });actions.push(b);row.append(b);}
   }
  }catch{if(active()&&token===serial)state.textContent='索引维护读取失败或权限不足，不能据此认定为默认关闭或没有任务。';}
  finally{reading=false;if(active())reload.disabled=false;}
 }
 await load();
}
