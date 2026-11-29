import test from 'node:test';
import assert from 'node:assert/strict';
import { MemoryWorkbench, ProcessingSkills } from './workbench.mjs';
import { lexicalEmbedding } from './workflow.mjs';

const add=p=>p.addFile({path:'memory/TEST.md',content:'用户偏好中文回答。\nTwikoo 运行于已核实服务。',scope:'shared'},'hermes');
test('published skill versions are immutable and files stay pinned until selected',()=>{
  const p=new MemoryWorkbench(),f=add(p),s=p.processingSkills.get('knowledge-extract');
  const original=p.processingSkills.release(s.id,'1.0.0');
  p.processingSkills.edit(s.id,{instructions:s.draft+'\n优先保留用户约束。',expectedRevision:1});
  assert.equal(p.processingSkills.get(s.id).version,'1.0.0');
  p.processingSkills.publish(s.id,{expectedRevision:2,note:'强化约束提取'});
  assert.equal(p.file(f.id,'hermes').processing.extract,'1.0.0');
  assert.deepEqual(p.processingSkills.release(s.id,'1.0.0'),original);
  p.configureFile(f.id,{compress:'1.0.0',extract:'1.0.1',expectedRevision:1},'hermes');
  assert.match(p.prompt(f.id,'extract','hermes'),/优先保留用户约束/);
  assert.throws(()=>p.processingSkills.edit(s.id,{instructions:'{{content}}',expectedRevision:1}),e=>e.code==='SKILL_CONFLICT');
});

test('source content placeholders are data and are not recursively rendered',()=>{
  const s=new ProcessingSkills(),content='Data {{budget}} {{schema}}';
  assert.ok(s.render('memory-compress','1.0.0',{content,budget:40,scope:'shared'}).endsWith(content));
  assert.throws(()=>s.edit('memory-compress',{instructions:'lost content',expectedRevision:1}),e=>e.code==='PROMPT_INVALID');
});

test('knowledge extraction keeps exact evidence, candidate state and repeated identity',()=>{
  const p=new MemoryWorkbench(),f=add(p),data=p.extractionDraft(f.id,'hermes');
  data.candidates[0].kind='preference';
  const result=p.importExtraction(f.id,data,'hermes'),count=p.state.memories.length;
  for(const id of result.memoryIds){const m=p.get(id,'dsh');assert.equal(m.status,'candidate');assert.equal(m.core,false);assert.equal(m.extraction.source.revision,1);}
  assert.equal(p.get(result.memoryIds[0],'dsh').kind,'preference');
  assert.deepEqual(p.importExtraction(f.id,data,'hermes').memoryIds,result.memoryIds);
  assert.equal(p.state.memories.length,count);
  assert.equal(p.get(result.memoryIds[0],'hermes').evidence.length,1);
  assert.equal(p.extractionRuns[0].sourceContent,f.content);
  assert.equal(p.extractionRuns[0].promptExecuted,false);
});

test('invalid evidence and stale sources fail before any partial ingestion',()=>{
  const p=new MemoryWorkbench(),f=add(p),data=p.extractionDraft(f.id,'hermes'),count=p.state.memories.length;
  const invalid=structuredClone(data);invalid.candidates[1].evidence.quote='invented quote';
  assert.throws(()=>p.importExtraction(f.id,invalid,'hermes'),e=>e.code==='EVIDENCE_INVALID');
  assert.equal(p.state.memories.length,count);assert.equal(p.extractionRuns.length,0);
  p.saveFile(f.id,{text:f.content+'\n新增观察',capacity:800,automatic:false,expectedRevision:1},'hermes');
  assert.throws(()=>p.importExtraction(f.id,data,'hermes'),e=>e.code==='SOURCE_CHANGED');
});

test('embedding failure rolls back an entire knowledge extraction batch',()=>{
  let count=0;
  const p=new MemoryWorkbench(undefined,{embedding:{...lexicalEmbedding,embed(text){if(++count===2)throw new Error('provider unavailable');return lexicalEmbedding.embed(text);}}}),f=add(p);
  const before=structuredClone(p.state.memories),vectors=structuredClone(p.vectors);
  assert.throws(()=>p.importExtraction(f.id,p.extractionDraft(f.id,'hermes'),'hermes'));
  assert.deepEqual(p.state.memories,before);assert.deepEqual(p.vectors,vectors);assert.equal(p.extractionRuns.length,0);
});

test('file management checks scope and identity and compression retains skill version',()=>{
  const p=new MemoryWorkbench(),f=add(p);
  assert.throws(()=>add(p),e=>e.code==='FILE_EXISTS');
  assert.throws(()=>p.addFile({path:'memory/../bad.md',content:'x',scope:'shared'},'hermes'),e=>e.code==='PATH_INVALID');
  assert.throws(()=>p.addFile({path:'memory/private.md',content:'x',scope:'agent:dsh'},'hermes'),e=>e.code==='SCOPE_MISMATCH');
  p.summarizeFile(f.id,{mode:'manual',manualText:'用户偏好中文。'},'hermes');
  assert.equal(p.fileArchive.at(-1).skill.version,'1.0.0');assert.equal(p.fileArchive.at(-1).promptExecuted,false);
  assert.equal(p.fileArchive.at(-1).content,f.content);
});

test('redacted and credential-like lines are excluded; output cannot self-confirm',()=>{
  const p=new MemoryWorkbench(),f=p.addFile({path:'memory/EXCLUSIONS.md',content:'正常观察\n[涉及凭据的内容未导入]\ntoken=example-placeholder',scope:'shared'},'hermes');
  const data=p.extractionDraft(f.id,'hermes');assert.equal(data.candidates.length,1);
  data.candidates[0].status='confirmed';
  assert.throws(()=>p.importExtraction(f.id,data,'hermes'),e=>e.code==='CANDIDATE_INVALID');
});
