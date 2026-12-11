"""Web host gates default off; existing references are explicitly supplied."""
import unittest
from contextlib import redirect_stderr
from io import StringIO
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch
from seraph_platform import web_server
import test_platform_service as fixtures


class TriliumWebOptionsTests(unittest.TestCase):
 def test_invalid_combinations_do_not_open_knowledge_or_accounts(self):
  for args in (['serve','--enable-trilium-write'],['serve','--enable-trilium-read'],
               ['user-add','--trilium-secrets','not-accessed']):
   with (self.subTest(args=args),redirect_stderr(StringIO()),patch.object(web_server,'PlatformStore',side_effect=AssertionError('No data access')),
        patch.object(web_server,'WebAccounts',side_effect=AssertionError('No account access'))):
    with self.assertRaises(SystemExit) as error:web_server.main(args)
    self.assertEqual(error.exception.code,2)

 def test_default_read_and_write_modes_reach_native_service_without_credential_fallback(self):
  f=fixtures.ServiceTests();self.addCleanup(f.doCleanups);f.setUp();f.stop()
  base=['serve','--database',str(Path(f.temp.name)/'db'),'--accounts',str(Path(f.temp.name)/'web-host.db'),'--origin','https://seraph.example']
  for read,write in ((False,False),(True,False),(True,True)):
   seen=[]
   def inspect(service,*args,**kwargs):
    seen.append(True);self.assertEqual(service.trilium_identity_delivery.read_enabled,read)
    self.assertEqual(service.trilium_identity_delivery.write_enabled,write)
    if read:
     self.assertEqual(service.trilium_identity_delivery.resolver('secret://synthetic-existing'),'synthetic-fixture-only-value')
     self.assertIsNone(service.trilium_identity_delivery.resolver('secret://missing'))
    else:self.assertIsNone(service.trilium_identity_delivery.resolver)
    self.assertIsNone(service.gateway_router._resolver)
    return SimpleNamespace(server_close=lambda:None)
   flags=(['--enable-trilium-read','--trilium-secrets','explicit-reference-map'] if read else [])+(['--enable-trilium-write'] if write else [])
   with (self.subTest(read=read,write=write),patch.object(web_server,'website',side_effect=inspect),patch.object(web_server,'_serve_until_signal'),
        patch('seraph_platform.service.load_secret_map',return_value={'secret://synthetic-existing':'synthetic-fixture-only-value'}) as loaded):
    self.assertEqual(web_server.main(base+flags),0);self.assertEqual(loaded.call_count,1 if read else 0)
   self.assertEqual(seen,[True])
