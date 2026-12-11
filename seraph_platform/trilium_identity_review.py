"""Read-only existing-note inventory; explicit delivery is separately gated."""
import json
from .core import fail,text,revision,digest,PlatformError
from .entity_redirects import EntityRedirects
from .assertion_identity import _aliases
from .trilium_sync_identity import component_identity,accepted_identity
from .legacy_access import LegacyAccess
from .trilium_mapping import TriliumMapping
from .sync_identity_interlock import inspect_sync_interlock


class TriliumIdentityReview:
 MAX_ACCEPTED=1000
 MAX_MAPPINGS=128
 def __init__(self,store):self.store=store
 def sources(self,session,scope_id,*,mapping_id,expected_revision,after='',limit=25):
  """Bounded local inventory, never attests evidence or observes a note."""
  from .trust import EvidenceTrust
  from .migration_quarantine import source_held
  mapping_id=text(mapping_id,'mapping_id');revision(expected_revision)
  if type(limit) is not int or not 1<=limit<=100:fail('INPUT_INVALID','Use a page size from 1 to 100.')
  if not isinstance(after,str) or len(after)>500 or after!=after.strip():fail('INPUT_INVALID','Invalid source cursor.')
  with self.store.transaction(read_only=True):
   self.store._authorize(session,scope_id,'read');self.store._admin(session)
   mapping=self.store.db.execute('SELECT revision FROM trilium_sync_maps WHERE id=? AND scope_id=?',(mapping_id,scope_id)).fetchone()
   if mapping is None:fail('NOT_FOUND','Trilium mapping is unavailable.')
   if mapping[0]!=expected_revision:fail('REVISION_CONFLICT','Read the current existing mapping revision.')
   if after and not self.store.db.execute('SELECT 1 FROM sources WHERE id=? AND scope_id=?',(after,scope_id)).fetchone():fail('INPUT_INVALID','Source cursor is unavailable in this scope.')
   rows=self.store.db.execute('SELECT id,current_revision FROM sources WHERE scope_id=? AND id>? ORDER BY id LIMIT ?',(scope_id,after,limit+1)).fetchall()
   trust=EvidenceTrust(self.store);items=[]
   for row in rows[:limit]:
    proof=trust.source_get(session,scope_id,row['id']);reasons=[]
    if proof['status']!='verified' or proof.get('source_revision')!=row['current_revision']:reasons.append('SOURCE_NOT_VERIFIED')
    if proof['lineage']['model_derived'] or proof['lineage']['invalid_ancestor']:reasons.append('SOURCE_NOT_INDEPENDENT')
    if source_held(self.store,scope_id,row['id']):reasons.append('SOURCE_HELD')
    items.append(dict(source_id=row['id'],source_revision=row['current_revision'],status=proof['status'],eligible=not reasons,reasons=reasons))
   return dict(mapping_id=mapping_id,mapping_revision=expected_revision,items=items,has_more=len(rows)>limit,next_after=rows[limit-1]['id'] if len(rows)>limit else None)
 def preview(self,session,scope_id,*,mapping_id,expected_revision,preferred_mapping_id=None):
  mapping_id=text(mapping_id,'mapping_id');revision(expected_revision)
  if preferred_mapping_id is not None:preferred_mapping_id=text(preferred_mapping_id,'preferred_mapping_id')
  with self.store.transaction(read_only=True):
   self.store._authorize(session,scope_id,'read');self.store._admin(session)
   if not self.store.db.execute('PRAGMA query_only').fetchone()[0]:fail('ENTITY_REDIRECT_CONTEXT','Use an independent read-only identity review snapshot.')
   mapping=self.store.db.execute('SELECT * FROM trilium_sync_maps WHERE id=? AND scope_id=?',(mapping_id,scope_id)).fetchone()
   if mapping is None:fail('NOT_FOUND','Trilium mapping is unavailable.')
   if mapping['revision']!=expected_revision:fail('REVISION_CONFLICT','Read the current existing mapping revision.')
   baseline=self.store.db.execute('SELECT * FROM trilium_sync_baselines WHERE mapping_id=? AND revision=? AND scope_id=?',(mapping_id,mapping['revision'],scope_id)).fetchone()
   if baseline is None:fail('MAPPING_INTEGRITY','Current note baseline is unavailable.')
   try:document=json.loads(baseline['document_json'])
   except (ValueError,TypeError):fail('MAPPING_INTEGRITY','Existing note baseline is invalid.')
   TriliumMapping(self.store)._plan(document,document,document,'')
   if document['entity_id']!=mapping['entity_id']:fail('MAPPING_INTEGRITY','Existing mapping and baseline identity disagree.')
   resolver=EntityRedirects(self.store);resolution=resolver._resolve_in_snapshot(scope_id,mapping['entity_id']);root=resolution['canonical_id']
   members=sorted(_aliases(self.store,scope_id,root));blockers=set()
   from .trilium_sync_pause import _state as sync_pause_state
   if sync_pause_state(self.store,scope_id,mapping_id)['paused']:blockers.add('NOTE_SYNCHRONIZATION_PAUSED')
   entities,types=component_identity(self.store,session,scope_id,members)
   if any(item['identity']['status']!='verified' for item in entities):blockers.add('COMPONENT_IDENTITY_REVIEW_REQUIRED')
   if len(types)>1:blockers.add('COMPONENT_TYPE_REVIEW_REQUIRED')
   binding=LegacyAccess(self.store).note_targets(session,scope_id,instance_id=mapping['instance_id'],note_id=mapping['note_id'])
   if binding['entity_ids']!=[mapping['entity_id']]:blockers.add('NOTE_BINDING_REVIEW_REQUIRED')
   encoded=json.dumps(members)
   peers=self.store.db.execute('SELECT id,instance_id,entity_id,note_id,revision FROM trilium_sync_maps WHERE scope_id=? AND entity_id IN (SELECT value FROM json_each(?)) ORDER BY instance_id,id LIMIT ?',(scope_id,encoded,self.MAX_MAPPINGS+1)).fetchall()
   if len(peers)>self.MAX_MAPPINGS:fail('TRILIUM_IDENTITY_REVIEW_LIMIT','Note mapping review exceeds its complete inventory budget.')
   same=[row for row in peers if row['instance_id']==mapping['instance_id']]
   if len(members)==1 and len(same)<2 and not self.store.db.execute('SELECT 1 FROM trilium_identity_review_confirmations WHERE mapping_id=? AND scope_id=? LIMIT 1',
       (mapping_id,scope_id)).fetchone():blockers.add('IDENTITY_REVIEW_NOT_REQUIRED')
   selection=None;note_role=None
   if len(same)>1 or preferred_mapping_id is not None:
    from .trilium_note_selection import selection_preview
    selection=selection_preview(self.store,scope_id,root,mapping['instance_id'],same,preferred_mapping_id)
   if len(same)>1:
    blockers.add('MULTIPLE_NOTES_REQUIRE_SELECTION')
    # A hypothetical preference is still only a preview. Only the independently
    # recorded, current primary may use the ordinary identity-review path.
    if preferred_mapping_id is None:
     from .trilium_note_role_steps import role_for_mapping
     note_role=role_for_mapping(self.store,session,scope_id,root,mapping['instance_id'],mapping_id)
     if note_role['selection_current']:
      if note_role['mapping_role']=='primary':blockers.remove('MULTIPLE_NOTES_REQUIRE_SELECTION')
      else:blockers.add('NOTE_PRESERVED_PAUSED')
   interlock=inspect_sync_interlock(self.store,scope_id,members)
   if interlock['blocked']:blockers.add('SYNCHRONIZATION_IN_FLIGHT')
   checked,projections=accepted_identity(self.store,scope_id,members,limit=self.MAX_ACCEPTED)
   if projections:blockers.add('ACCEPTED_ENDPOINT_REVIEW_REQUIRED')
   platform=TriliumMapping(self.store).snapshot(session,scope_id,root)
   if any(item['status']=='disputed' for item in platform['document']['assertions'].values()):blockers.add('UNAVAILABLE_ACCEPTED_KNOWLEDGE')
   result={'schema':'seraph.trilium-identity-review/1','scope_id':scope_id,
    'mapping':{key:mapping[key] for key in ('id','revision','instance_id','entity_id','note_id')},
    'baseline':{'document_digest':digest(document),'manual_hash_fingerprint':digest(baseline['manual_hash']),'remote_revision_fingerprint':digest(baseline['remote_revision'])},
    'canonical_entity_id':root,'members':entities,'note_bindings':[dict(row) for row in peers],
    'platform_version_fingerprint':digest(platform['version']),'binding_event_id':binding['event_id'],'existing_note_disposition':binding['disposition'],'accepted_references_checked':checked,'accepted_endpoint_reviews':projections,'sync_interlock':interlock,
    'proposed_operation':'acknowledge_canonical_mapping' if root==mapping['entity_id'] else 'rebind_existing_mapping',
    'existing_mapping_id_retained':True,'new_notes_required':False,'manual_content_must_be_preserved':True,
    'required_steps':['review_identity_evidence_and_accepted_endpoints','observe_exact_existing_note_and_blob','preserve_manual_html_and_attachment_links','verify_or_compare_replace_existing_managed_identity','append_baseline_and_review_receipt','invalidate_older_plans'],
    'blockers':sorted(blockers),'execution_available':not blockers,'fresh_remote_observation_required':True,'remote_observation_performed':False,
    'mapping_reconciliation_implemented':True,'automatic_sync_resume_available':True,
    'authorization_granted':False,'requires_host_gates':True,'execution_is_local_eligibility_only':True,
    'identity_verification_transferred':False,'fresh_revalidation_required':True}
   if selection is not None:result['note_selection']=selection
   if note_role is not None:result['note_role']=note_role
   try:result['plan_digest']=digest(result)
   except PlatformError as error:
    if error.code!='INPUT_TOO_LARGE':raise
    fail('TRILIUM_IDENTITY_REVIEW_LIMIT','Identity review response exceeds its complete metadata budget.')
   return result
