#!/usr/bin/env python3
"""Read-only scoped inventory hints, reconciled against the full import ledger.

Only a new private JSON report may be written under this project's artifacts.
--verify-existing recomputes the same evidence without replacing the file.
No provider requests, creation, approval or database mutations are performed.
"""
import argparse
import collections
import hashlib
import json
import os
from pathlib import Path
import sys

ROOT=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT))
from scripts.build_identity_review import audit_and_review
from seraph_platform.identity_review import readonly
from seraph_platform.resource_evidence import scoped_evidence,RULE_VERSION


def file_sha(path):return hashlib.sha256(path.read_bytes()).hexdigest()


def build(source,notes_path,target):
    paths=[source,notes_path,target];before={str(path):file_sha(path) for path in paths}
    report=audit_and_review(source,notes_path,target)
    notes=json.loads(notes_path.read_text());notes=notes.get('notes',notes) if isinstance(notes,dict) else notes
    if isinstance(notes,dict):notes=[dict(value,noteId=key) for key,value in notes.items()]
    evidence=scoped_evidence(notes);by_note={item['note_id']:item for item in evidence};groups=collections.defaultdict(list)
    for item in evidence:
        if item['resource_key_sha256']:groups[item['resource_key_sha256']].append(item['note_id'])
    db=readonly(target)
    try:
        batch=db.execute('SELECT id FROM import_batches').fetchone()[0]
        identities=collections.defaultdict(set)
        for row in db.execute("SELECT b.note_id,r.legacy_id FROM trilium_bindings b JOIN legacy_refs r ON r.entity_id=b.entity_id AND r.scope_id=b.scope_id AND r.batch_id=b.batch_id WHERE b.batch_id=? AND b.target_kind='entity' AND r.kind='entity'",(batch,)):
            identities[row['note_id']].add(row['legacy_id'])
    finally:db.close()
    items=[]
    for row in report['identity_candidates']:
        item=dict(by_note[row['note_id']]);key=item['resource_key_sha256'];peers=groups.get(key,[]) if key else []
        item['matching_note_ids']=[peer for peer in peers if peer!=row['note_id']]
        item['matching_existing_legacy_entity_ids']=sorted({legacy for peer in peers for legacy in identities[peer]})
        item['decision']='pending';items.append(item)
    summary={'notes':len(items),'scoped_inventory_hints':sum(bool(item['resource_key_sha256']) for item in items),
        'status_counts':dict(collections.Counter(item['status'] for item in items)),
        'with_matching_other_notes':sum(bool(item['matching_note_ids']) for item in items),
        'with_matching_existing_entities':sum(bool(item['matching_existing_legacy_entity_ids']) for item in items),
        'all_decisions_pending':True,'automatic_mutations':False,'online_provider_calls':False}
    if before!={str(path):file_sha(path) for path in paths}:raise ValueError('INPUT_CHANGED')
    return {'schema':RULE_VERSION,'input_file_sha256':before,'source_ledger_and_target_baseline_verified':True,
        'rules_sha256':file_sha(ROOT/'seraph_platform/resource_evidence.py'),
        'scope':'declared snapshot inventory only; not current provider verification or binding approval','summary':summary,'items':items}


def main():
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--source-db',type=Path,required=True);parser.add_argument('--notes-json',type=Path,required=True)
    parser.add_argument('--audit-db',type=Path,required=True);parser.add_argument('--output',type=Path,required=True)
    parser.add_argument('--verify-existing',action='store_true')
    args=parser.parse_args();output=args.output
    if not output.resolve().is_relative_to(ROOT/'artifacts'):raise SystemExit('Output must remain in project artifacts.')
    if output.exists() and not args.verify_existing:raise SystemExit('Preserve existing evidence; use --verify-existing to recompute without replacement.')
    if args.verify_existing and not output.is_file():raise SystemExit('Existing evidence file required.')
    try:
        result=build(args.source_db,args.notes_json,args.audit_db)
        if args.verify_existing:
            if json.loads(output.read_text())!=result:raise ValueError('EVIDENCE_CHANGED')
        else:
            output.parent.mkdir(parents=True,exist_ok=True,mode=0o700)
            if output.parent.stat().st_mode&0o077:raise ValueError('PRIVATE_OUTPUT_DIRECTORY_REQUIRED')
            fd=os.open(output,os.O_WRONLY|os.O_CREAT|os.O_EXCL,0o600)
            with os.fdopen(fd,'w') as stream:json.dump(result,stream,ensure_ascii=False,indent=2);stream.write('\n')
    except (ValueError,KeyError,TypeError,OSError):
        raise SystemExit('Scoped evidence validation failed; no decisions or source data were changed.')
    print(json.dumps(dict(result['summary'],existing_evidence_verified=args.verify_existing),ensure_ascii=False,indent=2))


if __name__=='__main__':main()
