import { seed } from './model.mjs';
export const nodePadding=102;
const palette=['#b8dfcd','#bdd2f4','#eed0ae','#dcc8ec','#f0bdce','#c6dddd'];
export function projectToRegions(point,regions){
  let p={x:point.x,y:point.y};
  for(let step=0;step<180;step++){
    let changed=false;
    for(const r of regions){const radius=r.radius-nodePadding,dx=p.x-r.x,dy=p.y-r.y,d=Math.hypot(dx,dy);if(radius<1)return {ok:false,point:p};if(d>radius){p={x:r.x+dx/d*radius,y:r.y+dy/d*radius};changed=true;}}
    if(!changed)break;
  }
  return {ok:regions.every(r=>Math.hypot(p.x-r.x,p.y-r.y)<=r.radius-nodePadding+.001),point:p};
}
export function memberRegions(node,regions){return regions.filter(r=>(node.tags||[]).includes(r.tag));}
export function placeInTagRegions(point,node,regions){
  const positive=memberRegions(node,regions),negative=regions.filter(r=>!positive.includes(r));
  const valid=p=>positive.every(r=>Math.hypot(p.x-r.x,p.y-r.y)<=r.radius-nodePadding+.001)&&negative.every(r=>Math.hypot(p.x-r.x,p.y-r.y)>=r.radius+nodePadding-.001);
  if(valid(point))return {ok:true,point:{...point}};
  let p={...point};
  for(let step=0;step<70;step++){
    const projected=projectToRegions(p,positive);if(!projected.ok)return projected;p=projected.point;
    for(const r of negative){const dx=p.x-r.x||.01,dy=p.y-r.y,d=Math.hypot(dx,dy),radius=r.radius+nodePadding;if(d<radius)p={x:r.x+dx/d*radius,y:r.y+dy/d*radius};}
    if(valid(p))return {ok:true,point:p};
  }
  const candidates=[];
  for(const r of positive)for(const fraction of [1,.6,0])for(let i=0;i<40;i++){const angle=i*Math.PI*2/40;candidates.push({x:r.x+Math.cos(angle)*(r.radius-nodePadding)*fraction,y:r.y+Math.sin(angle)*(r.radius-nodePadding)*fraction});}
  for(const x of [105,300,600,900,1095])for(const y of [55,180,360,540,665])candidates.push({x,y});
  const best=candidates.filter(valid).sort((a,b)=>Math.hypot(a.x-point.x,a.y-point.y)-Math.hypot(b.x-point.x,b.y-point.y))[0];
  return best?{ok:true,point:best}:{ok:false,point:{...point}};
}
export function constrainLayout(nodes,regions,{avoidCollisions=true}={}){
  const placed=nodes.map(n=>{const p=placeInTagRegions(n,n,regions);return {...n,...p.point,regionConflict:!p.ok};});
  for(let step=0;step<(avoidCollisions?90:0);step++){
    for(let i=0;i<placed.length;i++)for(let j=i+1;j<placed.length;j++){
      const a=placed[i],b=placed[j],dx=b.x-a.x,dy=b.y-a.y,ox=205-Math.abs(dx),oy=76-Math.abs(dy);
      if(ox>0&&oy>0){if(ox<oy){const shift=Math.min(6,ox/2)*(dx>=0?1:-1);a.x-=shift;b.x+=shift;}else{const shift=Math.min(6,oy/2)*(dy>=0?1:-1);a.y-=shift;b.y+=shift;}}
    }
    for(const n of placed){const p=placeInTagRegions(n,n,regions);n.x=p.point.x;n.y=p.point.y;n.regionConflict=!p.ok;}
  }
  return placed;
}
export class TagRegions {
  constructor(){this.regions=new Map();this.message='';}
  enable(tag){
    if(!this.regions.has(tag)){const i=this.regions.size,angle=i*2.4;this.regions.set(tag,{tag,x:i===0?470:i===1?730:600+110*Math.cos(angle),y:i<2?360:360+90*Math.sin(angle),radius:310,visible:true,color:palette[i%palette.length]});}
  }
  setVisible(tag,visible){if(!this.regions.has(tag))this.enable(tag);this.regions.get(tag).visible=Boolean(visible);this.message=visible?'分组区域已显示。':'已隐藏区域外观；成员归属和布局约束保留。';}
  resize(tag,radius,nodes,positions){
    const original=this.regions.get(tag);if(!original||!Number.isFinite(radius)||radius<150||radius>900){this.message='区域半径应在 150–900 之间。';return false;}
    const regions=this.list().map(r=>r.tag===tag?{...r,radius}:r),next=new Map();
    for(const node of nodes){const start=positions.get(node.id)||{x:original.x,y:original.y},p=placeInTagRegions(start,node,regions);if(!p.ok){this.message='缩放被阻止：当前大小无法容纳成员及其重叠约束。';return false;}next.set(node.id,p.point);}
    this.regions.set(tag,{...original,radius});for(const [id,p] of next)positions.set(id,p);this.message='区域大小已调整，成员仍保留在对应范围内。';return true;
  }
  disable(tag){this.regions.delete(tag);this.message='';}
  list(){return [...this.regions.values()].map(r=>({...r}));}
  move(tag,dx,dy,nodes,positions){
    const original=this.regions.get(tag);if(!original)return false;
    const regions=this.list().map(r=>r.tag===tag?{...r,x:r.x+dx,y:r.y+dy}:r),next=new Map();
    for(const node of nodes){
      const start=positions.get(node.id)||{x:original.x,y:original.y};
      const member=(node.tags||[]).includes(tag);
      const p=placeInTagRegions({x:start.x+(member?dx:0),y:start.y+(member?dy:0)},node,regions);
      if(!p.ok){this.message='区域移动被阻止：多标签成员没有可容纳的重叠空间。原位置与归属均保留。';return false;}
      next.set(node.id,p.point);
    }
    this.regions.set(tag,{...original,x:original.x+dx,y:original.y+dy});
    for(const [id,p] of next)positions.set(id,p);
    this.message='区域已移动；成员随区域移动，共享成员仍受全部所属区域约束。';return true;
  }
}
export function tagRegionDemo(){
  const demo=structuredClone(seed);
  demo.dataset={kind:'tag-region-demo'};
  const nodes=[['host-a','主机 A',['主机','生产']],['host-b','主机 B',['主机','生产']],['host-c','主机 C',['主机']],['host-d','主机 D',['主机']],['service-a','服务 A',['生产']],['service-b','服务 B',['生产']]];
  demo.entities=nodes.map(([id,name,tags])=>({id:`tag-demo:${id}`,name,tags,type:id.startsWith('host')?'主机':'服务',description:'仅用于标签分组布局演示'}));
  demo.memories=nodes.slice(0,4).map(([id,name],i)=>({id:`tag-demo:relation-${i}`,revision:1,text:`${name} 连接 ${i%2?'服务 B':'服务 A'}`,subject:`tag-demo:${id}`,predicate:'连接',target:`tag-demo:service-${i%2?'b':'a'}`,scope:'project:image-host',core:true,relation:true,pinned:false,status:'confirmed',history:[],evidence:[{id:'tag-demo',kind:'demo',text:'合成布局演示数据，不代表真实资产',strong:true}]}));
  return demo;
}
