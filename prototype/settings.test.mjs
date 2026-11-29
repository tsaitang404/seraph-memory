import test from 'node:test';
import assert from 'node:assert/strict';
import { IntegrationSettings } from './settings.mjs';
import { MemoryWorkbench } from './workbench.mjs';
const config=s=>({expectedRevision:s.revision,trilium:{...s.trilium,baseUrl:'https://notes.example',tokenRef:'secret://trilium/etapi'},git:{...s.git,repository:'https://git.example/org/skills.git'}});
test('settings save nonsecret references and do not claim a working connection',()=>{
  const s=new IntegrationSettings(),c=config(s);c.trilium.extra='discard';s.save(c);
  assert.equal(s.trilium.extra,undefined);assert.equal(s.revision,2);
  assert.match(s.inspect().trilium,/未检测/);assert.match(s.inspect().git,/未检测/);
  assert.throws(()=>s.save(c),e=>e.code==='CONFIG_INVALID');
});
test('embedded credentials, unsafe URL and invalid Git configuration fail atomically',()=>{
  const cases=[c=>c.trilium.baseUrl='https://user:placeholder@notes.example',c=>c.git.repository='https://git.example/a?token=placeholder',c=>c.git.branch='../bad',c=>c.git.directory='../skills',c=>c.git.sync='both',c=>c.trilium.tokenRef='literal-placeholder'];
  for(const change of cases){const s=new IntegrationSettings(),c=config(s);change(c);const before=JSON.stringify(s);assert.throws(()=>s.save(c));assert.equal(JSON.stringify(s),before);}
});
test('private Git modes require credential references and accept SSH scoped config',()=>{
  const s=new IntegrationSettings(),c=config(s);c.git.auth='ssh';c.git.repository='git@git.example:org/skills.git';c.git.sync='both';
  assert.throws(()=>s.save(c));c.git.credentialRef='secret://git/skills';s.save(c);assert.equal(s.git.auth,'ssh');
});
test('plugin direction is enforced by the model',()=>{
  const p=new MemoryWorkbench(),id=p.get('MEM-001','hermes').knowledgeNoteId;
  p.integrationSettings.trilium.direction='pull';assert.throws(()=>p.pushKnowledge(id,'hermes'),e=>e.code==='SYNC_DIRECTION');
  p.integrationSettings.trilium.direction='push';assert.throws(()=>p.pullKnowledge(id,'hermes'),e=>e.code==='SYNC_DIRECTION');
});
