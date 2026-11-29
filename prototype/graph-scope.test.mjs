import test from 'node:test';
import assert from 'node:assert/strict';
import { GraphWorkspace, aggregateGraph } from './graph-scope.mjs';
const entities=[{id:'a',type:'service',tags:['production']},{id:'b',type:'host',tags:['production']},{id:'c',type:'host',tags:['test']}];
const edges=[{id:'ab',subject:'a',predicate:'runs_on',target:'b'},{id:'bc',subject:'b',predicate:'connects',target:'c'}];
test('type and tag filtering distinguish relation boundaries without set operations',()=>{
  const w=new GraphWorkspace();w.type='host';w.tag='production';w.boundary='internal';
  let q=w.query(entities,edges);assert.deepEqual([...q.scopeIds],['b']);assert.equal(q.matching.length,0);
  w.boundary='incident';assert.equal(w.query(entities,edges).matching.length,2);
  w.tag='test';assert.deepEqual([...w.query(entities,edges).scopeIds],['c']);
  assert.equal(Object.hasOwn(w,'operation'),false);
});
test('relationship filtering and selection use the whole result rather than a page',()=>{
  const w=new GraphWorkspace();w.relation='runs_on';const q=w.query(entities,edges);assert.equal(q.matching.length,1);assert.deepEqual([...q.nodeIds],['a','b']);w.select(q.nodeIds);assert.equal(w.selected.size,2);
});
test('manual positions survive scope changes without changing knowledge',()=>{
  const w=new GraphWorkspace(),before=structuredClone(entities);w.savePosition('a',210,350);w.type='host';w.query(entities,edges);assert.equal(w.layout,'manual');assert.deepEqual(w.positions.get('a'),{x:210,y:350});assert.deepEqual(entities,before);
});
test('overview aggregates all scoped edges with direction and relationship counts',()=>{
  const g=aggregateGraph(entities,edges);assert.equal(g.nodeCount,3);assert.equal(g.edgeCount,2);assert.equal(g.groups.find(g=>g.type==='host').count,2);assert.equal(g.links.find(g=>g.source==='host').relations.connects,1);
});
