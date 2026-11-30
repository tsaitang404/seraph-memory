import unittest
from seraph_platform.privacy import credential_like,mask_credential_lines


class PrivacyEgressTests(unittest.TestCase):
    def test_common_bare_key_formats_are_blocked_without_labels(self):
        for value in ['sk-'+('a1b2'*10),'-----BEGIN OPENSSH PRIVATE KEY-----','eyJhbGciOiJub25lIn0.eyJzdWIiOiJmaXh0dXJlIn0.signature']:
            self.assertTrue(credential_like(value))
    def test_private_key_blocks_are_fully_masked_and_unicode_positions_remain_stable(self):
        prefix='中文说明\r\n';block='-----BEGIN PRIVATE KEY-----\r\nU3ludGhldGljLW5ldmVyLXNlbmQ=\r\n-----END PRIVATE KEY-----\r\n';suffix='A harmless fact.\n'
        raw=prefix+block+suffix;masked=mask_credential_lines(raw)
        self.assertEqual(len(masked),len(raw));self.assertNotIn('U3ludGhldGlj',masked)
        self.assertTrue(masked.startswith(prefix));self.assertTrue(masked.endswith(suffix));self.assertEqual(masked.index(suffix),raw.index(suffix))
