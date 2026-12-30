#!/usr/bin/env python3
"""Run the complete discovered unittest suite in independent module shards.

Each shard loads whole modules, preserving their load_tests hooks and class
fixtures. A multiset check binds the shards to canonical unittest discovery
before any test runs, and every shard must finish and report its case count.
"""

import argparse
from collections import Counter
import hashlib
import json
from concurrent.futures import ThreadPoolExecutor
import os
from pathlib import Path
import re
import subprocess
import sys
import tempfile
import unittest


def cases(suite):
    for item in suite:
        if isinstance(item, unittest.TestSuite):
            yield from cases(item)
        else:
            yield item


def plan(jobs):
    loader = unittest.TestLoader()
    original = list(cases(loader.discover('tests', pattern='test_*.py')))
    if loader.errors or not original:
        raise RuntimeError(f'discovery failed: {loader.errors}')
    expected = Counter(case.id() for case in original)
    counts = Counter(case.id().split('.')[0] for case in original)
    shards = [[] for _ in range(jobs)]
    sizes = [0] * jobs
    for module, count in sorted(counts.items(), key=lambda pair: (-pair[1], pair[0])):
        index = min(range(jobs), key=lambda i: (sizes[i], i))
        shards[index].append(module)
        sizes[index] += count
    actual = Counter()
    for modules in shards:
        actual.update(case.id() for case in cases(loader.loadTestsFromNames(modules)))
    if loader.errors or actual != expected:
        raise RuntimeError(f'shards differ from discovery: missing={sum((expected-actual).values())}, '
                           f'extra={sum((actual-expected).values())}, errors={loader.errors}')
    return shards, sizes, original


def selected_cases(original, modules):
    names = set(modules)
    return [case for case in original if case.id().split('.')[0] in names]


def digest(case_list):
    counts = Counter(case.id() for case in case_list)
    payload = json.dumps(sorted(counts.items()), separators=(',', ':')).encode()
    return hashlib.sha256(payload).hexdigest()


def run_shard(index, modules, directory, expected_digest, jobs=3):
    log = Path(directory) / f'shard-{index}.log'
    env = os.environ.copy()
    env['PYTHONPATH'] = os.pathsep.join(filter(None, (str(Path('tests').resolve()), env.get('PYTHONPATH'))))
    with log.open('wb') as output:
        result = subprocess.run([sys.executable, str(Path(__file__).resolve()),
                                 '--jobs', str(jobs), '--execute-shard', str(index),
                                 '--expected-digest', expected_digest],
                                stdout=output, stderr=subprocess.STDOUT, env=env, check=False)
    text = log.read_text(errors='replace')
    match = re.search(r'Ran (\d+) tests? in ', text)
    return result.returncode, int(match.group(1)) if match else None, text


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--jobs', type=int, default=3)
    parser.add_argument('--plan', action='store_true', help='Validate complete discovery without running tests')
    parser.add_argument('--execute-shard', type=int, help=argparse.SUPPRESS)
    parser.add_argument('--expected-digest', help=argparse.SUPPRESS)
    args = parser.parse_args()
    if not 1 <= args.jobs <= 8:
        parser.error('jobs must be between 1 and 8')
    if args.execute_shard is not None and (not 0 <= args.execute_shard < args.jobs or not args.expected_digest):
        parser.error('shard index and expected digest required')
    shards, sizes, original = plan(args.jobs)
    total = len(original)
    selections = [selected_cases(original, modules) for modules in shards]
    if [len(selection) for selection in selections] != sizes or sum(map(len, selections)) != total:
        raise RuntimeError('selected discovery cases differ from shard plan')
    if args.execute_shard is not None:
        selected = selections[args.execute_shard]
        if digest(selected) != args.expected_digest:
            raise RuntimeError('shard discovery digest differs from parent')
        result = unittest.TextTestRunner(verbosity=0).run(unittest.TestSuite(selected))
        return 0 if result.wasSuccessful() and result.testsRun == len(selected) else 1
    print(f'Canonical discovery: {total} cases; shard counts: {sizes}', flush=True)
    if args.plan:
        return 0
    with tempfile.TemporaryDirectory(prefix='seraph-package-tests-') as directory:
        with ThreadPoolExecutor(max_workers=args.jobs) as executor:
            results = list(executor.map(lambda pair: run_shard(pair[0], pair[1], directory,
                                                                digest(selections[pair[0]]), args.jobs),
                                        enumerate(shards)))
    passed = True
    for index, (code, count, text) in enumerate(results):
        print(f'=== shard {index + 1}: exit={code}, ran={count}, expected={sizes[index]} ===', flush=True)
        print(text, flush=True)
        if code != 0 or count != sizes[index]:
            passed = False
    if sum(count or 0 for _, count, _ in results) != total:
        passed = False
    print(f'Package unittest: {sum(count or 0 for _, count, _ in results)}/{total} cases; '
          f'{"success" if passed else "failure"}', flush=True)
    return 0 if passed else 1


if __name__ == '__main__':
    sys.exit(main())
