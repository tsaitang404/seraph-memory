#!/usr/bin/env python3
"""Run a packaged offline CLI against an explicitly captured PRIVATE snapshot.

No network or system installation. Reports contain counts/codes, not source
content. Raw data, identities and per-step reports stay in the private work dir.
"""
import argparse
import hashlib
import json
import os
from pathlib import Path
import sqlite3
import subprocess
import time
import zipfile


def private_write(path,data):
    fd=os.open(path,os.O_WRONLY|os.O_CREAT|os.O_EXCL,0o600)
    with os.fdopen(fd,'wb') as out:out.write(data)


def main():
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--package',type=Path,required=True)
    parser.add_argument('--capture-dir',type=Path,required=True)
    parser.add_argument('--work-dir',type=Path,required=True)
    parser.add_argument('--fact-note-root',action='append',default=[])
    parser.add_argument('--entity-note-root',action='append',default=[])
    parser.add_argument('--plan-only',action='store_true')
    args=parser.parse_args();capture=args.capture_dir.absolute();work=args.work_dir.absolute()
    work.mkdir(parents=True,exist_ok=True,mode=0o700);os.chmod(work,0o700)
    with zipfile.ZipFile(capture/'snapshot.zip') as archive:
        manifest=json.loads(archive.read('manifest.json'))
    source=capture/'source.db';notes=capture/'notes.json'
    assert hashlib.sha256(source.read_bytes()).hexdigest()==manifest['standalone_database_sha256']
    assert hashlib.sha256(notes.read_bytes()).hexdigest()==manifest['notes_sha256']
    trial_inputs={'package_sha256':hashlib.sha256(args.package.read_bytes()).hexdigest(),'source_sha256':manifest['standalone_database_sha256'],'notes_sha256':manifest['notes_sha256'],'fact_roots':args.fact_note_root,'entity_roots':args.entity_note_root}
    receipt=work/'trial-inputs.json'
    if receipt.exists():assert json.loads(receipt.read_text())==trial_inputs,'Validation input changed; existing receipt must not be reused'
    else:private_write(receipt,(json.dumps(trial_inputs,indent=2)+'\n').encode())
    names=subprocess.check_output(['bsdtar','-tf',str(args.package.absolute())],text=True).splitlines()
    assert all(not p.startswith('/') and '..' not in Path(p).parts for p in names),'Unsafe package path'
    root=work/'package';root.mkdir(exist_ok=True)
    subprocess.run(['bsdtar','-xf',str(args.package.absolute()),'-C',str(root)],check=True)
    site=next(root.glob('usr/lib/python*/site-packages'));cli=root/'usr/bin/seraph-memory-migrate'
    env={**os.environ,'PYTHONPATH':str(site),'PYTHONNOUSERSITE':'1','PYTHONDONTWRITEBYTECODE':'1'}
    steps={}
    def run(step,*cmd):
        saved=work/(step+'.json')
        if saved.exists():
            steps[step]=json.loads(saved.read_text());return steps[step]
        started=time.monotonic()
        result=subprocess.run([str(cli),*cmd],cwd=work,env=env,capture_output=True,text=True,timeout=600)
        if result.returncode:
            code='UNEXPECTED_LOCAL_FAILURE'
            try:code=json.loads(result.stderr).get('code',code)
            except ValueError:pass
            print(json.dumps({'step':step,'returncode':result.returncode,'code':code}))
            raise SystemExit(2)
        data=json.loads(result.stdout);private_write(saved,(json.dumps(data,ensure_ascii=False,indent=2)+'\n').encode())
        steps[step]=data
        print(json.dumps({'step':step,'seconds':round(time.monotonic()-started,2),'counts':data.get('counts'),
            'review_reasons':data.get('review_reasons'),'accounted':data.get('accounted')},ensure_ascii=False),flush=True)
        return data
    inputs=['--legacy-db',str(source),'--notes-json',str(notes),'--instance','soul-seraph']
    for root_id in args.fact_note_root:inputs+=['--fact-note-root',root_id]
    for root_id in args.entity_note_root:inputs+=['--entity-note-root',root_id]
    plan=run('plan','plan',*inputs,'--scratch-dir',str(work))
    assert plan['accounted'] and plan['source_records_verified'] and plan['foreign_key_violations']==0 and plan['rollback_verified']
    if args.plan_only:return
    target=work/'target.db'
    ids=run('identity','init','--database',str(target),'--workspace','Local real-data validation','--owner','Local assessor','--scope','Isolated source import')
    common=['--database',str(target),'--principal',ids['principal_id']]
    imported=run('import','import',*common,'--scope',ids['scope_id'],*inputs)
    repeated=run('repeat-import','import',*common,'--scope',ids['scope_id'],*inputs)
    assert imported==repeated
    checked=run('reconcile','reconcile',*common,'--batch',imported['batch_id'])
    assert checked['accounted'] and checked['source_records_verified'] and checked['unchanged'] and checked['foreign_key_violations']==0
    db=sqlite3.connect(target)
    native_counts={t:db.execute('SELECT COUNT(*) FROM '+t).fetchone()[0] for t in ['sources','entities','assertions','legacy_refs','trilium_notes','trilium_bindings','import_items','acceptances']}
    assert native_counts['acceptances']==0
    db.close()
    rolled=run('rollback','rollback',*common,'--batch',imported['batch_id'])
    repeated_roll=run('repeat-rollback','rollback',*common,'--batch',imported['batch_id'])
    assert rolled==repeated_roll and rolled['state']=='rolled_back'
    assert hashlib.sha256(source.read_bytes()).hexdigest()==manifest['standalone_database_sha256']
    db=sqlite3.connect(target)
    after_counts={t:db.execute('SELECT COUNT(*) FROM '+t).fetchone()[0] for t in native_counts}
    assert after_counts==native_counts,'Rollback altered immutable history or mappings'
    assert db.execute('PRAGMA integrity_check').fetchone()[0]=='ok'
    db.close()
    fresh=subprocess.run([str(cli),'reconcile',*common,'--batch',imported['batch_id']],cwd=work,env=env,capture_output=True,text=True,timeout=600)
    assert fresh.returncode==0,'Final audit failed'
    final=json.loads(fresh.stdout)
    assert final['state']=='rolled_back' and final['accounted'] and final['source_records_verified'] and final['unchanged'],'Final audit disagrees with saved receipts'
    summary={'package':args.package.name,'package_sha256':hashlib.sha256(args.package.read_bytes()).hexdigest(),
        'source_counts':manifest['database_counts'],'captured_notes':manifest['notes_count'],
        'notes_double_read_unchanged':manifest['notes_double_read_unchanged'],'cross_system_atomic':False,
        'counts':checked['counts'],'by_kind':checked['by_kind'],'review_reasons':checked['review_reasons'],
        'notes_without_export':checked['notes_without_export'],'unbound_notes':checked['unbound_notes'],
        'native_counts':native_counts,'all_input_records_accounted':True,'source_rows_verified':True,
        'target_unchanged_on_repeat':True,'foreign_key_violations':0,'readonly_source_verified':True,
        'rollback_verified':True,'rollback_preserved_history':True,'system_installation_performed':False,
        'online_services_changed':False,'ready_for_cutover':False}
    summary_path=work/'summary.json'
    if summary_path.exists():assert json.loads(summary_path.read_text())==summary,'Saved summary differs from fresh audit'
    else:private_write(summary_path,(json.dumps(summary,ensure_ascii=False,indent=2)+'\n').encode())
    print(json.dumps(summary,ensure_ascii=False,indent=2))


if __name__=='__main__':main()
