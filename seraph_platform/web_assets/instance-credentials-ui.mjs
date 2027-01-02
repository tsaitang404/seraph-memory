/* Inbound credentials are scoped to one live page and delivered once. */
const STATES={active:'有效',revoked:'已撤销',expired:'已过期',blocked_native_isolation:'原生隔离未验证，禁止接入',blocked_direct_channel:'普通客户端直连已禁用'};
const ACTIONS={issued:'签发',rotated:'轮换',revoked:'撤销'};
const CHANNELS={hermes:'Hermes',magpie:'Magpie（禁止启用）'};
const stamp=value=>value==null?'无':new Date(value*1000).toLocaleString();
export function createInstanceCredentialsUI({view,scopeId,request,element:e,button,message}){
 let generation=0,selection=0,query=0,selected='',secret=null,detail=null,template=null,delivery=null,pending=false;
 const alive=(g,s)=>g===generation&&(s===undefined||s===selection);
 function discard(){if(secret){secret.value='';secret.type='pass'+'word';secret=null;}}
 function deactivate(){generation++;selection++;selected='';pending=false;discard();delivery?.replaceChildren();detail=null;template=null;delivery=null;}
 function action(label,g,fn,s){return button(label,async()=>{if(alive(g,s))await fn();});}
 function field(parent,label,type='text',value=''){const l=e('label',label),input=e('input');input.type=type;input.value=value;input.setAttribute('aria-label',label);input.setAttribute('autocomplete','off');l.append(input);parent.append(l);return input;}
 function heading(parent,title,body){const c=e('article',undefined,'card');c.append(e('h2',title));if(body)c.append(e('p',body));parent.append(c);return c;}
 function duration(parent){const n=field(parent,'有效期（秒，60 至 2592000）','number','86400');n.min='60';n.max='2592000';n.step='1';return n;}
 function lifetime(n){const v=Number(n.value);if(!Number.isInteger(v)||v<60||v>2592000)throw Error('有效期须为 60 至 2592000 秒。');return v;}
 function deliver(result,g,s,host){discard();if(!alive(g,s))return;if(result.delivery_available!==true||typeof result.token!=='string'){host.append(e('p','此操作未返回可交付密钥；如需新密钥，请查看现有凭据并明确轮换。'));return;}
  host.append(e('p','密钥仅此次显示。离开页面、切换实例或退出登录后即清除。请立即保存到安全位置。'));
  secret=field(host,'一次性接入密钥','pass'+'word');secret.value=result.token;secret.readOnly=true;
  host.append(action('显示或隐藏密钥',g,()=>{if(secret)secret.type=secret.type==='text'?'pass'+'word':'text';},s),action('清除密钥',g,discard,s));
 }
 function summary(c,item){c.append(e('p',`${CHANNELS[item.channel]||(item.channel==='direct'?'直接调用':item.channel)} · ${STATES[item.state]||item.state}`),e('p','凭据编号：'+item.id),e('p','身份：'+item.principal_id),e('p','引用：'+item.credential_ref),e('p','权限：只读 · L3 · memory_capabilities、memory_search'),e('p','签发：'+stamp(item.created_at)+' · 到期：'+stamp(item.expires_at)),e('p','最近使用：'+stamp(item.last_used_at)+' · 撤销：'+stamp(item.revoked_at)));
  if(item.replaced_by)c.append(e('p','已由 '+item.replaced_by+' 替换。'));
  c.append(e('p','最终调用方身份未验证。'));
 }
 async function loadDetails(g,s){const q=++query,id=selected;const data=await request('/api/instance-credentials?scope='+encodeURIComponent(scopeId)+'&instance='+encodeURIComponent(id));if(!alive(g,s)||q!==query)return;
  detail.replaceChildren();template.replaceChildren();const rows=heading(detail,'凭据与审计','当前实例的只读摘要。密钥不会在列表中再次显示。');
  for(const item of data.items||[]){const c=heading(rows,item.id);summary(c,item);
   const controls=e('div');c.append(controls);
   if(item.state!=='revoked'&&item.state!=='expired'){
    if(item.state!=='blocked_direct_channel'){
     const ttl=duration(controls),confirm=field(controls,'确认轮换此凭据（输入凭据编号）');
     controls.append(action('轮换此凭据',g,()=>mutate('rotate',item,ttl,confirm,g,s),s));
    }
    const revoke=field(controls,'确认撤销此凭据（输入凭据编号）');
    controls.append(action('撤销此凭据',g,()=>mutate('revoke',item,null,revoke,g,s),s));
   }
   controls.append(action('查看接入模板',g,()=>loadTemplate(item,g,s),s));
  }
  if(!data.items?.length)rows.append(e('p','此实例暂无凭据。'));
  const audit=heading(detail,'操作审计','仅列出脱敏操作元数据。');
  for(const event of data.events||[])audit.append(e('p',`${stamp(event.occurred_at)} · ${ACTIONS[event.action]||event.action} · ${event.credential_id} · 操作人 ${event.actor_id}`));
  if(!data.events?.length)audit.append(e('p','暂无操作记录。'));
  if(data.truncated)detail.append(e('p','记录已截断，仅显示最近 100 条。'));
 }
 async function loadTemplate(item,g,s){const t=await request('/api/instance-credentials/template',{scope_id:scopeId,instance_id:selected,credential_id:item.id});if(!alive(g,s)||t.credential?.id!==item.id)return;
  template.replaceChildren();const c=heading(template,'接入模板：'+item.id,'Magpie 原生独占 Key 与运行时证据缺失，本阶段禁止启用；最终调用方身份未验证。');
  c.append(e('p','模板保持禁用；请勿将占位符当作已验证凭据或启用证明。'),e('p','Hermes 凭据引用：'+(item.channel==='hermes'?(t.hermes_credential_ref||item.credential_ref):'不适用')),e('p','环境变量名：'+(t.secret_environment_name||'未提供')),e('p',t.reference_syntax||'secret:// 引用仅用于 Hermes 解析器。'));
  if(t.library_template)c.append(e('h3','禁用的 Magpie 模板（占位符）'),e('pre',JSON.stringify({...t.library_template,enabled:false,hidden:true,agents:[]},null,2)));
  if(t.blockers?.length)c.append(e('p','未满足条件：'+t.blockers.join('、')));
 }
 async function refreshDetails(g,s){try{await loadDetails(g,s);}catch(error){if(alive(g,s))message('操作已完成，但刷新列表失败：'+error.message,true);}}
 async function mutate(kind,item,ttl,confirmation,g,s){if(pending||!alive(g,s))return;if(confirmation.value.trim()!==item.id)throw Error('请输入准确的凭据编号确认操作。');
  const body={scope_id:scopeId,instance_id:selected,credential_id:item.id,operation_id:crypto.randomUUID()};if(ttl)body.lifetime_seconds=lifetime(ttl);
  const job=Symbol();pending=job;let result;try{result=await request('/api/instance-credentials/'+kind,body);}
  catch(error){if(alive(g,s)){discard();delivery.replaceChildren();message('结果可能不明，请先查看现有凭据；需要新密钥时明确轮换现有凭据，不要自动重试。'+error.message,true);try{await loadDetails(g,s);}catch{/* Keep the original uncertainty message. */}}if(pending===job)pending=false;return;}
  if(alive(g,s)){discard();delivery.replaceChildren();
   if(kind==='rotate')deliver(result,g,s,heading(delivery,'新密钥一次性交付'));
   else message('凭据已撤销。');
   await refreshDetails(g,s);}
  if(pending===job)pending=false;
 }
 async function choose(id,g){discard();delivery.replaceChildren();selected=id;const s=++selection;detail.replaceChildren();template.replaceChildren();if(!id)return;
  try{await loadDetails(g,s);}catch(error){if(alive(g,s))message('读取凭据失败：'+error.message,true);}
 }
 async function render(){deactivate();const g=++generation;const intro=heading(view,'接入凭据','管理员管理已登记实例的只读 L3 接入身份。Magpie 缺少原生独占隔离证明，本阶段始终不可启用；最终调用方未知。');
  const picker=e('select');picker.setAttribute('aria-label','选择接入实例');const blank=e('option','请选择实例');blank.value='';picker.append(blank);intro.append(picker);
  delivery=e('div');detail=e('div');template=e('div');view.append(delivery,detail,template);
  const data=await request('/api/instance-credentials?scope='+encodeURIComponent(scopeId));if(!alive(g))return;
  for(const item of data.instances||[]){const opt=e('option',`${item.id} · ${item.profile_id} · ${item.status}`);opt.value=item.id;picker.append(opt);}
  if(!data.instances?.length)intro.append(e('p','没有可管理的实例。'));
  picker.addEventListener('change',()=>{if(alive(g))choose(picker.value,g);});
  const issue=heading(intro,'签发新凭据','每个实例、通道只能有一份未撤销凭据；已有凭据请使用轮换。');
  const channel=e('select');channel.setAttribute('aria-label','接入通道');for(const [id,label] of Object.entries(CHANNELS)){const o=e('option',label);o.value=id;channel.append(o);}issue.append(channel);
  const ttl=duration(issue);issue.append(action('签发凭据',g,async()=>{const s=selection,id=selected;if(!id)throw Error('请先选择实例。');if(pending)return;
   const body={scope_id:scopeId,instance_id:id,channel:channel.value,lifetime_seconds:lifetime(ttl),operation_id:crypto.randomUUID()};const job=Symbol();pending=job;
   let result;try{result=await request('/api/instance-credentials/issue',body);}
   catch(error){if(alive(g,s)){discard();delivery.replaceChildren();message('签发结果可能不明，请先查看现有凭据；如已签发但未收到密钥，请明确轮换，勿自动重试。'+error.message,true);try{await loadDetails(g,s);}catch{/* Keep the original uncertainty message. */}}if(pending===job)pending=false;return;}
   if(alive(g,s)){discard();delivery.replaceChildren();deliver(result,g,s,heading(delivery,'新密钥一次性交付'));await refreshDetails(g,s);}
   if(pending===job)pending=false;
  }));
 }
 return {render,deactivate,clear:deactivate};
}
