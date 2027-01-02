#!/usr/bin/env python3
"""Prepare a pinned local source release and build with makepkg, never install.

All generated files are confined to this project's artifacts/packaging.
The source whitelist excludes data, snapshots and caches. Legacy sources used
by compatibility tests are never installed by the package recipe.
"""
import argparse
import gzip
import hashlib
import io
import json
import os
from pathlib import Path
import re
import subprocess
import tarfile

ROOT=Path(__file__).resolve().parents[1]
OUT=ROOT/'artifacts/packaging'


def validate_schema_documentation(core,readme):
    schema=re.search(r"SCHEMA_VERSION = '([^']+)'",core)
    documented=re.search(r'（schema (\d+)）',readme)
    if not schema or not documented or schema.group(1)!=documented.group(1):
        raise SystemExit('Package README and actual schema differ; fix metadata before sealing source.')


def package_architecture(recipe,machine):
    match=re.search(r"^arch=\(([^\n]*)\)$",recipe,re.M)
    if not match:raise SystemExit('Explicit package architecture is required.')
    architectures=re.findall(r"'([^']+)'",match.group(1))
    if architectures==['any']:return 'any'
    if machine not in architectures:raise SystemExit('This native package architecture has not been enabled.')
    return machine


def main():
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--prepare-only',action='store_true')
    parser.add_argument('--force',action='store_true',help='Replace this version of the locally generated package')
    args=parser.parse_args()
    version=re.search(r"__version__ = '([^']+)'",(ROOT/'seraph_platform/__init__.py').read_text()).group(1)
    name=f'seraph-memory-{version}'
    recipe=ROOT/'packaging/arch/PKGBUILD'
    release=re.search(r'^pkgrel=(\d+)$',recipe.read_text(),re.M).group(1)
    archive=OUT/'sources'/f'{name}-{release}.tar.gz'
    architecture=package_architecture(recipe.read_text(),os.uname().machine)
    package=OUT/'packages'/f'{name}-{release}-{architecture}.pkg.tar.zst'
    if not args.force and (archive.exists() or package.exists()):
        raise SystemExit('This release already exists; bump the release before building changed source.')
    validate_schema_documentation((ROOT/'seraph_platform/core.py').read_text(),(ROOT/'packaging/arch/README.package.md').read_text())
    files=[ROOT/'LICENSE',ROOT/'packaging/arch/seraph-memory-migrate',ROOT/'packaging/arch/README.package.md',ROOT/'scripts/migrate_offline.py',
           ROOT/'tests/test_platform_core.py',ROOT/'tests/test_offline_importer.py',
           ROOT/'tests/test_migration_decisions.py',ROOT/'tests/test_decision_executor.py',
           ROOT/'tests/test_retrieval.py',ROOT/'tests/test_trilium_merge.py',ROOT/'tests/test_trilium_mapping.py',ROOT/'tests/test_trilium_pull.py',ROOT/'tests/test_trilium_html.py',ROOT/'tests/test_trilium_html_observation.py',ROOT/'tests/test_trilium_installed_runtime.py',ROOT/'scripts/validate_trilium_html.py',ROOT/'tests/test_platform_service.py',ROOT/'tests/test_platform_client.py',ROOT/'tests/test_hermes_adapter.py',ROOT/'tests/test_hermes_host.py',ROOT/'tests/test_file_bridge.py',ROOT/'tests/test_session_delivery.py',ROOT/'tests/test_session_snapshots.py',ROOT/'tests/test_mcp.py',
           ROOT/'tests/test_legacy_access.py',ROOT/'tests/test_knowledge_review.py',ROOT/'tests/test_verification.py',
           ROOT/'tests/test_automation_policy.py',ROOT/'tests/test_model_transport.py',ROOT/'tests/test_vector_index.py',
           ROOT/'tests/test_extraction.py',ROOT/'tests/test_pipeline_worker.py',ROOT/'tests/test_skill_registry.py',ROOT/'tests/test_memory_cache.py',ROOT/'tests/test_promotion.py']
    files+=sorted((ROOT/'seraph_platform').glob('*.py'))+sorted((ROOT/'seraph_platform').glob('*.sql'))
    files.append(ROOT/'seraph_platform/_numeric_products.c')
    files.append(ROOT/'scripts/build_numeric_kernel.py')
    # Tests load the recipe and synthetic verification drivers from the source
    # archive. Only source files are included, never their artifacts or data.
    files.append(ROOT/'packaging/arch/PKGBUILD')
    files+=sorted((ROOT/'scripts').glob('*.py'))+sorted((ROOT/'scripts').glob('*.cjs'))
    files.append(ROOT/'scripts/run_magpie_pilot.sh')
    # Only ship the reviewed, inert pilot templates. Rendered plans and
    # credentials never belong in the source archive.
    files.extend(ROOT/'deploy/magpie-pilot'/name for name in (
        'Caddyfile.in', 'edge.service.in', 'ingress.service.in', 'launch.py',
        'magpie.service.in', 'pilot.example.json', 'routes.caddy',
        'sysusers.conf.in', 'upstream.service.in',
    ))
    files+=sorted((ROOT/'seraph_platform/web_assets').glob('*'))
    files.append(ROOT/'packaging/arch/seraph-memory-web')
    files.append(ROOT/'scripts/validate_caddy_privacy.py')
    files.append(ROOT/'scripts/build_arch_package.py')
    files.append(ROOT/'scripts/benchmark_lexical_retrieval.py')
    files.append(ROOT/'scripts/benchmark_http_retrieval.py')
    files.append(ROOT/'scripts/benchmark_http_source_churn.py')
    files.append(ROOT/'scripts/read_coalescing_observer.py')
    files.append(ROOT/'scripts/validate_graph_renderer.cjs')
    files.append(ROOT/'scripts/validate_trilium_sync_renderer.cjs')
    files.append(ROOT/'prototype/lexical-index-schema.sql')
    files.append(ROOT/'tests/test_trilium_editor_runtime.py')
    files.append(ROOT/'tests/test_trilium_connector.py')
    files.append(ROOT/'tests/test_trilium_connections.py')
    files.append(ROOT/'tests/test_trilium_intents.py')
    files.append(ROOT/'tests/test_trilium_delivery.py')
    files.append(ROOT/'tests/test_trilium_push_queue.py')
    files.append(ROOT/'tests/trilium_native_queue_fixture.py')
    files.append(ROOT/'tests/read_mutation_oracle.py')
    files.append(ROOT/'tests/read_mutation_probe.py')
    files+=sorted((ROOT/'tests').glob('test_*.py'))
    # Explicit synthetic corpus required by test_verification_corpus in makepkg check.
    # Do not recursively archive arbitrary fixture directories or real snapshots.
    files.append(ROOT/'tests/fixtures/verification/archived-evidence.json')
    files+=sorted((ROOT/'prototype').glob('*.mjs'))
    files+=sorted((ROOT/'prototype/shared').glob('*.mjs'))
    files += [ROOT/name for name in ('__init__.py','store.py','retrieval.py','holographic.py','llm_extract.py',
        'backfill.py','batch_describe.py','refresh_descriptions.py','scripts/self_heal.py',
        'scripts/export_prototype.py','scripts/assess_platform_migration.py','scripts/build_identity_review.py','scripts/cutover_support.py',
        'scripts/build_scoped_resource_review.py','scripts/reconcile_current_resource_review.py','scripts/inspect_migration_references.py','scripts/prepare_package_transfer.py','scripts/capture_migration_snapshot.py','scripts/prepare_trilium_companion.py','scripts/validate_trilium_roundtrip.py','scripts/validate_real_shadow.py','scripts/validate_profiles_migration.py','scripts/shadow_stream.py')]
    files+=[ROOT/'packaging/hermes/seraph/__init__.py',ROOT/'packaging/hermes/seraph/plugin.yaml']
    files+=sorted((ROOT/'integrations/trilium').glob('*.mjs'))
    files+=sorted((ROOT/'integrations/trilium').glob('*.cjs'))
    files+=sorted((ROOT/'docs').rglob('*.md'))+sorted((ROOT/'docs/design/contracts').glob('*.schema.json'))
    contents={str(p.relative_to(ROOT)):p.read_bytes() for p in files}
    baseline=subprocess.check_output(['git','rev-parse','HEAD'],cwd=ROOT,text=True).strip()
    dirty=bool(subprocess.check_output(['git','status','--porcelain'],cwd=ROOT,text=True).strip())
    epoch=int(subprocess.check_output(['git','show','-s','--format=%ct','HEAD'],cwd=ROOT,text=True).strip())
    manifest={'package':name,'pkgrel':release,'architecture':architecture,'base_commit':baseline,'working_tree_modified':dirty,
              'schema_version':re.search(r"SCHEMA_VERSION = '([^']+)'",(ROOT/'seraph_platform/core.py').read_text()).group(1),
              'files':{p:hashlib.sha256(data).hexdigest() for p,data in sorted(contents.items())}}
    contents['RELEASE-MANIFEST.json']=(json.dumps(manifest,ensure_ascii=False,sort_keys=True,indent=2)+'\n').encode()
    for sub in ('sources','packages','build','logs','recipe','tmp'):(OUT/sub).mkdir(parents=True,exist_ok=True)
    archive=OUT/'sources'/f'{name}-{release}.tar.gz'
    with archive.open('wb') as raw:
        with gzip.GzipFile(filename='',mode='wb',fileobj=raw,mtime=epoch) as gz:
            with tarfile.open(fileobj=gz,mode='w') as tar:
                for relative,data in sorted(contents.items()):
                    entry=tarfile.TarInfo(f'{name}/{relative}');entry.size=len(data);entry.mtime=epoch
                    entry.mode=0o755 if relative=='packaging/arch/seraph-memory-migrate' else 0o644
                    tar.addfile(entry,io.BytesIO(data))
    sha=hashlib.sha256(archive.read_bytes()).hexdigest()
    recipe=ROOT/'packaging/arch/PKGBUILD'
    text=recipe.read_text()
    if f'pkgver={version}\n' not in text:raise SystemExit('PKGBUILD and module version differ')
    text=re.sub(r"sha256sums=\('[^']+'\)",f"sha256sums=('{sha}')",text)
    recipe.write_text(text)
    (OUT/'recipe/PKGBUILD').write_text(text)
    config=OUT/'makepkg.conf'
    # Use system defaults; explicitly keep build/source/log/package output here.
    config.write_text("source /etc/makepkg.conf\n"+''.join(f"{key}='{OUT/sub}'\n" for key,sub in
        [('BUILDDIR','build'),('SRCDEST','sources'),('PKGDEST','packages'),('SRCPKGDEST','sources'),('LOGDEST','logs')])+"BUILDENV=(!distcc !color !ccache check !sign)\n")
    env={**os.environ,'SOURCE_DATE_EPOCH':str(epoch),'PYTHONDONTWRITEBYTECODE':'1','TMPDIR':str(OUT/'tmp')}
    for key in ('SERAPH_TRILIUM_RUNTIME','SERAPH_TRILIUM_EDITOR','SERAPH_HERMES_SOURCE','SERAPH_HERMES_PYTHON','SERAPH_CADDY_BINARY'):
        env.pop(key,None)
    with (ROOT/'packaging/arch/.SRCINFO').open('w') as out:
        subprocess.run(['makepkg','--config',str(config),'--printsrcinfo'],cwd=OUT/'recipe',env=env,stdout=out,check=True)
    print(json.dumps({'source_archive':str(archive),'sha256':sha,'base_commit':baseline,'working_tree_modified':dirty},indent=2),flush=True)
    if not args.prepare_only:
        subprocess.run(['makepkg','--config',str(config),'--noconfirm','--nosign','--check','--log','--cleanbuild']+(['--force'] if args.force else []),cwd=OUT/'recipe',env=env,check=True)


if __name__=='__main__':main()
