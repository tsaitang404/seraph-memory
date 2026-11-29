// Identity keys are transparent tuples, never names or embedding similarity alone.
export const normalizeAssertion=text=>text.normalize('NFKC').replace(/\s+/g,' ').trim();
export const assertionKey=({scope,kind='fact',text})=>JSON.stringify([scope,kind,normalizeAssertion(text)]);
export const relationKey=({scope,subject,predicate,target,polarity='positive',validFrom=null,validUntil=null})=>JSON.stringify([scope,subject,predicate,target,polarity,validFrom,validUntil]);
export const entityKey=({scope,type,namespace,externalId})=>externalId?JSON.stringify([scope,type,namespace,externalId]):null;
export function textSimilarity(a,b){
  const grams=text=>new Set([...normalizeAssertion(text)].map((_,i,chars)=>chars.slice(i,i+2).join('')));
  const x=grams(a),y=grams(b);return [...x].filter(g=>y.has(g)).length/(new Set([...x,...y]).size||1);
}
export function resolveAssertion(candidate,memories){
  const exact=memories.filter(m=>assertionKey(m)===assertionKey(candidate));
  if(exact.length===1)return {action:'reuse',id:exact[0].id};
  if(exact.length>1)return {action:'review',reason:'旧库存在多个相同断言身份',matches:exact.map(m=>m.id)};
  const classification=memories.filter(m=>m.scope===candidate.scope&&normalizeAssertion(m.text)===normalizeAssertion(candidate.text));
  if(classification.length)return {action:'review',reason:'同一内容的知识类型分歧，需复核分类',matches:classification.map(m=>m.id)};
  const similar=memories.filter(m=>m.scope===candidate.scope&&(m.kind||'fact')===(candidate.kind||'fact')&&textSimilarity(m.text,candidate.text)>=.65);
  if(similar.length)return {action:'review',reason:'表述相近，需判断同义、冲突或不同知识',matches:similar.map(m=>m.id)};
  return {action:'create'};
}
