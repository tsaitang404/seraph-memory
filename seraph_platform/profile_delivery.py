"""Read-only native-plugin delivery planning; never stages or sends host writes."""
from .core import digest
from .profiles import Profiles
from .plugins import PluginRegistry
from .config_sync import ConfigDocuments

class ProfileDelivery:
    def __init__(self,store):self.store=store

    def preview(self,session,scope_id,*,preset_id=None):
        with self.store.transaction():
            profiles=Profiles(self.store);context=profiles.context(session,scope_id,preset_id=preset_id)
            plugins=PluginRegistry(self.store);hermes=plugins.get(session,scope_id,plugin_id='hermes');trilium=plugins.get(session,scope_id,plugin_id='trilium')
            reasons=[];targets=[];selection=context['selection'];preset=context['preset']
            if not preset:reasons.append('PROFILE_SELECTION_REQUIRED')
            elif selection['preset_id']!=preset['preset_id']:reasons.append('PROFILE_SELECTION_REQUIRED')
            for name,plugin,read,write in [('hermes',hermes,'files.read','files.write'),('trilium',trilium,'notes.read','notes.write')]:
                if not plugin['enabled'] or read not in plugin['grants']:reasons.append(name.upper()+'_READ_DISABLED')
                if write not in plugin['grants']:reasons.append(name.upper()+'_WRITE_DISABLED')
            if not context['files']:reasons.append('PROFILE_CONTEXT_EMPTY')
            for f in context['files']:
                if f['visibility']=='private':
                    reasons.append('PRIVATE_DESTINATION_NOT_AUTHORIZED');continue
                relative={'soul.md':'SOUL.md','user.md':'memories/USER.md'}.get(f['path_key'])
                if relative is None:reasons.append('PROFILE_PATH_NOT_BOUND');continue
                row=self.store.db.execute('SELECT id FROM plugin_documents WHERE scope_id=? AND profile_id=? AND relative_path=?',(scope_id,hermes['config'].get('profile_id',''),relative)).fetchone()
                if not row:reasons.append('EXISTING_DOCUMENT_REQUIRED');continue
                d=ConfigDocuments(self.store).get(session,scope_id,document_id=row['id'])
                if d['baseline']['state']!='synced' or d['source']['content']!=d['baseline']['content']:reasons.append('DOCUMENT_RECONCILIATION_REQUIRED')
                pending=self.store.db.execute('''SELECT 1 FROM plugin_sync_attempts a JOIN jobs j ON j.id=a.job_id
                    LEFT JOIN plugin_sync_results r ON r.attempt_id=a.id WHERE a.document_id=? AND
                    (r.attempt_id IS NULL OR (j.state='running' AND j.lease_until>?)) LIMIT 1''',(d['id'],self.store.clock())).fetchone()
                if pending:reasons.append('DOCUMENT_SYNC_IN_FLIGHT')
                targets.append({'file_id':f['id'],'file_revision':f['revision'],'path':f['path'],'document_id':d['id'],'profile_id':d['profile_id'],'relative_path':relative,'note_id':d['note_id'],'cache_id':d['cache_id'],'document_revision':d['revision'],'source_id':d['source_id'],'source_revision':d['source']['revision'],'current_content':d['source']['content'],'desired_content':f['content'],'changed':f['content']!=d['source']['content']})
            # Missing/disabled slots need an explicit clear/load policy, never silent inheritance.
            if {t['relative_path'] for t in targets}!={'SOUL.md','memories/USER.md'}:reasons.append('PROFILE_DESTINATION_SET_INCOMPLETE')
            result={'state':'blocked' if reasons else 'metadata_ready','reasons':sorted(set(reasons)),'selection':selection,'preset_id':preset['preset_id'] if preset else None,'preset_revision':preset['revision'] if preset else None,'plugin_revisions':{'hermes':hermes['revision'],'trilium':trilium['revision']},'targets':targets,'host_files_changed':False,'persistent_intent_created':False,'fresh_endpoint_observation_required':True,'host_delivery':'not_applied'}
            return {**result,'plan_digest':digest(result)}
