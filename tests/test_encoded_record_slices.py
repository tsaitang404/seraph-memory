"""Offline byte equality and corruption boundaries; no platform integration."""
from dataclasses import replace
import json
import unittest
import uuid
from seraph_platform.read_encoded_records import PackedRecordSlices
from seraph_platform.read_result_encoding import encode_result_batch, PreparedResultBody


class EncodedRecordSliceTests(unittest.TestCase):
    def rows(self):
        return [{'assertion_id': str(uuid.UUID(int=i + 1)), 'score': 1,
                 'body': {'text': '中文 " \\ \0', 'nested': {'body': None, 'x': [1, False]}}}
                for i in range(64)]

    def encode(self, rows):
        return encode_result_batch(rows, json.JSONEncoder(ensure_ascii=False, sort_keys=True,
                                   separators=(',', ':'), allow_nan=False)).encode()

    def test_full_decode_and_partial_replacement_equal_canonical_bytes(self):
        rows = self.rows()
        for prepared in (False, True):
            source = [{**r, 'body': PreparedResultBody(json.dumps(r['body'], ensure_ascii=False,
                      sort_keys=True, separators=(',', ':')))} for r in rows] if prepared else rows
            raw = self.encode(source)
            index = PackedRecordSlices.capture(raw, source)
            self.assertIsNotNone(index)
            slices = list(index.scan(raw))
            self.assertTrue(all(view.readonly for _, view in slices))
            self.assertEqual([json.loads(view.tobytes()) for _, view in slices], rows)
            changed = {**rows[12], 'score': 3, 'body': {'text': 'Synthetic correction'}}
            fragments = [(key, view.tobytes()) for key, view in slices if key[1] not in (rows[12]['assertion_id'], rows[50]['assertion_id'])]
            fragments.append(((-3, changed['assertion_id']), self.encode([changed])[1:-1]))
            merged = b'[' + b','.join(value for _, value in sorted(fragments)) + b']'
            expected = sorted([r for r in rows if r['assertion_id'] not in (rows[12]['assertion_id'], rows[50]['assertion_id'])] + [changed], key=lambda r: (-r['score'], r['assertion_id']))
            self.assertEqual(merged, self.encode(expected))

    def test_byte_budget_and_unsupported_values_decline_without_new_identity(self):
        rows = self.rows();raw = self.encode(rows)
        self.assertIsNone(PackedRecordSlices.capture(raw, rows, max_metadata_bytes=64 * 21 - 1))
        self.assertIsNotNone(PackedRecordSlices.capture(raw, rows, max_metadata_bytes=64 * 21))
        for field, value in [('score', True), ('score', 65536), ('assertion_id', 'legacy-id'), ('assertion_id', 'ABCDEF00-0000-0000-0000-000000000001')]:
            changed = [*rows];changed[1] = {**changed[1], field: value}
            self.assertIsNone(PackedRecordSlices.capture(raw, changed))

    def test_corruption_and_moved_metadata_anchor_reject(self):
        rows = self.rows();raw = self.encode(rows);index = PackedRecordSlices.capture(raw, rows)
        for changed in (raw[:-1], raw + b'x', raw.replace(b'nested', b'broken')):
            with self.assertRaises(ValueError):list(index.scan(changed))
        for changed in (replace(index, metadata=b'x' * len(index.metadata)), replace(index, count=63), replace(index, raw_digest=b'x' * 32)):
            with self.assertRaises(ValueError):list(changed.scan(raw))
        self.assertIsNone(PackedRecordSlices.capture(raw.replace(b'1', b'2', 1), rows))
        self.assertIsNone(PackedRecordSlices.capture(raw, list(reversed(rows))))

    def test_later_bad_boundary_exposes_no_partial_records(self):
        rows=self.rows();raw=self.encode(rows);index=PackedRecordSlices.capture(raw,rows)
        metadata=bytearray(index.metadata);metadata[21:24]=b'\0\0\0'
        broken=replace(index,metadata=bytes(metadata),anchor=())
        with self.assertRaises(ValueError):next(broken.scan(raw))
        for broken in (replace(index,anchor=None),replace(index,raw_digest=bytearray(index.raw_digest))):
            with self.assertRaises(ValueError):next(broken.scan(raw))
