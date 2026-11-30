#!/usr/bin/env python3
"""Offline synthetic Schema 30 -> current and original-backup restoration proof.

Never opens a configured production database, calls a model, or contacts an Agent.
"""
import argparse,hashlib,json,os,sqlite3,subprocess,sys,tempfile
from pathlib import Path

ROOT=Path(__file__).resolve().parents[1]

def main():
    parser=argparse.ArgumentParser(description=__doc__);parser.add_argument('--previous-package',type=Path,required=True);parser.add_argument('--sha256',required=True);parser.add_argument('--target-schema',default='34');parser.add_argument('--source-schema',default='30');args=parser.parse_args()
    package=args.previous_package.resolve();assert hashlib.sha256(package.read_bytes()).hexdigest()==args.sha256
    scratch=ROOT/'artifacts/profile-migration';scratch.mkdir(parents=True,exist_ok=True)
    with tempfile.TemporaryDirectory(dir=scratch) as folder:
        work=Path(folder);unpacked=work/'previous';unpacked.mkdir(mode=0o700)
        names=subprocess.check_output(['bsdtar','-tf',str(package)],text=True).splitlines();assert all(not name.startswith('/') and '..' not in Path(name).parts for name in names)
        subprocess.run(['bsdtar','-xf',str(package),'-C',str(unpacked)],check=True,capture_output=True)
        manifest=json.loads((unpacked/'usr/share/doc/seraph-memory/RELEASE-MANIFEST.json').read_text());assert manifest['schema_version']==args.source_schema
        site=next((unpacked/'usr/lib').glob('python*/site-packages'));database=work/'synthetic.db';backup=work/'original-schema30.db'
        old_code='''import sys,json,sqlite3
from pathlib import Path
sys.path.insert(0,sys.argv[1])
from seraph_platform import PlatformStore,Session
p=Path(sys.argv[2]);s=PlatformStore(p);owner=Session(s.bootstrap('Synthetic','Owner')['principal_id']);scope=s.create_scope(owner,'Fixture')
source=s.record_source(owner,scope,system='fixture',external_id='retained',content='Synthetic retained evidence',operation_id='source')
fact=s.create_assertion(owner,scope,body={'text':'Synthetic retained evidence'},source_id=source['source_id'],source_revision=1,operation_id='fact')
if int(s.SCHEMA_VERSION)>=31:
 from seraph_platform.profiles import Profiles
 profiles=Profiles(s);preset=profiles.create(owner,scope,name='Existing fixture profile',description='',operation_id='existing-profile')['preset_id']
 profiles.file_create(owner,scope,preset_id=preset,path='USER.md',category='user',visibility='private',content='Existing private fixture preference',enabled=True,load_order=20,operation_id='existing-private')
 profiles.select(owner,scope,preset_id=preset,expected_revision=0,expected_preset_revision=2,reason='Existing fixture choice',operation_id='existing-choice')
s.db.backup(sqlite3.connect(sys.argv[3]));print(json.dumps({'principal_id':owner.principal_id,'scope_id':scope,'source':source['source_id'],'assertion':fact['assertion_id']}));s.close()
'''
        ids=json.loads(subprocess.check_output([sys.executable,'-I','-B','-c',old_code,str(site),str(database),str(backup)],text=True))
        def inventory(path,tables=None):
            d=sqlite3.connect(path)
            if tables is None:
                tables=['entities','assertions','sources','source_revisions','assertion_revisions','scope_grants','operations','outbox']
                if args.source_schema in ('31','32','33'):tables+=['profile_presets','profile_preset_revisions','profile_files','profile_file_revisions','profile_selections','profile_selection_revisions']
            rows={table:list(d.execute('SELECT * FROM '+table+' ORDER BY rowid')) for table in tables};d.close();return rows
        before=inventory(database)
        sys.path.insert(0,str(ROOT))
        from seraph_platform import PlatformStore,Session
        from seraph_platform.profiles import Profiles
        s=PlatformStore(database);assert s.SCHEMA_VERSION==args.target_schema;assert inventory(database)==before
        owner=Session(ids['principal_id']);profiles=Profiles(s);preset=profiles.create(owner,ids['scope_id'],name='Fixture profile',description='',operation_id='profile')
        profiles.file_create(owner,ids['scope_id'],preset_id=preset['preset_id'],path='SOUL.md',category='identity',visibility='private',content='Synthetic profile only',enabled=True,load_order=10,operation_id='file')
        assert all(set(rows)<=set(inventory(database,before)[table]) for table,rows in before.items());assert s.db.execute('PRAGMA integrity_check').fetchone()[0]=='ok';assert not s.db.execute('PRAGMA foreign_key_check').fetchall();s.close()
        reopened=PlatformStore(database);assert Profiles(reopened).context(owner,ids['scope_id'],preset_id=preset['preset_id'])['files'][0]['content']=='Synthetic profile only';reopened.close()
        restore_code='''import sys
sys.path.insert(0,sys.argv[1])
from seraph_platform import PlatformStore
s=PlatformStore(sys.argv[2]);assert s.SCHEMA_VERSION==sys.argv[3];assert s.db.execute('SELECT count(*) FROM assertions').fetchone()[0]==1;s.close()
'''
        subprocess.run([sys.executable,'-I','-B','-c',restore_code,str(site),str(backup),args.source_schema],check=True,capture_output=True)
        print(json.dumps({'source_schema':int(args.source_schema),'target_schema':int(args.target_schema),'old_business_rows_and_ids_preserved':True,'profile_reopen_verified':True,'original_backup_opens_with_previous_release':True,'production_opened':False,'model_or_agent_calls':0,'temporary_fixture_cleaned_on_exit':True}))

if __name__=='__main__':main()
