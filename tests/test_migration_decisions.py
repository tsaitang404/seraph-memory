import copy
import unittest
from seraph_platform.migration_decisions import template, validate


class DecisionTests(unittest.TestCase):
    def setUp(self):
        self.report = {'audit': {'instance': 'source-a'},
                       'identity_candidates': [{'review_id': 'note:n', 'title': 'Service'}],
                       'invalid_references': [{'review_id': 'invalid:note:x', 'reason': 'MISSING_ENTITY'}]}
        self.doc = template(self.report)

    def decide(self, key, action, target=None):
        item = next(r for r in self.doc['decisions'] if r['review_id'] == key)
        item.update(action=action, target=target, reviewer='operator', reason='Verified resource identity',
                    evidence_refs=['inventory:stable-resource-id'])
        return item

    def test_template_is_pending_and_deterministic(self):
        self.assertEqual(self.doc, template(copy.deepcopy(self.report)))
        result = validate(self.report, self.doc)
        self.assertEqual(result['pending'], 2)
        self.assertFalse(result['applied'])

    def test_rejects_changed_review_or_source(self):
        changed = copy.deepcopy(self.report)
        changed['identity_candidates'][0]['title'] = 'Other'
        with self.assertRaisesRegex(ValueError, 'REVIEW_CHANGED'): validate(changed, self.doc)
        self.doc['instance'] = 'other'
        with self.assertRaisesRegex(ValueError, 'SOURCE_INSTANCE_CHANGED'): validate(self.report, self.doc)

    def test_requires_complete_unique_coverage(self):
        self.doc['decisions'].pop()
        with self.assertRaisesRegex(ValueError, 'INCOMPLETE_COVERAGE'): validate(self.report, self.doc)
        self.doc = template(self.report)
        self.doc['decisions'].append(self.doc['decisions'][0])
        with self.assertRaisesRegex(ValueError, 'DUPLICATE'): validate(self.report, self.doc)

    def test_binding_resolves_destination_not_audit_uuid(self):
        self.decide('note:n', 'bind_entity', {'legacy_entity_id': '12'})
        calls = []
        def resolve(instance, legacy):
            calls.append((instance, legacy))
            return 'destination-uuid'
        result = validate(self.report, self.doc, resolve)
        self.assertEqual(calls, [('source-a', '12')])
        self.assertEqual(next(r for r in result['items'] if r['review_id']=='note:n')['target_entity_id'], 'destination-uuid')
        with self.assertRaisesRegex(ValueError, 'MISSING'): validate(self.report, self.doc, lambda *_: None)

    def test_rejects_audit_id_or_missing_resolver(self):
        item = self.decide('note:n', 'bind_entity', {'platform_entity_id': 'audit-uuid'})
        with self.assertRaisesRegex(ValueError, 'LEGACY_TARGET_REQUIRED'): validate(self.report, self.doc)
        item['target'] = {'legacy_entity_id': '1'}
        with self.assertRaisesRegex(ValueError, 'RESOLVER_REQUIRED'): validate(self.report, self.doc)

    def test_candidate_name_is_not_approval(self):
        item = self.decide('note:n', 'independent_entity')
        item['evidence_refs'] = []
        with self.assertRaisesRegex(ValueError, 'REVIEW_EVIDENCE_REQUIRED'): validate(self.report, self.doc)
        item['evidence_refs'] = ['inventory:checked']
        result = validate(self.report, self.doc)
        self.assertTrue(next(r for r in result['items'] if r['review_id']=='note:n')['requires_entity_creation'])
        self.assertFalse(result['applied'])

    def test_missing_reference_cannot_be_resurrected_or_redirected(self):
        for action in ('bind_entity', 'supplement', 'independent_entity'):
            self.decide('invalid:note:x', action)
            with self.assertRaisesRegex(ValueError, 'SEPARATE_CORRECTION'): validate(self.report, self.doc)
        self.decide('invalid:note:x', 'historical')
        self.assertEqual(validate(self.report, self.doc)['pending'], 1)

    def test_rejects_unknown_fields_and_evidence_tampering(self):
        self.doc['decisions'][0]['evidence_sha256'] = 'changed'
        with self.assertRaisesRegex(ValueError, 'EVIDENCE_CHANGED'): validate(self.report, self.doc)
        self.doc = template(self.report)
        self.doc['execute'] = True
        with self.assertRaisesRegex(ValueError, 'INVALID_DOCUMENT_FIELDS'): validate(self.report, self.doc)
