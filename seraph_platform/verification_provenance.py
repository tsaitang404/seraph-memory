"""Bounded reporter-declared model provenance; metadata is not execution attestation."""
import re


def valid_model_provenance(value):
    fields={'schema','model_revision','recipe','instructions_sha256'}
    if not (isinstance(value,dict) and fields<=set(value)<=fields|{'skill','context_digest'}
            and value['schema']=='seraph.verification-model/1'
            and type(value['model_revision']) is int and value['model_revision']>0
            and value['recipe'] in ('archived-quotes/v1','archived-counterevidence/v2','bound-counterevidence/v3','interpreted-counterevidence/v4')
            and isinstance(value['instructions_sha256'],str)
            and re.fullmatch('[0-9a-f]{64}',value['instructions_sha256']) is not None):return False
    if value['recipe'] in ('bound-counterevidence/v3','interpreted-counterevidence/v4') and not {'context_digest','skill'}<=set(value):return False
    if 'context_digest' in value and (not isinstance(value['context_digest'],str) or re.fullmatch('[0-9a-f]{64}',value['context_digest']) is None):return False
    if 'skill' not in value:return True
    skill=value['skill']
    return (isinstance(skill,dict) and set(skill)=={'skill_id','revision','content_digest'}
            and isinstance(skill['skill_id'],str) and re.fullmatch('[a-z][a-z0-9._-]{0,127}',skill['skill_id']) is not None
            and type(skill['revision']) is int and skill['revision']>=0
            and isinstance(skill['content_digest'],str) and re.fullmatch('[0-9a-f]{64}',skill['content_digest']) is not None)
