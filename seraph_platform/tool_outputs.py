"""Native result envelopes and typed data, not a general JSON Schema engine.

Only this module's fixed schema vocabulary is accepted by the private checker.
No remote schemas, dynamic evaluation, business actions or new dependencies.
"""
from copy import deepcopy
import math
import re
from .core import fail,encode


def obj(properties,optional=()):
    return dict(type='object',properties=properties,required=[key for key in properties if key not in optional],additionalProperties=False)


STRING={'type':'string'}
ID={'type':'string','minLength':1}
REV={'type':'integer','minimum':1}
BOOL={'type':'boolean'}
NULL={'type':'null'}
LINEAGE=obj({'parent_source_id':ID,'parent_source_revision':REV,'kind':{'type':'string','enum':['original','summary','append']}},optional=('kind',))
DERIVED={'anyOf':[NULL,obj({'archived_source_id':ID,'job_id':ID}),LINEAGE]}
OUTPUTS={
    'memory_cache_list':obj({'items':{'type':'array','maxItems':100,'items':obj({'id':ID,'name':ID,'current_revision':REV})},
        'has_more':BOOL,'next_after':{'anyOf':[NULL,ID]}}),
    'memory_cache_get':obj({'cache_id':ID,'scope_id':ID,'source_id':ID,'revision':REV,'source_revision':REV,
        'capacity_chars':{'type':'integer','minimum':64,'maximum':100000},'auto_compress':BOOL,
        'compress_at':{'type':'number','minimum':.1,'maximum':1},'compression_mode':{'type':'string','enum':['extractive','abstractive']},
        'reason':STRING,'principal_id':ID,'operation_id':ID,'created_at':{'type':'number'},'name':ID,'current_revision':REV,
        'content':STRING,'characters':{'type':'integer','minimum':0},'usage':{'type':'number','minimum':0},
        'needs_compression':BOOL,'configuration_managed':BOOL,
        'content_origin':{'type':'string','enum':['agent_cache','manual_summary','model_candidate','restored_summary']},'derived_from':DERIVED}),
}
from .tool_output_verification_report import schema as verification_report_schema,NAME as VERIFICATION_REPORT_READ
OUTPUTS[VERIFICATION_REPORT_READ]=verification_report_schema(obj)
from .tool_output_verification_followup import schema as verification_followup_schema,NAME as VERIFICATION_FOLLOWUP_READ
OUTPUTS[VERIFICATION_FOLLOWUP_READ]=verification_followup_schema(obj)
from .tool_output_verification_assessment import schema as verification_assessment_schema,NAME as VERIFICATION_ASSESSMENT_READ
OUTPUTS[VERIFICATION_ASSESSMENT_READ]=verification_assessment_schema(obj)
from .tool_output_acceptance_proof import schema as acceptance_proof_schema,NAME as ACCEPTANCE_PROOF_READ
OUTPUTS[ACCEPTANCE_PROOF_READ]=acceptance_proof_schema(obj)
from .tool_output_acceptance_eligibility import schema as acceptance_eligibility_schema,NAME as ACCEPTANCE_ELIGIBILITY_READ
OUTPUTS[ACCEPTANCE_ELIGIBILITY_READ]=acceptance_eligibility_schema(obj)
from .tool_output_promotion_cause import schema as promotion_cause_schema,NAME as PROMOTION_CAUSE_READ
OUTPUTS[PROMOTION_CAUSE_READ]=promotion_cause_schema(obj)
from .tool_output_knowledge import schemas as knowledge_schemas
OUTPUTS.update(knowledge_schemas(obj))
from .tool_output_attestations import schemas as attestation_schemas,READS as ATTESTATION_READS,WRITES as ATTESTATION_WRITES
OUTPUTS.update(attestation_schemas(obj))
from .tool_output_resident_policy import schemas as resident_policy_schemas,READ as RESIDENT_POLICY_READ,WRITE as RESIDENT_POLICY_WRITE
OUTPUTS.update(resident_policy_schemas(obj))
from .tool_output_compression_policy import schemas as compression_policy_schemas,READ as COMPRESSION_POLICY_READ,WRITE as COMPRESSION_POLICY_WRITE
OUTPUTS.update(compression_policy_schemas(obj))
from .tool_output_adjustment_policy import schemas as adjustment_policy_schemas,READ as ADJUSTMENT_POLICY_READ,WRITE as ADJUSTMENT_POLICY_WRITE
OUTPUTS.update(adjustment_policy_schemas(obj))
from .tool_output_knowledge_locks import schemas as knowledge_lock_schemas,READ as KNOWLEDGE_LOCK_READ,WRITE as KNOWLEDGE_LOCK_WRITE
OUTPUTS.update(knowledge_lock_schemas(obj))
from .tool_output_adjustment_execution import schemas as adjustment_execution_schemas,READ as ADJUSTMENT_EXECUTION_READ,WRITE as ADJUSTMENT_EXECUTION_WRITE
OUTPUTS.update(adjustment_execution_schemas(obj))
from .tool_output_entity_changes import schemas as entity_change_schemas,READ as ENTITY_CHANGE_READ,WRITE as ENTITY_CHANGE_WRITE
OUTPUTS.update(entity_change_schemas(obj))
from .tool_output_adjustment_composite import schemas as composite_schemas,READ as COMPOSITE_READ,WRITE as COMPOSITE_WRITE
OUTPUTS.update(composite_schemas(obj))
from .tool_output_adjustment_knowledge import schemas as knowledge_adjustment_schemas,legacy_schemas as knowledge_legacy_schemas,READ as KNOWLEDGE_ADJUSTMENT_READ,WRITE as KNOWLEDGE_ADJUSTMENT_WRITE
OUTPUTS.update(knowledge_adjustment_schemas(obj))
from .tool_output_adjustment_views import schemas as adjustment_view_schemas,NAMES as ADJUSTMENT_READS
OUTPUTS.update(adjustment_view_schemas(obj,OUTPUTS['memory_search']['$defs']))
from .tool_output_entity_history import schema as entity_history_schema,NAME as ENTITY_HISTORY_READ,LIST_NAME as ENTITY_CHILDREN_READ,list_schema as entity_children_schema
OUTPUTS[ENTITY_HISTORY_READ]=entity_history_schema(obj,OUTPUTS['adjustment_task_get']['properties']['task'],OUTPUTS[ENTITY_CHANGE_WRITE])
OUTPUTS[ENTITY_CHILDREN_READ]=entity_children_schema(obj,OUTPUTS[ENTITY_HISTORY_READ]['properties']['task'])
from .tool_output_composite_history import schema as composite_history_schema,NAME as COMPOSITE_HISTORY_READ,LIST_NAME as COMPOSITE_CHILDREN_READ,list_schema as composite_children_schema
OUTPUTS[COMPOSITE_HISTORY_READ]=composite_history_schema(obj,OUTPUTS['adjustment_task_get']['properties']['task'],OUTPUTS[COMPOSITE_WRITE])
from .tool_output_knowledge_history import schema as knowledge_history_schema,NAME as KNOWLEDGE_HISTORY_READ,LIST_NAME as KNOWLEDGE_CHILDREN_READ,list_schema as knowledge_children_schema
OUTPUTS[KNOWLEDGE_HISTORY_READ]=knowledge_history_schema(obj,OUTPUTS['adjustment_task_get']['properties']['task'],knowledge_legacy_schemas(obj)[KNOWLEDGE_ADJUSTMENT_WRITE])
OUTPUTS[KNOWLEDGE_CHILDREN_READ]=knowledge_children_schema(obj,OUTPUTS['adjustment_task_get']['properties']['task'])
OUTPUTS[COMPOSITE_CHILDREN_READ]=composite_children_schema(obj,OUTPUTS[COMPOSITE_HISTORY_READ]['properties']['task'])
from .tool_output_adjustment_stages import schemas as adjustment_stage_schemas,NAME as ADJUSTMENT_ASSESSMENT_READ,EXECUTION_NAME as ADJUSTMENT_EXECUTION_HISTORY_READ,LIST_NAME as ADJUSTMENT_CHILDREN_READ
OUTPUTS.update(adjustment_stage_schemas(obj))
from .tool_output_adjustment_scans import schemas as adjustment_scan_schemas,NAMES as ADJUSTMENT_SCAN_READS
OUTPUTS.update(adjustment_scan_schemas(obj,OUTPUTS['adjustment_task_get']['properties']['task']))
from .tool_output_resident_enqueue import schemas as resident_enqueue_schemas,NAME as RESIDENT_ENQUEUE_WRITE
OUTPUTS.update(resident_enqueue_schemas(obj))
from .tool_output_resident_refresh import schemas as resident_refresh_schemas,NAME as RESIDENT_REFRESH_WRITE
OUTPUTS.update(resident_refresh_schemas(obj,OUTPUTS[RESIDENT_ENQUEUE_WRITE]))
from .tool_output_extraction_refresh import schemas as extraction_refresh_schemas,WRITES as EXTRACTION_REFRESH_WRITES,NAMES as EXTRACTION_REFRESH_NAMES
OUTPUTS.update(extraction_refresh_schemas(obj))
SCHEDULER_WRITES=frozenset({RESIDENT_REFRESH_WRITE})
LEASED_SCHEDULER_WRITES=EXTRACTION_REFRESH_WRITES
from .tool_output_verification_resume import schemas as verification_resume_schemas,NAME as VERIFICATION_RESUME_WRITE
OUTPUTS.update(verification_resume_schemas(obj))
from .tool_output_vectors import schemas as vector_schemas
OUTPUTS.update(vector_schemas(obj,OUTPUTS["memory_search"]))
from .tool_output_records import schemas as record_schemas
OUTPUTS.update(record_schemas(obj,OUTPUTS["memory_search"]))
from .tool_output_review_writes import schemas as review_write_schemas,NAMES as REVIEW_WRITES
OUTPUTS.update(review_write_schemas(obj,OUTPUTS['knowledge_review_get']))
from .tool_output_verification import schemas as verification_schemas
OUTPUTS.update(verification_schemas(obj))
from .tool_output_verification_tasks import schemas as verification_task_schemas,NAMES as VERIFICATION_TASK_READS
OUTPUTS.update(verification_task_schemas(obj,OUTPUTS['memory_search']['$defs']))
from .tool_output_verification_context import schemas as verification_context_schemas
OUTPUTS.update(verification_context_schemas(obj,OUTPUTS))
from .tool_output_detail import schemas as detail_schemas
OUTPUTS.update(detail_schemas(obj,OUTPUTS))
from .tool_output_graph import schemas as graph_schemas
OUTPUTS.update(graph_schemas(obj,OUTPUTS["knowledge_detail"]))
from .tool_output_graph_state import schemas as graph_state_schemas,READS as GRAPH_STATE_READS,WRITES as GRAPH_STATE_WRITES
OUTPUTS.update(graph_state_schemas(obj,OUTPUTS['entity_get']))
from .tool_output_list import schemas as list_schemas
OUTPUTS.update(list_schemas(obj,OUTPUTS))
from .tool_output_context import schemas as context_schemas
OUTPUTS.update(context_schemas(obj,OUTPUTS["memory_search"]))
from .tool_output_profiles import schemas as profile_schemas,NAMES as PROFILE_READS
OUTPUTS.update(profile_schemas(obj))
from .tool_output_profile_writes import schemas as profile_write_schemas,NAMES as PROFILE_WRITES
OUTPUTS.update(profile_write_schemas(obj))
from .tool_output_pins import schemas as pin_schemas
OUTPUTS.update(pin_schemas(obj,OUTPUTS["memory_search"]))
from .tool_output_resident import schemas as resident_schemas
OUTPUTS.update(resident_schemas(obj,OUTPUTS["memory_context_build"]))
from .tool_output_capabilities import schemas as capability_schemas,POLICY_WRITES
OUTPUTS.update(capability_schemas(obj,OUTPUTS["memory_search"]))
from .tool_output_promotion import schemas as promotion_schemas
OUTPUTS.update(promotion_schemas(obj,OUTPUTS))
from .tool_output_knowledge_writes import schemas as knowledge_write_schemas,NAMES as KNOWLEDGE_WRITES
OUTPUTS.update(knowledge_write_schemas(obj,OUTPUTS))
for name,read_name in POLICY_WRITES.items():OUTPUTS[name]=deepcopy(OUTPUTS[read_name])
from .tool_output_workbench import schemas as workbench_schemas,NAMES as WORKBENCH_READS
OUTPUTS.update(workbench_schemas(obj,OUTPUTS['memory_cache_get']))
OUTPUTS['cache_processing_set']=deepcopy(OUTPUTS['cache_processing_get'])
from .tool_output_skills import schemas as skill_schemas,NAMES as SKILL_READS,WRITES as SKILL_WRITES
OUTPUTS.update(skill_schemas(obj))
for name in SKILL_WRITES:
    OUTPUTS[name]=deepcopy(OUTPUTS['skill_get'])
OUTPUTS['skill_restore_draft']['properties']['restored_from_revision']={'type':'integer','minimum':0}
OUTPUTS['skill_restore_draft']['required'].append('restored_from_revision')
from .tool_output_models import schemas as model_schemas,READ as MODEL_READ,WRITE as MODEL_WRITE
OUTPUTS.update(model_schemas(obj))
WRITE_IDENTITIES={'source_record':'source_id','entity_create':'entity_id','assertion_create':'assertion_id',
    'entity_revise':'entity_id','entity_retype':'entity_id','assertion_revise':'assertion_id'}
from .tool_output_cache_writes import schemas as cache_write_schemas,NAMES as CACHE_WRITES
OUTPUTS.update(cache_write_schemas(obj))
from .tool_output_cache_span import schemas as cache_span_schemas,NAME as CACHE_SPAN_READ
OUTPUTS.update(cache_span_schemas(obj))
from .tool_output_processing_writes import schemas as processing_write_schemas,NAMES as PROCESSING_WRITES
OUTPUTS.update(processing_write_schemas(obj,OUTPUTS['memory_cache_create']))
TRANSACTIONAL_WRITES=frozenset(WRITE_IDENTITIES)|{'assertion_accept','cache_processing_set','context_pins_set',MODEL_WRITE,RESIDENT_POLICY_WRITE,RESIDENT_ENQUEUE_WRITE,COMPRESSION_POLICY_WRITE,ADJUSTMENT_POLICY_WRITE,KNOWLEDGE_LOCK_WRITE,ADJUSTMENT_EXECUTION_WRITE,ENTITY_CHANGE_WRITE,COMPOSITE_WRITE,KNOWLEDGE_ADJUSTMENT_WRITE,VERIFICATION_RESUME_WRITE}|CACHE_WRITES|PROCESSING_WRITES|SKILL_WRITES|frozenset(POLICY_WRITES)|REVIEW_WRITES|PROFILE_WRITES|GRAPH_STATE_WRITES|KNOWLEDGE_WRITES|ATTESTATION_WRITES
for tool,key in WRITE_IDENTITIES.items():
    OUTPUTS[tool]=obj({key:ID,'revision':REV,**({'changed':BOOL} if tool=='entity_retype' else {})})
intake_common={'schema':{'type':'string','enum':['seraph.coalescence-intake/1']},'source_id':ID,'source_revision':REV,'evidence_appended':{'type':'boolean','enum':[False]},'knowledge_accepted':{'type':'boolean','enum':[False]},'current_recheck_required':{'type':'boolean','enum':[True]}}
intake_metadata={'anyOf':[obj({**intake_common,'mode':{'type':'string','enum':['existing_support']},'review_required':{'type':'boolean','enum':[False]}}),obj({**intake_common,'mode':{'type':'string','enum':['pending_evidence']},'review_required':{'type':'boolean','enum':[True]},'extension_id':ID})]}
OUTPUTS['assertion_create']={'type':'object','anyOf':[OUTPUTS['assertion_create'],obj({'assertion_id':ID,'revision':REV,'coalescence':intake_metadata})]}
OUTPUTS['assertion_accept']=obj({'assertion_id':ID,'accepted_revision':REV,'acceptance_revision':REV,
    'status':{'type':'string','enum':['accepted','disputed','retracted']}})
from .agent_memory import WRITE_TOOLS as AGENT_MEMORY_WRITES
from .tool_output_agent_memory import schemas as agent_memory_schemas
OUTPUTS.update(agent_memory_schemas(obj, OUTPUTS))
TRANSACTIONAL_WRITES |= AGENT_MEMORY_WRITES
from .agent_skills import WRITE_TOOLS as AGENT_SKILL_WRITES, ROLES as AGENT_SKILL_ROLES
from .tool_output_agent_skills import schemas as agent_skill_schemas
OUTPUTS.update(agent_skill_schemas(obj))
TRANSACTIONAL_WRITES |= AGENT_SKILL_WRITES
ANNOTATIONS={'readOnlyHint':True,'destructiveHint':False,'idempotentHint':True,'openWorldHint':False}


from .tool_output_evidence_review import schemas as evidence_review_schemas,NAMES as EVIDENCE_REVIEW_READS
OUTPUTS.update(evidence_review_schemas(obj))
from .tool_output_evidence_approvals import schemas as evidence_approval_schemas,NAMES as EVIDENCE_APPROVAL_READS
OUTPUTS.update(evidence_approval_schemas(obj))


from .tool_output_evidence_review_commands import schemas as evidence_review_command_schemas,READ as EVIDENCE_PREPARE,WRITES as EVIDENCE_REVIEW_WRITES
OUTPUTS.update(evidence_review_command_schemas(obj))
TRANSACTIONAL_WRITES=TRANSACTIONAL_WRITES|EVIDENCE_REVIEW_WRITES
from .tool_output_evidence_source_reviews import schemas as evidence_source_schemas,READS as EVIDENCE_SOURCE_READS,WRITES as EVIDENCE_SOURCE_WRITES
OUTPUTS.update(evidence_source_schemas(obj,OUTPUTS))
TRANSACTIONAL_WRITES=TRANSACTIONAL_WRITES|EVIDENCE_SOURCE_WRITES
from .tool_output_source_adjudication_withdrawal import schemas as source_withdrawal_schemas,READ as SOURCE_WITHDRAWAL_READ,WRITE as SOURCE_WITHDRAWAL_WRITE
OUTPUTS.update(source_withdrawal_schemas(obj))
TRANSACTIONAL_WRITES=TRANSACTIONAL_WRITES|{SOURCE_WITHDRAWAL_WRITE}
from .tool_output_source_review_reevaluation import schemas as source_reevaluation_schemas,READ as SOURCE_REEVALUATION_READ,WRITE as SOURCE_REEVALUATION_WRITE
OUTPUTS.update(source_reevaluation_schemas(obj))
TRANSACTIONAL_WRITES=TRANSACTIONAL_WRITES|{SOURCE_REEVALUATION_WRITE}
from .tool_output_source_review_history import schemas as source_history_schemas,READ as SOURCE_HISTORY_READ
OUTPUTS.update(source_history_schemas(obj))
from .tool_output_source_compensation import schemas as source_compensation_schemas,READ as SOURCE_COMPENSATION_READ
OUTPUTS.update(source_compensation_schemas(obj))
from .tool_output_source_compensation_execution import schemas as source_compensation_execution_schemas,READS as SOURCE_COMPENSATION_EXECUTION_READS,WRITE as SOURCE_COMPENSATION_EXECUTION_WRITE
OUTPUTS.update(source_compensation_execution_schemas(obj,OUTPUTS))
TRANSACTIONAL_WRITES=TRANSACTIONAL_WRITES|{SOURCE_COMPENSATION_EXECUTION_WRITE}
from .tool_output_source_adjudication import schemas as source_adjudication_schemas,READS as SOURCE_ADJUDICATION_READS,WRITE as SOURCE_ADJUDICATION_WRITE
OUTPUTS.update(source_adjudication_schemas(obj))
TRANSACTIONAL_WRITES=TRANSACTIONAL_WRITES|{SOURCE_ADJUDICATION_WRITE}
from .tool_output_source_adjudication_tasks import schemas as source_decision_task_schemas,READS as SOURCE_DECISION_TASK_READS,WRITES as SOURCE_DECISION_TASK_WRITES
OUTPUTS.update(source_decision_task_schemas(obj,OUTPUTS))
TRANSACTIONAL_WRITES=TRANSACTIONAL_WRITES|SOURCE_DECISION_TASK_WRITES


from .tool_output_evidence_append import schemas as evidence_append_schemas,READS as EVIDENCE_APPEND_READS,WRITES as EVIDENCE_APPEND_WRITES
OUTPUTS.update(evidence_append_schemas(obj,OUTPUTS['evidence_review_apply']))
TRANSACTIONAL_WRITES=TRANSACTIONAL_WRITES|EVIDENCE_APPEND_WRITES


def metadata(name):
    if name not in OUTPUTS:return {}
    annotations=deepcopy(ANNOTATIONS)
    if name in TRANSACTIONAL_WRITES or name in SCHEDULER_WRITES or name in LEASED_SCHEDULER_WRITES:annotations["readOnlyHint"]=False
    if name in ("assertion_accept", "agent_memory_forget"):annotations["destructiveHint"]=True
    if name in ("memory_semantic_search","memory_hybrid_search"):annotations["openWorldHint"]=True
    return dict(outputSchema=deepcopy(OUTPUTS[name]),annotations=annotations)


def _json_value(value):
    pending=[(value,False)];active=set();done=set()
    while pending:
        item,leaving=pending.pop()
        if type(item) in (dict,list):
            identity=id(item)
            if leaving:active.remove(identity);done.add(identity);continue
            if identity in active:return False
            if identity in done:continue
            if type(item) is dict and any(type(key) is not str for key in item):return False
            active.add(identity);pending.append((item,True))
            pending.extend((child,False) for child in (item.values() if type(item) is dict else item))
        elif type(item) not in (str,int,float,bool,type(None)) or type(item) is float and not math.isfinite(item):return False
    return True


def _matches(value,schema):
    if '$ref' in schema:
        if schema['$ref']!='#/$defs/jsonValue':raise ValueError('Unsupported native schema reference')
        return _json_value(value)
    if 'anyOf' in schema:return any(_matches(value,part) for part in schema['anyOf'])
    kind=schema['type']
    valid={'object':type(value) is dict,'array':type(value) is list,'string':type(value) is str,
        'integer':type(value) is int,'number':type(value) in (int,float),'boolean':type(value) is bool,'null':value is None}[kind]
    if not valid:return False
    if kind=='object':
        fields=schema.get('properties',{});extra=schema['additionalProperties']
        if any(type(key) is not str for key in value) or len(value)>schema.get('maxProperties',len(value)) or not set(schema.get('required',[]))<=set(value):return False
        return all(_matches(item,fields[key]) if key in fields else extra is not False and _matches(item,extra) for key,item in value.items())
    if kind=='array':return schema.get('minItems',0)<=len(value)<=schema.get('maxItems',len(value)) and all(_matches(item,schema['items']) for item in value)
    if kind in ('number','integer'):
        if kind=='number' and type(value) is float and not math.isfinite(value):return False
        if 'minimum' in schema and value<schema['minimum'] or 'maximum' in schema and value>schema['maximum']:return False
    if kind=='string' and len(value)<schema.get('minLength',0):return False
    if kind=='string' and 'pattern' in schema and re.search(schema['pattern'],value) is None:return False
    return 'enum' not in schema or value in schema['enum']


def validate(name,value,*,arguments=None):
    schema=OUTPUTS.get(name)
    if schema is None:return
    if not _matches(value,schema):fail('OUTPUT_CONTRACT_INVALID','Native tool result does not match its declared contract.')
    if name in AGENT_SKILL_ROLES:
        from .tool_output_agent_skills import consistent
        if not consistent(name, value, arguments):
            fail('OUTPUT_CONTRACT_INVALID', 'Agent skill result differs from the exact request.')
        return
    if name.startswith('agent_memory_'):
        from .tool_output_agent_memory import consistent
        if not consistent(name, value, arguments):
            fail('OUTPUT_CONTRACT_INVALID', 'Agent memory result differs from the exact request.')
        return
    if name in EVIDENCE_APPEND_READS or name in EVIDENCE_APPEND_WRITES:
        from .tool_output_evidence_append import consistent
        if not consistent(name,value,arguments):fail('OUTPUT_CONTRACT_INVALID','Delegated evidence result differs from exact policy, scope or decision.')
        return
    if name==EVIDENCE_PREPARE or name in EVIDENCE_REVIEW_WRITES:
        from .tool_output_evidence_review_commands import consistent
        if not consistent(name,value,arguments):fail('OUTPUT_CONTRACT_INVALID','Evidence-review command differs from exact confirmation, scope or preparation.')
        return
    if name in SOURCE_DECISION_TASK_READS or name in SOURCE_DECISION_TASK_WRITES:
        from .tool_output_source_adjudication_tasks import consistent
        if not consistent(name,value,arguments):fail('OUTPUT_CONTRACT_INVALID','Source decision task differs from its owned native generation or receipt.')
        return
    if name in (SOURCE_WITHDRAWAL_READ,SOURCE_WITHDRAWAL_WRITE):
        from .tool_output_source_adjudication_withdrawal import consistent
        if not consistent(name,value,arguments):fail('OUTPUT_CONTRACT_INVALID','Source decision withdrawal differs from exact inputs or owner constraints.')
        return
    if name in (SOURCE_REEVALUATION_READ,SOURCE_REEVALUATION_WRITE):
        from .tool_output_source_review_reevaluation import consistent
        if not consistent(name,value,arguments):fail('OUTPUT_CONTRACT_INVALID','Source generation differs from exact cancellation, source inputs or owner constraints.')
        return
    if name==SOURCE_HISTORY_READ:
        from .tool_output_source_review_history import consistent
        if not consistent(value,arguments):fail('OUTPUT_CONTRACT_INVALID','Source history differs from exact scope or bounded event cursor.')
        return
    if name==SOURCE_COMPENSATION_READ:
        from .tool_output_source_compensation import consistent
        if not consistent(value,arguments):fail('OUTPUT_CONTRACT_INVALID','Consumed decision compensation differs from exact attribution, scope or affected versions.')
        return
    if name in SOURCE_COMPENSATION_EXECUTION_READS or name==SOURCE_COMPENSATION_EXECUTION_WRITE:
        from .tool_output_source_compensation_execution import consistent
        if not consistent(name,value,arguments):fail('OUTPUT_CONTRACT_INVALID','Compensation execution differs from exact source decision or explicit complete plan.')
        return
    if name in SOURCE_ADJUDICATION_READS or name==SOURCE_ADJUDICATION_WRITE:
        from .tool_output_source_adjudication import consistent
        if not consistent(name,value,arguments):fail('OUTPUT_CONTRACT_INVALID','Independent source decision differs from its exact actor, input or eligibility.')
        return
    if name in EVIDENCE_SOURCE_READS or name in EVIDENCE_SOURCE_WRITES:
        from .tool_output_evidence_source_reviews import consistent
        if not consistent(name,value,arguments):fail('OUTPUT_CONTRACT_INVALID','Agent source inspection differs from its exact native identity or currentness.')
        return
    if name in EVIDENCE_APPROVAL_READS:
        from .tool_output_evidence_approvals import consistent
        if not consistent(name,value,arguments):fail('OUTPUT_CONTRACT_INVALID','Approval metadata differs from its exact native identity or eligibility.')
        return
    if name in EVIDENCE_REVIEW_READS:
        from .tool_output_evidence_review import consistent
        if not consistent(name,value,arguments):fail('OUTPUT_CONTRACT_INVALID','Evidence-review status differs from its exact identity, currentness or read-only contract.')
        return
    if name in EXTRACTION_REFRESH_NAMES:
        from .tool_output_extraction_refresh import consistent
        if not consistent(name,value,arguments):fail('OUTPUT_CONTRACT_INVALID','Refresh metadata differs from its bounded scheduling state.')
        return
    if name in SCHEDULER_WRITES:return
    if name in TRANSACTIONAL_WRITES:
        if name==VERIFICATION_RESUME_WRITE:
            from .tool_output_verification_resume import consistent
            if not consistent(value,arguments):fail('OUTPUT_CONTRACT_INVALID','Native resumption differs from the exact task generation or approved budget.')
        if name==KNOWLEDGE_ADJUSTMENT_WRITE:
            from .tool_output_adjustment_knowledge import consistent
            if not consistent(name,value,arguments):fail('OUTPUT_CONTRACT_INVALID','Native knowledge candidate differs from its preparation, new revision or fresh review request.')
        if name==COMPOSITE_WRITE:
            from .tool_output_adjustment_composite import consistent
            if not consistent(name,value,arguments):fail('OUTPUT_CONTRACT_INVALID','Native composite correction differs from its exact preparation or result.')
        if name==ENTITY_CHANGE_WRITE:
            from .tool_output_entity_changes import consistent
            if not consistent(name,value,arguments):fail('OUTPUT_CONTRACT_INVALID','Native entity correction differs from its exact preview or result.')
        if name==ADJUSTMENT_EXECUTION_WRITE:
            from .tool_output_adjustment_execution import consistent
            if not consistent(name,value,arguments):fail('OUTPUT_CONTRACT_INVALID','Native adjustment execution differs from its requested generation or dispositions.')
        if name==KNOWLEDGE_LOCK_WRITE:
            from .tool_output_knowledge_locks import consistent
            if not consistent(name,value,arguments):fail('OUTPUT_CONTRACT_INVALID','Native knowledge lock differs from its requested target or baseline.')
        if name==ADJUSTMENT_POLICY_WRITE:
            from .tool_output_adjustment_policy import consistent
            if not consistent(name,value,arguments):fail('OUTPUT_CONTRACT_INVALID','Native adjustment policy differs from its requested values or baseline.')
        if name==COMPRESSION_POLICY_WRITE:
            from .tool_output_compression_policy import consistent
            if not consistent(name,value,arguments):fail('OUTPUT_CONTRACT_INVALID','Native compression policy differs from its requested cache, values or baseline.')
        if name==RESIDENT_POLICY_WRITE:
            from .tool_output_resident_policy import consistent
            if not consistent(name,value,arguments):fail('OUTPUT_CONTRACT_INVALID','Native resident policy differs from its requested values or baseline.')
        if name=='context_pins_set':
            from .tool_output_pins import consistent
            if not consistent(name,value,arguments):fail('OUTPUT_CONTRACT_INVALID','Native fixed-context selection differs from its requested versions or baseline.')
        if name in ATTESTATION_WRITES:
            from .tool_output_attestations import consistent
            if not consistent(name,value,arguments):fail('OUTPUT_CONTRACT_INVALID','Native attestation differs from its requested identity, version or origin.')
        if name in KNOWLEDGE_WRITES:
            from .tool_output_knowledge_writes import consistent
            if not consistent(name,value,arguments):fail('OUTPUT_CONTRACT_INVALID','Native knowledge mutation differs from its requested identity, revision or policy result.')
        if name in GRAPH_STATE_WRITES:
            from .tool_output_graph_state import consistent
            if not consistent(name,value,arguments):fail('OUTPUT_CONTRACT_INVALID','Native graph metadata differs from its requested identity, layout or labels.')
        if name in PROFILE_WRITES:
            from .tool_output_profile_writes import consistent
            if not consistent(name,value,arguments):fail('OUTPUT_CONTRACT_INVALID','Native profile result differs from its requested identity or revision.')
        if name in REVIEW_WRITES:
            from .tool_output_review_writes import consistent
            if not consistent(name,value,arguments):fail('OUTPUT_CONTRACT_INVALID','Native feedback or assessment differs from its requested knowledge revision.')
        if name in POLICY_WRITES:
            from .tool_output_capabilities import policy_write_consistent
            if not policy_write_consistent(name,value,arguments):fail('OUTPUT_CONTRACT_INVALID','Native policy result differs from its requested values or revision.')
        if name==MODEL_WRITE:
            from .tool_output_models import consistent
            if not consistent(name,value,arguments):fail('OUTPUT_CONTRACT_INVALID','Native model metadata differs from its requested configuration or revision.')
        if name in SKILL_WRITES:
            from .tool_output_skills import write_consistent
            if not write_consistent(name,value,arguments):fail('OUTPUT_CONTRACT_INVALID','Native Skill write result differs from its requested version or state.')
        if name=='cache_processing_set':
            from .tool_output_workbench import binding_write_consistent
            if not binding_write_consistent(value,arguments):fail('OUTPUT_CONTRACT_INVALID','Native processing binding differs from its requested releases or baseline.')
        if name in PROCESSING_WRITES:
            from .tool_output_processing_writes import consistent
            if not consistent(name,value,arguments):fail('OUTPUT_CONTRACT_INVALID','Native processing result differs from its requested baseline or job identities.')
        if name in CACHE_WRITES:
            from .tool_output_cache_writes import consistent
            if not consistent(name,value,arguments):fail('OUTPUT_CONTRACT_INVALID','Native cache result differs from its requested identity or baseline.')
        if name=='assertion_create' and arguments is not None and 'coalescence' in value:
            routed=value['coalescence']
            if routed['source_id']!=arguments['source_id'] or routed['source_revision']!=arguments['source_revision']:fail('OUTPUT_CONTRACT_INVALID','Routed pending intake differs from the requested exact source version.')
        if name=='assertion_accept' and arguments is not None:
            if (value['assertion_id']!=arguments['assertion_id'] or value['accepted_revision']!=arguments['assertion_revision']
                or value['acceptance_revision']!=arguments['expected_acceptance_revision']+1 or value['status']!=arguments.get('status','accepted')):
                fail('OUTPUT_CONTRACT_INVALID','Native acceptance result differs from its requested identity, status or baseline.')
        if arguments is not None and name in ('entity_revise','entity_retype','assertion_revise'):
            key=WRITE_IDENTITIES[name]
            increment=1 if name!='entity_retype' or value['changed'] else 0
            if value[key]!=arguments[key] or value['revision']!=arguments['expected_revision']+increment:
                fail('OUTPUT_CONTRACT_INVALID','Native revision result differs from its requested identity or baseline.')
        return
    if name==CACHE_SPAN_READ:
        from .tool_output_cache_span import consistent
        valid=consistent(value,arguments)
    elif name in ADJUSTMENT_SCAN_READS:
        from .tool_output_adjustment_scans import consistent
        valid=consistent(name,value,arguments)
    elif name==ADJUSTMENT_CHILDREN_READ:
        from .tool_output_adjustment_stages import children_consistent
        valid=children_consistent(value,arguments)
    elif name==ADJUSTMENT_EXECUTION_HISTORY_READ:
        from .tool_output_adjustment_stages import execution_consistent
        valid=execution_consistent(value,arguments)
    elif name==ADJUSTMENT_ASSESSMENT_READ:
        from .tool_output_adjustment_stages import consistent
        valid=consistent(value,arguments)
    elif name in ADJUSTMENT_READS:
        from .tool_output_adjustment_views import consistent
        valid=consistent(name,value,arguments)
    elif name==ENTITY_CHILDREN_READ:
        from .tool_output_entity_history import list_consistent
        valid=list_consistent(value,arguments)
    elif name==COMPOSITE_CHILDREN_READ:
        from .tool_output_composite_history import list_consistent
        valid=list_consistent(value,arguments)
    elif name==KNOWLEDGE_CHILDREN_READ:
        from .tool_output_knowledge_history import list_consistent
        valid=list_consistent(value,arguments)
    elif name==PROMOTION_CAUSE_READ:
        from .tool_output_promotion_cause import consistent
        valid=consistent(value,arguments)
    elif name==ACCEPTANCE_ELIGIBILITY_READ:
        from .tool_output_acceptance_eligibility import consistent
        valid=consistent(value,arguments)
    elif name==ACCEPTANCE_PROOF_READ:
        from .tool_output_acceptance_proof import consistent
        valid=consistent(value,arguments)
    elif name==VERIFICATION_ASSESSMENT_READ:
        from .tool_output_verification_assessment import consistent
        valid=consistent(value,arguments)
    elif name==VERIFICATION_FOLLOWUP_READ:
        from .tool_output_verification_followup import consistent
        valid=consistent(value,arguments)
    elif name==VERIFICATION_REPORT_READ:
        from .tool_output_verification_report import consistent
        valid=consistent(value,arguments)
    elif name==KNOWLEDGE_HISTORY_READ:
        from .tool_output_knowledge_history import consistent
        valid=consistent(value,arguments)
    elif name==COMPOSITE_HISTORY_READ:
        from .tool_output_composite_history import consistent
        valid=consistent(value,arguments)
    elif name==ENTITY_HISTORY_READ:
        from .tool_output_entity_history import consistent
        valid=consistent(value,arguments)
    elif name==KNOWLEDGE_ADJUSTMENT_READ:
        from .tool_output_adjustment_knowledge import consistent
        valid=consistent(name,value,arguments)
    elif name==COMPOSITE_READ:
        from .tool_output_adjustment_composite import consistent
        valid=consistent(name,value,arguments)
    elif name==ENTITY_CHANGE_READ:
        from .tool_output_entity_changes import consistent
        valid=consistent(name,value,arguments)
    elif name==ADJUSTMENT_EXECUTION_READ:
        from .tool_output_adjustment_execution import consistent
        valid=consistent(name,value,arguments)
    elif name==KNOWLEDGE_LOCK_READ:
        from .tool_output_knowledge_locks import consistent
        valid=consistent(name,value,arguments)
    elif name==ADJUSTMENT_POLICY_READ:
        from .tool_output_adjustment_policy import consistent
        valid=consistent(name,value,arguments)
    elif name==COMPRESSION_POLICY_READ:
        from .tool_output_compression_policy import consistent
        valid=consistent(name,value,arguments)
    elif name==RESIDENT_POLICY_READ:
        from .tool_output_resident_policy import consistent
        valid=consistent(name,value,arguments)
    elif name in ATTESTATION_READS:
        from .tool_output_attestations import consistent
        valid=consistent(name,value,arguments)
    elif name in GRAPH_STATE_READS:
        from .tool_output_graph_state import consistent
        valid=consistent(name,value,arguments)
    elif name=='promotion_check':
        from .tool_output_promotion import consistent
        valid=consistent(value,arguments)
    elif name=='verification_context':
        from .tool_output_verification_context import consistent
        valid=consistent(value,arguments)
    elif name in VERIFICATION_TASK_READS:
        from .tool_output_verification_tasks import consistent
        valid=consistent(name,value,arguments)
    elif name==MODEL_READ:
        from .tool_output_models import consistent
        valid=consistent(name,value,arguments)
    elif name in SKILL_READS:
        from .tool_output_skills import consistent
        valid=consistent(name,value,arguments)
    elif name in WORKBENCH_READS:
        from .tool_output_workbench import consistent
        valid=consistent(name,value,arguments)
    elif name=='memory_cache_list':
        keys=[item['id'] for item in value['items']]
        valid=len(keys)==len(set(keys)) and (bool(keys) and value['next_after']==keys[-1] if value['has_more'] else value['next_after'] is None)
    elif name=='memory_cache_get':
        valid=(value['characters']==len(value['content']) and value['usage']==value['characters']/value['capacity_chars']
            and value['needs_compression']==(value['characters']>=value['capacity_chars']*value['compress_at'])
            and value['revision']<=value['current_revision'])
        if arguments is not None:valid=valid and value['scope_id']==arguments['scope_id'] and value['cache_id']==arguments['cache_id'] and value['revision']==(arguments.get('cache_revision') or value['current_revision'])
    elif name in ("memory_capabilities","automation_policy_get","promotion_policy_get"):
        from .tool_output_capabilities import consistent
        valid=consistent(name,value,arguments)
    elif name=="resident_summary_get":
        from .tool_output_resident import consistent
        valid=consistent(value,arguments)
    elif name in ("context_pins_get","context_pins_inspect"):
        from .tool_output_pins import consistent
        valid=consistent(name,value,arguments)
    elif name in PROFILE_READS:
        from .tool_output_profiles import consistent
        valid=consistent(name,value,arguments)
    elif name=="memory_context_build":
        from .tool_output_context import consistent
        valid=consistent(value,arguments)
    elif name=="knowledge_list":
        from .tool_output_list import consistent
        valid=consistent(value,arguments)
    elif name=="knowledge_graph":
        from .tool_output_graph import consistent
        valid=consistent(value,arguments)
    elif name=="knowledge_detail":
        from .tool_output_detail import consistent
        valid=consistent(value,arguments)
    elif name=="verification_summary":
        from .tool_output_verification import summary_consistent
        valid=summary_consistent(value)
    elif name=="verification_list":
        from .tool_output_verification import consistent
        valid=consistent(value,arguments)
    elif name in ("knowledge_review_get","source_get","assertion_get","accepted_get"):
        from .tool_output_records import consistent
        valid=consistent(name,value,arguments)
    elif name in ("memory_semantic_search","memory_hybrid_search","vector_index_status"):
        from .tool_output_vectors import consistent
        valid=consistent(name,value,arguments)
    else:
        from .tool_output_knowledge import consistent
        valid=consistent(name,value,arguments)
    if not valid:fail('OUTPUT_CONTRACT_INVALID','Native tool result metadata is inconsistent.')


def validate_write_receipt(store,session,operation_id,value):
    """Check the native receipt before the enclosing local write can commit."""
    if not store.db.in_transaction or store._transaction_token is None or store.db.execute('PRAGMA query_only').fetchone()[0]:
        fail('OUTPUT_CONTRACT_INVALID','Native write result requires its managed commit boundary.')
    principal=store._principal(session)
    receipt=store.db.execute('SELECT result_json FROM operations WHERE workspace_id=? AND principal_id=? AND operation_id=?',
        (principal['workspace_id'],session.principal_id,operation_id)).fetchone()
    if receipt is None or receipt['result_json']!=encode(value):
        fail('OUTPUT_CONTRACT_INVALID','Native write result differs from its operation receipt.')
