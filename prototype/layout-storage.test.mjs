import test from 'node:test';
import assert from 'node:assert/strict';
import { GraphWorkspace } from './graph-scope.mjs';
import { connectLayoutStorage, encodeLayout, decodeLayout, reconcileLayoutRegions, projectedLayoutPosition } from './layout-storage.mjs';
const allowed={nodeIds:new Set(['a']),tags:new Set(['host'])};
const storage=()=>{const map=new Map();return {getItem:key=>map.get(key)||null,setItem:(key,value)=>map.set(key,value)};};
test('layout reload restores visibility, geometry, node positions and viewport',()=>{
  const s=storage(),w=new GraphWorkspace();connectLayoutStorage(w,s,'dataset:agent',allowed);
  w.tagRegions.enable('host');w.tagRegions.setVisible('host',false);Object.assign(w.tagRegions.regions.get('host'),{x:510,y:390,radius:340});w.savePosition('a',500,400);w.viewport={zoom:1.2,x:40,y:50};w.saveLayout();
  const restored=new GraphWorkspace();connectLayoutStorage(restored,s,'dataset:agent',allowed);
  assert.equal(restored.layout,'manual');assert.deepEqual(restored.positions.get('a'),{x:500,y:400});assert.equal(restored.tagRegions.list()[0].visible,false);assert.equal(restored.tagRegions.list()[0].radius,340);assert.equal(restored.tagRegions.list()[0].x,510);assert.deepEqual(restored.viewport,w.viewport);
});
test('namespaces isolate layouts; removed entities and tags are pruned',()=>{
  const s=storage(),w=new GraphWorkspace();connectLayoutStorage(w,s,'first',allowed);w.savePosition('a',500,400);w.tagRegions.enable('host');w.saveLayout();
  const other=new GraphWorkspace();connectLayoutStorage(other,s,'second',allowed);assert.equal(other.positions.size,0);
  const pruned=decodeLayout(s.getItem('first'),{nodeIds:new Set(),tags:new Set()});assert.equal(pruned.positions.length,0);assert.equal(pruned.regions.length,0);
});
test('storage only writes layout metadata, and corrupted data does not partially restore',()=>{
  const w=new GraphWorkspace();w.privateText='not layout';w.apiKey='not layout';assert.equal(JSON.stringify(encodeLayout(w)).includes('not layout'),false);
  const s=storage();s.setItem('bad',JSON.stringify({version:1,layout:'manual',positions:[{id:'a',x:500,y:500}],regions:[{tag:'host',x:1,y:1,radius:0,visible:true}]}));
  const restored=new GraphWorkspace();connectLayoutStorage(restored,s,'bad',allowed);assert.equal(restored.layout,'auto');assert.equal(restored.positions.size,0);assert.match(restored.layoutStorageMessage,/不可用/);
});
test('write failures are visible instead of silently claiming success',()=>{
  const w=new GraphWorkspace();connectLayoutStorage(w,{getItem:()=>null,setItem:()=>{throw new Error('quota');}},'key',allowed);w.saveLayout();assert.match(w.layoutStorageMessage,/未能保存/);
});

test('platform reload retains hidden alias positions and dormant tag geometry through merge and release',()=>{
  const original=new GraphWorkspace();original.savePosition('old',210,310);original.tagRegions.enable('old-tag');
  Object.assign(original.tagRegions.regions.get('old-tag'),{x:410,y:350,radius:280,visible:false});
  const saved=encodeLayout(original),merged=decodeLayout(JSON.stringify(saved),{nodeIds:new Set(['root']),tags:new Set(),preserveUnknown:true});
  const w=new GraphWorkspace();w.layout=merged.layout;w.positions=new Map(merged.positions.map(p=>[p.id,{x:p.x,y:p.y}]));
  w.retainedLayoutRegions=new Map(merged.regions.map(r=>[r.tag,r]));reconcileLayoutRegions(w,new Set());
  assert.equal(w.tagRegions.list().length,0,'dormant regions must not constrain unrelated nodes');
  assert.deepEqual(projectedLayoutPosition(w,{id:'root',alias_entity_ids:['old']}),{x:210,y:310});
  assert.equal(w.positions.has('root'),false,'display projection must not persist an invented canonical position');
  w.savePosition('root',650,400);const next=encodeLayout(w);
  assert.deepEqual(next.positions.find(p=>p.id==='old'),{id:'old',x:210,y:310});assert.deepEqual(next.regions,saved.regions);
  const released=decodeLayout(JSON.stringify(next),{nodeIds:new Set(['old','root']),tags:new Set(['old-tag']),preserveUnknown:true});
  const restored=new GraphWorkspace();restored.positions=new Map(released.positions.map(p=>[p.id,{x:p.x,y:p.y}]));restored.retainedLayoutRegions=new Map(released.regions.map(r=>[r.tag,r]));
  reconcileLayoutRegions(restored,new Set(['old-tag']));
  assert.deepEqual(projectedLayoutPosition(restored,{id:'old'}),{x:210,y:310});assert.deepEqual(projectedLayoutPosition(restored,{id:'root'}),{x:650,y:400});
  const region=restored.tagRegions.list()[0];assert.equal(region.visible,false);assert.equal(region.radius,280);assert.equal(region.x,410);
});
test('canonical manual position takes precedence and alias fallback is deterministic without tag transfer',()=>{
  const w=new GraphWorkspace();w.savePosition('z',200,250);w.savePosition('a',350,450);
  const node={id:'root',alias_entity_ids:['z','a'],tags:['canonical-tag']};
  assert.deepEqual(projectedLayoutPosition(w,node),{x:350,y:450});assert.deepEqual(node.tags,['canonical-tag']);
  w.savePosition('root',600,500);assert.deepEqual(projectedLayoutPosition(w,node),{x:600,y:500});
  assert.deepEqual(w.positions.get('a'),{x:350,y:450});
});
test('dormant regions retain live geometry when disappearing and reappearing',()=>{
  const w=new GraphWorkspace();w.tagRegions.enable('host');w.tagRegions.regions.get('host').radius=410;
  reconcileLayoutRegions(w,new Set());assert.equal(w.tagRegions.list().length,0);
  assert.equal(encodeLayout(w).regions[0].radius,410);
  reconcileLayoutRegions(w,new Set(['host']));assert.equal(w.tagRegions.list()[0].radius,410);
  w.tagRegions.regions.get('host').radius=430;assert.equal(encodeLayout(w).regions[0].radius,430);
});
