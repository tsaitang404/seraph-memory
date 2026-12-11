"""Endpoint partition invariants independent of database mutation/authorization."""
import copy
import unittest

from seraph_platform.core import PlatformError
from seraph_platform.entity_split_routes import partition_routes


class SplitRouteTests(unittest.TestCase):
    def setUp(self):
        self.records = [dict(assertion_id='a', revision=2, body=dict(
            subject_id='mixed', object_entity_id='mixed', qualifiers={'tags': ['original']})),
            dict(assertion_id='b', revision=3, body=dict(subject_id='mixed', object_entity_id='other'))]
        self.routes = [self.route('a', 2, 'subject_id', 'host'),
                       self.route('a', 2, 'object_entity_id', 'service'),
                       self.route('b', 3, 'subject_id', 'mixed')]

    def route(self, key, version, field, target):
        return dict(assertion_id=key, expected_revision=version, field=field, target_entity_id=target)

    def run_plan(self, **overrides):
        args = dict(source_entity_id='mixed', target_entity_ids=['host', 'service'],
                    assertions=self.records, routes=self.routes)
        args.update(overrides)
        return partition_routes(**args)

    def rejected(self, code, **overrides):
        with self.assertRaises(PlatformError) as error:
            self.run_plan(**overrides)
        self.assertEqual(error.exception.code, code)

    def test_self_relation_endpoints_can_move_independently_and_other_relation_retains(self):
        plan = self.run_plan()
        self.assertEqual(len(plan['changes']), 1)
        body = plan['changes'][0]['body']
        self.assertEqual((body['subject_id'], body['object_entity_id']), ('host', 'service'))
        self.assertFalse(plan['execution_available'])
        self.assertFalse(plan['authorization_granted'])
        self.assertFalse(plan['source_redirect_created'])

    def test_input_order_does_not_change_canonical_plan(self):
        self.assertEqual(self.run_plan(), self.run_plan(
            assertions=list(reversed(self.records)), routes=list(reversed(self.routes)),
            target_entity_ids=['service', 'host']))

    def test_input_and_result_nested_content_are_independent(self):
        before = copy.deepcopy(self.records)
        plan = self.run_plan()
        plan['changes'][0]['body']['qualifiers']['tags'].append('client edit')
        self.assertEqual(self.records, before)

    def test_missing_endpoint_is_not_implicitly_retained(self):
        self.rejected('SPLIT_ASSIGNMENT_REQUIRED', routes=self.routes[:-1])

    def test_duplicate_assignment_rejected_even_if_identical(self):
        self.rejected('INPUT_INVALID', routes=self.routes + [self.routes[0]])

    def test_unlisted_destination_and_unrelated_endpoint_rejected(self):
        for route in (self.route('a', 2, 'subject_id', 'new'),
                      self.route('b', 3, 'object_entity_id', 'host'),
                      self.route('absent', 2, 'subject_id', 'host')):
            self.rejected('INPUT_INVALID', routes=[route] + self.routes[1:])

    def test_stale_version_and_boolean_revision_rejected(self):
        for version, code in ((1, 'REVISION_CONFLICT'), (True, 'INPUT_INVALID')):
            self.rejected(code, routes=[self.route('a', version, 'subject_id', 'host')] + self.routes[1:])

    def test_empty_or_unused_target_and_duplicate_inventory_rejected(self):
        self.rejected('SPLIT_ASSIGNMENT_REQUIRED', target_entity_ids=['host', 'service', 'unused'])
        self.rejected('INPUT_INVALID', assertions=self.records + [self.records[0]])
        self.rejected('SPLIT_ASSIGNMENT_REQUIRED', assertions=[], routes=[])

    def test_exact_ids_targets_and_fields_required(self):
        for targets in (['host', 'host'], ['mixed'], [], [' host', 'service']):
            self.rejected('INPUT_INVALID', target_entity_ids=targets)
        self.rejected('INPUT_INVALID', source_entity_id=' mixed')
        self.rejected('INPUT_INVALID', routes=[self.route('a', 2, [], 'host')])

    def test_oversized_inventory_and_total_payload_fail_without_partial_plan(self):
        self.rejected('SPLIT_PLAN_LIMIT', assertions=[self.records[0]] * 1001)
        records = copy.deepcopy(self.records)
        records[0]['body']['text'] = 'x' * 1_000_001
        self.rejected('INPUT_TOO_LARGE', assertions=records)

    def test_unknown_route_fields_and_non_json_body_rejected(self):
        route = dict(self.routes[0], create_entity=True)
        self.rejected('INPUT_INVALID', routes=[route] + self.routes[1:])
        records = copy.deepcopy(self.records)
        records[0]['body']['value'] = float('nan')
        self.rejected('INPUT_INVALID', assertions=records)

    def test_alias_endpoint_requires_explicit_choice_and_can_retain_exact_member(self):
        records = copy.deepcopy(self.records)
        records[1]['body']['subject_id'] = 'alias'
        routes = copy.deepcopy(self.routes)
        routes[-1]['target_entity_id'] = 'alias'
        plan = self.run_plan(assertions=records, routes=routes, source_component_ids=['alias', 'mixed'])
        self.assertEqual(len(plan['changes']), 1)
        self.assertEqual(plan['source_component_ids'], ['alias', 'mixed'])
        self.rejected('SPLIT_ASSIGNMENT_REQUIRED', assertions=records, routes=routes[:-1],
                      source_component_ids=['alias', 'mixed'])

    def test_component_members_cannot_be_destinations_or_fabricated_retention_targets(self):
        self.rejected('INPUT_INVALID', source_component_ids=['mixed', 'host'])
        routes = copy.deepcopy(self.routes)
        routes[-1]['target_entity_id'] = 'alias'
        self.rejected('INPUT_INVALID', source_component_ids=['mixed', 'alias'], routes=routes)

    def test_component_membership_requires_source_unique_exact_ids(self):
        for members in ([], ['other'], ['mixed', 'mixed'], ['mixed', ' alias']):
            self.rejected('INPUT_INVALID', source_component_ids=members)


if __name__ == '__main__':
    unittest.main()
