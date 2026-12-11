"""Public partition commands share native transactions and verified history."""
import unittest
from unittest.mock import patch
from seraph_platform import PlatformError
from seraph_platform.entity_split_commands import EntitySplitCommands, APPLY, UNDO, native_id
import test_entity_split_core as fixtures


class SplitCommandTests(unittest.TestCase):
    def setUp(self):
        self.h = h = fixtures.SplitCoreTests()
        h.setUp()
        self.addCleanup(h.doCleanups)
        self.f, self.store = h.f, h.store
        self.api = EntitySplitCommands(self.store)
        self.plan = self.preview()

    def preview(self):
        return self.api.preview(self.f.admin, self.f.scope, source_entity_id=self.h.h.ids[0],
            expected_source_revision=1, targets=self.h.targets, routes=self.h.routes, support_reviews=self.h.reviews)

    def apply(self, **kw):
        args = dict(source_entity_id=self.h.h.ids[0], expected_source_revision=1, targets=self.h.targets,
                    routes=self.h.routes, support_reviews=self.h.reviews, plan_digest=self.plan['plan_digest'],
                    reason='Synthetic public partition', operation_id='public-split', confirm_split=True)
        args.update(kw)
        return self.api.apply(self.f.admin, self.f.scope, **args)

    def undo_plan(self):
        return self.api.compensation_preview(self.f.admin, self.f.scope, original_operation_id='public-split')

    def undo(self, plan, **kw):
        args = dict(original_operation_id='public-split', plan_digest=plan['plan_digest'],
                    reason='Synthetic public undo', operation_id='public-undo', confirm_compensation=True)
        args.update(kw)
        return self.api.compensate(self.f.admin, self.f.scope, **args)

    def test_public_plan_is_readonly_and_core_digest_cannot_authorize(self):
        before = self.h.snapshot()
        self.assertTrue(self.preview()['execution_available'])
        self.assertNotEqual(self.plan['plan_digest'], self.plan['core_plan_digest'])
        with self.assertRaises(PlatformError) as error:
            self.apply(plan_digest=self.plan['core_plan_digest'])
        self.assertEqual(error.exception.code, 'REVISION_CONFLICT')
        self.assertEqual(before, self.h.snapshot())

    def test_apply_get_paginated_history_undo_and_both_exact_retries(self):
        result = self.apply()
        self.assertEqual(result['schema'], APPLY)
        before = self.h.snapshot()
        self.assertEqual(result, self.apply())
        self.assertEqual(self.api.get(self.f.admin, self.f.scope, operation_id='public-split')['record'], result)
        self.assertEqual(before, self.h.snapshot())
        plan = self.undo_plan()
        self.assertTrue(plan['execution_available'])
        undone = self.undo(plan)
        self.assertEqual(undone['schema'], UNDO)
        before = self.h.snapshot()
        self.assertEqual(undone, self.undo(plan))
        self.assertEqual(self.api.get(self.f.admin, self.f.scope, operation_id='public-undo')['record'], undone)
        page = self.api.list(self.f.admin, self.f.scope, limit=1)
        self.assertEqual(page['items'], [result])
        self.assertTrue(page['has_more'])
        self.assertEqual(self.api.list(self.f.admin, self.f.scope, after=page['next_after'])['items'], [undone])
        self.assertEqual(before, self.h.snapshot())

    def test_late_public_event_failure_rolls_back_native_split_and_receipts(self):
        before = self.h.snapshot()
        native = self.store._event
        def event(*args, **kw):
            if args[1] == 'entity_split_command':
                raise RuntimeError('Synthetic public event failure')
            return native(*args, **kw)
        with patch.object(self.store, '_event', side_effect=event), self.assertRaises(RuntimeError):
            self.apply()
        self.assertEqual(before, self.h.snapshot())

    def test_later_correction_blocks_public_undo_without_hiding_history(self):
        result = self.apply()
        plan = self.undo_plan()
        claim = self.h.h.claim['assertion_id']
        body = self.store.get_assertion(self.f.admin, self.f.scope, claim)['body']
        body['text'] = 'Later human correction'
        self.store.revise_assertion(self.f.admin, self.f.scope, claim, body=body,
            source_id=self.h.h.evidence['source_id'], source_revision=1, expected_revision=2,
            reason='Synthetic correction', operation_id='later-correction')
        self.assertFalse(self.undo_plan()['execution_available'])
        before = self.h.snapshot()
        with self.assertRaises(PlatformError):
            self.undo(plan)
        self.assertEqual(before, self.h.snapshot())
        self.assertEqual(self.api.get(self.f.admin, self.f.scope, operation_id='public-split')['record'], result)

    def test_missing_child_receipt_rejects_historical_success(self):
        self.apply()
        child = native_id(APPLY, self.f.admin.principal_id, 'public-split')
        self.store.db.execute('DROP TRIGGER immutable_operations_update')
        self.store.db.execute("UPDATE operations SET result_json='{}' WHERE operation_id=?", (child,))
        with self.assertRaises(PlatformError):
            self.api.get(self.f.admin, self.f.scope, operation_id='public-split')

    def test_changed_retry_inputs_and_missing_confirmation_are_rejected(self):
        self.apply()
        for args, code in ((dict(reason='Changed'), 'OPERATION_REUSED'),
                           (dict(confirm_split=False), 'REVIEW_CONFIRMATION_REQUIRED')):
            with self.assertRaises(PlatformError) as error:
                self.apply(**args)
            self.assertEqual(error.exception.code, code)

    def test_public_parent_receipt_failure_rolls_back_native_children(self):
        import sqlite3
        self.store.db.execute("CREATE TRIGGER synthetic_public_split BEFORE INSERT ON operations WHEN NEW.operation_id='public-split' BEGIN SELECT RAISE(ABORT,'synthetic'); END")
        before = self.h.snapshot()
        with self.assertRaises(sqlite3.IntegrityError):
            self.apply()
        self.assertEqual(before, self.h.snapshot())

    def test_public_undo_event_failure_rolls_back_native_compensation(self):
        self.apply()
        plan = self.undo_plan()
        before = self.h.snapshot()
        native = self.store._event
        def event(*args, **kw):
            if args[1] == 'entity_split_command':
                raise RuntimeError('Synthetic public undo event failure')
            return native(*args, **kw)
        with patch.object(self.store, '_event', side_effect=event), self.assertRaises(RuntimeError):
            self.undo(plan)
        self.assertEqual(before, self.h.snapshot())
        self.assertTrue(self.undo(plan)['compensation_applied'])

    def test_other_admin_compensation_preserves_original_actor_binding(self):
        from seraph_platform import Session
        self.apply()
        other = Session(self.store.provision_principal(self.f.admin, 'Public second reviewer', admin=True))
        args = dict(original_operation_id='public-split', original_principal_id=self.f.admin.principal_id)
        plan = self.api.compensation_preview(other, self.f.scope, **args)
        self.assertTrue(plan['execution_available'])
        result = self.api.compensate(other, self.f.scope, **args, plan_digest=plan['plan_digest'],
            reason='Synthetic public second reviewer', operation_id='other-public-undo', confirm_compensation=True)
        self.assertEqual(self.api.get(self.f.admin, self.f.scope, operation_id='other-public-undo',
            original_principal_id=other.principal_id)['record'], result)

    def test_real_http_mcp_roundtrip_and_read_credential_write_rejection(self):
        import hashlib, http.client, json, secrets, threading
        from seraph_platform.service import ToolService, Credential, local_server
        tokens = [secrets.token_urlsafe(32) for _ in range(2)]
        credentials = [Credential(hashlib.sha256(token.encode()).hexdigest(), self.f.admin.principal_id,
            frozenset({self.f.scope}), self.store.clock()+60, permissions=frozenset(rights))
            for token, rights in zip(tokens, ({'read', 'write', 'accept', 'admin'}, {'read', 'admin'}))]
        service = ToolService(self.store, credentials)
        server = local_server(service)
        thread = threading.Thread(target=server.serve_forever, kwargs={'poll_interval': .01}, daemon=True)
        thread.start()
        def call(index, name, arguments, *, mcp=False):
            connection = http.client.HTTPConnection('127.0.0.1', server.server_port, timeout=10)
            try:
                args = dict(scope_id=self.f.scope, **arguments)
                body = dict(jsonrpc='2.0', id=1, method='tools/call', params=dict(name=name, arguments=args)) if mcp else dict(name=name, arguments=args)
                connection.request('POST', '/mcp' if mcp else '/v1/tools/call', body=json.dumps(body),
                    headers={'Authorization': 'Bearer '+tokens[index], 'Content-Type': 'application/json', 'Accept': 'application/json, text/event-stream'})
                response = connection.getresponse()
                value = json.loads(response.read())
                self.assertEqual(response.getheader('Cache-Control'), 'no-store')
                return response.status, value
            finally:
                connection.close()
        try:
            args = dict(source_entity_id=self.h.h.ids[0], expected_source_revision=1, targets=self.h.targets,
                        routes=self.h.routes, support_reviews=self.h.reviews)
            status, identity = call(1, 'entity_split_identity_preview', {k:args[k] for k in ('source_entity_id','expected_source_revision','targets')})
            self.assertEqual(status, 200)
            self.assertFalse(identity['result']['execution_available'])
            status, response = call(1, 'entity_split_preview', args)
            self.assertEqual(status, 200)
            plan = response['result']
            self.assertTrue(plan['execution_available'])
            args.update(plan_digest=plan['plan_digest'], reason='Synthetic HTTP split', operation_id='http-split', confirm_split=True)
            before = self.h.snapshot()
            _, response = call(1, 'entity_split_apply', args)
            self.assertEqual(response['error'], 'INSUFFICIENT_SCOPE')
            self.assertEqual(before, self.h.snapshot())
            status, response = call(0, 'entity_split_apply', args, mcp=True)
            self.assertEqual(status, 200)
            self.assertFalse(response['result']['isError'])
            result = json.loads(response['result']['content'][0]['text'])
            self.assertEqual(result['schema'], APPLY)
            _, response = call(1, 'entity_split_get', dict(operation_id='http-split'))
            self.assertEqual(response['result']['record'], result)
            _, response = call(1, 'entity_split_compensation_preview', dict(original_operation_id='http-split'))
            self.assertTrue(response['result']['execution_available'])
            _, response = call(0, 'entity_split_compensate', dict(original_operation_id='http-split',
                plan_digest=response['result']['plan_digest'], reason='Synthetic HTTP undo', operation_id='http-undo', confirm_compensation=True))
            self.assertTrue(response['result']['compensation_applied'])
            self.assertNotIn('memory original claim', json.dumps(response))
        finally:
            server.shutdown()
            server.server_close()
            thread.join(5)
            self.assertFalse(thread.is_alive())


if __name__ == '__main__':
    unittest.main()
