#!/usr/bin/env python3
"""Offline partial-block handling comparison, not native retrieval capacity."""
import argparse
import hashlib
import json
import math
from pathlib import Path
import statistics
import sys
import time
import uuid

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from prototype.encoded_record_slices import PackedRecordSlices
from seraph_platform.read_result_encoding import encode_result_batch, PreparedResultBody
from seraph_platform.read_result_proofs import ResultBlockProofs


def run(blocks=100, pairs=12):
    if type(blocks) is not int or not 1 <= blocks <= 500 or type(pairs) is not int or not 1 <= pairs <= 32:
        raise ValueError('Use 1..500 blocks and 1..32 pairs.')
    encoder = json.JSONEncoder(ensure_ascii=False, sort_keys=True, separators=(',', ':'), allow_nan=False)
    cases = []
    capture_ms = 0.0
    owned = []
    native_fact_cost = None
    for block in range(blocks):
        rows = [{'assertion_id': str(uuid.UUID(int=block * 64 + i + 1)), 'score': 1, 'revision': 1,
                 'body': {'text': 'synthetic 中文 ' + 'x' * 180,
                          'subject_id': str(uuid.UUID(int=70000)), 'predicate': 'value',
                          'object_value': {'type': 'number', 'value': block * 64 + i}},
                 'evidence': [{'source_id': str(uuid.UUID(int=80000)), 'source_revision': 1}]}
                for i in range(64)]
        native = [{**row, 'body': PreparedResultBody(encoder.encode(row['body']))} for row in rows]
        raw = encode_result_batch(native, encoder).encode()
        started = time.perf_counter()
        index = PackedRecordSlices.capture(raw, native)
        capture_ms += (time.perf_counter() - started) * 1000
        assert index is not None
        selected = {rows[5]['assertion_id'], rows[40]['assertion_id']}
        replacement = {**rows[5], 'body': {'text': 'Synthetic corrected body'}}
        cases.append((raw, index, selected, replacement))
        owned.append(sys.getsizeof(index) + sys.getsizeof(index.metadata)
                     + sys.getsizeof(index.raw_digest) + sys.getsizeof(index.anchor)
                     + sys.getsizeof(index.raw_size) + sys.getsizeof(index.count))
        if native_fact_cost is None:
            native_fact_cost = ResultBlockProofs._cost(ResultBlockProofs._from_records(raw, raw, rows))

    def ordinary(case):
        raw, _, selected, replacement = case
        rows = [row for row in json.loads(raw) if row['assertion_id'] not in selected] + [replacement]
        rows.sort(key=lambda row: (-row['score'], row['assertion_id']))
        return encode_result_batch(rows, encoder).encode()

    def sliced(case):
        raw, index, selected, replacement = case
        parts = [(key, view) for key, view in index.scan(raw) if key[1] not in selected]
        parts.append(((-replacement['score'], replacement['assertion_id']),
                      encode_result_batch([replacement], encoder).encode()[1:-1]))
        parts.sort(key=lambda item: item[0])
        return b'[' + b','.join(part for _, part in parts) + b']'

    assert all(ordinary(case) == sliced(case) for case in cases)
    samples = {'json_roundtrip': [], 'anchored_slices': []}
    expected_digest = None
    for trial in range(pairs):
        methods = [('json_roundtrip', ordinary), ('anchored_slices', sliced)]
        for name, method in (methods if trial % 2 == 0 else methods[::-1]):
            started = time.perf_counter()
            digest = hashlib.sha256()
            for case in cases:
                digest.update(method(case))
            samples[name].append((time.perf_counter() - started) * 1000)
            if expected_digest is None:
                expected_digest = digest.digest()
            assert digest.digest() == expected_digest
    estimated = 512 + math.ceil(100000 / 64) * (native_fact_cost + statistics.mean(owned))
    return {'schema': 'seraph.offline-encoded-slices-paired/2', 'blocks': blocks,
            'records_per_block': 64, 'modified_ids_per_block': 2, 'pairs': pairs,
            'samples_ms': samples, 'median_ms': {key: statistics.median(values) for key, values in samples.items()},
            'all_transformed_bytes_equal': True, 'capture_total_ms': capture_ms,
            'metadata_payload_bytes_per_record': len(cases[0][1].metadata) // 64,
            'prototype_owned_metadata_bytes_per_full_block': statistics.mean(owned),
            'conservative_total_proof_plus_prototype_bytes_at_100000': estimated,
            'existing_proof_budget_bytes': 4 * 1024 * 1024,
            'prototype_fits_estimated_proof_budget': estimated <= 4 * 1024 * 1024,
            'platform_integrated': False,
            'limitations': [
                'Partial-block JSON handling only; excludes eligibility, decompression, compression, full-result digest and HTTP',
                'Metadata estimate includes native block facts plus standalone prototype objects, anchors and scalars; not aggregate runtime admission or total RSS',
                'Capture re-encoding cost is measured separately; cold-read cost must be checked before integration',
                'Only canonical UUIDs and uint16 scores qualify; unsupported records require the unchanged complete parser',
                'No permission, eligibility, database snapshot or production capacity certification',
            ]}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--blocks', type=int, default=100)
    parser.add_argument('--pairs', type=int, default=12)
    parser.add_argument('--output', type=Path, required=True)
    args = parser.parse_args()
    output = args.output.resolve()
    if not output.is_relative_to(ROOT / 'artifacts/retrieval-capacity') or output.exists() or not output.parent.is_dir():
        parser.error('Use a new report under project artifacts/retrieval-capacity.')
    paths = [Path(__file__).resolve(), ROOT / 'prototype/encoded_record_slices.py',
             ROOT / 'seraph_platform/read_encoded_records.py',
             ROOT / 'seraph_platform/read_result_encoding.py', ROOT / 'seraph_platform/read_result_proofs.py']
    hashes = {str(path.relative_to(ROOT)): hashlib.sha256(path.read_bytes()).hexdigest() for path in paths}
    report = run(args.blocks, args.pairs)
    report['source_sha256'] = hashes
    report['source_unchanged'] = all(hashlib.sha256((ROOT / name).read_bytes()).hexdigest() == value
                                     for name, value in hashes.items())
    with output.open('x') as stream:
        json.dump(report, stream, indent=2)
        stream.write('\n')
    print(json.dumps({key: report[key] for key in ['median_ms', 'capture_total_ms',
                      'conservative_total_proof_plus_prototype_bytes_at_100000', 'prototype_fits_estimated_proof_budget']}))
    return 0 if report['source_unchanged'] else 1


if __name__ == '__main__':
    raise SystemExit(main())
