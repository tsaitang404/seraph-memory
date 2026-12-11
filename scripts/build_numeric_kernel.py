#!/usr/bin/env python3
"""Build the optional extension into an explicit local directory; never install."""
import argparse
import os
from pathlib import Path
import shlex
import subprocess
import sysconfig
import tempfile

ROOT=Path(__file__).resolve().parents[1]

def build(output_dir):
    output_dir=Path(output_dir).resolve()
    if not output_dir.is_relative_to(ROOT) or output_dir==ROOT:
        raise ValueError('Use a build directory inside the source workspace.')
    output_dir.mkdir(parents=True,exist_ok=True)
    suffix=sysconfig.get_config_var('EXT_SUFFIX')
    if not isinstance(suffix,str) or not suffix.endswith('.so'):
        raise ValueError('A supported Python extension ABI is required.')
    target=output_dir/('_numeric_products'+suffix)
    command=shlex.split(os.environ.get('CC','cc'))
    if not command:raise ValueError('A compiler is required.')
    flags=shlex.split(os.environ.get('CPPFLAGS',''))+shlex.split(os.environ.get('CFLAGS','-O2'))
    link=shlex.split(os.environ.get('LDFLAGS',''))
    with tempfile.TemporaryDirectory(prefix='numeric-build-',dir=output_dir) as directory:
        temporary=Path(directory)/target.name
        subprocess.run([*command,*flags,'-fno-fast-math','-ffp-contract=off','-shared','-fPIC',
                        '-I'+sysconfig.get_path('include'),str(ROOT/'seraph_platform/_numeric_products.c'),
                        *link,'-o',str(temporary)],check=True)
        os.replace(temporary,target)
    return target

def main():
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--output-dir',type=Path,required=True)
    args=parser.parse_args();print(build(args.output_dir))

if __name__=='__main__':main()
