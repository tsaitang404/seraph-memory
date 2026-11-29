import test from 'node:test';
import assert from 'node:assert/strict';
import { GraphWorkspace } from './graph-scope.mjs';
import { connectLayoutStorage, encodeLayout, decodeLayout } from './layout-storage.mjs';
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
