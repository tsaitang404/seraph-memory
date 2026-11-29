"""Pure three-way managed-document plans; no ETAPI writes or core-table access."""
import copy
import json
import uuid
from .client import ClientError

SCHEMA = 'seraph.trilium/1'
_ABSENT = object()


def _validate(document):
    try:
        if (not isinstance(document,dict) or set(document) != {'schema','entity_id','entity','assertions'}
                or document['schema'] != SCHEMA or str(uuid.UUID(document['entity_id'])) != document['entity_id']
                or not isinstance(document['entity'],dict) or set(document['entity']) != {'name','description','type_key'}
                or not all(isinstance(v,str) for v in document['entity'].values())
                or not document['entity']['name'].strip() or not document['entity']['type_key'].strip()
                or not isinstance(document['assertions'],dict) or len(document['assertions'])>1000):
            raise ValueError('document')
        for key,value in document['assertions'].items():
            if (str(uuid.UUID(key)) != key or not isinstance(value,dict) or set(value) != {'body','status'}
                    or value['status'] not in ('accepted','disputed','retracted')
                    or not isinstance(value['body'],dict) or not isinstance(value['body'].get('text'),str)):
                raise ValueError('assertion')
        encoded = json.dumps(document,allow_nan=False,ensure_ascii=False)
        if len(encoded.encode())>2097152:
            raise ValueError('size')
        # Detach inputs and reject non-JSON values (tuples, int keys) rather than
        # changing their meaning as part of the synchronization operation.
        detached = json.loads(encoded)
        if detached != document:
            raise ValueError('json')
        return detached
    except (ValueError,TypeError,AttributeError,UnicodeError,RecursionError):
        raise ClientError('TRILIUM_DOCUMENT_INVALID') from None


def _same(left, right):
    # JSON bool is not a numeric value; Python's True == 1 must not hide edits.
    if left is _ABSENT or right is _ABSENT:
        return left is right
    return json.dumps(left,sort_keys=True,allow_nan=False) == json.dumps(right,sort_keys=True,allow_nan=False)


def _pointer(path, key):
    return path + '/' + key.replace('~','~0').replace('/','~1')


def plan(base, platform, note, *, manual_html, remote_cas_verified=False):
    """Compare explicit documents sharing one entity identity.

    Output is a proposal, never authorization or a successful synchronization.
    Manual rich HTML is passed through byte-for-byte (as Unicode), never parsed.
    A real codec and a verified remote atomic writer remain required.
    """
    base,platform,note = (_validate(value) for value in (base,platform,note))
    try:
        manual_valid = isinstance(manual_html,str) and len(manual_html.encode())<=2097152
    except UnicodeError:
        manual_valid = False
    if (len({d['entity_id'] for d in (base,platform,note)}) != 1
            or not manual_valid
            or type(remote_cas_verified) is not bool):
        raise ClientError('TRILIUM_IDENTITY_OR_INPUT_INVALID')
    conflicts,review = [],[]

    def merge(old, left, right, path):
        if _same(left,right):
            return copy.deepcopy(left) if left is not _ABSENT else _ABSENT
        if _same(left,old):
            return copy.deepcopy(right) if right is not _ABSENT else _ABSENT
        if _same(right,old):
            return copy.deepcopy(left) if left is not _ABSENT else _ABSENT
        if all(isinstance(v,dict) for v in (old,left,right)):
            result = {}
            for key in sorted(set(old)|set(left)|set(right)):
                value = merge(old.get(key,_ABSENT),left.get(key,_ABSENT),right.get(key,_ABSENT),_pointer(path,key))
                if value is not _ABSENT:
                    result[key] = value
            return result
        conflicts.append({'path':path,'reason':'BOTH_CHANGED'})
        # A conflicting plan retains the current platform value as an uncommitted
        # preview. Consumers must never apply a plan with conflicts.
        return copy.deepcopy(left) if left is not _ABSENT else _ABSENT

    merged = merge(base,platform,note,'')
    if any(d['entity']['type_key'] != base['entity']['type_key'] for d in (platform,note)):
        conflicts.append({'path':'/entity/type_key','reason':'IMMUTABLE_ENTITY_TYPE'})
    old_ids,left_ids,right_ids = (set(d['assertions']) for d in (base,platform,note))
    for key in sorted(right_ids-old_ids-left_ids):
        review.append({'path':_pointer('/assertions',key),'reason':'UNRESOLVED_NEW_ASSERTION'})
    for key in sorted((old_ids-left_ids)|(old_ids-right_ids)):
        review.append({'path':_pointer('/assertions',key),'reason':'MISSING_ASSERTION_NOT_A_DELETE'})
    # Trilium status edits must be explicit adjudication, never inferred acceptance.
    for key in sorted(old_ids&right_ids):
        if (note['assertions'][key]['status'] != base['assertions'][key]['status']
                and note['assertions'][key]['status'] != platform['assertions'].get(key,{}).get('status')):
            review.append({'path':_pointer('/assertions',key)+'/status','reason':'STATUS_REQUIRES_ADJUDICATION'})
    push,pull = not _same(merged,note),not _same(merged,platform)
    direction = 'merge' if push and pull else 'push' if push else 'pull' if pull else 'unchanged'
    status = ('conflict' if conflicts else 'review' if review else
              'blocked' if push and not remote_cas_verified else 'proposal' if push or pull else 'unchanged')
    return {'schema':'seraph.trilium-plan/1','entity_id':base['entity_id'],
            'direction':direction,'status':status,'merged':merged,'manual_html':manual_html,
            'conflicts':conflicts,'review':review,'push_required':push,'pull_required':pull,
            'baseline_advance_required':not _same(merged,base),
            'blocker':'REMOTE_COMPARE_AND_SET_REQUIRED' if status=='blocked' else None,
            'applied':False}
