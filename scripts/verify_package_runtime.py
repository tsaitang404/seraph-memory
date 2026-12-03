#!/usr/bin/env python3
"""Exercise extracted candidate modules with explicit existing local hosts.

No pacman install, production data/configuration or network endpoints are used.
The worktree supplies test harnesses; every production module and asset must
still match the immutable package manifest before and after execution.
"""
import argparse
import hashlib
import json
import os
import re
from pathlib import Path
import subprocess
import sys
import tempfile

ROOT=Path(__file__).resolve().parents[1]


def main():
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('package',type=Path)
    parser.add_argument('--hermes-source',type=Path,required=True)
    parser.add_argument('--hermes-python',type=Path,required=True)
    parser.add_argument('--report-tag',default='')
    parser.add_argument('--migration-core',action='store_true',help='Also exercise maintenance, recovery, identity and legacy compatibility tools from the package')
    args=parser.parse_args()
    if args.report_tag and not re.fullmatch(r'[a-z0-9][a-z0-9._-]{0,79}',args.report_tag):
        raise SystemExit('Use a stable report tag.')
    host_root=args.hermes_source.resolve()
    # Reject an archive's parent directory before a subprocess can fall back
    # to another installed Hermes. Module-origin checks still run in tests.
    if not all((host_root/'agent'/name).is_file() for name in ('memory_manager.py','memory_provider.py')):
        raise SystemExit('Select the Hermes source root containing agent/memory_manager.py and agent/memory_provider.py.')
    host_manifest=host_root/'CAPTURE-MANIFEST.json'
    def check_host_sources():
        if not host_manifest.exists():return None
        captured=json.loads(host_manifest.read_text())
        for relative,sha in captured['files'].items():
            assert (host_root/relative).resolve().is_relative_to(host_root)
            assert hashlib.sha256((host_root/relative).read_bytes()).hexdigest()==sha
        return {'package':captured['package'],'source_files':len(captured['files']),
            'manifest_sha256':hashlib.sha256(host_manifest.read_bytes()).hexdigest()}
    captured_host=check_host_sources()
    package=args.package.resolve()
    subprocess.run([sys.executable,str(ROOT/'scripts/verify_arch_package.py'),str(package)],
        cwd=ROOT,check=True,capture_output=True,text=True)
    scratch=ROOT/'artifacts/packaging/runtime';scratch.mkdir(parents=True,exist_ok=True)
    with tempfile.TemporaryDirectory(dir=scratch) as folder:
        work=Path(folder).resolve();extracted=work/'root';extracted.mkdir()
        subprocess.run(['bsdtar','-xf',str(package),'-C',str(extracted)],check=True)
        site=next(extracted.glob('usr/lib/python*/site-packages'))
        manifest=json.loads((extracted/'usr/share/doc/seraph-memory/RELEASE-MANIFEST.json').read_text())
        def check_sources():
            for relative,sha in manifest['files'].items():
                if (relative.startswith('seraph_platform/') and relative.endswith(('.py','.sql'))
                        or relative.startswith('integrations/trilium/') and relative.endswith('.mjs') and not relative.endswith('.test.mjs')):
                    assert hashlib.sha256((ROOT/relative).read_bytes()).hexdigest()==sha,'Worktree production code differs from candidate'
        check_sources()
        runner='''import json,sys,unittest,io,re
from pathlib import Path
site=Path(sys.argv[1]).resolve()
sys.path.insert(0,str(site))
import seraph_platform
assert Path(seraph_platform.__file__).resolve().is_relative_to(site)
sys.path.insert(0,sys.argv[2])
names=['test_trilium_installed_runtime','test_trilium_editor_runtime','test_hermes_host']
if sys.argv[3]=='migration-core':
    names+=['test_note_exception_review','test_scope_maintenance','test_frozen_export','test_frozen_restore','test_export_diff',
        'test_note_registration','test_resource_evidence','test_current_resource_evidence',
        'test_legacy_related','test_entity_types','test_legacy_entity_tools','test_knowledge_conflicts','test_legacy_contradict',
        'test_service_shutdown','test_migration_quarantine','test_quarantine_resolution',
        'test_model_transport','test_model_stream','test_legacy_http','test_trilium_connections','test_trilium_tool_delivery','test_trilium_adoption',
        'test_trilium_observed_binding','test_migration_reference_metadata','test_legacy_queue_audit',
        'test_hermes_legacy_tools','test_legacy_fact_tools','test_legacy_fact_update','test_retrieval','test_hermes_file_import']
suite=unittest.TestSuite(unittest.defaultTestLoader.loadTestsFromName(name) for name in names)
result=unittest.TextTestRunner(stream=io.StringIO(),verbosity=0).run(suite)
modules=[module for name,module in sys.modules.items() if name=='seraph_platform' or name.startswith('seraph_platform.')]
assert all(Path(module.__file__).resolve().is_relative_to(site) for module in modules)
print(json.dumps({'successful':result.wasSuccessful(),'tests':result.testsRun,'skipped':len(result.skipped),
    'failures':[test.id() for test,_ in result.failures],'errors':[test.id() for test,_ in result.errors],
    'package_module_origins_verified':True,'loaded_platform_modules':len(modules),
    'safe_host_failures':[re.findall(r'Hermes host integration failed:[^\\n]*',error) for test,error in result.failures if test.id().startswith('test_hermes_host.')]}))
sys.exit(0 if result.wasSuccessful() and not result.skipped else 1)
'''
        environment=dict(os.environ,PYTHONDONTWRITEBYTECODE='1',PYTHONNOUSERSITE='1',PYTHONPATH=str(site),
            TMPDIR=str(work),SERAPH_PLATFORM_TEST_SITE=str(site),
            SERAPH_TRILIUM_TEST_MODULE_DIR=str(extracted/'usr/share/seraph-memory/integrations/trilium'),
            SERAPH_TRILIUM_RUNTIME='1',SERAPH_TRILIUM_EDITOR='1',
            SERAPH_HERMES_TEMPLATE=str(extracted/'usr/share/seraph-memory/templates/hermes/seraph'),
            SERAPH_HERMES_SOURCE=str(args.hermes_source.resolve()),SERAPH_HERMES_PYTHON=str(args.hermes_python.absolute()))
        run=subprocess.run([sys.executable,'-c',runner,str(site),str(ROOT/'tests'),
            'migration-core' if args.migration_core else 'hosts'],cwd=work,env=environment,
            capture_output=True,text=True,timeout=120)
        result=json.loads(run.stdout.strip().splitlines()[-1])
        if run.returncode:
            print(json.dumps(result,indent=2));raise SystemExit('Candidate host integration failed')
        check_sources()
        assert check_host_sources()==captured_host
        harnesses=['integrations/trilium/installed-runtime.cjs','integrations/trilium/editor-runtime.cjs',
            'tests/test_trilium_installed_runtime.py','tests/test_trilium_editor_runtime.py',
            'tests/trilium_native_queue_fixture.py','tests/test_hermes_host.py']
        if args.migration_core:
            harnesses += ['tests/test_'+name+'.py' for name in ('scope_maintenance','frozen_export',
                'frozen_restore','export_diff','note_registration','resource_evidence','current_resource_evidence',
                'legacy_related','entity_types','legacy_entity_tools','knowledge_conflicts','legacy_contradict',
                'service_shutdown','migration_quarantine','quarantine_resolution','model_transport','model_stream','legacy_http',
                'trilium_connections','trilium_tool_delivery','trilium_adoption','trilium_observed_binding',
                'migration_reference_metadata','legacy_queue_audit','hermes_legacy_tools',
                'legacy_fact_tools','legacy_fact_update','retrieval','hermes_file_import')]
            harnesses += ['scripts/inspect_migration_references.py']
        report=dict(result,package=package.name,package_sha256=hashlib.sha256(package.read_bytes()).hexdigest(),
            production_sources_match_manifest=True,worktree_harness=True,migration_core_exercised=args.migration_core,
            captured_host_source=captured_host,
            hermes_dependency_interpreter=str(args.hermes_python.absolute()),
            harness_sha256={relative:hashlib.sha256((ROOT/relative).read_bytes()).hexdigest() for relative in harnesses},
            system_installation_performed=False,online_accessed=False)
    tag='.'+args.report_tag if args.report_tag else ''
    output=ROOT/'artifacts/packaging'/(package.name.removesuffix('.pkg.tar.zst')+tag+'.runtime-verification.json')
    output.write_text(json.dumps(report,indent=2)+'\n')
    print(json.dumps(report,indent=2))


if __name__=='__main__':main()
