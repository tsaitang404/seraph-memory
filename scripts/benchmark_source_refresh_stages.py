#!/usr/bin/env python3
"""Synthetic native refresh stage timing; no model, supplied DB or endpoint.

Wrap only this process, retain no arguments/results, restore every method even
on failure. Timings include scheduling/instrumentation and are not production
latency. The enclosing churn probe still verifies every HTTP response.
"""
import argparse
from collections import Counter
from contextlib import ExitStack
import functools
import hashlib
import json
from pathlib import Path
import statistics
import sys
from threading import Lock, local
from types import SimpleNamespace
import time
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from scripts.benchmark_http_source_churn import run as churn_run
from seraph_platform import read_l2_source_refresh as refresh_module
from seraph_platform import read_l2_refresh_slot as slot_module
from seraph_platform import read_result_merge as merge_module
from seraph_platform.retrieval_projection import _Projection, L2ResultProjections
from seraph_platform.read_result_proofs import ResultBlockProofs,EncodedBlockFacts
from seraph_platform.read_encoded_records import PackedRecordSlices
from seraph_platform.read_source_impact import SourceEvidenceDependencies
from seraph_platform.read_source_revision_changes import SourceRevisionObservation
from seraph_platform.read_mutation_checkpoint import OrdinaryMutationCheckpoint
from seraph_platform.read_fts_snapshot import FtsShadowSnapshot
from seraph_platform.read_source_heads import SourceHeads
from seraph_platform.retrieval import Retrieval


def run(rows, entities, readers, requests, updates, interval_ms, execution_slots,
        coalesce_pending_reads=False, encoded_records=False):
    if type(encoded_records) is not bool:
        raise ValueError('Use an explicit boolean for experimental record facts.')
    context = local()
    lock = Lock()
    observations = []
    original_get = slot_module.SourceRefreshSlot.get

    def stage(name, function):
        @functools.wraps(function)
        def measured(*args, **kwargs):
            frame = getattr(context, 'frame', None)
            if frame is None:
                return function(*args, **kwargs)
            started = time.perf_counter_ns()
            try:
                return function(*args, **kwargs)
            finally:
                value = frame['stages'].setdefault(name, {'calls': 0, 'elapsed_ms': 0.0})
                value['calls'] += 1
                value['elapsed_ms'] += (time.perf_counter_ns() - started) / 1e6
                if name=='result_merge' and len(args)>=3 and type(args[1]) is tuple and type(args[2]) in (tuple,list):
                    value['selected_ids']=value.get('selected_ids',0)+len(args[1])
                    value['replacement_records']=value.get('replacement_records',0)+len(args[2])
        return measured

    @functools.wraps(original_get)
    def measured_get(slot, *args, **kwargs):
        prior = getattr(context, 'frame', None)
        if prior is not None:
            raise RuntimeError('Unexpected nested refresh-slot observation')
        before = slot.statistics()
        frame = {'stages': {}, 'completed': False}
        context.frame = frame
        started = time.perf_counter_ns()
        try:
            result = original_get(slot, *args, **kwargs)
            frame['completed'] = True
            return result
        finally:
            frame['elapsed_ms'] = (time.perf_counter_ns() - started) / 1e6
            after = slot.statistics()
            changed = [name for name in ('captures', 'refreshes', 'hits', 'fallbacks')
                       if after[name] > before[name]]
            frame['kind'] = '+'.join(changed) or 'rejected_or_failed'
            if encoded_records:
                retained = slot._state
                proofs = retained.block_proofs if retained is not None else None
                frame['record_fact_admission'] = (None if proofs is None else {
                    'blocks': len(proofs.blocks),
                    'encoded_blocks': sum(fact.encoded_records is not None for fact in proofs.blocks),
                    'metadata_payload_bytes': sum(len(fact.encoded_records) for fact in proofs.blocks if fact.encoded_records is not None),
                    'proof_accounted_bytes': proofs.accounted_bytes,
                    'slot_accounted_bytes': after['accounted_bytes'],
                    'slot_budget_bytes': slot.max_bytes,
                })
            context.frame = prior
            with lock:
                observations.append(frame)

    targets = (
        (SourceEvidenceDependencies, 'advance', 'dependency_advance'),
        (SourceEvidenceDependencies, 'affected_since', 'affected_lookup'),
        (Retrieval, '_eligible', 'native_eligibility'),
        (refresh_module, 'merge_revalidated', 'result_merge'),
        (slot_module, 'retained_bytes', 'retained_accounting'),
        (refresh_module.L2SourceRefresh, 'refresh', 'refresh_total'),
        (SourceRevisionObservation, 'capture', 'source_observation_capture'),
        (OrdinaryMutationCheckpoint, 'capture', 'mutation_checkpoint'),
        (FtsShadowSnapshot, 'capture', 'fts_snapshot'),
        (SourceHeads, 'capture', 'source_heads'),
        (_Projection, 'raw_block', 'raw_block_decode'),
        (merge_module, 'encode_result_batch', 'result_encode'),
        (ResultBlockProofs, '_from_records', 'block_facts_build'),
        (ResultBlockProofs, '_from_verified_atoms', 'block_atoms_build'),
        (ResultBlockProofs, '_record_atoms', 'record_atoms_scan'),
        (ResultBlockProofs, 'matches', 'block_anchor_check'),
        (L2ResultProjections, '_compress', 'result_compress'),
        (PackedRecordSlices, 'capture', 'record_table_capture'),
        (EncodedBlockFacts, 'encode_and_observe', 'record_encode_and_facts'),
    )
    with ExitStack() as stack:
        if encoded_records:
            native_builder = refresh_module.EncodedBlockFacts
            def record_builder(*args, **kwargs):
                return native_builder(*args, **{**kwargs, 'encoded_records': True})
            stack.enter_context(patch.object(refresh_module, 'EncodedBlockFacts', record_builder))
        # Replace only the merger's module references, not hashlib/json used
        # by authorities, the oracle or other threads. No input bytes retained.
        native_hashlib = merge_module.hashlib
        class ObservedHash:
            def __init__(self, value):
                self.value = value
                self.update = stage('merge_digest_update', value.update)

            def __getattr__(self, name):
                return getattr(self.value, name)

        def observed_sha256(*args, **kwargs):
            return ObservedHash(native_hashlib.sha256(*args, **kwargs))

        hash_namespace = SimpleNamespace(**vars(native_hashlib))
        hash_namespace.sha256 = observed_sha256
        json_namespace = SimpleNamespace(**vars(merge_module.json))
        json_namespace.loads = stage('merge_json_decode', merge_module.json.loads)
        stack.enter_context(patch.object(merge_module, 'hashlib', hash_namespace))
        stack.enter_context(patch.object(merge_module, 'json', json_namespace))
        stack.enter_context(patch.object(slot_module.SourceRefreshSlot, 'get', measured_get))
        for owner, attribute, name in targets:
            descriptor = vars(owner).get(attribute)
            # Preserve classmethod binding: observation capture must receive
            # the actual class, including callers through an instance.
            replacement = (classmethod(stage(name, descriptor.__func__))
                           if isinstance(descriptor, classmethod)
                           else staticmethod(stage(name, descriptor.__func__))
                           if isinstance(descriptor, staticmethod)
                           else stage(name, getattr(owner, attribute)))
            stack.enter_context(patch.object(owner, attribute, replacement))
        workload = churn_run(rows, entities, readers, requests, updates, interval_ms,
                             execution_slots, False, coalesce_pending_reads)

    def summarize(kind):
        selected = [row for row in observations if row['kind'] == kind and row['completed']]
        summaries = {}
        for name in [*(name for _, _, name in targets), 'merge_digest_update', 'merge_json_decode']:
            values = [row['stages'][name]['elapsed_ms'] for row in selected if name in row['stages']]
            if values:
                summaries[name] = {'samples': len(values), 'median_ms': statistics.median(values),
                                   'max_ms': max(values), 'sum_ms': sum(values)}
        return summaries
    return {'schema': 'seraph.synthetic-refresh-stages/1', 'workload': workload,
            'observations': observations, 'refresh_stage_summary': summarize('refreshes'),
            'capture_stage_summary': summarize('captures'),
            'experimental_record_facts': encoded_records,
            'kind_counts': dict(Counter(row['kind'] for row in observations)),
            'boundaries': [
                'Thread-local wall time for actual native slot calls, not profiler call-tree percentages',
                'All slot observations include cold, prewarm and final reads; summary selects successful refreshes only',
                'refresh_total includes its nested stages; do not add it to their totals',
                'Nested same-stage calls are inclusive, not exclusive CPU attribution',
                'No per-client pairing: do not subtract these medians from HTTP latency percentiles',
                'Contains counters/timings only; no arguments, credentials or result bodies in stage records',
                'Instrumentation and scheduling overhead included; not production p95 or a capacity pass',
            ], 'capacity_gate_passed': False}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    for name, default in (('rows', 1000), ('entities', 100), ('readers', 2), ('requests', 6),
                          ('updates', 5), ('interval-ms', 100), ('execution-slots', 1)):
        parser.add_argument('--' + name, type=int, default=default)
    parser.add_argument('--coalesce-pending-reads', action='store_true')
    parser.add_argument('--encoded-record-facts', action='store_true',
                        help='Development-only canonical record metadata and native merge consumer; defaults remain disabled.')
    parser.add_argument('--output', required=True, type=Path)
    args = parser.parse_args()
    output = args.output.resolve()
    if not output.is_relative_to(ROOT / 'artifacts/retrieval-capacity') or output.exists() or not output.parent.is_dir():
        parser.error('Use a new report under project artifacts/retrieval-capacity.')
    paths = [*sorted((ROOT / 'seraph_platform').glob('*.py')),
             *sorted((ROOT / 'seraph_platform').glob('*.sql')),
             ROOT / 'scripts/benchmark_http_source_churn.py',
             ROOT / 'scripts/benchmark_http_retrieval.py',
             ROOT / 'scripts/read_coalescing_observer.py', Path(__file__).resolve()]
    hashes = {str(path.relative_to(ROOT)): hashlib.sha256(path.read_bytes()).hexdigest() for path in paths}
    report = run(args.rows, args.entities, args.readers, args.requests, args.updates,
                 args.interval_ms, args.execution_slots, args.coalesce_pending_reads, args.encoded_record_facts)
    report['source_sha256'] = hashes
    report['source_unchanged'] = all(hashlib.sha256((ROOT / name).read_bytes()).hexdigest() == value
                                     for name, value in hashes.items())
    with output.open('x') as stream:
        json.dump(report, stream, indent=2)
        stream.write('\n')
    print(json.dumps({'correct': report['workload']['all_responses_match_native_snapshots'],
                      'stages': report['refresh_stage_summary']}))
    return 0 if report['workload']['all_responses_match_native_snapshots'] and report['source_unchanged'] else 1


if __name__ == '__main__':
    raise SystemExit(main())
