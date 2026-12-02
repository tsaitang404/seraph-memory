"""Query-independent read preparation, not authority or eligibility.

This pure component does not create an index, change canonical records or serve
Agent reads. A future derived index must certify complete revision coverage and
current preparation rules before using these fields in a native read snapshot.
"""
from dataclasses import dataclass
import hashlib
import json
from .lexical_index import NORMALIZATION_VERSION
from .privacy import credential_like_json
from .retrieval import normalized


@dataclass(frozen=True, slots=True)
class PreparedBody:
    format: str
    normalization: str
    input_sha256: str
    credential_content: bool
    canonical_json: str | None
    canonical_sha256: str | None
    text: str | None
    predicate: str | None
    body_lexical_text: str | None
    subject_id: str | None
    object_entity_id: str | None
    valid_from: str | None
    valid_until: str | None

    def decode_body(self):
        """Fresh mutable data only; no shared decoded body can be poisoned."""
        if self.canonical_json is None:raise ValueError('Protected body is not retained in prepared read data.')
        return json.loads(self.canonical_json)


def prepare_body(serialized):
    """Prepare a canonical body without inventing identities or accepting facts.

    Classify the entire object, including qualifiers and unknown legacy fields.
    Credential-bearing objects retain only exclusion/fingerprint metadata, never
    a second copy of the secret body or its searchable text. Source/review/time
    and authorization gates remain independent and must still be evaluated.
    """
    if type(serialized) is not str:raise ValueError('A JSON body string is required.')
    try:
        source_bytes=serialized.encode('utf-8');body=json.loads(serialized)
        if type(body) is not dict or type(body.get('text')) is not str:raise ValueError()
        for key in ('predicate','subject_id','object_entity_id','valid_from','valid_until'):
            if key in body and body[key] is not None and type(body[key]) is not str:raise ValueError()
        # The native predicate cannot be null. Do not silently reinterpret it.
        if 'predicate' in body and body['predicate'] is None:raise ValueError()
        canonical=json.dumps(body,ensure_ascii=False,sort_keys=True,separators=(',',':'),allow_nan=False)
        canonical_bytes=canonical.encode('utf-8')
    except (ValueError,TypeError,UnicodeError):
        raise ValueError('Invalid prepared read body.') from None
    fingerprint=hashlib.sha256(source_bytes).hexdigest()
    protected=credential_like_json(body,serialized)
    if protected:
        return PreparedBody('seraph.read-body/1',NORMALIZATION_VERSION,fingerprint,True,
                            None,None,None,None,None,None,None,None,None)
    predicate=body.get('predicate','')
    return PreparedBody('seraph.read-body/1',NORMALIZATION_VERSION,fingerprint,False,
                        canonical,hashlib.sha256(canonical_bytes).hexdigest(),body['text'],predicate,
                        normalized(body['text']+' '+predicate),body.get('subject_id'),body.get('object_entity_id'),
                        body.get('valid_from'),body.get('valid_until'))
