import { TagRegions } from './tag-regions.mjs';
export class GraphWorkspace {
  constructor(){this.objects='all';this.type='all';this.tag='all';this.tagRegions=new TagRegions();this.regionMembers=[];this.relation='all';this.boundary='incident';this.limit=25;this.layout='auto';this.positions=new Map();this.selected=new Set();}
  query(entities,edges,search=''){
    // Callers supply only entities already authorized for this graph.
    const available=entities,byId=new Map(available.map(e=>[e.id,e]));
    const validEdges=edges.filter(e=>byId.has(e.subject)&&byId.has(e.target));
    const referenced=new Set(validEdges.flatMap(e=>[e.subject,e.target]));
    const ids=new Set(available.filter(e=>(this.type==='all'||e.type===this.type)&&(this.tag==='all'||(e.tags||[]).includes(this.tag))).map(e=>e.id));
    const needle=search.toLowerCase();
    const matching=this.objects==='unlinked'?[]:validEdges.filter(e=>{
      if(this.relation!=='all'&&e.predicate!==this.relation)return false;
      const inside=this.boundary==='internal'?ids.has(e.subject)&&ids.has(e.target):ids.has(e.subject)||ids.has(e.target);
      if(!inside)return false;
      return !needle||[e.text,e.predicate,byId.get(e.subject)?.name,byId.get(e.target)?.name,...(byId.get(e.subject)?.tags||[]),...(byId.get(e.target)?.tags||[])].join(' ').toLowerCase().includes(needle);
    });
    const unlinked=this.objects==='connected'||(this.objects!=='unlinked'&&this.relation!=='all')?[]:
      available.filter(e=>ids.has(e.id)&&!referenced.has(e.id)&&(!needle||[e.id,e.name,e.type,e.description,...(e.tags||[])].join(' ').toLowerCase().includes(needle)));
    const resultIds=new Set([...matching.flatMap(e=>[e.subject,e.target]),...unlinked.map(e=>e.id)]);
    return {available,scopeIds:ids,matching,unlinked,nodeIds:resultIds,total:matching.length+unlinked.length};
  }
  page(scope,offset=0){
    // One bounded page of relationships and/or unlinked objects, not all nodes.
    const end=offset+this.limit,edges=scope.matching.slice(offset,end);
    const unlinked=scope.unlinked.slice(Math.max(0,offset-scope.matching.length),Math.max(0,end-scope.matching.length));
    return {edges,unlinked,nodeIds:new Set([...edges.flatMap(e=>[e.subject,e.target]),...unlinked.map(e=>e.id)])};
  }

  select(ids){this.selected=new Set(ids);}
  savePosition(id,x,y){if(Number.isFinite(x)&&Number.isFinite(y)){this.positions.set(id,{x,y});this.layout='manual';}}
}

export function aggregateGraph(entities,edges,{includeUnlinked=false}={}){
  const ids=new Set(edges.flatMap(e=>[e.subject,e.target])),nodes=includeUnlinked?entities:entities.filter(e=>ids.has(e.id)),byId=new Map(nodes.map(n=>[n.id,n]));
  const groups=new Map(),links=new Map();
  for(const n of nodes){const type=n.type||'未分类';if(!groups.has(type))groups.set(type,{type,count:0});groups.get(type).count++;}
  for(const e of edges){const a=byId.get(e.subject)?.type||'未分类',b=byId.get(e.target)?.type||'未分类',key=JSON.stringify([a,b]);if(!links.has(key))links.set(key,{source:a,target:b,count:0,relations:{}});const link=links.get(key);link.count++;link.relations[e.predicate]=(link.relations[e.predicate]||0)+1;}
  return {nodeCount:nodes.length,edgeCount:edges.length,groups:[...groups.values()],links:[...links.values()]};
}
export function overviewView(entities,edges,{esc,button,includeUnlinked=false}){
  const graph=aggregateGraph(entities,edges,{includeUnlinked}),groups=graph.groups.sort((a,b)=>b.count-a.count),positions=new Map(groups.map((g,i)=>[g.type,{x:500+350*Math.cos(i*2*Math.PI/Math.max(1,groups.length)),y:300+220*Math.sin(i*2*Math.PI/Math.max(1,groups.length))}]));
  return `<section class="panel section-gap"><div class="panel-head"><h2>整体关系总览 · 按对象类型聚合</h2><span class="pill">${graph.nodeCount} 个实体 · ${graph.edgeCount} 条关系</span></div><div class="panel-body"><p class="muted">基于当前筛选范围的对象与全部关系，而非当前页；无连线的类型组也可显示。点击类型组展开局部；线表示类型组间连接数量，详细关系类型在下方列出。这里只汇总已有原生关系，不冒充完整 Trilium 正文超链接地图。</p><svg viewBox="0 0 1000 600" class="overview-graph" aria-label="整体关系聚合图">${graph.links.map(l=>{const a=positions.get(l.source),b=positions.get(l.target);if(a===b)return '';return `<g><line x1="${a.x}" y1="${a.y}" x2="${b.x}" y2="${b.y}" stroke="#b8cbbf" stroke-width="${Math.min(8,1+Math.log1p(l.count))}"/><text x="${(a.x+b.x)/2}" y="${(a.y+b.y)/2}" text-anchor="middle">${l.count}</text></g>`;}).join('')}${groups.map(g=>{const p=positions.get(g.type);return `<g data-action="graph-overview-expand" data-id="${esc(g.type)}" role="button" tabindex="0" aria-label="展开类型 ${esc(g.type)}"><circle cx="${p.x}" cy="${p.y}" r="46" fill="#edf5ef" stroke="#76a38a"/><text x="${p.x}" y="${p.y-4}" text-anchor="middle">${esc(g.type)}</text><text x="${p.x}" y="${p.y+16}" text-anchor="middle">${g.count}</text></g>`;}).join('')}</svg><details><summary>查看全部组间关系统计（含方向与组内连接）</summary>${graph.links.map(l=>`<p><strong>${esc(l.source)} → ${esc(l.target)}：${l.count}</strong><small class="muted"> · ${Object.entries(l.relations).map(([key,count])=>`${esc(key)} ${count}`).join('、')}</small></p>`).join('')}</details>${button('graph-overview-close','','关闭总览')}</div></section>`;
}
