import test from 'node:test';
import assert from 'node:assert/strict';
import { MemoryWorkbench } from './workbench.mjs';
import { resolveAssertion, relationKey, entityKey } from './identity.mjs';
const options={scope:'shared',sourceId:'cache',sourceRevision:1,actor:'hermes'};
test('repeated summaries reuse IDs, keep trust and never create entities',()=>{
  const p=new MemoryWorkbench(),entities=structuredClone(p.state.entities);
  const [id]=p.ingest('Database requests require a verified source.',options),before=p.get(id,'hermes');
  assert.deepEqual(p.ingest('Database  requests require a verified source.',{...options,sourceRevision:2}),[id]);
  const after=p.get(id,'hermes');assert.equal(after.status,before.status);assert.equal(after.evidence.length,1);assert.equal(after.ingestionSources.length,2);assert.deepEqual(p.state.entities,entities);
});
test('near duplicates and classification differences are queued without new assertions',()=>{
  const p=new MemoryWorkbench();p.ingest('Database requests require a verified source.',options);const count=p.state.memories.length;
  assert.deepEqual(p.ingest('Database requests require a verified original source.',options),[]);
  assert.deepEqual(p.ingest('Database requests require a verified source.',{...options,kind:'constraint'}),[]);
  assert.equal(p.state.memories.length,count);assert.equal(p.identityReviews.size,2);
});
test('same-batch similarity is checked against accepted candidates; scope remains separate',()=>{
  const p=new MemoryWorkbench();const ids=p.ingest('Database requests require a verified source.\nDatabase requests require a verified original source.',options);
  assert.equal(ids.length,1);assert.equal(p.identityReviews.size,1);
  const other=p.ingest('Database requests require a verified source.',{...options,scope:'agent:hermes'});assert.notEqual(other[0],ids[0]);
});
test('ambiguous legacy identities are not resolved by picking the first item',()=>{
  const m={scope:'shared',text:'same text',kind:'fact'};const result=resolveAssertion(m,[{...m,id:'a'},{...m,id:'b'}]);assert.equal(result.action,'review');assert.equal(result.matches.length,2);
});
test('processing confidence and feedback do not rewrite native knowledge',()=>{
  const p=new MemoryWorkbench(),before=p.get('MEM-001','hermes');
  p.assess(before.id,{level:'high',reason:'reviewed process',expectedRevision:0},'hermes');p.feedbackOn(before.id,'wrong','source requires review','hermes');
  assert.deepEqual(p.get(before.id,'hermes'),before);assert.equal(p.search('hermes','twikoo-assets').length,0);assert.equal(p.summary('hermes').find(m=>m.id===before.id).ready,false);assert.equal(p.graph('hermes').find(m=>m.id===before.id).text,before.text);
});
test('entity and relation keys distinguish namespace, direction, polarity and time',()=>{
  assert.notEqual(entityKey({scope:'shared',type:'host',namespace:'A',externalId:'1'}),entityKey({scope:'shared',type:'host',namespace:'B',externalId:'1'}));
  assert.equal(entityKey({scope:'shared',type:'host',name:'same'}),null);
  const r={scope:'shared',subject:'a',predicate:'uses',target:'b'};assert.notEqual(relationKey(r),relationKey({...r,subject:'b',target:'a'}));assert.notEqual(relationKey(r),relationKey({...r,polarity:'negative'}));assert.notEqual(relationKey(r),relationKey({...r,validFrom:'2026-01-01'}));
});
