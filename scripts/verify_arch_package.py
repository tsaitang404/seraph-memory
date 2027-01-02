#!/usr/bin/env python3
"""Verify a built pacman archive without installing or touching system paths."""
import argparse
import hashlib
import importlib.util
import json
import os
import re
from pathlib import Path
import sqlite3
import subprocess
import sys
import tempfile

ROOT=Path(__file__).resolve().parents[1]


def main():
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('package',type=Path)
    args=parser.parse_args();package=args.package.absolute()
    names=subprocess.check_output(['bsdtar','-tf',str(package)],text=True).splitlines()
    assert all(not p.startswith('/') and '..' not in Path(p).parts for p in names),'Unsafe archive path'
    listing=subprocess.check_output(['bsdtar','-tvf',str(package)],text=True).splitlines()
    assert all(line and line[0] in ('-','d') for line in listing),'Links and special files are not permitted'
    assert '.INSTALL' not in names,'Package must not run installation hooks'
    assert not any(p.startswith(('etc/','var/','home/','opt/')) or p.endswith(('.db','.sqlite','.log')) for p in names),'Unexpected runtime data'
    assert all(p in ('.PKGINFO','.BUILDINFO','.MTREE') or p.startswith('usr/') for p in names),'Unexpected package root'
    metadata=subprocess.check_output(['bsdtar','-xOf',str(package),'.PKGINFO'],text=True)
    assert 'pkgname = seraph-memory\n' in metadata
    release=re.search(r'^pkgver = (\d+\.\d+\.\d+-\d+)$',metadata,re.M).group(1)
    version=release.rsplit('-',1)[0]
    architecture=re.search(r'^arch = ([^\n]+)$',metadata,re.M).group(1)
    assert package.name==f'seraph-memory-{release}-{architecture}.pkg.tar.zst'
    subprocess.run(['pacman','-Qip',str(package)],check=True,stdout=subprocess.DEVNULL)
    scratch=ROOT/'artifacts/packaging/verify';scratch.mkdir(parents=True,exist_ok=True)
    with tempfile.TemporaryDirectory(dir=scratch) as tmp:
        directory=Path(tmp);extracted=directory/'root';extracted.mkdir();work=directory/'work';work.mkdir()
        subprocess.run(['bsdtar','-xf',str(package),'-C',str(extracted)],check=True)
        site=next(extracted.glob('usr/lib/python*/site-packages'))
        env={**os.environ,'PYTHONPATH':str(site),'PYTHONNOUSERSITE':'1','PYTHONDONTWRITEBYTECODE':'1'}
        manifest=json.loads((extracted/'usr/share/doc/seraph-memory/RELEASE-MANIFEST.json').read_text())
        assert manifest['package']=='seraph-memory-'+version and str(manifest['pkgrel'])==release.rsplit('-',1)[1]
        modules={p:sha for p,sha in manifest['files'].items() if p.startswith('seraph_platform/') and p.endswith(('.py','.sql'))}
        installed={str(p.relative_to(site)) for p in (site/'seraph_platform').iterdir() if p.suffix in ('.py','.sql')}
        assert installed==set(modules),'Missing or extra platform source/schema'
        for relative,sha in modules.items():
            data=(site/relative).read_bytes()
            assert hashlib.sha256(data).hexdigest()==sha
            if relative.endswith('.py'):
                cache=next((site/'seraph_platform/__pycache__').glob(Path(relative).stem+'.cpython-*.pyc'))
                header=cache.read_bytes()[:16]
                assert header[:4]==importlib.util.MAGIC_NUMBER and int.from_bytes(header[4:8],'little')==3
                assert header[8:16]==importlib.util.source_hash(data),'Bytecode differs from packaged source'
        for relative,sha in manifest['files'].items():
            if relative.startswith('seraph_platform/web_assets/'):
                assert hashlib.sha256((site/relative).read_bytes()).hexdigest()==sha
            if relative.startswith('integrations/trilium/') and relative.endswith('.mjs') and not relative.endswith('.test.mjs'):
                assert hashlib.sha256((extracted/'usr/share/seraph-memory'/relative).read_bytes()).hexdigest()==sha
            if relative.startswith('packaging/hermes/seraph/'):
                assert hashlib.sha256((extracted/'usr/share/seraph-memory/templates/hermes/seraph'/Path(relative).name).read_bytes()).hexdigest()==sha
            if relative.startswith('docs/'):
                assert hashlib.sha256((extracted/'usr/share/doc/seraph-memory'/relative).read_bytes()).hexdigest()==sha
        pilot_files = {p: sha for p, sha in manifest['files'].items() if p.startswith('deploy/magpie-pilot/')}
        if pilot_files:
            share = extracted/'usr/share/seraph-memory'
            deployed = {str(path.relative_to(share)) for path in (share/'deploy/magpie-pilot').iterdir()}
            assert deployed == set(pilot_files), 'Pilot template inventory differs from the source manifest'
            for relative in ('scripts/render_magpie_pilot.py', 'scripts/check_magpie_pilot_https.py',
                             'scripts/probe_magpie_pilot.py'):
                pilot_files[relative] = manifest['files'][relative]
            for relative, sha in pilot_files.items():
                path = share/relative
                assert path.stat().st_mode & 0o777 == 0o644
                assert hashlib.sha256(path.read_bytes()).hexdigest() == sha
            subprocess.run([sys.executable, '-I', '-B', str(share/'scripts/render_magpie_pilot.py'),
                            str(share/'deploy/magpie-pilot/pilot.example.json'), '--dry-run'],
                           cwd=work, check=True, stdout=subprocess.DEVNULL)
            subprocess.run([sys.executable, '-B', str(share/'scripts/check_magpie_pilot_https.py'), '--help'],
                           cwd=work, env=env, check=True, stdout=subprocess.DEVNULL)
        assert hashlib.sha256((extracted/'usr/share/licenses/seraph-memory/LICENSE').read_bytes()).hexdigest()==manifest['files']['LICENSE']
        cli=extracted/'usr/bin/seraph-memory-migrate'
        assert os.access(cli,os.X_OK)
        assert hashlib.sha256(cli.read_bytes()).hexdigest()==manifest['files']['packaging/arch/seraph-memory-migrate']
        minor=site.parent.name.removeprefix('python')
        major,small=map(int,minor.split('.'));next_minor=f'{major}.{small+1}'
        assert f'depend = python>={minor}\n' in metadata and f'depend = python<{next_minor}\n' in metadata
        def run(*arguments):
            return subprocess.check_output([str(cli),*arguments],cwd=work,env=env,text=True)
        assert version in run('--version')
        assert version in subprocess.check_output([sys.executable,'-m','seraph_platform','--version'],cwd=work,env=env,text=True)
        origin=Path(subprocess.check_output([sys.executable,'-c','import seraph_platform; print(seraph_platform.__file__)'],cwd=work,env=env,text=True).strip())
        assert origin.is_relative_to(site),'Verification accidentally imported repository code'
        runtime=json.loads(subprocess.check_output([sys.executable,'-c',
            'import json,seraph_platform; print(json.dumps({"version":seraph_platform.__version__,"schema":seraph_platform.PlatformStore.SCHEMA_VERSION}))'],
            cwd=work,env=env,text=True))
        assert runtime['version']==version
        if 'schema_version' in manifest:assert manifest['schema_version']==runtime['schema']
        domain_identity=None
        if 'seraph_platform/entity_identity.py' in modules:
            assert 'depend = python-idna>=3.20\n' in metadata,'Domain identity runtime dependency is missing'
            code="""import json,sys
from pathlib import Path
site=Path(sys.argv[1]);sys.path.insert(0,str(site))
from seraph_platform.entity_identity import domain_key
import seraph_platform.entity_identity as identity,idna
assert Path(identity.__file__).is_relative_to(site)
assert domain_key('EXAMPLE.COM.')=='example.com'
assert domain_key('例子.测试')==domain_key('xn--fsqu00a.xn--0zwm56d')
assert domain_key('faß.de')!=domain_key('fass.de')
print(json.dumps({'declared_runtime_dependency_verified':True,'module_origin_verified':True,'nontransitional_domain_rules_verified':True,'idna_version':idna.__version__}))"""
            domain_identity=json.loads(subprocess.check_output([sys.executable,'-I','-B','-c',code,str(site)],cwd=work,text=True))
        skill_routes='seraph_platform/skill_routes.py' in modules
        if skill_routes:
            worker_help=subprocess.check_output(
                [sys.executable,'-m','seraph_platform.plugin_worker','--help'],cwd=work,env=env,text=True)
            assert '--skill-routes' in worker_help,'Hermes skill routing CLI is missing'
        protected_restore='seraph_platform/protected_restore.py' in modules
        if protected_restore:assert 'export-restore-protected' in run('--help'),'Protected restore CLI is missing'
        readme=(extracted/'usr/share/doc/seraph-memory/README.md').read_text()
        documented_schema=re.search(r'（schema (\d+)）',readme)
        assert documented_schema and documented_schema.group(1)==runtime['schema'],'Package README and actual schema differ'
        source=work/'legacy.db';db=sqlite3.connect(source)
        db.executescript('CREATE TABLE entities(entity_id INTEGER PRIMARY KEY,name TEXT,entity_type TEXT); CREATE TABLE facts(fact_id INTEGER PRIMARY KEY,content TEXT); CREATE TABLE note_map(note_id TEXT,fact_id INTEGER);')
        db.execute("INSERT INTO entities VALUES (1,'Host','host')");db.execute("INSERT INTO facts VALUES (1,'Package verification fact')")
        db.execute("INSERT INTO note_map VALUES ('fact-note',1)");db.commit();db.close()
        source_hash=hashlib.sha256(source.read_bytes()).hexdigest()
        notes=work/'notes.json';notes.write_text(json.dumps([{'noteId':'fact-note','type':'text','content':'<p>Original rich text</p>','attributes':[]}]))
        inputs=['--legacy-db',str(source),'--notes-json',str(notes),'--instance','package-fixture']
        plan=json.loads(run('plan',*inputs,'--scratch-dir',str(work)))
        assert plan['state']=='planned' and plan['rollback_verified'] and plan['accounted']
        target=work/'target.db'
        ids=json.loads(run('init','--database',str(target),'--workspace','Local package verification','--owner','Owner','--scope','Offline import'))
        with sqlite3.connect(f'file:{target}?mode=ro',uri=True) as connection:
            assert connection.execute("SELECT value FROM platform_meta WHERE key='schema_version'").fetchone()[0]==runtime['schema']
            for number in range(2,int(runtime['schema'])+1):
                assert connection.execute('SELECT value FROM platform_meta WHERE key=?',(f'migration_{number}_digest',)).fetchone()[0]==modules[f'seraph_platform/migration_v{number}.sql']
            assert connection.execute('PRAGMA integrity_check').fetchone()[0]=='ok'
        connection.close()
        common=['--database',str(target),'--principal',ids['principal_id']]
        imported=json.loads(run('import',*common,'--scope',ids['scope_id'],*inputs))
        repeated=json.loads(run('import',*common,'--scope',ids['scope_id'],*inputs))
        assert imported==repeated
        checked=json.loads(run('reconcile',*common,'--batch',imported['batch_id']))
        assert checked['accounted'] and checked['unchanged'] and checked['source_records_verified'] and checked['foreign_key_violations']==0
        assert checked['trilium_bindings']==1 and checked['counts'].get('review',0)==0
        rolled=json.loads(run('rollback',*common,'--batch',imported['batch_id']))
        assert rolled['state']=='rolled_back'
        assert json.loads(run('rollback',*common,'--batch',imported['batch_id']))==rolled
        assert source_hash==hashlib.sha256(source.read_bytes()).hexdigest(),'Source database changed'
    report={'package':package.name,'sha256':hashlib.sha256(package.read_bytes()).hexdigest(),
            'package_metadata_valid':True,'source_hashes_verified':True,'imports_from_extracted_package':True,
            'cli_version_verified':True,'module_entry_verified':True,'schema_version_verified':runtime['schema'],
            'package_readme_schema_verified':True,
            'all_migration_hashes_verified':True,'checked_hash_bytecode_verified':True,'optional_assets_verified':True,
            'plan_import_reconcile_rollback_verified':True,'repeat_import_and_rollback_verified':True,
            'readonly_source_verified':True,'system_installation_performed':False,
            'base_commit':manifest['base_commit'],'working_tree_modified':manifest['working_tree_modified']}
    if domain_identity is not None:report['domain_identity_runtime']=domain_identity
    if protected_restore:report['protected_restore_cli_available']=True
    if skill_routes:report['skill_routes_cli_available']=True
    if pilot_files:report['pilot_templates_verified']=len(pilot_files)
    report_path=ROOT/'artifacts/packaging'/f'seraph-memory-{release}.verification.json'
    if report_path.exists():
        assert json.loads(report_path.read_text())==report,'Existing verification evidence differs; do not overwrite it'
    else:
        with report_path.open('x') as output:output.write(json.dumps(report,indent=2)+'\n')
    print(json.dumps(report,indent=2))


if __name__=='__main__':main()
