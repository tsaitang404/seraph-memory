import test from 'node:test';
import assert from 'node:assert/strict';
import { TagRegions, tagRegionDemo, constrainLayout, nodePadding, placeInTagRegions } from './tag-regions.mjs';
import { graphLayout } from './graph-view.mjs';
const setup=()=>{const data=tagRegionDemo(),regions=new TagRegions();regions.enable('主机');regions.enable('生产');return {data,regions};};
function valid(node,regions){return regions.every(r=>(node.tags||[]).includes(r.tag)?Math.hypot(node.x-r.x,node.y-r.y)<=r.radius-nodePadding+.01:Math.hypot(node.x-r.x,node.y-r.y)>=r.radius+nodePadding-.01);}
test('automatic layout confines full nodes to exact tag regions and their intersections',()=>{
  const {data,regions}=setup(),nodes=constrainLayout(graphLayout(data.entities,data.memories),regions.list());
  assert.equal(nodes.length,6);assert.ok(nodes.every(n=>!n.regionConflict&&valid(n,regions.list())));
});
test('dragging a region moves members while preserving all memberships',()=>{
  const {data,regions}=setup(),before=structuredClone(data.entities),nodes=constrainLayout(graphLayout(data.entities,data.memories),regions.list()),positions=new Map(nodes.map(n=>[n.id,{x:n.x,y:n.y}]));
  assert.equal(regions.move('主机',30,10,data.entities,positions),true);
  assert.deepEqual(data.entities,before);assert.ok(data.entities.every(n=>valid({...n,...positions.get(n.id)},regions.list())));
});
test('impossible region drag is atomic and retains previous node positions',()=>{
  const {data,regions}=setup(),nodes=constrainLayout(graphLayout(data.entities,data.memories),regions.list()),positions=new Map(nodes.map(n=>[n.id,{x:n.x,y:n.y}])),before=structuredClone(positions),old=regions.list();
  assert.equal(regions.move('主机',2000,0,data.entities,positions),false);assert.deepEqual(positions,before);assert.deepEqual(regions.list(),old);assert.match(regions.message,/被阻止/);
});
test('dragging a shared node cannot escape either tag region',()=>{
  const {regions}=setup(),node={tags:['主机','生产']},result=placeInTagRegions({x:-500,y:1000},node,regions.list());assert.equal(result.ok,true);assert.equal(valid({...node,...result.point},regions.list()),true);
});
test('hiding a region retains geometry and constraints and restores the same region',()=>{
  const {regions}=setup(),before=regions.list()[0];regions.setVisible('主机',false);
  const hidden=regions.list()[0];assert.equal(hidden.visible,false);assert.equal(hidden.radius,before.radius);assert.equal(hidden.x,before.x);
  regions.setVisible('主机',true);assert.deepEqual(regions.list()[0],before);
});
test('resize keeps membership constraints and rejects impossible shrink atomically',()=>{
  const {data,regions}=setup(),nodes=constrainLayout(graphLayout(data.entities,data.memories),regions.list()),positions=new Map(nodes.map(n=>[n.id,{x:n.x,y:n.y}]));
  assert.equal(regions.resize('主机',330,data.entities,positions),true);assert.ok(data.entities.every(n=>valid({...n,...positions.get(n.id)},regions.list())));
  const before=regions.list(),old=structuredClone(positions);assert.equal(regions.resize('主机',150,data.entities,positions),false);assert.deepEqual(regions.list(),before);assert.deepEqual(positions,old);
});
