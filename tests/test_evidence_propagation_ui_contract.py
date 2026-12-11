"""Actual native plan/receipt JSON consumed by the isolated UI component.

This is a cross-language contract check, not HTTP, browser or deployed evidence.
"""
import json,subprocess,unittest
from pathlib import Path
import test_evidence_propagation as fixtures

SCRIPT='''
import assert from 'node:assert/strict';import {pathToFileURL} from 'node:url';
const {renderEvidencePropagation,renderEvidenceWithdrawal}=await import(pathToFileURL(process.argv[1]));
let raw='';for await(const chunk of process.stdin)raw+=chunk;const d=JSON.parse(raw);
class Node{constructor(tag,text){this.tag=tag;this.textContent=text??'';this.children=[];this.attrs={};this.value='';}append(...v){this.children.push(...v);}replaceChildren(...v){this.children=v;}setAttribute(k,v){this.attrs[k]=v;}}
const e=(tag,text)=>new Node(tag,text),walk=n=>[n,...n.children.flatMap(walk)],parent=e('div'),calls=[];let changes=0;
await (d.legacy?renderEvidenceWithdrawal:renderEvidencePropagation)({revision:d.legacy?.contribution.assertion_revision,item:d.item,parent,element:e,button:(label,click)=>Object.assign(e('button',label),{click}),current:()=>true,scopeId:d.plan.scope_id,assertionId:d.plan.base.contribution.assertion_id,contributionId:d.plan.contribution_id,operationId:()=> 'synthetic-contract',onKnowledgeChanged:()=>changes++,call:async(name,args)=>{calls.push({name,args});return structuredClone(name==='evidence_withdrawal_preview'?d.legacy:name==='evidence_propagation_preview'?d.plan:d.receipt);}});
if(d.legacy){const entry=walk(parent).find(n=>n.textContent==='查看跨版本完整影响');assert.ok(entry,'Existing preview must expose propagation entry');await entry.click();}
const reason=walk(parent).find(n=>n.attrs['aria-label']==='跨版本撤回依据');assert.ok(reason,'Actual native plan must expose confirmation');reason.value='Synthetic contract';
await walk(parent).find(n=>n.textContent==='确认撤回原始贡献并暂停受影响版本').click();
assert.equal(changes,1,'Actual native receipt must be confirmed');assert.equal(calls.length,d.legacy?3:2);assert.equal(calls.at(-1).args.preview_digest,d.plan.preview_digest);assert.equal(calls.at(-1).args.confirm_withdraw,true);
process.stdout.write(JSON.stringify({confirmed:true,requests:calls.length,versions:d.plan.targets.length}));
'''

class PropagationUIContractTests(unittest.TestCase):
 def setUp(self):
  self.t=fixtures.EvidencePropagationTests();self.t.setUp();self.addCleanup(self.t.doCleanups)
 def check_contract(self,through_entry=False):
  t=self.t;plan=t.plan()
  payload=dict(plan=plan)
  if through_entry:
   from seraph_platform.evidence_contributions import EvidenceContributions
   payload['legacy']=plan['base']
   payload['item']=next(i for i in EvidenceContributions(t.f.store).get(t.f.admin,t.f.scope,t.fixture.key,assertion_revision=1)['items'] if i['contribution_id']==t.fixture.root)
  payload['receipt']=t.apply(plan)
  module=Path(__file__).resolve().parents[1]/('seraph_platform/web_assets/evidence-ui.mjs' if through_entry else 'seraph_platform/web_assets/evidence-propagation-ui.mjs')
  result=subprocess.run(['node','--input-type=module','-e',SCRIPT,str(module)],input=json.dumps(payload),text=True,capture_output=True,timeout=15)
  self.assertEqual(result.returncode,0,result.stderr);self.assertEqual(json.loads(result.stdout),dict(confirmed=True,requests=3 if through_entry else 2,versions=2))
 def test_real_native_current_and_historical_holds_with_l3_dispute(self):
  self.t.assess(2);self.t.accept(2);self.check_contract()
 def test_real_native_current_hold_rebinds_after_historical_review_write(self):
  from seraph_platform.review import KnowledgeReview
  t=self.t;f=t.f
  KnowledgeReview(f.store).feedback(f.admin,f.scope,t.fixture.key,assertion_revision=2,kind='uncertain',reason='Synthetic pending',operation_id='already-pending')
  self.check_contract()
 def test_real_native_independent_current_acceptance_and_historical_only_holds(self):
  t=self.t;f=t.f
  f.store.revise_assertion(f.admin,f.scope,t.fixture.key,body={'text':'Independent current fact'},source_id=f.source['source_id'],source_revision=1,expected_revision=2,reason='Synthetic independent revision',operation_id='independent-third')
  t.assess(3,.93);t.accept(3,current=3);self.check_contract()

 def test_actual_native_plan_through_existing_withdrawal_entry(self):
  self.t.assess(2);self.t.accept(2);self.check_contract(through_entry=True)
