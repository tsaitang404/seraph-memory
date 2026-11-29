import test from 'node:test';
import assert from 'node:assert/strict';
import { ProfileFiles } from './profiles.mjs';
import { MemoryWorkbench } from './workbench.mjs';
test('profile edits retain identity and complete version history',()=>{
  const p=new ProfileFiles(),before=p.get('profile:soul','hermes');
  p.update(before.id,{content:'# Updated',enabled:true,order:5,reason:'用户修改',expectedRevision:1},'hermes');
  const after=p.get(before.id,'hermes');assert.equal(after.revision,2);assert.equal(after.history[0].content,before.content);
  assert.throws(()=>p.update(before.id,{content:'stale',expectedRevision:1},'hermes'),e=>e.code==='REVISION_CONFLICT');
});
test('scope, duplicate filenames and private loading override are enforced',()=>{
  const p=new ProfileFiles(),data={path:'USER.md',category:'user',scope:'agent:hermes',content:'private',order:1,enabled:true};
  const f=p.add(data,'hermes');assert.equal(p.context('hermes').find(x=>x.path==='USER.md').content,'private');assert.notEqual(p.context('dsh').find(x=>x.path==='USER.md').content,'private');
  assert.throws(()=>p.add({...data,path:'user.MD'},'hermes'),e=>e.code==='PROFILE_EXISTS');
  assert.throws(()=>p.get(f.id,'dsh'),e=>e.code==='NOT_FOUND');
  p.update(f.id,{content:'private',order:1,enabled:false,reason:'停用',expectedRevision:1},'hermes');assert.equal(p.context('hermes').some(x=>x.path==='USER.md'),false);
});
test('profile files cannot be rewritten by cache compression',()=>{
  const p=new MemoryWorkbench(),before=structuredClone(p.profileFiles.files);
  p.summarizeFile('working-memory',{mode:'manual',manualText:'缓存摘要'},'hermes');
  assert.deepEqual(p.profileFiles.files,before);
});
test('profile presets switch independently for each Agent and retain separate contents',()=>{
  const p=new ProfileFiles(),defaultText=p.get('profile:user','hermes').content;
  const work=p.createPreset({name:'工作画像'},'hermes');
  const user=p.list('hermes').find(f=>f.path==='USER.md');p.update(user.id,{content:'工作偏好',enabled:true,order:20,reason:'独立画像',expectedRevision:1},'hermes');
  assert.equal(p.activePreset('dsh'),'default');assert.equal(p.get('profile:user','dsh').content,defaultText);
  p.usePreset('default','hermes');assert.equal(p.get('profile:user','hermes').content,defaultText);
  p.usePreset(work,'hermes');assert.equal(p.get(user.id,'hermes').content,'工作偏好');assert.equal(p.get(user.id,'hermes').history.length,1);
  assert.throws(()=>p.get('profile:user','hermes'),e=>e.code==='NOT_FOUND');
});
test('copying a profile preserves visible content without sharing references or exposing other Agent files',()=>{
  const p=new ProfileFiles();p.add({path:'PRIVATE.md',category:'other',scope:'agent:hermes',content:'private',order:30,enabled:true},'hermes');
  p.createPreset({name:'DSH 画像',copyFrom:'default'},'dsh');assert.equal(p.list('dsh').some(f=>f.path==='PRIVATE.md'),false);
  const copy=p.list('dsh').find(f=>f.path==='USER.md');assert.equal(copy.copiedFrom.fileId,'profile:user');
  p.update(copy.id,{content:'changed copy',enabled:true,order:20,reason:'copy edit',expectedRevision:1},'dsh');assert.notEqual(p.get('profile:user','hermes').content,'changed copy');
});
test('duplicate preset names are rejected and metadata edits check revision',()=>{
  const p=new ProfileFiles(),id=p.createPreset({name:'工作'},'hermes');assert.throws(()=>p.createPreset({name:' 工作 '},'hermes'),e=>e.code==='PRESET_EXISTS');
  p.editPreset(id,{name:'工作模式',description:'工作用途',expectedRevision:1});assert.equal(p.presets.get(id).name,'工作模式');assert.throws(()=>p.editPreset(id,{name:'old',description:'',expectedRevision:1}),e=>e.code==='REVISION_CONFLICT');
});
