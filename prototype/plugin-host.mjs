export const pluginApiVersion=1;
const slots=new Set(['navigation','graph.toolbar','graph.node','settings.section']);
export class PluginHost {
  constructor({reservedRoutes=[]}={}){this.plugins=new Map();this.commands=new Map();this.pages=new Map();this.events=[];this.reservedRoutes=new Set(reservedRoutes);}
  register(definition){
    const m=structuredClone(definition.manifest);
    if(!m||m.apiVersion!==pluginApiVersion||!/^\w[\w.-]*$/.test(m.id)||!m.name||!m.version||!Array.isArray(m.capabilities)||!Array.isArray(m.contributions))throw new Error('插件声明或 API 版本无效。');
    if(this.plugins.has(m.id))throw new Error('同一插件 ID 已注册，请复用既有实例。');
    const ids=new Set(),routes=new Set();
    for(const c of m.contributions){
      if(!slots.has(c.slot)||!c.id||ids.has(c.id)||!c.label)throw new Error('插件扩展点声明无效。');ids.add(c.id);
      if(c.slot==='navigation'&&(!c.route||routes.has(c.route)||this.reservedRoutes.has(c.route)||[...this.plugins.values()].some(p=>p.manifest.contributions.some(x=>x.route===c.route))))throw new Error('插件页面与既有路由冲突。');
      if(c.slot==='navigation')routes.add(c.route);
    }
    this.plugins.set(m.id,{manifest:m,definition,state:'stopped',grants:[],cleanup:[]});
  }
  get(id){const p=this.plugins.get(id);if(!p)throw new Error('插件未注册。');return p;}
  running(id){return this.get(id).state==='running';}
  start(id,grants=[]){
    const p=this.get(id);if(p.state==='running')return;
    if(p.manifest.capabilities.some(c=>!grants.includes(c)))throw new Error('插件所需能力尚未授予。');
    p.grants=[...grants];p.state='starting';
    const context=Object.freeze({
      registerPage:(route,renderer)=>{
        if(!p.manifest.contributions.some(c=>c.slot==='navigation'&&c.route===route)||this.pages.has(route)||typeof renderer!=='function')throw new Error('页面未声明或已注册。');
        this.pages.set(route,{owner:id,renderer});p.cleanup.push(()=>this.pages.delete(route));
      },
      registerCommand:(name,capability,handler)=>{
        if(!name.startsWith(id+'.')||this.commands.has(name)||!p.manifest.capabilities.includes(capability)||!p.grants.includes(capability)||typeof handler!=='function')throw new Error('插件命令或能力声明不匹配。');
        this.commands.set(name,{owner:id,capability,handler});
        p.cleanup.push(()=>this.commands.delete(name));
      },
      onDispose:callback=>{if(typeof callback!=='function')throw new Error('无效释放函数。');p.cleanup.push(callback);},
    });
    try{
      const result=p.definition.activate?.(context);
      if(result&&typeof result.then==='function')throw new Error('原型仅支持同步激活。');
      p.state='running';this.events.push({pluginId:id,event:'started'});
    }catch{
      this.dispose(p);p.state='error';this.events.push({pluginId:id,event:'activation-failed'});throw new Error('插件激活失败，扩展点与命令已撤销。');
    }
  }
  dispose(p){for(const cleanup of p.cleanup.reverse()){try{cleanup();}catch{}}p.cleanup=[];p.grants=[];}
  stop(id){const p=this.get(id);this.dispose(p);p.state='stopped';this.events.push({pluginId:id,event:'stopped'});}
  contributions(slot){return [...this.plugins.values()].filter(p=>p.state==='running').flatMap(p=>p.manifest.contributions.filter(c=>c.slot===slot).map(c=>({...structuredClone(c),pluginId:p.manifest.id})));}
  renderPage(route,context){const page=this.pages.get(route);if(!page||!this.running(page.owner))throw new Error('插件页面未运行。');return page.renderer(context);}
  invoke(name,args){
    const command=this.commands.get(name);
    if(!command||!this.running(command.owner)||!this.get(command.owner).grants.includes(command.capability))throw new Error('插件未运行或命令能力已撤销。');
    try{return command.handler(args);}catch{throw new Error('插件操作未完成，请检查配置、同步方向和版本冲突。');}
  }
  list(){return [...this.plugins.values()].map(p=>({manifest:structuredClone(p.manifest),state:p.state,grants:[...p.grants]}));}
}
