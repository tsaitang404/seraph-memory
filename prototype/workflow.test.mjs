import test from 'node:test';
import assert from 'node:assert/strict';
import { WorkflowPlatform, lexicalEmbedding } from './workflow.mjs';

const op=(kind,id,revision,data={},key='operation',noteRevision)=>({kind,memoryId:id,expectedRevision:revision,data,operationId:key,actor:'hermes',expectedNoteRevision:noteRevision});

test('full file archives complete input before compression and builds nonsemantic vectors',()=>{
  const p=new WorkflowPlatform(),text=Array.from({length:8},(_,i)=>`事实 ${i}：Twikoo 的观察记录需要保留完整来源。`).join('\n');
  p.saveFile('working-memory',{text,capacity:100,automatic:false,expectedRevision:1},'hermes');
  assert.equal(p.fileArchive[0].content,text);
  assert.equal(p.files[0].lastSummary.mode,'capacity');
  assert.ok(p.files[0].content.length<100);
  assert.equal(p.fileArchive[0].memoryIds.length,8);
  assert.ok(p.fileArchive[0].memoryIds.every(id=>p.vectors.get(id).values.length===96));
  assert.equal(lexicalEmbedding.semantic,false);
});

test('automatic threshold and manual summary are different recorded routes',()=>{
  const p=new WorkflowPlatform(),text='A reliable observation.\n'.repeat(5);
  p.saveFile('working-memory',{text,capacity:140,automatic:true,expectedRevision:1},'hermes');
  assert.equal(p.files[0].lastSummary.mode,'automatic');
  p.summarizeFile('working-memory',{mode:'manual',manualText:'用户手写总结'},'hermes');
  assert.equal(p.files[0].lastSummary.method,'user-written');
});

test('embedding failure leaves the original file and L2 records intact',()=>{
  const p=new WorkflowPlatform(undefined,{embedding:{...lexicalEmbedding,embed(){throw new Error('provider unavailable');}}});
  const before=structuredClone(p.files),count=p.state.memories.length;
  assert.throws(()=>p.saveFile('working-memory',{text:'New fact.\n'.repeat(30),capacity:100,automatic:true,expectedRevision:1},'hermes'));
  assert.deepEqual(p.files,before);assert.equal(p.state.memories.length,count);assert.equal(p.fileArchive.length,0);
});

test('normalization and repeated ingestion reuse memory identity without reinforcing trust',()=>{
  const p=new WorkflowPlatform(),options={scope:'project:image-host',sourceId:'working',sourceRevision:1,actor:'hermes'};
  const a=p.ingest('Twikoo   is running',options),count=p.state.memories.length;
  const b=p.ingest('Twikoo is running',{...options,sourceRevision:2});
  assert.deepEqual(a,b);assert.equal(p.state.memories.length,count);
  assert.equal(p.get(a[0],'hermes').evidence.length,1);
  assert.equal(p.get(a[0],'hermes').status,'candidate');
});

test('shared working files never contain another agent private source',()=>{
  const p=new WorkflowPlatform();assert.ok(!p.files[0].content.includes('私有'));
  assert.throws(()=>p.ingest('private',{scope:'agent:dsh',sourceId:'x',sourceRevision:1,actor:'hermes'}),e=>e.code==='SCOPE_MISMATCH');
});

test('native promotion and correction work while the Trilium plugin is disabled',()=>{
  const p=new WorkflowPlatform();p.triliumEnabled=false;
  p.apply(op('confirm','MEM-002',1,{evidence:'Checked'},'confirm'));
  p.apply(op('promote','MEM-002',2,{},'promote'));
  assert.equal(p.get('MEM-002','dsh').core,true);
  p.apply(op('correct','MEM-001',1,{text:'Twikoo 使用 twikoo-media。',target:'bucket-media',reason:'checked'},'correct'));
  assert.equal(p.graph('hermes').find(m=>m.id==='MEM-001').target,'bucket-media');
  assert.throws(()=>p.pushKnowledge(p.get('MEM-001','hermes').knowledgeNoteId,'hermes'),e=>e.code==='PLUGIN_DISABLED');
});

test('plugin roundtrip preserves IDs, manual sections, and replay does not create versions',()=>{
  const p=new WorkflowPlatform(),id=p.get('MEM-001','hermes').knowledgeNoteId;
  p.apply(op('correct','MEM-001',1,{text:'Twikoo 使用 twikoo-media。',target:'bucket-media',reason:'checked'},'correct'));
  p.pushKnowledge(id,'hermes');const revision=p.knowledgeNotes.get(id).revision;
  p.pushKnowledge(id,'hermes');assert.equal(p.knowledgeNotes.get(id).revision,revision);
  p.noteEdit(op('correct','MEM-001',2,{text:'Twikoo 使用 twikoo-assets。',target:'bucket-assets',reason:'manual',manualText:'保留资料'},'note',revision));
  assert.equal(p.get('MEM-001','hermes').target,'bucket-media');
  p.pullKnowledge(id,'hermes');const latest=p.get('MEM-001','hermes').revision;
  p.pullKnowledge(id,'hermes');assert.equal(p.get('MEM-001','hermes').revision,latest);
  assert.equal(p.get('MEM-001','dsh').target,'bucket-assets');
  assert.match(p.template('MEM-001','hermes'),/保留资料/);
});

test('concurrent graph and note changes refuse either overwrite',()=>{
  const p=new WorkflowPlatform(),id=p.get('MEM-001','hermes').knowledgeNoteId;
  p.noteEdit(op('correct','MEM-001',1,{text:'Twikoo 使用 twikoo-media。',target:'bucket-media',reason:'manual'},'note',1));
  p.feedbackOn('MEM-001','wrong','待复核','dsh');
  assert.throws(()=>p.pullKnowledge(id,'hermes'),e=>e.code==='SYNC_CONFLICT');
  assert.throws(()=>p.pushKnowledge(id,'hermes'),e=>e.code==='SYNC_CONFLICT');
  assert.equal(p.knowledgeNotes.get(id).blocks['MEM-001'].target,'bucket-media');
  assert.equal(p.get('MEM-001','hermes').target,'bucket-assets');
});

test('relation derivation preserves original fact and reuses an existing triple',()=>{
  const p=new WorkflowPlatform(),before=p.get('MEM-003','hermes');
  const result=p.deriveRelation('MEM-002',{subject:'service-twikoo',predicate:'使用',target:'bucket-assets',reason:'checked',confirmed:true},'hermes');
  assert.equal(result.id,'MEM-001');assert.deepEqual(p.get(before.id,'hermes'),before);
});

test('existing imported graph identity is retained without changing trust',()=>{
  const p=new WorkflowPlatform(),m=p.state.memories.find(m=>m.id==='MEM-001');
  const initial=structuredClone(p.state);initial.memories.find(x=>x.id===m.id).imported=true;
  const loaded=new WorkflowPlatform(initial);
  assert.equal(loaded.get(m.id,'hermes').core,true);
  assert.equal(loaded.get(m.id,'hermes').status,m.status);
});
