"""Compile to private project artifacts; no package build or installation."""
import importlib.util
import json
from pathlib import Path
import shutil
import struct
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import patch
from scripts.build_numeric_kernel import build,ROOT

class NumericKernelBuildTests(unittest.TestCase):
    def test_external_output_is_rejected_before_creation(self):
        with self.assertRaises(ValueError):build(ROOT.parent/'outside-native-build')

    @unittest.skipUnless(shutil.which('cc'),'Local native compiler required')
    def test_compiled_module_loads_through_host_contract_and_failed_build_preserves_it(self):
        scratch=ROOT/'artifacts/numeric-kernel-build';scratch.mkdir(parents=True,exist_ok=True)
        with tempfile.TemporaryDirectory(dir=scratch) as directory:
            with patch.dict('os.environ',{'CC':'cc','CFLAGS':'-O2 -Wall -Wextra -Werror','CPPFLAGS':'','LDFLAGS':''}):
                path=build(Path(directory));before=path.read_bytes()
            spec=importlib.util.spec_from_file_location('seraph_platform._numeric_products',path)
            module=importlib.util.module_from_spec(spec);spec.loader.exec_module(module)
            from seraph_platform.numeric_kernel import NativeNumericKernel
            with patch('seraph_platform.numeric_kernel.import_module',return_value=module):kernel=NativeNumericKernel()
            vector=memoryview(struct.pack('<2d',1.,-0.)).cast('d')
            self.assertEqual(kernel.score((1.,0.),vector),1.)
            with patch.dict('os.environ',{'CC':'/nonexistent-seraph-compiler'}):
                with self.assertRaises(FileNotFoundError):build(Path(directory))
            self.assertEqual(path.read_bytes(),before)
            self.assertEqual(list(Path(directory).iterdir()),[path])

    @unittest.skipUnless(shutil.which('cc'),'Local native compiler required')
    def test_actual_binary_boundary_and_lifetimes_in_isolated_process(self):
        scratch=ROOT/'artifacts/numeric-kernel-build';scratch.mkdir(parents=True,exist_ok=True)
        with tempfile.TemporaryDirectory(dir=scratch) as directory:
            with patch.dict('os.environ',{'CC':'cc','CFLAGS':'-O2 -Wall -Wextra -Werror','CPPFLAGS':'','LDFLAGS':''}):
                path=build(Path(directory))
            code='''
import gc,importlib.util,json,math,random,struct,sys
spec=importlib.util.spec_from_file_location('seraph_platform._numeric_products',sys.argv[1])
native=importlib.util.module_from_spec(spec);spec.loader.exec_module(native)
class Evil:
    calls=0
    def __float__(self):self.calls+=1;raise AssertionError('Unexpected callback')
    def __iter__(self):self.calls+=1;raise AssertionError('Unexpected callback')
evil=Evil();left=[1.,0.];payload=struct.pack('<2d',1.,-0.);view=memoryview(payload).cast('d')
released=memoryview(payload).cast('d');released.release()
bad=[(evil,view),(left,evil),([],[]),([True,0.],view),([1,0],view),([evil,0.],view),
     ([float('nan'),0.],view),([float('inf'),0.],view),([2.,0.],view),(left,[evil,0.]),
     (left,[float('nan'),0.]),(left,[float('inf'),0.]),(left,[2.,0.]),(left,[1.]),
     (left,memoryview(bytearray(payload)).cast('d')),
     (left,memoryview(bytearray(payload)).cast('d').toreadonly()),(left,memoryview(payload)),
     (left,memoryview(payload).cast('d',shape=[1,2])),
     (left,memoryview(struct.pack('<4d',1.,0.,0.,0.)).cast('d')[::2]),
     ([0.]*65537,[0.]*65537),(left,released)]
for a,b in bad:
    try:native.dot(a,b)
    except (ValueError,TypeError,BufferError):pass
    else:raise AssertionError('Invalid input accepted')
assert evil.calls==0
owners=(left,payload,view);before=[sys.getrefcount(v) for v in owners]
for _ in range(2000):assert native.dot(left,view)==1.
gc.collect();assert before==[sys.getrefcount(v) for v in owners]
original=math.fsum
def fail(values):raise RuntimeError('Synthetic failure')
math.fsum=fail
try:
    for _ in range(200):
        try:native.dot(left,view)
        except RuntimeError:pass
        else:raise AssertionError('Exception swallowed')
finally:math.fsum=original
gc.collect();assert before==[sys.getrefcount(v) for v in owners]
def mutate(values):left.clear();return sum(values)
math.fsum=mutate
try:assert native.dot(left,view)==1.
finally:math.fsum=original
rng=random.Random(9482)
for n in range(300):
    dims=(2,17,128,1536)[n%4]
    def vector():
        raw=[math.ldexp(rng.uniform(-1,1),rng.randrange(-900,900)) for _ in range(dims)]
        norm=math.hypot(*raw);return [v/norm for v in raw]
    a=vector();b=vector();b[0]=-0.
    expected=math.fsum(x*y for x,y in zip(a,b)).hex()
    assert native.dot(a,b).hex()==expected
    assert native.dot(tuple(a),memoryview(struct.pack('<'+str(dims)+'d',*b)).cast('d')).hex()==expected
print(json.dumps(dict(invalid_cases=len(bad),arithmetic_cases=300,success_lifetimes=2000,error_lifetimes=200)))
'''
            result=subprocess.run([sys.executable,'-I','-B','-c',code,str(path)],
                                  capture_output=True,text=True,timeout=30)
            self.assertEqual(result.returncode,0,result.stderr[-1200:])
            self.assertEqual(json.loads(result.stdout),dict(invalid_cases=21,arithmetic_cases=300,
                             success_lifetimes=2000,error_lifetimes=200))
