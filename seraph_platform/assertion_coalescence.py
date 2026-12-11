"""Complete native support inventory before cross-assertion evidence adoption.

Original contribution ownership never moves. Source-version cohorts, not alias
counts, are the units shown here; neither cohort nor root count is confidence.
"""
from .core import digest,encode,fail,text
from .coalescence_read_proof import actor
from .assertion_identity_links import AssertionIdentityLinks
from .evidence_inheritance import _Reader


class AssertionCoalescence:
 MAX_EDGES=1000
 MAX_CONTRIBUTIONS=1000
 def __init__(self,store):self.store=store
 def evidence_plan(self,session,scope_id,*,assertion_id):
  exact=text(assertion_id,'assertion_id')
  if exact!=assertion_id:fail('INPUT_INVALID','Use the exact existing assertion ID.')
  with self.store.transaction(read_only=True):
   if not self.store.db.execute('PRAGMA query_only').fetchone()[0]:fail('ASSERTION_IDENTITY_CONTEXT','Read a plan in an independent read-only snapshot.')
   return self._evidence_plan(session,scope_id,exact)

 def _evidence_plan(self,session,scope_id,assertion_id,*,_read_proof=None):
  if not self.store.db.in_transaction or self.store._transaction_token is None:fail('ASSERTION_IDENTITY_CONTEXT','Plan in an owning managed snapshot.')
  actor(self.store,session,scope_id,_read_proof);self.store._authorize(session,scope_id,'read')
  component=AssertionIdentityLinks(self.store)._component(scope_id,assertion_id)
  # The component preservation checkpoint preflights every selected physical
  # ledger row before _Reader validates original/derived root attribution.
  reader=_Reader(self.store,scope_id);groups={};blockers=set();edge_count=0;contribution_count=0
  for member in component['members']:
   aid=member['assertion_id'];version=member['current_revision'];args=(scope_id,aid,version)
   edges=self.store.db.execute('SELECT source_id,source_revision FROM assertion_evidence WHERE scope_id=? AND assertion_id=? AND assertion_revision=? ORDER BY source_id,source_revision LIMIT ?',(*args,self.MAX_EDGES+1)).fetchall()
   edge_count+=len(edges)
   if edge_count>self.MAX_EDGES:fail('ASSERTION_COALESCENCE_LIMIT','Complete component evidence exceeds its edge budget.')
   contributions=self.store.db.execute('SELECT id,source_id,source_revision FROM evidence_contributions WHERE scope_id=? AND assertion_id=? AND assertion_revision=? ORDER BY source_id,source_revision,id LIMIT ?',(*args,self.MAX_CONTRIBUTIONS+1)).fetchall()
   contribution_count+=len(contributions)
   if contribution_count>self.MAX_CONTRIBUTIONS:fail('ASSERTION_COALESCENCE_LIMIT','Complete component evidence exceeds its contribution budget.')
   physical={(r['source_id'],r['source_revision']) for r in edges};cohorts={key:[] for key in physical}
   for row in contributions:
    key=(row['source_id'],row['source_revision'])
    if key not in physical:fail('ASSERTION_COALESCENCE_INTEGRITY','Contribution lacks its retained physical edge.')
    cohorts[key].append(row['id'])
   for key,ids in sorted(cohorts.items()):
    group=groups.setdefault(key,dict(source_id=key[0],source_revision=key[1],members=[],roots=set(),active_roots=set(),contribution_ids=set(),unknown_active_attribution=False))
    roots=set();active=set();known=True
    for cid in ids:
     state=reader.state(cid);roots.update(state['roots']);active.update(state['active_roots'])
     if state['active_roots']:known &= state['attribution_known']
    if not ids:blockers.add('EVIDENCE_ATTRIBUTION_MISSING')
    if not known:blockers.add('ACTIVE_EVIDENCE_ATTRIBUTION_UNKNOWN')
    group['members'].append(dict(assertion_id=aid,assertion_revision=version,contribution_ids=sorted(ids),original_root_ids=sorted(roots),active_root_ids=sorted(active),attribution_complete=bool(ids),active_attribution_known=known if active else None))
    group['roots'].update(roots);group['active_roots'].update(active);group['contribution_ids'].update(ids);group['unknown_active_attribution'] |= not known
  result=[]
  for key,group in sorted(groups.items()):
   result.append(dict(source_id=key[0],source_revision=key[1],members=group['members'],contribution_ids=sorted(group['contribution_ids']),original_root_ids=sorted(group['roots']),active_root_ids=sorted(group['active_roots']),has_active_attributed_support=bool(group['active_roots']) and not group['unknown_active_attribution'],independent_support_proven=False))
  if not any(g['active_root_ids'] for g in result):blockers.add('NO_ACTIVE_ORIGINAL_SUPPORT')
  from .assertion_source_gate import evaluate
  sources=evaluate(self.store,scope_id,result)
  for group,source in zip(result,sources['items']):
   group['source_eligible']=source['eligible']
   group['usable_attributed_support']=group['has_active_attributed_support'] and source['eligible']
   if group['active_root_ids'] and not source['eligible']:blockers.add('ACTIVE_SOURCE_UNUSABLE')
  if not any(g['usable_attributed_support'] for g in result):blockers.add('NO_USABLE_ATTRIBUTED_SUPPORT')
  from .assertion_knowledge_gate import inspect
  knowledge=inspect(self.store,session,scope_id,component['members'])
  if knowledge['held']:blockers.add('KNOWLEDGE_STATE_HELD')
  value=dict(schema='seraph.assertion-coalescence-evidence-plan/3',scope_id=scope_id,canonical_id=component['canonical_id'],component_digest=component['input_digest'],knowledge_snapshot_digest=component['knowledge_snapshot_digest'],groups=result,member_count=len(component['members']),physical_edge_count=edge_count,contribution_count=contribution_count,source_version_cohort_count=len(result),active_source_version_cohort_count=sum(bool(g['active_root_ids']) for g in result),blockers=sorted(blockers),scan_complete=True,read_only=True,executable=False,knowledge_evaluation=knowledge,source_evaluation=sources,source_eligibility_checked=True,independent_support_proven=False,confidence_transferred=False,acceptance_transferred=False,physical_edges_deleted=0,evidence_adopted=False)
  if len(encode(value).encode())>262144:fail('ASSERTION_COALESCENCE_LIMIT','Complete evidence plan exceeds its metadata budget.')
  return {**value,'plan_digest':digest(value)}
