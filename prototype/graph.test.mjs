import test from 'node:test';
import assert from 'node:assert/strict';
import { MemoryWorkbench } from './workbench.mjs';
import { graphLayout } from './graph-view.mjs';
import { pluginContributions } from './plugins.mjs';
test('plugin lifecycle controls every graph contribution without removing graph data',()=>{
  const p=new MemoryWorkbench(),before=p.graph('hermes');
  assert.equal(pluginContributions(p,'graph.toolbar').filter(c=>c.pluginId==='trilium').length,1);
  p.triliumEnabled=false;assert.equal(pluginContributions(p,'graph.toolbar').filter(c=>c.pluginId==='trilium').length,0);assert.equal(pluginContributions(p,'graph.node').length,0);
  assert.deepEqual(p.graph('hermes'),before);
});
test('entity edits keep identity, aliases and history; stale edit is rejected',()=>{
  const p=new MemoryWorkbench(),before=p.editableEntity('service-twikoo','hermes');
  p.editEntity(before.id,{name:'Twikoo 服务',type:before.type,description:'服务说明',reason:'用户确认',expectedRevision:1},'hermes');
  const after=p.editableEntity(before.id,'dsh');assert.equal(after.id,before.id);assert.ok(after.aliases.includes('Twikoo'));assert.equal(after.history[0].name,'Twikoo');
  assert.throws(()=>p.editEntity(before.id,{name:'old',type:'服务',reason:'x',expectedRevision:1},'hermes'));
  const note=p.knowledgeNotes.get(p.get('MEM-001','hermes').knowledgeNoteId);assert.equal(p.pluginStatus(note,'hermes').localChanged,true);
});
test('line edits change relation type once, preserve history and synchronize to plugin',()=>{
  const p=new MemoryWorkbench(),op={operationId:'edge-edit',actor:'hermes',kind:'correct',memoryId:'MEM-001',expectedRevision:1,data:{text:'Twikoo 依赖于 twikoo-assets。',predicate:'依赖于',target:'bucket-assets',reason:'核实'}};
  p.apply(op);const replay=p.apply(op);assert.equal(replay.predicate,'依赖于');assert.equal(replay.revision,2);assert.equal(replay.history[0].predicate,'使用');
  const id=replay.knowledgeNoteId;p.pushKnowledge(id,'hermes');assert.equal(p.knowledgeNotes.get(id).blocks[op.memoryId].predicate,'依赖于');
});
test('graph layout is deterministic, bounded, and preserves entity identity',()=>{
  const p=new MemoryWorkbench(),edges=p.graph('hermes'),nodes=p.state.entities.filter(e=>edges.some(m=>m.subject===e.id||m.target===e.id));
  const first=graphLayout(nodes,edges);assert.deepEqual(first,graphLayout(nodes,edges));assert.equal(first.length,nodes.length);assert.ok(first.every(n=>Number.isFinite(n.x)&&n.x>=105&&n.x<=1095&&n.y>=55&&n.y<=665));
});
