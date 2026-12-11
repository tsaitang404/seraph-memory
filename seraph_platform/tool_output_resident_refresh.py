"""Explicit local refresh has a derived enqueue receipt, not a caller operation ID."""
import json
from .core import digest,fail

NAME='resident_summary_refresh'


def schemas(obj,enqueue):
    false={'type':'boolean','enum':[False]};key={'type':'string','minLength':1};rev={'type':'integer','minimum':1}
    state=lambda value:{'type':'string','enum':[value]}
    branches=[obj({'state':state('idle'),'reason':state('NO_PREVIOUS_RECIPE'),'model_called':false}),
        obj({'state':state('blocked'),'reason':{'type':'string','enum':['MODEL_UNCONFIGURED','RESIDENT_NO_PINS','RESIDENT_PIN_UNAVAILABLE','RESIDENT_INPUT_LIMIT']},'model_called':false}),
        obj({'state':state('unchanged'),'job_id':key,'generation':rev,'model_called':false}),
        obj({'state':state('scheduled'),'request':enqueue,'model_called':false,'host_files_changed':false})]
    return {NAME:{'type':'object','anyOf':branches}}


def latest(store,session,scope):
    row=store.db.execute('SELECT * FROM resident_summary_requests WHERE scope_id=? AND principal_id=? ORDER BY generation DESC LIMIT 1',
        (scope,session.principal_id)).fetchone()
    return None if row is None else dict(row)


def capture(store,session,scope):
    for permission in ('read','write','work'):store._authorize(session,scope,permission)
    return latest(store,session,scope),store.db.total_changes


def validate_receipt(store,session,scope,value,before):
    old,changes=before;current=latest(store,session,scope)
    def invalid():fail('OUTPUT_CONTRACT_INVALID','Native refresh result differs from its local scheduling receipt.')
    if value['state']!='scheduled':
        if store.db.total_changes!=changes or current!=old:invalid()
        if value['state']=='idle':
            if old is not None:invalid()
        elif old is None:invalid()
        elif value['state']=='unchanged' and (value['job_id']!=old['job_id'] or value['generation']!=old['generation']):invalid()
        return
    request=value['request']
    if old is None or current is None or current['generation']!=old['generation']+1:invalid()
    if request['job_id']!=current['job_id'] or request['generation']!=current['generation']:invalid()
    skill=json.loads(old['skill_json'])
    args=dict(expected_pin_revision=current['pin_revision'],expected_model_revision=current['model_revision'],
        target_chars=old['target_chars'],mode=old['mode'],skill_id=skill['skill_id'],skill_revision=skill['revision'])
    operation='resident-refresh:'+digest([scope,session.principal_id,current['snapshot_digest'],old['job_id'],args])
    if current['request_key']!=digest([scope,session.principal_id,operation]):invalid()
    if any(current[key]!=old[key] for key in ('target_chars','mode','skill_json')):invalid()
    from .tool_outputs import validate_write_receipt
    validate_write_receipt(store,session,operation,request)
