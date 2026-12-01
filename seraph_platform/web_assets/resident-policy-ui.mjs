/* Caller-private refresh preferences. Stable retries do not mistake old receipts for current state. */
export async function renderResidentPolicy({body,call,element:e,button,active,scopeId}){
 const section=e('details');section.append(e('summary','自动刷新设置（当前账号）'));body.append(section);
 section.append(e('p','只有同一账号的 worker 已运行且模型网络已启用时才会执行。沿用上次生成配置，不会自动挑选新的知识版本；关闭只停止新自动调度，不取消已入队任务。'));
 const label=e('label','自动刷新已有摘要'),enabled=e('input');enabled.type='checkbox';enabled.setAttribute('aria-label','自动刷新已有摘要');label.append(enabled);section.append(label);
 const field=(label,value,type='text')=>{const l=e('label',label),n=e('input');n.type=type;n.value=value;n.setAttribute('aria-label',label);l.append(n);section.append(l);return n;};
 const interval=field('最短自动刷新间隔（秒）',300,'number');interval.min=0;interval.max=86400;
 const reason=field('自动刷新设置修改理由','');reason.maxLength=1500;
 const status=e('p'),preview=e('div'),state=e('p');let base=null,original,serial=0,reading=false,locked=false;
 const controls=[enabled,interval,reason],lock=v=>{locked=v;for(const n of controls)n.disabled=v;};
 const invalidate=()=>{serial++;preview.replaceChildren();};for(const n of controls)n.addEventListener('input',()=>{if(!locked)invalidate();});
 const reload=button('重新读取自动刷新设置',load),prepare=button('预览自动刷新设置',()=>{
  if(!active()||locked||base===null)return;invalidate();const token=serial,values={enabled:enabled.checked,min_interval_seconds:Number(interval.value)},why=reason.value.trim();
  if(!Number.isSafeInteger(values.min_interval_seconds)||values.min_interval_seconds<0||values.min_interval_seconds>86400||!why){status.textContent='请填写修改理由及 0–86400 秒的间隔。';return;}
  if(JSON.stringify(values)===JSON.stringify(original)){status.textContent='设置没有变化，无需保存。';return;}
  preview.append(e('p',`拟${values.enabled?'开启':'关闭'}自动刷新 · 最短间隔 ${values.min_interval_seconds} 秒 · 基于第 ${base} 版`),e('p','理由：'+why));
  let frozen,busy=false,done=false;
  const confirm=button('确认保存自动刷新设置',async()=>{
   if(!active()||token!==serial||busy||done)return;
   if(!frozen){frozen={values,expected_revision:base,reason:why,operation_id:crypto.randomUUID()};lock(true);reload.disabled=true;prepare.disabled=true;}
   busy=true;confirm.disabled=true;
   try{const r=await call('resident_policy_configure',structuredClone(frozen));if(!active()||token!==serial)return;
    if(r?.revision!==frozen.expected_revision+1||JSON.stringify(r.values)!==JSON.stringify(frozen.values)||r.policy_recorded!==true||r.model_called!==false||r.host_files_changed!==false)throw Error('Unconfirmed policy');
    done=true;base=null;status.textContent='原设置操作已记录；请重新读取当前设置。回执不代表后续没有其他修改，也不证明 worker 已运行。';reload.disabled=false;
   }catch(error){if(!active()||token!==serial)return;
    if(['REVISION_CONFLICT','FORBIDDEN','INSUFFICIENT_SCOPE','NOT_FOUND','SCOPE_FROZEN','SCOPE_RECOVERY_REQUIRED','INPUT_INVALID','CREDENTIAL_CONTENT'].includes(error.message)){done=true;base=null;status.textContent='设置已变化、内容不合规或缺少权限。请重新读取后操作。';reload.disabled=false;}
    else{status.textContent='保存结果尚未确认，请原样重试，保持相同操作标识及设置。';confirm.textContent='重试原自动刷新设置请求';}
   }finally{busy=false;if(active())confirm.disabled=done;}
  });preview.append(confirm);
 });section.append(reload,state,prepare,status,preview);
 async function load(){if(!active()||reading)return;reading=true;invalidate();const token=serial;base=null;lock(true);reload.disabled=true;prepare.disabled=true;state.textContent='正在读取当前账号设置。';
  try{const r=await call('resident_policy_get',{});if(!active()||token!==serial)return;
   if(r?.schema!=='seraph.resident-policy/1'||r.scope_id!==scopeId||!Number.isSafeInteger(r.revision)||r.revision<0||r.read_only!==true||r.host_files_changed!==false||typeof r.values?.enabled!=='boolean'||!Number.isSafeInteger(r.values.min_interval_seconds)||r.values.min_interval_seconds<0||r.values.min_interval_seconds>86400)throw Error('Invalid policy');
   base=r.revision;original={enabled:r.values.enabled,min_interval_seconds:r.values.min_interval_seconds};enabled.checked=original.enabled;interval.value=original.min_interval_seconds;reason.value='';state.textContent=`读取时第 ${base} 版 · 自动刷新${original.enabled?'开启':'关闭'} · 最短间隔 ${original.min_interval_seconds} 秒`;lock(false);prepare.disabled=false;status.textContent='仅保存调度偏好，不启动服务、调用模型或改变权限。';
  }catch{if(active()&&token===serial){state.textContent='自动刷新设置读取失败，不能据此认定为默认关闭。';}}
  finally{reading=false;if(active())reload.disabled=false;}
 }
 await load();
}
