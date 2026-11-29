import test from 'node:test';
import assert from 'node:assert/strict';
import { MemoryPlatform } from './model.mjs';

const operation = (kind, data={}, revision=1, id='MEM-002', actor='hermes', operationId='test-operation') =>
  ({kind,data,expectedRevision:revision,memoryId:id,actor,operationId});

test('core promotion requires evidence; L2 record and identity remain after promotion',()=>{
  const p=new MemoryPlatform();
  assert.throws(()=>p.apply(operation('promote')),e=>e.code==='NOT_CONFIRMED');
  assert.equal(p.get('MEM-002','hermes').revision,1);
  p.apply(operation('confirm',{evidence:'Checked authoritative binding'}));
  p.apply(operation('promote',{},2,'MEM-002','hermes','promote'));
  assert.equal(p.list('dsh').find(m=>m.id==='MEM-002').core,true);
  assert.equal(p.state.memories.length,4);
  assert.equal(p.graph('dsh').length,2);
});

test('L1 inclusion does not require core graph promotion',()=>{
  const p=new MemoryPlatform();
  const preference=p.get('MEM-003','dsh');
  assert.equal(preference.core,false);
  assert.ok(p.summary('dsh').some(m=>m.id===preference.id&&m.ready));
});

test('correction keeps ID, changes graph target, preserves history and suppresses stale L1',()=>{
  const p=new MemoryPlatform();
  p.apply(operation('correct',{text:'Twikoo 使用 twikoo-media 存储桶。',target:'bucket-media',reason:'Updated binding'},1,'MEM-001','dsh'));
  const m=p.get('MEM-001','hermes');
  assert.equal(m.revision,2);assert.equal(m.history[0].target,'bucket-assets');
  assert.equal(p.graph('openclaw').find(m=>m.id==='MEM-001').target,'bucket-media');
  const stale=p.summary('hermes').find(m=>m.id==='MEM-001');
  assert.equal(stale.ready,false);assert.equal(stale.text,'');
  p.sync('MEM-001','hermes');
  assert.match(p.summary('hermes').find(m=>m.id==='MEM-001').text,/twikoo-media/);
});

test('stale concurrent corrections fail without losing accepted data',()=>{
  const p=new MemoryPlatform();
  p.apply(operation('confirm',{evidence:'Binding verified'}));
  assert.throws(()=>p.apply(operation('confirm',{evidence:'Old revision'},1,'MEM-002','dsh','stale')),e=>e.code==='REVISION_CONFLICT');
  assert.equal(p.get('MEM-002','hermes').revision,2);
});

test('replayed operations are idempotent; changed payload cannot reuse operation ID',()=>{
  const p=new MemoryPlatform();const op=operation('confirm',{evidence:'Verified'});
  assert.deepEqual(p.apply(op),p.apply(op));assert.equal(p.state.events.length,1);
  assert.throws(()=>p.apply({...op,data:{evidence:'Other'}}),e=>e.code==='OPERATION_REUSED');
});

test('private scope cannot be read, searched or written by another Agent',()=>{
  const p=new MemoryPlatform();
  assert.equal(p.list('hermes').length,4);assert.equal(p.list('dsh').length,3);
  assert.throws(()=>p.get('MEM-004','dsh'),e=>e.code==='NOT_FOUND');
  assert.throws(()=>p.apply(operation('confirm',{evidence:'test'},1,'MEM-004','dsh')),e=>e.code==='NOT_FOUND');
  assert.equal(p.search('dsh','私有').length,0);
});

test('recall frequency does not change confidence, revision or evidence',()=>{
  const p=new MemoryPlatform();const before=p.get('MEM-001','hermes');
  for(let i=0;i<5;i++)p.search('dsh','Twikoo');
  assert.deepEqual(p.get('MEM-001','hermes'),before);
});

test('note edits use the same memory and version; stale note projection is rejected',()=>{
  const p=new MemoryPlatform();
  const op=operation('correct',{text:'Twikoo 使用 twikoo-media 存储桶。',target:'bucket-media',reason:'Note correction'},1,'MEM-001');
  assert.deepEqual(p.noteEdit(op),p.noteEdit(op));
  assert.equal(p.get('MEM-001','dsh').revision,2);
  assert.equal(p.state.events[0].origin,'trilium');
  assert.throws(()=>p.noteEdit(operation('correct',{text:'old',reason:'old',target:'bucket-assets'},2,'MEM-001','hermes','stale-note')),e=>e.code==='NOTE_STALE');
});

test('disputed core assertions are no longer served as confirmed graph or summary',()=>{
  const p=new MemoryPlatform();
  p.apply(operation('dispute',{reason:'Conflicting observation'},1,'MEM-001'));
  assert.equal(p.graph('hermes').length,0);assert.equal(p.search('dsh','twikoo-assets').length,0);
  assert.ok(!p.summary('dsh').some(m=>m.id==='MEM-001'));
  assert.equal(p.get('MEM-001','hermes').history.length,1);
});

test('skills retain versions and refuse distribution to incapable agents',()=>{
  const p=new MemoryPlatform();
  assert.throws(()=>p.distributeSkill('host-inspect','openclaw'),e=>e.code==='CAPABILITY_MISSING');
  assert.equal(p.publishSkill('host-inspect').version,'1.1.1');
  p.distributeSkill('host-inspect','dsh');
  const s=p.state.skills.find(s=>s.id==='host-inspect');
  assert.equal(s.deployments.dsh,'1.1.1');assert.deepEqual(s.history,['1.0.0','1.1.0','1.1.1']);
});

test('imported graph can be browsed without silently confirming its assertions',()=>{
  const p=new MemoryPlatform();
  const m=p.state.memories.find(m=>m.id==='MEM-001');m.imported=true;m.status='candidate';
  assert.equal(p.graph('hermes').length,0);
  assert.equal(p.graph('hermes',{includeUnreviewed:true}).length,1);
  assert.equal(p.search('hermes','twikoo-assets').length,0);
  assert.equal(p.get(m.id,'hermes').status,'candidate');
});
