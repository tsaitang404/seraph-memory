export function createUpstreamAuthorizationUI({view,request,element:e,button,message,navigateExternal=url=>location.assign(url)}){
 let generation=0;const owned=new Set();
 function deactivate(){generation++;for(const n of owned){if(n.tagName==='DIALOG')n.close();n.remove();}owned.clear();}
 function action(label,g,fn){return button(label,async()=>{if(g===generation)await fn();});}
 function panel(title,text){const box=e('section',undefined,'card');box.append(e('h2',title),e('p',text));view.append(box);owned.add(box);return box;}
 async function render(){deactivate();const g=generation;try{const status=await request('/api/upstream-oauth/status');if(g!==generation)return;if(!status.enabled){panel('上游服务授权','此服务尚未启用上游登录。已有网关连接保持原状。');return;}if(!status.is_owner){panel('上游服务授权','上游登录由平台所有者管理。');return;}
  const box=panel('上游服务授权','仅使用管理员已准备的现有客户端与连接。本页只保存授权；启用连接需另行核对，并重新发现和审核工具。');const result=await request('/api/upstream-oauth/connections');if(g!==generation)return;
  if(!result.items.length)box.append(e('p','没有已准备的现有上游连接。'));for(const item of result.items){const row=e('article',undefined,'card');row.append(e('h3',item.name),e('p',item.resource),action('核对上游授权',g,async()=>{const plan=await request('/api/upstream-oauth/preview',{scope_id:item.scope_id,upstream_id:item.upstream_id});if(g!==generation)return;review(item,plan,g);}));box.append(row);}
 }catch{if(g===generation){deactivate();panel('上游服务授权','授权设置暂不可用，其他设置仍可使用。');}}}
 function review(item,plan,g){const d=e('dialog',undefined,'knowledge-dialog');owned.add(d);d.append(e('h2','核对上游授权'),e('p',item.name),e('p','资源：'+plan.binding[0]),e('p','认证方：'+plan.binding[1]),e('p','已有客户端：'+plan.binding[2]),e('p','请求权限：'+plan.requested_scopes.join('、')),e('p','回调：'+plan.callback),e('p',`本地授权状态：${plan.credential_state} · 第 ${plan.credential_revision} 版`),e('p','关联范围仅覆盖当前平台登记，不代表已核对所有外部使用。保存授权不会激活路由或修改现有配置。'));
  for(const ref of plan.references)d.append(e('p',`已有引用：${ref.scope_id} / ${ref.upstream_id} · ${ref.name}`));let submitted=false;
  d.append(action('确认登录现有上游',g,async()=>{if(submitted)return;submitted=true;try{const result=await request('/api/upstream-oauth/begin',{scope_id:item.scope_id,upstream_id:item.upstream_id,plan_digest:plan.plan_digest});if(g!==generation)return;const url=new URL(result.authorization_url);if(url.protocol!=='https:'||url.username||url.password)throw Error('登录地址无效');navigateExternal(result.authorization_url);}catch(error){submitted=false;throw error;}}));
  for(const pending of plan.authorizations.filter(v=>v.state==='pending'))d.append(action('取消这项等待授权',g,async()=>{const confirm=e('dialog',undefined,'knowledge-dialog');owned.add(confirm);confirm.append(e('h2','取消等待授权'),e('p','只取消这次尚未交换的等待，不撤销已有授权或删除上游客户端。'),action('确认取消等待',g,async()=>{await request('/api/upstream-oauth/cancel',{pending_id:pending.id});if(g!==generation)return;message('等待授权已取消。');await render();}),button('返回',()=>{confirm.close();confirm.remove();owned.delete(confirm);}));view.append(confirm);confirm.showModal();}));
  d.append(button('关闭',()=>{d.close();d.remove();owned.delete(d);}));view.append(d);d.showModal();}
 return {render,deactivate,clear:deactivate};
}
