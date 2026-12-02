"""Internal prepared body transport, never authorization or an Agent value.

Only certified canonical body JSON may be wrapped. No validation is skipped for
ordinary result bodies. Encoders preserve exact canonical result/cursor bytes.
"""
from dataclasses import dataclass
import json


@dataclass(frozen=True, slots=True)
class PreparedResultBody:
    canonical_json: str

    def decode(self):return json.loads(self.canonical_json)


def materialize_record(record):
    body=record.get('body')
    return {**record,'body':body.decode()} if type(body) is PreparedResultBody else record


def encode_result_batch(records, encoder):
    if not any(type(record.get('body')) is PreparedResultBody for record in records):
        return encoder.encode(records)
    if encoder.ensure_ascii or not encoder.sort_keys or encoder.allow_nan or encoder.item_separator!=',' or encoder.key_separator!=':':
        raise ValueError('Canonical result encoder required.')
    marker='"body":null'
    if all(type(record.get('body')) is PreparedResultBody for record in records):
        raw=encoder.encode([{**record,'body':None} for record in records])
        parts=raw.split(marker)
        # Each prepared record contributes exactly one top-level marker. JSON
        # strings escape quotes; any nested metadata body:null adds a marker.
        # Exact cardinality therefore proves unambiguous record-order insertion.
        # Body JSON is inserted only afterwards, so its own nested keys are safe.
        if len(parts)==len(records)+1:
            fragments=[parts[0]]
            for index,record in enumerate(records):
                fragments.extend(('"body":',record['body'].canonical_json,parts[index+1]))
            return ''.join(fragments)
    fragments=[]
    for record in records:
        body=record.get('body')
        if type(body) is not PreparedResultBody:
            fragments.append(encoder.encode(record));continue
        # All fields sorting before body must be scalar. Thus the first literal
        # body:null token belongs to this top-level field; strings escape quotes.
        # Unknown compound metadata uses ordinary materialization, never an
        # ambiguous replacement of a nested field with the same name.
        if any(type(value) not in (str,int,float,bool,type(None)) for key,value in record.items() if key<'body'):
            fragments.append(encoder.encode(materialize_record(record)));continue
        placeholder={**record,'body':None}
        raw=encoder.encode(placeholder)
        marker='"body":null'
        if marker not in raw:raise ValueError('Canonical result encoder required.')
        fragments.append(raw.replace(marker,'"body":'+body.canonical_json,1))
    return '['+','.join(fragments)+']'
