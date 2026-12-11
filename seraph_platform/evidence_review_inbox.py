"""Read-only Agent inbox for native pending evidence and advisory observations."""
from .core import digest,PlatformError
from .coalescence_evidence_extensions import CoalescenceEvidenceExtensions
from .coalescence_ingestion_plan import _plan
from .coalescence_extension_assessment import ExtensionAssessment
from .coalescence_extension_tasks import ExtensionAssessmentTasks


def task_summary(value):
 assessment=value['assessment']
 return dict(job_id=value['job_id'],state=value['state'],attempts=value['attempts'],error_code=value['error_code'],inputs_current=value['inputs_current'],stored_result_present=value['stored_result_present'],observation=None if assessment is None else assessment['observation'],evidence_approved=False,read_only=True)


class EvidenceReviewInbox:
 def __init__(self,store):self.store=store
 def list(self,session,scope_id,*,limit=50,after_id=None):
  value=CoalescenceEvidenceExtensions(self.store).list(session,scope_id,limit=limit,after_id=after_id)
  return dict(value,current_state_checked=False)
 def assessment_get(self,session,scope_id,*,job_id):
  return task_summary(ExtensionAssessmentTasks(self.store).get(session,scope_id,job_id=job_id))
 def get(self,session,scope_id,*,extension_id):
  with self.store.transaction(read_only=True):
   raw=CoalescenceEvidenceExtensions(self.store).get(session,scope_id,extension_id=extension_id);entry=raw['extension'];routing=False;active=False;assessment=None;blocker=None
   if raw['content_suppressed'] or not raw['source_lineage_usable']:blocker='SOURCE_REVIEW_REQUIRED'
   else:
    try:
     plan=_plan(self.store,session,scope_id,entry['original_request']['body'],entry['source_id'],entry['source_revision']);routing=(plan['adoption_id'],plan['canonical_id'],plan['canonical_revision'])==(entry['adoption_id'],entry['assertion_id'],entry['assertion_revision']);active=routing and plan['evidence_mode']=='existing_support'
     if not active and routing:
      _,_,binding=ExtensionAssessment(self.store)._snapshot(session,scope_id,extension_id)
      job=self.store.db.execute('SELECT id FROM jobs WHERE scope_id=? AND dedupe_key=?',(scope_id,'extension-assessment:'+digest(binding))).fetchone()
      if job is not None:assessment=self.assessment_get(session,scope_id,job_id=job[0])
      else:blocker='EXTENSION_ASSESSMENT_NOT_QUEUED'
    except PlatformError as error:
     if error.code in ('NOT_FOUND','INSUFFICIENT_SCOPE','UNAUTHENTICATED','SCOPE_ROLLED_BACK','SCOPE_RECOVERY_REQUIRED'):raise
     blocker=error.code
   return dict(extension_id=entry['extension_id'],assertion_id=entry['assertion_id'],assertion_revision=entry['assertion_revision'],adoption_id=entry['adoption_id'],source_id=entry['source_id'],source_revision=entry['source_revision'],state='active_support' if active else ('pending_evidence' if routing and raw['source_lineage_usable'] else 'held'),source_current=raw['source_current'],source_lineage_usable=raw['source_lineage_usable'],content_suppressed=raw['content_suppressed'],routing_current=routing,source_support_active=active,assessment=assessment,blocker=blocker,knowledge_accepted=False,read_only=True)
