#!/usr/bin/env python3
"""Read-only offline preservation check. Reports counts, never note names/content."""
import argparse
import copy
from collections import Counter
import hashlib
import json
from pathlib import Path
import sys

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT))
from seraph_platform.trilium_html import compose,decode,rewrite
from seraph_platform.client import ClientError


def validate(notes):
    document = {'schema':'seraph.trilium/1','entity_id':'00000000-0000-4000-8000-000000000001',
                'entity':{'name':'Codec fixture','description':'','type_key':'fixture'},'assertions':{}}
    changed = copy.deepcopy(document)
    changed['entity']['description'] = 'Changed fixture'
    counts,failures = Counter(),Counter()
    for note in notes:
        content = note.get('content')
        if note.get('type') != 'text' or not isinstance(content,str):
            counts['excluded_nontext'] += 1
            continue
        try:
            rendered = compose(document,manual_html=content)
            decoded = decode(rendered)
            updated = rewrite(rendered,changed)
            if not decoded.manual_html.endswith(content) or not updated.endswith(content):
                raise ClientError('PRESERVATION_FAILED')
            counts['preserved_text'] += 1
        except ClientError as exc:
            failures[exc.code] += 1
    return {'scope':'offline_codec_only_no_binding_or_writes','counts':dict(counts),'failures':dict(failures)}


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--notes',type=Path,required=True)
    args = parser.parse_args(argv)
    try:
        if args.notes.stat().st_size > 134217728:
            raise ValueError('size')
        raw = args.notes.read_bytes()
        notes = json.loads(raw)['notes']
        if not isinstance(notes,list) or any(not isinstance(n,dict) for n in notes):
            raise ValueError('notes')
        result = validate(notes)
        result['source_sha256'] = hashlib.sha256(raw).hexdigest()
        result['source_unchanged'] = hashlib.sha256(args.notes.read_bytes()).hexdigest() == result['source_sha256']
    except Exception:
        print(json.dumps({'error':'OFFLINE_CODEC_VALIDATION_FAILED'}))
        return 1
    print(json.dumps(result,sort_keys=True))
    return 0 if not result['failures'] and result['source_unchanged'] else 1


if __name__ == '__main__':
    raise SystemExit(main())
