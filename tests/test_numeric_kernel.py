"""Host-only loading contract; native numerical boundary has separate probe."""
import importlib
import hashlib
import math
import sys
from types import SimpleNamespace
import unittest
from unittest.mock import patch
from seraph_platform.numeric_kernel import NativeNumericKernel


class NumericKernelTests(unittest.TestCase):
    def test_importing_wrapper_does_not_load_or_require_extension(self):
        import seraph_platform.numeric_kernel as wrapper
        with patch.object(wrapper,'import_module',side_effect=AssertionError('Implicit native load')):
            importlib.reload(wrapper)

    def test_explicit_missing_backend_fails_without_fallback(self):
        with patch('seraph_platform.numeric_kernel.import_module',side_effect=ImportError('missing')):
            with self.assertRaisesRegex(ValueError,'unavailable'):NativeNumericKernel()

    def test_unknown_abi_or_python_callable_is_not_a_native_kernel(self):
        for module in (SimpleNamespace(),SimpleNamespace(KERNEL_ABI=True),
                       SimpleNamespace(KERNEL_ABI=2),
                       SimpleNamespace(KERNEL_ABI=1,ARITHMETIC='other'),
                       SimpleNamespace(KERNEL_ABI=1,ARITHMETIC='rounded-products-python-fsum/1',dot=lambda a,b:0.)):
            with patch('seraph_platform.numeric_kernel.import_module',return_value=module):
                with self.assertRaisesRegex(ValueError,'contract differs'):NativeNumericKernel()

    def test_invalid_arithmetic_output_is_rejected_and_clipping_preserved(self):
        kernel=object.__new__(NativeNumericKernel)
        for bad in (None,True,1,float('nan'),float('inf')):
            kernel._dot=lambda a,b:bad
            with self.assertRaises(ValueError):kernel.score((),())
        for value,expected in ((1.0000000000000002,1.),(-1.0000000000000002,-1.),(-0.,-0.),(.25,.25)):
            kernel._dot=lambda a,b:value
            self.assertEqual(kernel.score((),()).hex(),expected.hex())

    def test_optional_kernel_preserves_native_read_pool_gates(self):
        from test_vector_index import VectorTests
        from seraph_platform import PlatformError
        from seraph_platform.models import ModelConfiguration
        from seraph_platform.numeric_kernel import NativeNumericKernel as CurrentKernel
        from seraph_platform.service import Credential,ToolService
        from seraph_platform.vectors import VectorIndex
        f=VectorTests();f.setUp();self.addCleanup(f.doCleanups)
        f.build();f.build(f.cat,operation='cat-vector')
        calls=[];kernel=object.__new__(CurrentKernel)
        def dot(left,right):
            calls.append(1)
            return math.fsum(a*b for a,b in zip(left,right))
        kernel._dot=dot
        with patch('seraph_platform.numeric_kernel.import_module',side_effect=AssertionError('Default native load')):
            default=VectorIndex(f.store,transport=f.transport)
        self.assertIsNone(default.numeric_kernel)
        with self.assertRaises(ValueError):VectorIndex(f.store,numeric_kernel=lambda a,b:0.)
        credential=Credential(hashlib.sha256(b'synthetic-kernel').hexdigest(),f.agent.principal_id,
                              frozenset({f.scope}),f.store.clock()+300,frozenset({'read'}))
        service=ToolService(f.store,[credential],model_transport=f.transport,read_connections=2,
                            staged_semantic_reads=True,vector_numeric_kernel=kernel)
        self.addCleanup(service.read_pool.close)
        args={'scope_id':f.scope,'query':'dog','use_semantic':True}
        before=f.store.db.total_changes
        self.assertEqual(service.call(credential,'memory_hybrid_search',args),
                         default.hybrid_search(f.agent,f.scope,query='dog',use_semantic=True))
        self.assertEqual(len(calls),2);self.assertEqual(f.store.db.total_changes,before)
        reader,child=service.read_pool._idle[0];self.assertIs(child.vectors.numeric_kernel,kernel)
        self.assertEqual(reader.db.total_changes,0)
        f.store.record_source(f.admin,f.scope,system='test',external_id='1',content='Changed fixture',
                              expected_revision=1,operation_id='changed')
        self.assertEqual([v['assertion_id'] for v in service.call(credential,'memory_hybrid_search',args)['items']],
                         [f.cat['assertion_id']])
        before_calls=len(calls);f.store.set_grants(f.admin,f.agent.principal_id,f.scope,[])
        with self.assertRaises(PlatformError):service.call(credential,'memory_hybrid_search',args)
        self.assertEqual(len(calls),before_calls)
        f.store.set_grants(f.admin,f.agent.principal_id,f.scope,['read'])
        f.values['embedding']['model']='next-space'
        ModelConfiguration(f.store).configure(f.admin,f.scope,values=f.values,expected_revision=1,
                                             reason='Synthetic next space',operation_id='model-next')
        self.assertEqual(service.call(credential,'memory_hybrid_search',args)['semantic_total'],0)
        self.assertEqual(len(calls),before_calls)
