const validNumber=n=>typeof n==='number'&&Number.isFinite(n)&&Math.abs(n)<=100000;
export function encodeLayout(workspace){
  return {version:1,layout:workspace.layout,
    regions:workspace.tagRegions.list().map(({tag,x,y,radius,visible})=>({tag,x,y,radius,visible:visible!==false})),
    positions:[...workspace.positions].map(([id,p])=>({id,x:p.x,y:p.y})),
    viewport:{zoom:workspace.viewport?.zoom||1,x:workspace.viewport?.x||0,y:workspace.viewport?.y||0}};
}
export function decodeLayout(raw,{nodeIds,tags}){
  if(typeof raw!=='string'||raw.length>2000000)throw new Error('Invalid layout size');
  const value=JSON.parse(raw);
  if(!value||value.version!==1||!['auto','manual'].includes(value.layout)||!Array.isArray(value.regions)||value.regions.length>10000||!Array.isArray(value.positions)||value.positions.length>20000)throw new Error('Invalid layout');
  const regionIds=new Set(),positionsIds=new Set();
  const regions=value.regions.filter(r=>{
    if(!r||typeof r.tag!=='string'||!validNumber(r.x)||!validNumber(r.y)||!validNumber(r.radius)||r.radius<150||r.radius>900||typeof r.visible!=='boolean'||regionIds.has(r.tag))throw new Error('Invalid region');
    regionIds.add(r.tag);return tags.has(r.tag);
  }).map(({tag,x,y,radius,visible})=>({tag,x,y,radius,visible}));
  const positions=value.positions.filter(p=>{
    if(!p||typeof p.id!=='string'||!validNumber(p.x)||!validNumber(p.y)||positionsIds.has(p.id))throw new Error('Invalid position');positionsIds.add(p.id);return nodeIds.has(p.id);
  }).map(({id,x,y})=>({id,x,y}));
  const viewport=value.viewport||{zoom:1,x:0,y:0};
  if(!validNumber(viewport.zoom)||viewport.zoom<.35||viewport.zoom>2.5||!validNumber(viewport.x)||!validNumber(viewport.y))throw new Error('Invalid viewport');
  return {layout:value.layout,regions,positions,viewport:{zoom:viewport.zoom,x:viewport.x,y:viewport.y}};
}
export function connectLayoutStorage(workspace,storage,key,allowed){
  if(workspace.layoutStorage)return;
  workspace.layoutStorage={storage,key};
  try{
    const raw=storage.getItem(key);
    if(raw){const saved=decodeLayout(raw,allowed);workspace.layout=saved.layout;workspace.positions=new Map(saved.positions.map(p=>[p.id,{x:p.x,y:p.y}]));workspace.tagRegions.regions.clear();for(const r of saved.regions){workspace.tagRegions.enable(r.tag);Object.assign(workspace.tagRegions.regions.get(r.tag),r);}workspace.viewport=saved.viewport;workspace.layoutStorageMessage='已恢复此数据集与 Agent 的本机布局。';}
  }catch{workspace.layoutStorageMessage='旧布局不可用，已采用默认布局；知识数据未修改。';}
  workspace.saveLayout=()=>{
    try{storage.setItem(key,JSON.stringify(encodeLayout(workspace)));workspace.layoutStorageMessage='布局已自动保存到当前浏览器。';}
    catch{workspace.layoutStorageMessage='浏览器未能保存布局；本次修改仅在当前页生效。';}
    const status=typeof document==='undefined'?null:document.querySelector('#layout-save-status');if(status)status.textContent=workspace.layoutStorageMessage;
  };
}
