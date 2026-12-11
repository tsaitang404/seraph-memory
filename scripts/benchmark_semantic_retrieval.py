#!/usr/bin/env python3
"""Local serial semantic/hybrid diagnostic; configurable synthetic embeddings.

Uses native mutation APIs, never real providers. This deliberately small diagnostic
is not the 100k/10-agent capacity gate or a real-provider semantic quality test.
"""
import argparse
from contextlib import closing
from unittest.mock import patch
import hashlib
import json
import math
import statistics
import sys
import tempfile
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from seraph_platform import PlatformStore, Session
from seraph_platform.models import ModelConfiguration
from seraph_platform.vectors import VectorIndex
from seraph_platform.trust import EvidenceTrust
from seraph_platform import vectors as vector_module
from seraph_platform.core import fail


def previous_unit_vector(values, dimensions):
    """Development-only exact previous validation, not a historical binary."""
    try:
        if not isinstance(values,list) or len(values)!=dimensions or any(type(v) not in (int,float) or not math.isfinite(v) for v in values):
            raise ValueError()
        norm=math.hypot(*values)
        if not math.isfinite(norm) or norm<=0:raise ValueError()
        return [value/norm for value in values]
    except (ValueError,OverflowError):
        fail('VECTOR_INVALID','Vector dimensions and finite nonzero norm must match configuration.')


class SyntheticTransport:
    def __init__(self, dimensions=2):
        if type(dimensions) is not int or not 2 <= dimensions <= 4096 or dimensions % 2:
            raise ValueError('Use even synthetic dimensions from 2 through 4096.')
        self.dimensions = dimensions
        self.weights = tuple(1.+(number//2+1)/(dimensions//2+1) for number in range(dimensions))
        self.calls = 0
        self.elapsed_ns = 0

    def embedding(self, values, *, texts):
        start = time.perf_counter_ns()
        self.calls += 1
        assert values['embedding']['dimensions'] == self.dimensions
        if self.dimensions == 2:
            result = [[1., 0.] if 'dog' in value else [0., 1.] for value in texts]
        else:
            # Pairwise equal weights give orthogonal A=(w,w,...) and
            # B=(w,-w,...). Each row rotates by a distinct known coefficient.
            result=[]
            for value in texts:
                suffix=value.rsplit(' ',1)[-1]
                coefficient=(int(suffix)+1)/131072 if suffix.isdecimal() else 0.
                assert 0<=coefficient<.5
                if 'dog' in value:
                    vector=[weight*(1.+(coefficient if number%2==0 else -coefficient))
                            for number,weight in enumerate(self.weights)]
                else:
                    vector=[weight*((1. if number%2==0 else -1.)+coefficient)
                            for number,weight in enumerate(self.weights)]
                result.append(vector)
        self.elapsed_ns += time.perf_counter_ns() - start
        return result


def expected_item_ids(expected,hybrid,*,limit=10,candidates=20):
    """Independent fixture RRF: lexical dog ties sort by ID, semantic by angle."""
    if not hybrid:return [key for key,_ in expected[:limit]]
    lexical=sorted(key for key,score in expected if score>.5)[:candidates]
    scores={}
    for ranking in (lexical,[key for key,_ in expected[:candidates]]):
        for rank,key in enumerate(ranking,1):scores[key]=scores.get(key,0.)+1./(60+rank)
    return sorted(scores,key=lambda key:(-scores[key],key))[:limit]


def run(rows, repeats, *, compare_scope_presence=False, dimensions=2, compare_normalization=False, _fixture_probe=None, numeric_facts=False, compare_numeric_facts=False):
    if sum(bool(value) for value in (compare_scope_presence,compare_normalization,compare_numeric_facts))>1:
        raise ValueError('Compare one change at a time on the same fixture.')
    if compare_numeric_facts and not numeric_facts:raise ValueError('Numeric-facts comparison requires explicit numeric facts.')
    transport = SyntheticTransport(dimensions)
    if type(numeric_facts) is not bool:raise ValueError('Use an explicit numeric-facts switch.')
    from seraph_platform.vector_numeric_facts import VectorNumericFacts
    facts=VectorNumericFacts() if numeric_facts else None
    scratch = ROOT / 'artifacts/packaging/tmp'
    scratch.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(dir=scratch) as directory:
        with closing(PlatformStore(Path(directory) / 'synthetic.db', clock=lambda: 1800000000)) as store:
            owner = Session(store.bootstrap('Synthetic semantic benchmark', 'Owner')['principal_id'])
            scope = store.create_scope(owner, 'Synthetic only')
            agent = Session(store.provision_principal(owner, 'Synthetic reader'))
            store.set_grants(owner, agent.principal_id, scope, ['read'])
            base = dict(endpoint='http://127.0.0.1:1/v1', model='synthetic', auth='none', credential_ref='', timeout=2)
            ModelConfiguration(store).configure(owner, scope, values={
                'language': {**base, 'protocol': 'chat-completions', 'temperature': None, 'max_output': 100},
                'embedding': {**base, 'dimensions': dimensions, 'batch_size': 4}},
                expected_revision=0, reason='Synthetic diagnostic', operation_id='model')
            index = VectorIndex(store, transport=transport,numeric_facts=facts)
            expected = []
            build_start = time.perf_counter_ns()
            for number in range(rows):
                content = ('dog' if number % 2 == 0 else 'cat') + ' synthetic ' + str(number)
                source = store.record_source(owner, scope, system='benchmark.synthetic', external_id=str(number),
                                             content=content, operation_id=f'source-{number}')
                fact = store.create_assertion(owner, scope, body={'text': content}, source_id=source['source_id'],
                                              source_revision=1, operation_id=f'fact-{number}')
                identity = fact['assertion_id']
                coefficient=(number+1)/131072 if dimensions>2 else 0.
                expected_score=(1. if number%2==0 else coefficient)/math.sqrt(1.+coefficient**2)
                expected.append((identity,expected_score))
                store.accept(owner, scope, identity, assertion_revision=1, expected_assertion_revision=1,
                             expected_acceptance_revision=0, reason='Synthetic fixture', operation_id=f'accept-{number}')
                index.build(owner, scope, identity, expected_assertion_revision=1,
                            expected_model_revision=1, operation_id=f'vector-{number}')
            expected.sort(key=lambda item: (-item[1], item[0]))
            build_ms = (time.perf_counter_ns() - build_start) / 1e6
            distinct=len({hashlib.sha256(row[0].encode()).digest() for row in store.db.execute('SELECT vector_json FROM assertion_vectors')})
            population={'distribution':'weighted-distinct-angle/1' if dimensions>2 else 'two-orthogonal-vectors/1',
                        'distinct_vector_digests':distinct}
            assert distinct==(rows if dimensions>2 else 2)
            statements = []
            store.db.set_trace_callback(statements.append)
            try:
                list(index._vector_rows(scope, [{'assertion_id':key, 'revision':1}
                                               for key, _ in expected[:64]], 1))
            finally:
                store.db.set_trace_callback(None)
            vector_sql = next(sql for sql in statements if 'JOIN assertion_vectors v' in sql)
            vector_plan = [row['detail'] for row in store.db.execute('EXPLAIN QUERY PLAN ' + vector_sql)]
            if _fixture_probe is not None:
                # Development observers reuse this exact native fixture while
                # its database/temporary directory remain owned by this scope.
                return _fixture_probe(store,agent,scope,index,transport,expected,build_ms,vector_plan,population)
            reports = {}
            before = store.db.total_changes
            for layer in ('L2', 'L3'):
                for hybrid in (False, True):
                    def read():
                        if hybrid:
                            return index.hybrid_search(agent, scope, query='dog', layer=layer, limit=10,
                                                       use_semantic=True, candidate_limit=20)
                        return index.search(agent, scope, query='dog', layer=layer, limit=10)
                    oracle = read()
                    assert oracle['eligible'] == rows and oracle['unindexed'] == 0
                    if not hybrid:
                        assert [item['assertion_id'] for item in oracle['items']] == [item[0] for item in expected[:10]]
                        assert all(math.isclose(item['score'], target[1], abs_tol=1e-12)
                                   for item, target in zip(oracle['items'], expected[:10]))
                    else:
                        assert [item['assertion_id'] for item in oracle['items']] == expected_item_ids(expected,True)
                        assert oracle['semantic_total'] == rows
                        assert oracle['lexical_total'] == (rows + 1) // 2
                    times, provider_times, exact_times = [], [], []
                    for iteration in range(repeats):
                        modes = [False, True] if compare_scope_presence or compare_normalization or compare_numeric_facts else [False]
                        if iteration % 2: modes.reverse()
                        for exact in modes:
                            def timed():
                                provider_before = transport.elapsed_ns
                                start = time.perf_counter_ns()
                                result = read()
                                elapsed = time.perf_counter_ns() - start
                                assert result == oracle
                                return elapsed / 1e6, (transport.elapsed_ns - provider_before) / 1e6
                            if exact:
                                # Same current source/DB; select the reference algorithm.
                                # Plain function avoids adding Mock call-recording costs.
                                target = (patch.object(index,'numeric_facts',None) if compare_numeric_facts else
                                          patch.object(vector_module, 'unit_vector', previous_unit_vector)
                                          if compare_normalization else
                                          patch.object(EvidenceTrust, '_scope_has_rows', lambda self, table, scope: True))
                                with target:
                                    elapsed, _ = timed()
                                exact_times.append(elapsed)
                            else:
                                elapsed, provider_elapsed = timed()
                                times.append(elapsed);provider_times.append(provider_elapsed)
                    counts = {'statements': 0, 'vector_selects': 0}
                    def trace(sql):
                        counts['statements'] += 1
                        if 'SELECT * FROM assertion_vectors WHERE' in sql or 'JOIN assertion_vectors v' in sql:
                            counts['vector_selects'] += 1
                    store.db.set_trace_callback(trace)
                    try:
                        assert read() == oracle
                    finally:
                        store.db.set_trace_callback(None)
                    assert store.db.total_changes == before
                    reports[layer + ('_hybrid' if hybrid else '_semantic')] = {
                        'samples_ms': times, 'median_ms': statistics.median(times),
                        'platform_samples_ms': [elapsed - provider for elapsed, provider in zip(times, provider_times)],
                        'synthetic_provider_ms': provider_times, 'sql': counts,
                        'result_digest': hashlib.sha256(json.dumps(oracle, sort_keys=True).encode()).hexdigest(),
                        'independent_ranking_checked': True, 'database_writes': 0}
                    if compare_scope_presence or compare_normalization or compare_numeric_facts:
                        reference_name = ('uncached_numeric_reference' if compare_numeric_facts else
                                          'previous_normalization_reference' if compare_normalization else 'forced_exact_reference')
                        reports[layer + ('_hybrid' if hybrid else '_semantic')][reference_name] = {
                            'samples_ms': exact_times, 'median_ms': statistics.median(exact_times),
                            'same_database': True, 'alternating_order': True, 'full_result_equal': True,
                            'historical_binary': False}
            return {'rows': rows, 'schema': store.SCHEMA_VERSION, 'dimensions': dimensions,
                    'native_fixture_build_ms': build_ms, 'vector_lookup_plan': vector_plan,
                    'vector_population':population,'numeric_facts':facts.statistics() if facts else None,'cases': reports}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--rows', type=int, default=100)
    parser.add_argument('--repeats', type=int, default=3)
    parser.add_argument('--dimensions', type=int, default=2,
                        help='Even synthetic dimensions, 2..4096; values above 2 use dense orthogonal vectors.')
    parser.add_argument('--output', type=Path, required=True)
    parser.add_argument('--numeric-facts',action='store_true',help='Local experiment: bounded packed numeric facts, not eligibility caching.')
    comparisons = parser.add_mutually_exclusive_group()
    comparisons.add_argument('--compare-scope-presence', action='store_true',
                        help='Alternate native absence reuse and forced exact optional queries on the same DB.')
    comparisons.add_argument('--compare-normalization', action='store_true',
                             help='Alternate current and previous numeric normalization on the same DB.')
    comparisons.add_argument('--compare-numeric-facts',action='store_true',help='Alternate cached/uncached numeric decoding on the same DB; requires --numeric-facts.')
    args = parser.parse_args()
    output = args.output.resolve()
    if not 20 <= args.rows <= 10000 or not 1 <= args.repeats <= 20:
        parser.error('Use 20..10000 rows and 1..20 repeats.')
    if not 2 <= args.dimensions <= 4096 or args.dimensions % 2:
        parser.error('Use even dimensions from 2 through 4096.')
    if not output.is_relative_to(ROOT / 'artifacts/retrieval-capacity') or output.exists():
        parser.error('Use a new output inside artifacts/retrieval-capacity.')
    hashes = {str(p.relative_to(ROOT)): hashlib.sha256(p.read_bytes()).hexdigest()
              for p in sorted((ROOT / 'seraph_platform').iterdir()) if p.suffix in ('.py', '.sql')}
    report = run(args.rows, args.repeats, compare_scope_presence=args.compare_scope_presence,
                 dimensions=args.dimensions, compare_normalization=args.compare_normalization,numeric_facts=args.numeric_facts,
                 compare_numeric_facts=args.compare_numeric_facts)
    assert all(hashlib.sha256((ROOT / p).read_bytes()).hexdigest() == value for p, value in hashes.items())
    report.update(source_hashes=hashes, source_unchanged=True, capacity_gate_passed=False,
                  benchmark_sha256=hashlib.sha256(Path(__file__).read_bytes()).hexdigest(),
                  limitations=['Serial direct API, not concurrent HTTP', f'Synthetic {args.dimensions}D vectors; no real model',
                               'Warm samples; no capacity conclusion'])
    output.write_text(json.dumps(report, indent=2) + '\n')


if __name__ == '__main__':
    main()
