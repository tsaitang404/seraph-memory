#!/usr/bin/env python3
"""Upgrade a COPY of an explicitly held real snapshot using extracted package code.

No review is approved, no original database is opened by PlatformStore, and no
credentials, source payloads or identifiers are printed or written to reports.
"""
import argparse
from contextlib import closing
import base64
import hashlib
import json
import os
from pathlib import Path
import re
import shutil
import sqlite3
import subprocess
import sys
import tempfile

ROOT=Path(__file__).resolve().parents[1]
OUT=ROOT/'artifacts/packaging'
RUNNER='''import json,sys
from pathlib import Path
site=Path(sys.argv[1]).resolve();sys.path.insert(0,str(site))
from seraph_platform import PlatformStore,Session
from seraph_platform.migration_quarantine import MigrationQuarantine
from seraph_platform.migration_decisions import entries
from seraph_platform.trust import EvidenceTrust
from seraph_platform.legacy_access import LegacyAccess
from seraph_platform.legacy_fact_tools import LegacyFactTools
ctx=json.loads(Path(sys.argv[3]).read_bytes());report=json.loads(Path(sys.argv[4]).read_bytes())
s=PlatformStore(sys.argv[2]);owner=Session(ctx['principal_id']);scope=ctx['scope_id']
try:
 q=MigrationQuarantine(s);changes=s.db.total_changes
 pages=[];after=None
 while True:
  page=q.list(owner,scope,instance_id=report['audit']['instance'],limit=100,after=after)
  pages.extend(page['items']);after=page['next_after']
  if after is None:break
 assert len(pages)==len(entries(report)) and {r['review_id'] for r in pages}==set(entries(report))
 assert all(r['resolution'] is None for r in pages)
 runtime=0
 for row in pages:
  if row['source_id'] is None:continue
  assert EvidenceTrust(s).lineage(scope,row['source_id'],1)['invalid_ancestor']
  binding=LegacyAccess(s).note_targets(owner,scope,instance_id=report['audit']['instance'],note_id=row['legacy_id'])
  assert binding['disposition']=='quarantined' and not binding['entity_ids'] and not binding['assertion_ids']
  runtime+=1
 selected=next(row for row in pages if row['review_id'].startswith('note:'))
 item=q.get(owner,scope,instance_id=report['audit']['instance'],review_id=selected['review_id'])
 assert item['document']['decisions'][0]['action']=='pending' and not item['template_approved']
 compact_bytes=len(json.dumps(item).encode());assert compact_bytes<262144
 policies=s.db.execute('SELECT DISTINCT reviewer,reason,evidence_ref,operation_id FROM migration_review_holds WHERE batch_id=?',(ctx['batch_id'],)).fetchall()
 assert len(policies)==1
 replay=q.apply(owner,ctx['batch_id'],report,**dict(policies[0]))
 assert replay['held']==len(pages) and changes==s.db.total_changes
 recalled=LegacyFactTools(s).read(owner,scope,instance_id=report['audit']['instance'],action='list',limit=1)
 assert s.db.execute('SELECT COUNT(*) FROM migration_review_resolutions').fetchone()[0]==0
 assert not s.db.execute('PRAGMA foreign_key_check').fetchall()
 assert s.db.execute('PRAGMA integrity_check').fetchone()[0]=='ok'
 origins=all(Path(module.__file__).resolve().is_relative_to(site) for name,module in sys.modules.items() if name=='seraph_platform' or name.startswith('seraph_platform.'))
 assert origins
 print(json.dumps({'schema_version':s.SCHEMA_VERSION,'held_records':len(pages),'runtime_sources_blocked':runtime,
  'real_resolutions_executed':0,'pending_template_verified':True,'compact_review_bytes':compact_bytes,
  'policy_replay_without_writes':True,'eligible_legacy_facts':recalled['total'],
  'package_module_origins_verified':origins,'integrity_and_foreign_keys_verified':True}))
finally:s.close()
'''


def sha(path):return hashlib.sha256(path.read_bytes()).hexdigest()


def inventory(path):
    with closing(sqlite3.connect(path.as_uri()+'?mode=ro&immutable=1',uri=True)) as db:
        db.row_factory=sqlite3.Row
        tables={}
        for (name,) in db.execute("SELECT name FROM sqlite_master WHERE type='table' AND name!='platform_meta'"):
            assert re.fullmatch('[A-Za-z_][A-Za-z_0-9]*',name)
            rows=[]
            for row in db.execute('SELECT * FROM "'+name+'"'):
                value=json.dumps(dict(row),sort_keys=True,separators=(',',':'),
                    default=lambda value:{'base64':base64.b64encode(value).decode()})
                rows.append(hashlib.sha256(value.encode()).hexdigest())
            tables[name]={'rows':len(rows),'digest':hashlib.sha256(json.dumps(sorted(rows)).encode()).hexdigest()}
        return tables,dict(db.execute('SELECT key,value FROM platform_meta'))


def main():
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('package',type=Path)
    parser.add_argument('--database',type=Path,required=True)
    parser.add_argument('--context',type=Path,required=True)
    parser.add_argument('--review-report',type=Path,required=True)
    parser.add_argument('--allow-same-schema',action='store_true',help='Explicitly verify same-format package compatibility; never claims a schema migration')
    args=parser.parse_args()
    package,source,context,review=[path.absolute() for path in (args.package,args.database,args.context,args.review_report)]
    assert not source.is_symlink() and all(path.is_file() for path in (package,source,context,review))
    assert not any(Path(str(source)+suffix).exists() for suffix in ('-wal','-shm','-journal')),'Use a quiescent explicit input'
    output=OUT/(package.name.removesuffix('-any.pkg.tar.zst')+'.quarantine-upgrade.verification.json')
    if output.exists():raise SystemExit('Preserve existing quarantine upgrade evidence; do not overwrite it.')
    inputs=[sha(path) for path in (package,source,context,review)]
    before,meta=inventory(source)
    subprocess.run([sys.executable,str(ROOT/'scripts/verify_arch_package.py'),str(package)],
        cwd=ROOT,check=True,capture_output=True,text=True)
    scratch=OUT/'quarantine-upgrade';scratch.mkdir(exist_ok=True)
    with tempfile.TemporaryDirectory(dir=scratch) as temp:
        work=Path(temp).resolve();work.chmod(0o700);extracted=work/'root';extracted.mkdir()
        subprocess.run(['bsdtar','-xf',str(package),'-C',str(extracted)],check=True)
        site=next(extracted.glob('usr/lib/python*/site-packages'));copy=work/'platform.db'
        shutil.copyfile(source,copy);copy.chmod(0o600)
        run=subprocess.run([sys.executable,'-I','-c',RUNNER,str(site),str(copy),str(context),str(review)],
            cwd=work,env=dict(os.environ,PYTHONNOUSERSITE='1',PYTHONDONTWRITEBYTECODE='1',TMPDIR=str(work)),
            capture_output=True,text=True,timeout=120)
        if run.returncode:raise RuntimeError('Packaged quarantine upgrade failed; original inputs are unchanged and no source payload is reported.')
        report=json.loads(run.stdout)
        after,new_meta=inventory(copy)
        assert all(after.get(table)==value for table,value in before.items()),'Preexisting table contents changed'
        assert all(new_meta.get(key)==value for key,value in meta.items() if key!='schema_version')
        assert report['schema_version']==new_meta['schema_version']
        changed=int(new_meta['schema_version'])>int(meta['schema_version'])
        same=new_meta['schema_version']==meta['schema_version']
        assert changed or (args.allow_same_schema and same),'Require a forward schema migration or explicit same-format validation'
        assert inputs==[sha(path) for path in (package,source,context,review)],'Original input changed'
        report.update(package=package.name,package_sha256=inputs[0],from_schema=meta['schema_version'],
            schema_upgrade_performed=changed,same_schema_compatibility_checked=same,
            preexisting_tables_preserved=len(before),preexisting_rows_preserved=sum(row['rows'] for row in before.values()),
            original_inputs_unchanged=True,all_existing_table_rows_verified=True,original_quarantine_database_sha256=inputs[1],
            system_installation_performed=False,online_accessed=False,ready_for_cutover=False,
            harness_sha256=sha(Path(__file__)))
    with output.open('x') as stream:stream.write(json.dumps(report,indent=2)+'\n')
    print(json.dumps(report,indent=2))


if __name__=='__main__':main()
