const authorizationLabels={unavailable:'授权状态暂不可读',ready:'授权已保存',not_authorized:'尚未登录',reauth_required:'需要重新登录',uncertain:'结果不确定，需核实',authorizing:'换码处理中',refreshing:'刷新处理中',revoked:'授权已撤销'};
const activationLabels={authorization_unavailable:'绑定状态需核实',suspended:'已停用平台新调用',bound:'已绑定（调用时再次校验）',identity_changed:'授权已更新，需重新审核',not_activated:'尚未绑定',configuration_changed:'连接配置已变化，需重新审核'};
const toolLabels={configured_not_checked:'等待工具发现与审核',tools_loaded:'已有发现记录，调用仍需策略审核',call_verified:'已有合成验证记录',plugin_disabled:'插件未启用'};
export function createUpstreamAuthorizationUI({view,request,element:e,button,message,navigateExternal=url=>location.assign(url)}){
 let generation=0;const owned=new Set();
 function deactivate(){generation++;for(const n of owned){if(n.tagName==='DIALOG')n.close();n.remove();}owned.clear();}
 function action(label,g,fn){return button(label,async()=>{if(g===generation)await fn();});}
 function panel(title,text){const box=e('section',undefined,'card');box.append(e('h2',title),e('p',text));view.append(box);owned.add(box);return box;}
 async function render(){deactivate();const g=generation;try{const status=await request('/api/upstream-oauth/status');if(g!==generation)return;if(!status.enabled){panel('上游服务授权','此服务尚未启用上游登录。已有网关连接保持原状。');return;}if(!status.is_owner){panel('上游服务授权','上游登录由平台所有者管理。');return;}
  const box=panel('上游服务授权','仅使用管理员已准备的现有客户端与连接。登录、绑定和工具策略分别审核。本地状态记录不代表实际业务调用已经验证。');const result=await request('/api/upstream-oauth/connections');if(g!==generation)return;
  if(!result.items.length)box.append(e('p','没有已准备的现有上游连接。'));for(const item of result.items){const row=e('article',undefined,'card');row.append(e('h3',item.name),e('p',item.resource));if(!item.connection_state?.scope_frozen)row.append(action('核对上游授权',g,async()=>{const plan=await request('/api/upstream-oauth/preview',{scope_id:item.scope_id,upstream_id:item.upstream_id});if(g!==generation)return;review(item,plan,g);}));if(item.connection_state){const state=item.connection_state;if(state.scope_frozen)row.append(e('p','空间已停写，仅可只读核对恢复条件。'));row.append(e('p',`${authorizationLabels[state.authorization_state]||'授权待核实'} · ${activationLabels[state.activation_state]||'绑定待核实'}`),e('p',toolLabels[state.tools_state]||'工具记录待核实'));}if(result.activation_available)row.append(action('核对本机恢复条件',g,async()=>{try{const checked=await request('/api/upstream-oauth/recovery-check',{scope_id:item.scope_id,upstream_id:item.upstream_id});if(g!==generation)return;recoveryReport(item,checked);}catch{if(g===generation)message('未能核实原锁或授权状态。未恢复连接，请保留现状继续检查。');}}));if(result.activation_available&&!item.connection_state?.scope_frozen)row.append(action(item.connection_state?.activation_state==='suspended'?'审核恢复连接':'审核绑定到连接',g,async()=>{const plan=await request('/api/upstream-oauth/activation-preview',{scope_id:item.scope_id,upstream_id:item.upstream_id});if(g!==generation)return;reviewActivation(item,plan,g);}));if(result.activation_available&&!item.connection_state?.scope_frozen&&item.connection_state&&item.connection_state.activation_state!=='not_activated'&&item.connection_state.activation_state!=='suspended')row.append(action('审核停用新调用',g,async()=>{const plan=await request('/api/upstream-oauth/suspension-preview',{scope_id:item.scope_id,upstream_id:item.upstream_id});if(g!==generation)return;reviewActivation(item,plan,g,true);}));box.append(row);}
 }catch{if(g===generation){deactivate();panel('上游服务授权','授权设置暂不可用，其他设置仍可使用。');}}}
 function recoveryReport(item,checked){
  const d=e('dialog',undefined,'knowledge-dialog');owned.add(d);
  d.append(e('h2','本机恢复条件核对'),e('p',item.name),e('p','这只是本次本机观察，不是恢复授权，也不代表上游授权有效或旧进程已全部退出。未读取令牌、未刷新授权、未发起网络请求。'),
   e('p',checked.authorization.original_guard_verified_at_check?'本次已取得并核对原执行锁。':'原执行锁尚未核实。'),
   e('p',checked.all_current_binding_identities_match?'当前绑定标识与本机授权一致。':'部分连接尚未绑定或授权标识已变化，需要重新审核。'),
   e('p',`授权状态：${authorizationLabels[checked.authorization.state]||'待核实'}；访问有效期：${checked.authorization.access_expired?'已到期，未尝试刷新':'本地记录未到期，未核对上游'}`),
   e('p',`等待刷新 ${checked.authorization.pending_refreshes} 项，等待授权 ${checked.authorization.pending_authorizations} 项；未决调用 ${checked.unresolved_calls} 项，未完成任务 ${checked.unfinished_jobs} 项。`));
  for(const ref of checked.references)d.append(e('p',`${ref.name} · ${ref.scope_id} / ${ref.upstream_id} · 第 ${ref.upstream_revision} 版 · ${activationLabels[ref.binding_state==='suspended'?'suspended':ref.authorization_identity_matches?'bound':'identity_changed']}`));
  d.append(e('p','账号、外部依赖和切换后的变更仍须另外核实。恢复连接请返回原审核入口；恢复后需要重新发现并审核工具。'),button('关闭',()=>{d.close();d.remove();owned.delete(d);}));view.append(d);d.showModal();
 }
 function reviewActivation(item,plan,g,suspending=false){
  const d=e('dialog',undefined,'knowledge-dialog');owned.add(d);let closed=false,inflight=false,payload=null;
  function close(){closed=true;d.close();d.remove();owned.delete(d);}
  d.append(e('h2',suspending?'审核停用新调用':'审核授权绑定'),e('p',item.name),e('p','资源：'+plan.resource),e('p',(suspending?'上次绑定标识：':'本次授权标识：')+plan.grant_id),e('p',suspending?'停用下列现有连接的新调用，不撤销上游凭据。已发出的请求不会被宣称取消，仍需按原回执核实。恢复时必须重新发现和审核工具。':'将同时更新下列现有连接。旧工具发现、调用策略和单次写入审批会失效；需要重新发现并审核。不会新增权限，也不会调用上游业务工具。'));
  for(const ref of plan.references)d.append(e('p',`${ref.name} · ${ref.scope_id} / ${ref.upstream_id} · 第 ${ref.upstream_revision} 版 · ${ref.route_policies} 条策略`));
  const busy=plan.blocking_calls.length+plan.blocking_jobs.length;
  if(busy)d.append(e('p',`还有 ${plan.blocking_calls.length} 项未完成调用、${plan.blocking_jobs.length} 项队列任务。`+(suspending?'停用不会宣称这些操作已取消，请按原回执继续核实。':'请先完成或核实。')));
  if(!suspending&&plan.already_active)d.append(e('p','当前授权已绑定，无需重复提交。'));
  if(suspending&&plan.already_suspended)d.append(e('p','当前连接已停用，无需重复提交。'));
  if(suspending?!plan.already_suspended:(!busy&&!plan.already_active)){const label=e('label','修改原因'),reason=e('textarea');reason.setAttribute('aria-label','修改原因');reason.maxLength=1500;label.append(reason);d.append(label,e('p','此审核五分钟有效。网络中断后可重试同一次操作，或刷新核实当前状态。'));
   d.append(action(suspending?'确认停用新调用':'确认绑定并使旧审批失效',g,async()=>{if(closed||inflight)return;if(!payload){const value=(reason.value||'').trim();if(!value){message('请填写修改原因。');return;}payload={scope_id:item.scope_id,upstream_id:item.upstream_id,plan_digest:plan.plan_digest,core_plan_digest:plan.core_plan_digest,expires_at:plan.expires_at,reason:value,operation_id:crypto.randomUUID()};reason.disabled=true;}inflight=true;
    try{const result=await request(suspending?'/api/upstream-oauth/suspension-apply':'/api/upstream-oauth/activation-apply',payload);if(g!==generation||closed)return;const state=result.connection_state;message(suspending?(state.activation_state==='suspended'?'停用回执已保存。已发出的请求仍需按原回执核实。':'操作回执已保存，当前连接状态已变化，请重新核实。'):state.activation_state==='bound'&&state.grant_id===result.receipt.grant_id?'绑定回执已保存。请重新发现工具并审核调用策略。':'操作回执已保存，当前授权或连接状态已有变化，请重新核实。');close();await render();}
    catch(error){if(g===generation&&!closed){const terminal={LOGIN_REQUIRED:'登录已失效，请重新登录后核实状态。',REVISION_CONFLICT:'审核已过期或配置已变化，请重新核对。',GATEWAY_OAUTH_WEB_SESSION:'此审核不属于当前浏览器会话，请重新核对。',GATEWAY_OAUTH_ACTIVATION_BUSY:'还有未完成操作，请先核实后再审核。'}[error.message];message(terminal||'未完成结果核实，请重试同一次操作，或关闭后刷新查看。');if(terminal){close();await render();}}}
    finally{inflight=false;}
   }));
  }
  d.append(button('关闭',close));view.append(d);d.showModal();
 }
 function review(item,plan,g){const d=e('dialog',undefined,'knowledge-dialog');owned.add(d);d.append(e('h2','核对上游授权'),e('p',item.name),e('p','资源：'+plan.binding[0]),e('p','认证方：'+plan.binding[1]),e('p','已有客户端：'+plan.binding[2]),e('p','请求权限：'+plan.requested_scopes.join('、')),e('p','回调：'+plan.callback),e('p',`本地授权状态：${plan.credential_state} · 第 ${plan.credential_revision} 版`),e('p','关联范围仅覆盖当前平台登记，不代表已核对所有外部使用。保存授权不会激活路由或修改现有配置。'));
  for(const ref of plan.references)d.append(e('p',`已有引用：${ref.scope_id} / ${ref.upstream_id} · ${ref.name}`));let submitted=false;
  d.append(action('确认登录现有上游',g,async()=>{if(submitted)return;submitted=true;try{const result=await request('/api/upstream-oauth/begin',{scope_id:item.scope_id,upstream_id:item.upstream_id,plan_digest:plan.plan_digest});if(g!==generation)return;const url=new URL(result.authorization_url);if(url.protocol!=='https:'||url.username||url.password)throw Error('登录地址无效');navigateExternal(result.authorization_url);}catch(error){submitted=false;throw error;}}));
  for(const pending of plan.authorizations.filter(v=>v.state==='pending'))d.append(action('取消这项等待授权',g,async()=>{const confirm=e('dialog',undefined,'knowledge-dialog');owned.add(confirm);confirm.append(e('h2','取消等待授权'),e('p','只取消这次尚未交换的等待，不撤销已有授权或删除上游客户端。'),action('确认取消等待',g,async()=>{await request('/api/upstream-oauth/cancel',{pending_id:pending.id});if(g!==generation)return;message('等待授权已取消。');await render();}),button('返回',()=>{confirm.close();confirm.remove();owned.delete(confirm);}));view.append(confirm);confirm.showModal();}));
  d.append(button('关闭',()=>{d.close();d.remove();owned.delete(d);}));view.append(d);d.showModal();}
 return {render,deactivate,clear:deactivate};
}
