import { PluginHost } from './plugin-host.mjs';
import { GatewayPrototype } from './gateway.mjs';
import { gatewayView } from './gateway-view.mjs';
// Bundled plugin registry: contributions are resolved at runtime, not hardcoded navigation entries.
export const triliumPlugin={apiVersion:1,id:'trilium',name:'Trilium 知识同步',version:'0.1.0-prototype',capabilities:['graph.sync.push','graph.sync.pull','note.template'],contributions:[{slot:'graph.toolbar',id:'trilium-sync',command:'trilium.open-sync',label:'Trilium 同步'},{slot:'graph.node',id:'trilium-node',command:'trilium.open-sync',label:'同步此实体'}]};
export const gatewayPlugin={apiVersion:1,id:'mcp-gateway',name:'MCP 网关',version:'0.1.0-prototype',capabilities:['gateway.configure','gateway.invoke'],contributions:[{slot:'navigation',id:'gateway-page',route:'gateway',icon:'⇄',label:'MCP 网关'},{slot:'settings.section',id:'gateway-config',label:'网关配置',route:'gateway'}]};
export const overviewPlugin={apiVersion:1,id:'graph-overview',name:'整体关系总览',version:'0.1.0-prototype',home:'graph',description:'按对象类型聚合筛选范围内的全部连接，查看整体关系并展开局部。不会把当前分页当成全图，也不会自动读取 Trilium 正文链接。',capabilities:['graph.read'],contributions:[{slot:'graph.toolbar',id:'overview',label:'整体关系总览',command:'graph-overview.open'}]};
export function createPluginHost(platform){
  const host=new PluginHost({reservedRoutes:['overview','profiles','files','memories','graph','plugins','skills','agents','settings']});
  const gateway=new GatewayPrototype();
  host.register({manifest:triliumPlugin,activate(context){
    context.registerCommand('trilium.open-sync','note.template',({entityId})=>({view:'trilium-sync',entityId}));
    context.registerCommand('trilium.push','graph.sync.push',({id,actor})=>platform.pushKnowledge(id,actor));
    context.registerCommand('trilium.pull','graph.sync.pull',({id,actor})=>platform.pullKnowledge(id,actor));
  }});
  host.register({manifest:gatewayPlugin,activate(context){
    context.registerPage('gateway',ui=>gatewayView(structuredClone({services:gateway.services,calls:gateway.calls}),platform,ui.actor,ui));
    context.registerCommand('mcp-gateway.inspect','gateway.configure',()=>structuredClone({services:gateway.services,calls:gateway.calls}));
    context.registerCommand('mcp-gateway.toggle','gateway.configure',({id})=>gateway.toggle(id));
    context.registerCommand('mcp-gateway.allow','gateway.configure',({id,actor,enabled})=>gateway.allow(id,actor,enabled));
    context.registerCommand('mcp-gateway.call','gateway.invoke',({id,actor})=>gateway.call(id,actor));
  }});
  host.register({manifest:overviewPlugin,activate(context){context.registerCommand('graph-overview.open','graph.read',()=>({view:'graph-overview'}));}});
  for(const manifest of [triliumPlugin,gatewayPlugin,overviewPlugin])host.start(manifest.id,manifest.capabilities);
  return host;
}
export function pluginContributions(platform,slot){
  if(platform.pluginHost)return platform.pluginHost.contributions(slot);
  return platform.triliumEnabled?triliumPlugin.contributions.filter(c=>c.slot===slot):[];
}
export function pluginView(platform,{heading,button,badge}){
  return heading('插件管理','非核心能力通过统一插件契约接入；菜单、页面与按钮随运行状态注入。')+
    platform.pluginHost.list().map(({manifest:m,state})=>`<section class="panel section-gap"><div class="panel-head"><h2>${m.name}</h2>${badge(state==='running'?'本页模拟运行':state==='error'?'激活失败':'已停用',state==='running'?'green':'')}</div><div class="panel-body"><p>插件 ID：${m.id} · 版本 ${m.version} · 插件 API ${m.apiVersion}</p><p>${m.description||(m.id==='trilium'?'提供实体笔记映射、模板与双向同步。':'提供统一 MCP 工具入口与路由，停用后从导航移除；记忆核心继续工作。')}</p><p class="muted">声明能力：${m.capabilities.join('、')}</p><p class="muted">扩展点：${m.contributions.map(c=>c.slot).join('、')}</p><div class="actions">${button('plugin-lifecycle',m.id,state==='running'?'停用插件':'运行插件',true)}<a href="#${m.home||(m.id==='trilium'?'settings':'gateway')}" class="button">配置与使用</a></div></div></section>`).join('')+
    '<div class="guide section-gap">框架已实现注册、生命周期、扩展点与命令能力检查。仅加载随原型提供的内置代码；能力检查不是进程隔离，也不是生产认证。第三方插件安装、隔离运行和真实服务执行尚未实现。</div>'+
    '<section class="panel"><div class="panel-head"><h2>插件开发契约</h2></div><div class="panel-body"><p>清单声明稳定 ID、版本、API 版本、所需能力和扩展点；激活时注册命令，停用时释放资源。插件只能通过受控命令请求服务，不能通过菜单名获得权限。</p><p>核心保留记忆身份、来源、版本、事务、权限及晋升规则。同步、外部存储和 MCP 网关等可选能力由插件提供。</p><p class="muted">已有连接、凭据和外部对象继续复用，插件启用不创建云资源或替代连接。</p></div></section>';
}
