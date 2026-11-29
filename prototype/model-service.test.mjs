import test from 'node:test';
import assert from 'node:assert/strict';
import { ModelService } from './model-service.mjs';
const config=s=>({expectedRevision:s.revision,language:{...s.language,endpoint:'https://model.example/v1',model:'language-model',credentialRef:'secret://models/llm'},embedding:{...s.embedding,endpoint:'http://127.0.0.1:11434/v1',model:'embedding-model',dimensions:3,auth:'none'}});
test('separate model routes create plans with provenance and never execute a network call',()=>{
  const s=new ModelService();s.save(config(s));const plan=s.plan({task:'extract',input:'source',operationId:'op',source:{id:'source',revision:1},skill:{id:'knowledge-extract',version:'1.0.0'}});
  assert.equal(plan.writesAllowed,false);assert.equal(plan.executor,'not-connected');assert.equal(plan.model,'language-model');assert.equal(plan.source.revision,1);assert.equal(s.plan({task:'embed',input:'x',operationId:'e'}).model,'embedding-model');assert.throws(()=>s.execute(),e=>e.code==='MODEL_EXECUTOR_UNAVAILABLE');
});
test('invalid configuration is atomic and embedded credentials are rejected',()=>{
  for(const mutate of [c=>c.language.endpoint='https://user:placeholder@model.example',c=>c.embedding.dimensions=0,c=>c.language.temperature=NaN,c=>c.language.credentialRef='raw-placeholder']){
    const s=new ModelService(),c=config(s),before=JSON.stringify(s);mutate(c);assert.throws(()=>s.save(c));assert.equal(JSON.stringify(s),before);
  }
});
test('index generations reject old vectors and validate provider output',()=>{
  const s=new ModelService();s.save(config(s));const generation=s.embeddingGeneration;
  assert.deepEqual(s.validateVectors([[3,0,4]],1,generation),[[.6,0,.8]]);
  assert.throws(()=>s.validateVectors([[0,0,0]],1,generation));assert.throws(()=>s.validateVectors([[1,2]],1,generation));assert.throws(()=>s.validateVectors([[1,2,Infinity]],1,generation));
  const c=config(s);c.embedding.model='different';s.save(c);assert.ok(s.indexNeedsRebuild);assert.throws(()=>s.validateVectors([[3,0,4]],1,generation),e=>e.code==='INDEX_GENERATION');
});
