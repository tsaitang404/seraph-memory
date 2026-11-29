#!/usr/bin/env python3
"""Upgrade synthetic data made by an actual older package using extracted code.

No system installation, online service or real user data is involved. Original
archives and the old database remain unchanged. This is not a rollback strategy
for new production writes or a target-machine pacman installation test.
"""
import argparse
import hashlib
import json
import os
from pathlib import Path
import re
import sqlite3
import subprocess
import sys
import tarfile
import tempfile

ROOT=Path(__file__).resolve().parents[1]
OUT=ROOT/'artifacts/packaging'

COMMON='''import hashlib,json,sys,base64,re
from pathlib import Path
site=Path(sys.argv[1]).resolve();sys.path.insert(0,str(site))
import seraph_platform
from seraph_platform import PlatformStore,Session,PlatformError
from seraph_platform.importer import OfflineImporter
from seraph_platform.queue import JobQueue
assert Path(seraph_platform.__file__).resolve().is_relative_to(site)
def snapshot(store):
    tables=[row[0] for row in store.db.execute("SELECT name FROM sqlite_master WHERE type='table' AND name NOT LIKE 'sqlite_%' AND name!='platform_meta'")]
    result={}
    for table in tables:
        assert re.fullmatch('[a-z_0-9]+',table)
        rows=[json.dumps(dict(row),sort_keys=True,default=lambda b:{'base64':base64.b64encode(b).decode()}) for row in store.db.execute('SELECT * FROM '+table)]
        result[table]={'rows':len(rows),'digest':hashlib.sha256(json.dumps(sorted(rows)).encode()).hexdigest()}
    return result
def origins():
    return all(Path(module.__file__).resolve().is_relative_to(site) for name,module in sys.modules.items() if name=='seraph_platform' or name.startswith('seraph_platform.'))
'''
SEED='''
s=PlatformStore(sys.argv[2]);owner=Session(s.bootstrap('Upgrade fixture','Owner')['principal_id'])
scope=s.create_scope(owner,'Shared');agent=Session(s.provision_principal(owner,'Agent'))
s.set_grants(owner,agent.principal_id,scope,['read','write','work'])
OfflineImporter(s).import_data(owner,scope,instance_id='upgrade-fixture',data={
 'entities':[{'entity_id':1,'name':'Service','entity_type':'service'},{'entity_id':2,'name':'Host','entity_type':'host'}],
 'facts':[{'fact_id':7,'content':'Original upgrade fact','trust_score':.8},{'fact_id':8,'content':'Retained upgrade fact','trust_score':.7}],
 'relations':[{'relation_id':1,'source_entity':1,'target_entity':2,'relation':'uses','fact_id':7}],
 'fact_entities':[{'fact_id':7,'entity_id':1}]})
source=s.record_source(owner,scope,system='fixture',external_id='native',content='Native accepted upgrade claim',operation_id='source')
assertion=s.create_assertion(owner,scope,body={'text':'Native accepted upgrade claim'},source_id=source['source_id'],source_revision=1,operation_id='assertion')['assertion_id']
s.accept(owner,scope,assertion,assertion_revision=1,expected_assertion_revision=1,expected_acceptance_revision=0,reason='Synthetic acceptance',operation_id='accept')
job=JobQueue(s).enqueue(owner,scope,kind='fixture.upgrade',dedupe_key='upgrade',payload={'check':'retained'},
 input_versions=[{'type':'source','id':source['source_id'],'revision':1}])
state={'schema':s.SCHEMA_VERSION,'tables':snapshot(s),'meta':dict(s.db.execute('SELECT key,value FROM platform_meta')),
 'owner':owner.principal_id,'agent':agent.principal_id,'scope':scope,'assertion':assertion,'job':job['id'],'origins_verified':origins()}
s.close();print(json.dumps(state))
'''
UPGRADE='''
old=json.load(sys.stdin);s=PlatformStore(sys.argv[2]);before=snapshot(s)
assert all(before[table]==state for table,state in old['tables'].items()),'Existing table data changed during upgrade'
meta=dict(s.db.execute('SELECT key,value FROM platform_meta'))
assert all(meta[key]==value for key,value in old['meta'].items() if key!='schema_version')
assert int(s.SCHEMA_VERSION)>=int(old['schema'])
assert not s.db.execute('PRAGMA foreign_key_check').fetchall()
owner=Session(old['owner']);agent=Session(old['agent']);scope=old['scope']
assert s.get_accepted(agent,scope,old['assertion'])['assertion_id']==old['assertion']
type_history_verified=False;typed_entity=None
if int(s.SCHEMA_VERSION)>=25:
    existing=[dict(row) for row in s.db.execute('SELECT id,type_key,current_revision FROM entities ORDER BY id')]
    assert existing
    for entity in existing:
        for revision in range(1,entity['current_revision']+1):
            assert s.get_entity(owner,scope,entity['id'],revision)['type_key']==entity['type_key']
    typed_entity=existing[0]
    keys=[tuple(row) for row in s.db.execute('SELECT * FROM entity_keys ORDER BY namespace,external_key')]
    typed=s.retype_entity(owner,scope,typed_entity['id'],type_key='corrected-resource',
        expected_revision=typed_entity['current_revision'],reason='Synthetic post-upgrade type correction',operation_id='upgrade-type')
    assert typed['changed'] and typed['entity_id']==typed_entity['id']
    assert s.get_entity(owner,scope,typed_entity['id'],1)['type_key']==typed_entity['type_key']
    assert s.get_entity(owner,scope,typed_entity['id'])['type_key']=='corrected-resource'
    assert keys==[tuple(row) for row in s.db.execute('SELECT * FROM entity_keys ORDER BY namespace,external_key')]
    type_history_verified=True
from seraph_platform.legacy_fact_tools import LegacyFactTools
facts=LegacyFactTools(s);items=facts.read(agent,scope,instance_id='upgrade-fixture',action='list')['facts']
assert [item['fact_id'] for item in items]==[7,8]
item=items[0]
result=facts.update(agent,scope,instance_id='upgrade-fixture',fact_id=7,expected_revisions=item['native_revisions'],
 expected_fact_revision=1,content='Corrected upgrade fact',operation_id='edit')
assert result['fact_revision']==2
item=facts.read(agent,scope,instance_id='upgrade-fixture',action='search',query='Corrected')['results'][0]
assert item['fact_id']==7 and item['fact_revision']==2
facts.remove(agent,scope,instance_id='upgrade-fixture',fact_id=7,expected_revisions=item['native_revisions'],
 expected_fact_revision=2,reason='Synthetic withdrawal after upgrade',operation_id='remove')
queue=JobQueue(s);job=queue.claim(owner,scope,kinds=['fixture.upgrade'])
assert job['id']==old['job'] and job['payload']=={'check':'retained'}
queue.complete(owner,scope,job['id'],job['fencing_token'],result={'verified':True})
new_schema=s.SCHEMA_VERSION;assert origins();s.close()
s=PlatformStore(sys.argv[2]);assert s.SCHEMA_VERSION==new_schema
if type_history_verified:
    assert s.get_entity(owner,scope,typed_entity['id'])['type_key']=='corrected-resource'
    assert s.get_entity(owner,scope,typed_entity['id'],1)['type_key']==typed_entity['type_key']
assert [item['fact_id'] for item in LegacyFactTools(s).read(agent,scope,instance_id='upgrade-fixture',action='list')['facts']]==[8]
assert JobQueue(s).get(agent,scope,old['job'])['state']=='succeeded'
assert not s.db.execute('PRAGMA foreign_key_check').fetchall();s.close()
print(json.dumps({'from_schema':old['schema'],'to_schema':new_schema,'preserved_tables':len(old['tables']),
 'preserved_rows':sum(table['rows'] for table in old['tables'].values()),'data_and_grants_preserved':True,
 'legacy_integer_ids_preserved':True,'new_update_remove_verified':True,'queued_work_resumed':True,
 'reopen_verified':True,'foreign_keys_valid':True,'module_origins_verified':origins(),
 'entity_type_history_and_identity_verified':type_history_verified}))
'''
DOWNGRADE='''
target=int(json.load(sys.stdin)['schema'])
if int(PlatformStore.SCHEMA_VERSION)<target:
    try:PlatformStore(sys.argv[2])
    except PlatformError as exc:assert exc.code=='SCHEMA_VERSION'
    else:raise AssertionError('Old code unexpectedly opened the newer schema')
    result={'unsafe_downgrade_refused':True,'same_schema_compatibility_checked':False}
else:
    assert int(PlatformStore.SCHEMA_VERSION)==target
    s=PlatformStore(sys.argv[2])
    assert s.db.execute('PRAGMA integrity_check').fetchone()[0]=='ok'
    assert not s.db.execute('PRAGMA foreign_key_check').fetchall()
    s.close()
    result={'schema_downgrade_attempted':False,'same_schema_compatibility_checked':True}
assert origins();print(json.dumps(result))
'''


def extract(package,directory):
    names=subprocess.check_output(['bsdtar','-tf',str(package)],text=True).splitlines()
    assert all(not name.startswith('/') and '..' not in Path(name).parts for name in names)
    entries=subprocess.check_output(['bsdtar','-tvf',str(package)],text=True).splitlines()
    assert all(line and line[0] in ('-','d') for line in entries),'No links or special files'
    assert '.INSTALL' not in names
    directory.mkdir();subprocess.run(['bsdtar','-xf',str(package),'-C',str(directory)],check=True)
    site=next(directory.glob('usr/lib/python*/site-packages'))
    manifest=json.loads((directory/'usr/share/doc/seraph-memory/RELEASE-MANIFEST.json').read_text())
    for relative,sha in manifest['files'].items():
        if relative.startswith('seraph_platform/') and relative.endswith(('.py','.sql')):
            assert hashlib.sha256((site/relative).read_bytes()).hexdigest()==sha
    return site,manifest


def main():
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('old_package',type=Path);parser.add_argument('new_package',type=Path)
    args=parser.parse_args();packages=[args.old_package.resolve(),args.new_package.resolve()]
    for package in packages:
        assert package.is_relative_to(OUT/'packages') and re.fullmatch(r'seraph-memory-\d+\.\d+\.\d+-\d+-any.pkg.tar.zst',package.name)
    assert packages[0]!=packages[1]
    def release_key(path):return tuple(map(int,re.fullmatch(r'seraph-memory-(\d+)\.(\d+)\.(\d+)-(\d+)-any.pkg.tar.zst',path.name).groups()))
    assert release_key(packages[1])>release_key(packages[0]),'New release must be strictly newer'
    report_path=OUT/(packages[1].name.removesuffix('-any.pkg.tar.zst')+'.upgrade-from-'+packages[0].name.removeprefix('seraph-memory-').removesuffix('-any.pkg.tar.zst')+'.verification.json')
    if report_path.exists():raise SystemExit('Upgrade report already exists; preserve the original evidence.')
    hashes=[hashlib.sha256(package.read_bytes()).hexdigest() for package in packages]
    scratch=OUT/'upgrade';scratch.mkdir(parents=True,exist_ok=True)
    with tempfile.TemporaryDirectory(dir=scratch) as folder:
        work=Path(folder);work.chmod(0o700)
        sites=[];manifests=[]
        for index,package in enumerate(packages):
            site,manifest=extract(package,work/f'root-{index}');sites.append(site);manifests.append(manifest)
        def run(site,code,database,state=None):
            result=subprocess.run([sys.executable,'-I','-c',COMMON+code,str(site),str(database)],
                cwd=work,input=None if state is None else json.dumps(state),capture_output=True,text=True,timeout=60,
                env=dict(os.environ,PYTHONDONTWRITEBYTECODE='1',TMPDIR=str(work)))
            if result.returncode:raise RuntimeError('Synthetic package upgrade check failed:\n'+result.stderr[-4000:])
            return json.loads(result.stdout)
        old_db=work/'original.db';state=run(sites[0],SEED,old_db)
        old_hash=hashlib.sha256(old_db.read_bytes()).hexdigest()
        new_db=work/'upgraded.db'
        with sqlite3.connect(old_db.as_uri()+'?mode=ro',uri=True) as source,sqlite3.connect(new_db) as target:source.backup(target)
        report=run(sites[1],UPGRADE,new_db,state)
        new_hash=hashlib.sha256(new_db.read_bytes()).hexdigest()
        report.update(run(sites[0],DOWNGRADE,new_db,{'schema':report['to_schema']}))
        assert hashlib.sha256(new_db.read_bytes()).hexdigest()==new_hash,'Compatibility/downgrade inspection changed the database'
        assert hashlib.sha256(old_db.read_bytes()).hexdigest()==old_hash,'Original database changed'
        assert hashes==[hashlib.sha256(package.read_bytes()).hexdigest() for package in packages]
        report.update(old_package=packages[0].name,new_package=packages[1].name,old_package_sha256=hashes[0],new_package_sha256=hashes[1],
            original_database_unchanged=True,archives_unchanged=True,system_installation_performed=False,online_accessed=False,
            synthetic_data_only=True,harness_sha256=hashlib.sha256(Path(__file__).read_bytes()).hexdigest())
    report_path.write_text(json.dumps(report,indent=2)+'\n');print(json.dumps(report,indent=2))


if __name__=='__main__':main()
