#!/usr/bin/env python3
"""Generate PRIVATE identity/invalid-reference review lists from local snapshots.

Reads SQLite with immutable=1 after refusing pending WAL. No PlatformStore,
provider, SSH, HTTP, migration, binding or repair commands are executed.
"""
from collections import Counter, defaultdict
import argparse
import base64
import hashlib
import json
import os
from pathlib import Path
import sys
import tempfile

ROOT=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT))
from seraph_platform.identity_review import RULE_VERSION, dump, sha, readonly, review_data, csv_text, render_html, add_prior_context


def file_sha(path):return hashlib.sha256(Path(path).read_bytes()).hexdigest()


def source_rows(conn,notes):
    records=[];entities=[];facts=[];relations=[]
    present={r[0] for r in conn.execute("SELECT name FROM sqlite_master WHERE type='table'")}
    for table,kind,key in [('entities','entity','entity_id'),('facts','fact','fact_id'),
        ('entity_relations','relation','relation_id'),('fact_entities','fact_entity',None),('note_map','note_map',None)]:
        if table not in present:
            if table in ('entities','facts'):raise ValueError('Required source tables missing')
            continue
        for r in conn.execute('SELECT * FROM '+table):
            row={k:({'encoding':'base64','bytes':base64.b64encode(v).decode()} if isinstance(v,bytes) else v) for k,v in dict(r).items()}
            if key:identity=str(row[key])
            elif kind=='fact_entity':identity=dump([str(row['fact_id']),str(row['entity_id'])])
            else:identity=dump([str(row['note_id']),str(row['fact_id'])])
            records.append((kind,identity,sha(row)))
            if kind=='entity':entities.append(row)
            if kind=='fact':facts.append(row)
            if kind=='relation':relations.append(row)
    for note in notes:records.append(('note',note['noteId'],sha(note)))
    return records,entities,facts,relations


def audit_and_review(source,notes_path,target,batch_id=None):
    notes=json.loads(Path(notes_path).read_text())
    if isinstance(notes,dict):notes=notes['notes']
    if isinstance(notes,dict):notes=[{**n,'noteId':i} for i,n in notes.items()]
    if len({n['noteId'] for n in notes})!=len(notes):raise ValueError('This review input requires canonical unique note IDs')
    source_conn=readonly(source);target_conn=readonly(target)
    try:
        batches=target_conn.execute('SELECT * FROM import_batches'+(' WHERE id=?' if batch_id else ''),(batch_id,) if batch_id else ()).fetchall()
        if len(batches)!=1:raise ValueError('Choose exactly one explicit import batch')
        batch=dict(batches[0]);scope=batch['scope_id']
        ledger=[dict(r) for r in target_conn.execute('SELECT * FROM import_items WHERE batch_id=? ORDER BY ordinal',(batch['id'],))]
        records,entities,facts,relations=source_rows(source_conn,notes)
        actual=Counter((r['kind'],r['legacy_id'],sha(json.loads(r['record_json']))) for r in ledger)
        if actual!=Counter(records) or any(r['record_digest']!=sha(json.loads(r['record_json'])) for r in ledger):
            raise ValueError('Source-to-ledger record reconciliation failed')
        manifest_records=[(r['kind'],r['legacy_id'],json.loads(r['record_json'])) for r in ledger]
        if sha({'metadata':json.loads(batch['metadata_json']),'records':sorted(manifest_records,key=dump)})!=batch['input_digest']:
            raise ValueError('Batch input digest mismatch')
        state={}
        for table in ('sources','source_revisions','entities','entity_keys','entity_revisions','assertions',
            'assertion_keys','assertion_revisions','assertion_evidence','acceptances','acceptance_history',
            'outbox','legacy_refs','trilium_notes','trilium_bindings','legacy_fact_entity_links'):
            query='SELECT * FROM '+table+' WHERE scope_id=?'
            if table=='outbox':query+=" AND event_type!='scope.maintenance_changed'"
            state[table]=sorted((dict(r) for r in target_conn.execute(query,(scope,))),key=dump)
        if sha(state)!=batch['data_digest']:raise ValueError('Target domain/mappings changed after import; re-audit first')
        bound=defaultdict(set);bound_notes=set();platform_to_old={};target_entities={}
        for ref in target_conn.execute("SELECT * FROM legacy_refs WHERE batch_id=? AND kind='entity'",(batch['id'],)):
            platform_to_old[ref['entity_id']]=ref['legacy_id'];target_entities[ref['legacy_id']]=ref['entity_id']
        for binding in target_conn.execute('SELECT * FROM trilium_bindings WHERE batch_id=?',(batch['id'],)):
            bound_notes.add(binding['note_id'])
            if binding['target_kind']=='entity':bound[binding['note_id']].add(platform_to_old[binding['entity_id']])
        source_refs={r['note_id']:r['source_id'] for r in target_conn.execute('SELECT * FROM trilium_notes WHERE batch_id=?',(batch['id'],))}
        report=review_data(entities,facts,relations,notes,ledger,bound,target_entities,source_refs,bound_notes)
        report['audit']={'batch_id':batch['id'],'batch_state':batch['state'],'instance':batch['instance_id'],
            'source_record_count':len(records),'source_ledger_reconciled':True,'target_baseline_verified':True,
            'input_digest_verified':True,'rule_version':report['schema'],'all_decisions_pending':True}
        return report
    finally:source_conn.close();target_conn.close()


def write_reports(output,files,manifest,replace=False):
    output=Path(output).absolute();output.mkdir(parents=True,exist_ok=True,mode=0o700)
    if output.is_symlink():raise ValueError('Output directory cannot be a symlink')
    os.chmod(output,0o700)
    receipt=output/'manifest.json'
    if receipt.exists():
        old=json.loads(receipt.read_text())
        if not replace:raise ValueError('Review exists; reuse it, or explicitly regenerate unchanged generated files with --replace')
        for name,expected in old['output_sha256'].items():
            if name not in files or file_sha(output/name)!=expected:raise ValueError('Generated output was edited; preserve reviewer changes before regenerating')
    elif any(output.iterdir()):raise ValueError('Output directory contains files without a generated manifest')
    for name,content in files.items():
        fd,tmp=tempfile.mkstemp(dir=output,prefix='.review-',suffix='.tmp')
        try:
            with os.fdopen(fd,'w',encoding='utf-8') as out:out.write(content)
            os.replace(tmp,output/name)
        finally:Path(tmp).unlink(missing_ok=True)
    manifest['output_sha256']={name:file_sha(output/name) for name in files}
    fd,tmp=tempfile.mkstemp(dir=output,prefix='.review-',suffix='.tmp')
    try:
        with os.fdopen(fd,'w') as out:json.dump(manifest,out,ensure_ascii=False,indent=2)
        os.replace(tmp,receipt)
    finally:Path(tmp).unlink(missing_ok=True)


def main():
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--source-db',type=Path,required=True);parser.add_argument('--notes-json',type=Path,required=True)
    parser.add_argument('--audit-db',type=Path,required=True);parser.add_argument('--output-dir',type=Path,required=True)
    parser.add_argument('--prior-prototype-snapshot',type=Path)
    parser.add_argument('--batch');parser.add_argument('--replace',action='store_true')
    parser.add_argument('--expect-notes',type=int);parser.add_argument('--expect-invalid',type=int)
    args=parser.parse_args()
    sources=[args.source_db,args.notes_json,args.audit_db]+([args.prior_prototype_snapshot] if args.prior_prototype_snapshot else [])
    inputs={str(p.absolute()):file_sha(p) for p in sources}
    report=audit_and_review(args.source_db,args.notes_json,args.audit_db,args.batch)
    if args.prior_prototype_snapshot:add_prior_context(report,json.loads(args.prior_prototype_snapshot.read_text()))
    if args.expect_notes is not None and len(report['identity_candidates'])!=args.expect_notes:raise ValueError('Unexpected note-review coverage')
    if args.expect_invalid is not None and len(report['invalid_references'])!=args.expect_invalid:raise ValueError('Unexpected invalid-reference coverage')
    assert all(r['decision']=='pending' for r in report['identity_candidates']+report['invalid_references']+report.get('note_exceptions',[]))
    assert all(file_sha(p)==h for p,h in inputs.items()),'A read-only input changed'
    counts={'notes':len(report['identity_candidates']),'invalid_references':len(report['invalid_references']),
            'note_exceptions':len(report.get('note_exceptions',[])),
            'candidate_statuses':dict(Counter(r['status'] for r in report['identity_candidates'])),
            'invalid_categories':dict(Counter(r['kind']+':'+r['reason'] for r in report['invalid_references'])),
            'unique_missing_entity_ids':sum(r['reason']=='MISSING_ENTITY' for r in report['invalid_reference_groups']),
            'unique_missing_fact_ids':sum(r['reason']=='MISSING_FACT' for r in report['invalid_reference_groups']),
            'absence_confirmed':sum(r['absence_confirmed_in_snapshot'] for r in report['invalid_references']),
            'prior_export_absence_observations':sum(r.get('prior_export_context',{}).get('absence_observed',False) for r in report['invalid_references']),
            'prior_missing_fact_note_flags':sum(r.get('prior_export_context',{}).get('note_already_flagged_missing_fact',False) for r in report['invalid_references']),
            'inputs_unchanged':True,'all_decisions_pending':True,'automatic_mutations':False,'online_calls':False}
    report['summary']=counts
    files={'identity-review.json':json.dumps(report,ensure_ascii=False,indent=2)+'\n',
        'note-identity-candidates.csv':csv_text(report['identity_candidates'],['review_id','note_id','title','note_type','status','candidate_count_total','candidates_truncated','candidates','decision','action','recommendation']),
        'invalid-references.csv':csv_text(report['invalid_references'],['review_id','kind','legacy_id','title','missing_legacy_id','reason','absence_confirmed_in_snapshot','representation_mismatch','relation','entity_candidates','fact_candidates','ledger_ordinal','record_sha256','prior_export_context','same_missing_id_references','decision','action','recommendation']),
        'review.html':render_html(report)}
    if report.get('note_exceptions'):
        files['note-exceptions.csv']=csv_text(report['note_exceptions'],['review_id','note_id','title','reason','ledger_ordinal','record_sha256','decision','recommendation'])
    manifest={'schema':report['schema'],'input_file_sha256':inputs,'summary':counts,'generator_sha256':file_sha(__file__),
              'rules_sha256':file_sha(ROOT/'seraph_platform/identity_review.py')}
    write_reports(args.output_dir,files,manifest,args.replace)
    print(json.dumps(counts,ensure_ascii=False,indent=2))


if __name__=='__main__':main()
