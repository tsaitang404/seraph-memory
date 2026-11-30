#!/usr/bin/env python3
"""Prepare a private, read-only companion deployment proposal. Never calls a server."""
import argparse
import hashlib
import json
import os
from pathlib import Path
import re
import subprocess
import sys
import tempfile

ROOT=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT))
from seraph_platform.identity_review import readonly
from seraph_platform.importer import checksum

PACKAGE_SHA='3b1262b9e06b0479c150aa0735c4dee7816e0b284266f4cf20b71fc9c3808a08'
MANIFEST_SHA='c39ff7c815c9dd83ae235020e4c20710f8087eae932a26ba6a2e5f028811dc03'
NOTE_ID=re.compile(r'[A-Za-z0-9]{1,64}')
PROPOSED_NOTE_ID='seraphMemorySync'


def select_notes(database,context):
    db=readonly(database)
    try:
        batch=db.execute('SELECT * FROM import_batches WHERE id=?',(context['batch_id'],)).fetchone()
        if (not batch or batch['state']!='committed' or batch['scope_id']!=context['scope_id']
                or batch['principal_id']!=context['principal_id']):raise ValueError('Use the exact active reviewed import context.')
        if db.execute("""SELECT 1 FROM import_items i LEFT JOIN migration_review_holds h
                ON h.batch_id=i.batch_id AND h.ledger_ordinal=i.ordinal AND h.record_digest=i.record_digest
                WHERE i.batch_id=? AND i.status='review' AND h.review_id IS NULL LIMIT 1""",(batch['id'],)).fetchone():
            raise ValueError('Unresolved import records lack persistent review holds.')
        candidates={}
        for row in db.execute("SELECT note_id,entity_id FROM trilium_bindings WHERE batch_id=? AND target_kind='entity'",(batch['id'],)):
            candidates.setdefault(row['note_id'],set()).add(row['entity_id'])
        held={r[0] for r in db.execute("SELECT legacy_id FROM migration_review_holds WHERE batch_id=? AND ledger_kind='note'",(batch['id'],))}
        selected=[];excluded={}
        for note_id,targets in sorted(candidates.items()):
            reason=None
            row=db.execute("SELECT * FROM import_items WHERE batch_id=? AND kind='note' AND legacy_id=? AND status='imported'",(batch['id'],note_id)).fetchone()
            if note_id in held:reason='review_history_requires_explicit_recheck'
            elif len(targets)!=1:reason='ambiguous_entity_binding'
            elif not NOTE_ID.fullmatch(note_id) or note_id=='root':reason='unsupported_note_id'
            elif not row:reason='no_imported_note_evidence'
            else:
                note=json.loads(row['record_json'])
                if checksum(note)!=row['record_digest']:raise ValueError('Note ledger evidence changed.')
                if (note.get('type')!='text' or note.get('mime')!='text/html' or note.get('isProtected') is not False
                        or not isinstance(note.get('content'),str) or note.get('captureContent')):reason='content_not_verified_html'
            if reason:excluded[reason]=excluded.get(reason,0)+1
            else:selected.append(dict(note_id=note_id,entity_id=next(iter(targets)),record_sha256=row['record_digest']))
        if not selected:raise ValueError('No reviewed entity-note bindings are eligible; do not create a broad route.')
        return dict(instance_id=batch['instance_id'],batch_id=batch['id'],scope_id=batch['scope_id'],
            notes=selected,excluded=excluded,held_note_count=len(held),selection_policy='existing_entity_binding_and_no_review_hold_history')
    finally:db.close()


def validate_inventory(value):
    if (value.get('schema')!='seraph.trilium-companion-inventory/1'
            or value.get('code_note_listing_complete') is not True
            or any(value.get(k)!=0 for k in ('protocol_matches','handler_factory_matches','custom_request_handler_matches','parent_related_hook_count'))
            or value.get('parent_metadata_checked') is not True or value.get('backend_scripting_enabled') is not True
            or value.get('proposed_note_id')!=PROPOSED_NOTE_ID or value.get('proposed_note_id_matches')!=0
            or not isinstance(value.get('parent_note_id'),str) or not NOTE_ID.fullmatch(value['parent_note_id'])):
        raise ValueError('Reuse existing objects or resolve incomplete/conflicting inventory before proposing creation.')


def main():
    parser=argparse.ArgumentParser(description=__doc__)
    for name in ('database','context','inventory','package','output-dir'):parser.add_argument('--'+name,type=Path,required=True)
    args=parser.parse_args();output=args.output_dir.absolute()
    if not output.resolve().is_relative_to(ROOT/'artifacts') or output.exists():raise SystemExit('Use a new private proposal directory in project artifacts.')
    inventory=json.loads(args.inventory.read_bytes());validate_inventory(inventory)
    context=json.loads(args.context.read_bytes())
    original=hashlib.sha256(args.database.read_bytes()).hexdigest()
    selection=select_notes(args.database,context)
    if args.package.name!='seraph-memory-0.3.0-10-any.pkg.tar.zst' or hashlib.sha256(args.package.read_bytes()).hexdigest()!=PACKAGE_SHA:
        raise SystemExit('Use the exact reviewed package.')
    manifest_raw=subprocess.check_output(['bsdtar','-xOf',str(args.package),'usr/share/doc/seraph-memory/RELEASE-MANIFEST.json'])
    if hashlib.sha256(manifest_raw).hexdigest()!=MANIFEST_SHA:raise SystemExit('Package manifest changed.')
    manifest=json.loads(manifest_raw)
    with tempfile.TemporaryDirectory(dir=ROOT/'artifacts/target-validation') as directory:
        directory=Path(directory)
        for name in ('script-module.mjs','etapi-auth.mjs','conditional-note.mjs','parsed-handler.mjs'):
            raw=subprocess.check_output(['bsdtar','-xOf',str(args.package),'usr/share/seraph-memory/integrations/trilium/'+name])
            if hashlib.sha256(raw).hexdigest()!=manifest['files']['integrations/trilium/'+name]:raise SystemExit('Companion asset changed.')
            (directory/name).write_bytes(raw)
        program="""import {readFileSync} from 'node:fs';import {pathToFileURL} from 'node:url';
const {buildScriptModule}=await import(pathToFileURL(process.argv[1]));
const ids=JSON.parse(readFileSync(0,'utf8'));
const code=await buildScriptModule({allowedNoteIds:ids,runtimeVerified:false,requestHandler:true});
new Function('api','exports',code);process.stdout.write(code);"""
        result=subprocess.run(['node','--input-type=module','-e',program,str(directory/'script-module.mjs')],
            input=json.dumps([n['note_id'] for n in selection['notes']]),capture_output=True,text=True,timeout=20)
        if result.returncode:raise SystemExit('Companion generation failed; no private stderr relayed.')
    final_read=readonly(args.database);final_read.close()
    if hashlib.sha256(args.database.read_bytes()).hexdigest()!=original:raise SystemExit('Reviewed database changed during preparation.')
    output.mkdir(mode=0o700)
    code=result.stdout.encode()
    review=dict(schema='seraph.trilium-companion-plan/1',execution_authorized=False,
        existing_object_inventory_sha256=hashlib.sha256(args.inventory.read_bytes()).hexdigest(),
        source_database_sha256=original,package_sha256=PACKAGE_SHA,code_sha256=hashlib.sha256(code).hexdigest(),
        proposed_note=dict(noteId=PROPOSED_NOTE_ID,title='Seraph 知识同步',parent_note_id=inventory['parent_note_id'],type='code',mime='application/javascript;env=backend',
            labels={'memoryIgnore':'','disabled:customRequestHandler':'^seraph-memory$'}),
        endpoint_path='/custom/seraph-memory',new_objects={'code_notes':1,'tokens':0,'services':0,'connections':0},
        authentication='reuse existing ETAPI token hashes; no token contents in generated code',
        writes_enabled=False,auto_start=False,allowed_note_count=len(selection['notes']),held_note_count=selection['held_note_count'],
        user_activation_required=True,activation_attribute='customRequestHandler',activation_value='^seraph-memory$',
        required_before_activation=['Recheck existing objects and parent hooks; reuse any matching object',
            'Approve this new code-note object and the existing ingress body-limit change',
            'Limit this exact ingress path before Trilium parses bodies; do not widen unrelated routes',
            'Keep legacy forwarding hook and Hermes unchanged during read-only validation'],
        verification=['Existing authentication; capabilities write_enabled=false',
            'Observe a selected existing note; compare metadata-only digest and blob revision',
            'Wrong credential and non-allowlisted note rejected; no business-note writes'],
        rollback='Remove only the explicitly approved new code note and revert its ingress diff; do not modify legacy script or notes',
        remote_calls_performed=False)
    for name,data in [('companion.backend.js',code),('eligible-notes.json',json.dumps(selection,ensure_ascii=False,indent=2).encode()),
                      ('deployment-review.json',json.dumps(review,ensure_ascii=False,indent=2).encode())]:
        fd=os.open(output/name,os.O_WRONLY|os.O_CREAT|os.O_EXCL,0o600)
        with os.fdopen(fd,'wb') as out:out.write(data)
    print(json.dumps(dict(execution_authorized=False,allowed_note_count=len(selection['notes']),held_note_count=selection['held_note_count'],
        writes_enabled=False,code_sha256=review['code_sha256'],remote_calls_performed=False)))


if __name__=='__main__':main()
