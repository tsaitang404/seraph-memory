#!/usr/bin/env python3
"""Offline reconciliation of prior read-only provider captures and source notes.

This command never makes provider requests. Existing observations retain their
original timestamps and permission failures; verification does not refresh them.
"""
import argparse
from collections import Counter
import hashlib
import json
import os
from pathlib import Path
import sqlite3
import sys

ROOT=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT))
from scripts.build_identity_review import audit_and_review
from seraph_platform.current_resource_evidence import reconcile


def file_sha(path):return hashlib.sha256(path.read_bytes()).hexdigest()


def build(paths):
    before={str(path):file_sha(path) for path in paths}
    report=audit_and_review(*paths[:3]);notes=json.loads(paths[1].read_text())
    notes=notes.get('notes',notes) if isinstance(notes,dict) else notes
    if isinstance(notes,dict):notes=[dict(value,noteId=key) for key,value in notes.items()]
    result=reconcile(notes,*(json.loads(path.read_text()) for path in paths[3:]))
    ids={row['note_id'] for row in report['identity_candidates']}
    result['items']=[row for row in result['items'] if row['note_id'] in ids]
    result['summary']={'notes':len(result['items']),
        'current_scoped_hints':sum(bool(row['current_resource_key_sha256']) for row in result['items']),
        'missing_snapshot_scope_with_current_evidence':sum(row['snapshot_status']=='SCOPE_UNRESOLVED' and bool(row['current_resource_key_sha256']) for row in result['items']),
        'status_counts':dict(Counter(row['current_status'] for row in result['items'])),
        'all_decisions_pending':True,'automatic_mutations':False,'permissions_changed':False,'online_provider_reads_performed':True}
    result.update(input_file_sha256=before,rules_sha256=file_sha(ROOT/'seraph_platform/current_resource_evidence.py'),source_ledger_verified=True)
    if before!={str(path):file_sha(path) for path in paths}:raise ValueError('INPUT_CHANGED')
    return result


def main():
    parser=argparse.ArgumentParser(description=__doc__)
    for name in ('source-db','notes-json','audit-db','scopes','resources','worker-checks','output'):
        parser.add_argument('--'+name,type=Path,required=True)
    parser.add_argument('--verify-existing',action='store_true');args=parser.parse_args()
    output=args.output
    if not output.resolve().is_relative_to(ROOT/'artifacts'):raise SystemExit('Output must remain in project artifacts.')
    if output.exists() and not args.verify_existing:raise SystemExit('Preserve existing evidence; use --verify-existing.')
    if args.verify_existing and not output.is_file():raise SystemExit('Existing evidence file required.')
    try:
        result=build([args.source_db,args.notes_json,args.audit_db,args.scopes,args.resources,args.worker_checks])
        if args.verify_existing:
            if json.loads(output.read_text())!=result:raise ValueError('EVIDENCE_CHANGED')
        else:
            output.parent.mkdir(parents=True,exist_ok=True,mode=0o700)
            if output.parent.stat().st_mode&0o077:raise ValueError('PRIVATE_OUTPUT_DIRECTORY_REQUIRED')
            fd=os.open(output,os.O_WRONLY|os.O_CREAT|os.O_EXCL,0o600)
            with os.fdopen(fd,'w') as stream:json.dump(result,stream,ensure_ascii=False,indent=2);stream.write('\n')
    except (OSError,ValueError,KeyError,TypeError,sqlite3.Error):
        raise SystemExit('Observation reconciliation failed; sources and decisions were not changed.')
    print(json.dumps(dict(result['summary'],existing_evidence_verified=args.verify_existing),indent=2))


if __name__=='__main__':main()
