import test from 'node:test';
import assert from 'node:assert/strict';
import {GraphWorkspace,aggregateGraph} from './graph-scope.mjs';
import {graphView} from './graph-view.mjs';
import {MemoryWorkbench} from './workbench.mjs';
const entities=[{id:'a',name:'Service',type:'service',tags:[]},{id:'b',name:'Host',type:'host',tags:[]},
 {id:'c',name:'独立主机',description:'测试资源',type:'host',tags:['生产']},{id:'d',name:'Other',type:'host',tags:[]}];
const edges=[{id:'ab',subject:'a',target:'b',predicate:'runs_on',text:'Service runs on host'}];
test('authorized unlinked objects remain searchable without fabricating relationships',()=>{
 const w=new GraphWorkspace(),before=structuredClone({entities,edges});
 let q=w.query(entities,edges);assert.deepEqual(q.unlinked.map(n=>n.id),['c','d']);assert.equal(q.total,3);
 assert.deepEqual([...q.nodeIds],['a','b','c','d']);
 for(const word of ['独立','测试资源','生产','c'])assert.deepEqual(w.query(entities,edges,word).unlinked.map(n=>n.id),['c']);
 w.type='host';w.tag='生产';q=w.query(entities,edges);assert.deepEqual([...q.nodeIds],['c']);
 assert.deepEqual({entities,edges},before);
});
test('relation filtering does not reclassify previously connected nodes as unlinked',()=>{
 const w=new GraphWorkspace();w.relation='missing';assert.equal(w.query(entities,edges).nodeIds.size,0);
 w.objects='unlinked';assert.deepEqual([...w.query(entities,edges).nodeIds],['c','d']);
 w.objects='connected';w.relation='all';assert.deepEqual([...w.query(entities,edges).nodeIds],['a','b']);
});
test('mixed pages are bounded and whole-range selection includes unlinked objects',()=>{
 const w=new GraphWorkspace();w.limit=2;const q=w.query(entities,edges),first=w.page(q,0),second=w.page(q,2);
 assert.equal(first.edges.length,1);assert.deepEqual(first.unlinked.map(n=>n.id),['c']);
 assert.equal(second.edges.length,0);assert.deepEqual(second.unlinked.map(n=>n.id),['d']);
 assert.deepEqual([...first.nodeIds],['a','b','c']);assert.deepEqual([...second.nodeIds],['d']);
 w.select(q.nodeIds);assert.equal(w.selected.size,4);
});
test('missing or unauthorized endpoints do not inject node IDs or relationship metadata',()=>{
 const w=new GraphWorkspace(),q=w.query(entities.slice(0,1),edges);
 assert.equal(q.matching.length,0);assert.deepEqual([...q.nodeIds],['a']);assert.deepEqual(q.unlinked.map(n=>n.id),['a']);
});
test('overview may include unlinked type groups without adding edges',()=>{
 const rows=[...entities,{id:'e',name:'Bucket',type:'bucket'}];
 const overview=aggregateGraph(rows,edges,{includeUnlinked:true});
 assert.equal(overview.nodeCount,5);assert.equal(overview.edgeCount,1);
 assert.equal(overview.groups.find(g=>g.type==='bucket').count,1);assert.equal(overview.links.length,1);
});
test('prototype exposes only authorized known or explicitly scoped entities, including editable orphans',()=>{
 const p=new MemoryWorkbench();p.state.entities.push({id:'public-orphan',name:'Public',type:'host',scope:'shared'},
  {id:'private-orphan',name:'Private',type:'host',scope:'agent:hermes'},{id:'unknown-orphan',name:'Unknown',type:'host'});
 assert.ok(p.graphEntities('dsh').some(n=>n.id==='public-orphan'));
 assert.ok(!p.graphEntities('dsh').some(n=>n.id==='private-orphan'||n.id==='unknown-orphan'));
 assert.ok(p.graphEntities('hermes').some(n=>n.id==='private-orphan'));
 assert.throws(()=>p.editableEntity('private-orphan','dsh'));
 const edited=p.editEntity('public-orphan',{name:'Updated',type:'host',description:'Known scope',tags:['生产'],reason:'Synthetic edit',expectedRevision:1},'dsh');
 assert.equal(edited.id,'public-orphan');assert.equal(edited.revision,2);assert.equal(edited.history.length,1);
 assert.throws(()=>p.editEntity('public-orphan',{name:'Stale',type:'host',reason:'Stale',expectedRevision:1},'dsh'));
});
test('ten thousand unlinked objects render only one bounded editable page',()=>{
 const rows=Array.from({length:10000},(_,i)=>({id:String(i),name:'Host '+i,type:'host',tags:[]}));
 const w=new GraphWorkspace();const adapter={state:{entities:rows},graphEntities:()=>rows,graph:()=>[]};
 const esc=x=>String(x??'').replaceAll('&','&amp;').replaceAll('<','&lt;').replaceAll('"','&quot;');
 const html=graphView(adapter,null,{esc,heading:()=>'',button:(action,id,label)=>`<button data-action="${action}">${label}</button>`,badge:x=>x,filter:'',offset:0,workspace:w});
 assert.equal((html.match(/class="kg-node /g)||[]).length,25);assert.match(html,/10000 个未连线对象/);
 assert.match(html,/data-action="edit-entity"/);assert.doesNotMatch(html,/没有符合筛选条件的对象或关系/);
 const next=graphView(adapter,null,{esc,heading:()=>'',button:()=>'',badge:x=>x,filter:'',offset:25,workspace:w});
 assert.match(next,/data-id="25"/);assert.doesNotMatch(next,/data-id="0"/);
});

test('visible note ownership exposes note-only entities without leaking another Agent notes',()=>{
 const p=new MemoryWorkbench();p.state.entities.push({id:'note-only',name:'Visible note',type:'resource'},
  {id:'private-note-only',name:'Private note',type:'resource'});
 p.state.memories.push({id:'note-observation',scope:'shared',entityId:'note-only'},
  {id:'private-note-observation',scope:'agent:hermes',entityId:'private-note-only'});
 assert.ok(p.graphEntities('dsh').some(e=>e.id==='note-only'));
 assert.ok(!p.graphEntities('dsh').some(e=>e.id==='private-note-only'));
 assert.equal(p.editableEntity('note-only','dsh').id,'note-only');
 assert.throws(()=>p.editableEntity('private-note-only','dsh'));
});
