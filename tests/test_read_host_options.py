"""Startup options reach native readers; invalid combinations do not open data."""
from contextlib import redirect_stderr
from io import StringIO
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch
import unittest
from seraph_platform import service,web_server
from seraph_platform.read_payload_index import ReadPayloadIndex
from seraph_platform.read_evidence_index import ReadEvidenceIndex
import test_platform_service as fixtures


class ReadHostOptionsTests(unittest.TestCase):
    def test_invalid_combinations_fail_before_database_or_account_access(self):
        for module,base in ((service,['--database','missing','--credentials','missing']),
                            (web_server,['serve','--database','missing'])):
            for flags in (['--enable-prepared-bodies'],['--enable-l2-source-refresh'],
                          ['--read-connections','1','--enable-l2-source-refresh','--enable-lexical-index']):
                with self.subTest(entry=module.__name__,flags=flags),redirect_stderr(StringIO()):
                    with patch('seraph_platform.core.PlatformStore',side_effect=AssertionError('No database access')),patch.object(web_server,'PlatformStore',side_effect=AssertionError('No database access')):
                        with self.assertRaises(SystemExit) as error:module.main(base+flags)
                    self.assertEqual(error.exception.code,2)

    def test_both_entrypoints_keep_defaults_and_forward_explicit_flags_to_native_pool(self):
        f=fixtures.ServiceTests();f.setUp();self.addCleanup(f.doCleanups);f.stop()
        source=f.store.record_source(f.owner,f.scope,system='fixture',external_id='host-options',content='Synthetic option source',operation_id='host-source')
        f.store.create_assertion(f.owner,f.scope,body={'text':'Synthetic option knowledge'},source_id=source['source_id'],source_revision=1,operation_id='host-fact')
        ReadPayloadIndex(f.store).rebuild();ReadEvidenceIndex(f.store).rebuild()
        credential=f.service.credentials[0]
        arguments={'scope_id':f.scope,'query':'Synthetic','layer':'L2','limit':50}
        expected=f.service.call(credential,'memory_search',arguments)
        for module,factory,base in (
            (service,'local_server',['--database',str(Path(f.temp.name)/'db'),'--credentials','unused']),
            (web_server,'website',['serve','--database',str(Path(f.temp.name)/'db'),'--accounts',str(Path(f.temp.name)/'accounts.db'),'--origin','https://seraph.example'])):
            for enabled in (False,True):
                seen=[]
                def inspect_host(host,*args,**kwargs):
                    seen.append(True)
                    self.assertEqual(host.prepared_bodies,enabled);self.assertEqual(host.l2_source_refresh,enabled)
                    actual=host.call(credential,'memory_search',arguments)
                    self.assertEqual(actual,expected)
                    if enabled:
                        self.assertIsNotNone(host.read_pool)
                        reader,child=host.read_pool._idle[0]
                        self.assertTrue(child.prepared_bodies);self.assertTrue(child.l2_source_refresh)
                        self.assertEqual(child.retrieval._source_refresh.statistics()['captures'],1)
                        self.assertEqual(host.call(credential,'memory_search',arguments),expected)
                        self.assertEqual(child.retrieval._source_refresh.statistics()['hits'],1)
                        self.assertEqual(reader.db.total_changes,0)
                    else:self.assertIsNone(host.read_pool)
                    return SimpleNamespace(server_close=lambda:host.read_pool.close() if host.read_pool else None)
                flags=['--read-connections','1','--enable-prepared-bodies','--enable-l2-source-refresh'] if enabled else []
                with self.subTest(entry=module.__name__,enabled=enabled),patch.object(module,factory,side_effect=inspect_host),patch.object(module,'_serve_until_signal'),patch.object(service,'load_credentials',return_value=f.service.credentials):
                    self.assertIn(module.main(base+flags),(None,0))
                self.assertEqual(seen,[True])
