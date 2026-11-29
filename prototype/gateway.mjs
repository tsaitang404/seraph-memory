// UI-only fixtures. No upstream connections or credentials.
export class GatewayPrototype {
  constructor() {
    this.services = [
      { id:'notes', name:'Trilium', description:'笔记读取与知识同步工具样例', tool:'trilium.notes_read', transport:'远程 HTTP（目标）', enabled:true, agents:['hermes','dsh','openclaw'] },
      { id:'images', name:'poto', description:'图床工具样例；实际权限与接口待核实', tool:'poto.image_list', transport:'远程 HTTP（目标）', enabled:true, agents:['hermes'] },
    ];
    this.calls=[];
  }
  service(id) { const service=this.services.find(s=>s.id===id); if(!service)throw new Error('未知模拟服务'); return service; }
  toggle(id) { const s=this.service(id);s.enabled=!s.enabled; }
  allow(id,actor,enabled) { const s=this.service(id);s.agents=s.agents.filter(a=>a!==actor);if(enabled)s.agents.push(actor); }
  call(id,actor) {
    const s=this.service(id);
    const result=!s.agents.includes(actor)?'模拟拒绝：Agent 无此工具权限':!s.enabled?'模拟拒绝：上游已停用':'模拟路由通过；未发起真实上游调用';
    this.calls.push({tool:s.tool,actor,result});return result;
  }
}
