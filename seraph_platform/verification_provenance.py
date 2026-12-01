"""Bounded reporter-declared model provenance; metadata is not execution attestation."""
import re


def valid_model_provenance(value):
    return (isinstance(value,dict) and set(value)=={'schema','model_revision','recipe','instructions_sha256'}
            and value['schema']=='seraph.verification-model/1'
            and type(value['model_revision']) is int and value['model_revision']>0
            and value['recipe']=='archived-quotes/v1'
            and isinstance(value['instructions_sha256'],str)
            and re.fullmatch('[0-9a-f]{64}',value['instructions_sha256']) is not None)
