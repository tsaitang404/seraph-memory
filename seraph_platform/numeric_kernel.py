"""Host-only optional arithmetic backend; no authority or knowledge cache."""
from importlib import import_module
import math
from types import BuiltinFunctionType


class NativeNumericKernel:
    """Explicit construction requires the package's compiled binary64 helper.

    The caller must first run the native authorization, source, model-space,
    digest and normalization checks. This object is only arithmetic; it cannot
    make an unchecked vector eligible or prove a cached result current.
    """
    def __init__(self):
        try:
            module=import_module('seraph_platform._numeric_products')
        except ImportError as exc:
            raise ValueError('The packaged native numeric backend is unavailable.') from exc
        function=getattr(module,'dot',None)
        if (type(getattr(module,'KERNEL_ABI',None)) is not int or module.KERNEL_ABI!=1
                or getattr(module,'ARITHMETIC',None)!='rounded-products-python-fsum/1'
                or type(function) is not BuiltinFunctionType
                or function.__module__!='seraph_platform._numeric_products'):
            raise ValueError('The packaged native numeric backend contract differs.')
        self._dot=function

    def score(self,left,right):
        value=self._dot(left,right)
        if type(value) is not float or not math.isfinite(value):
            raise ValueError('The native numeric backend returned an invalid score.')
        return max(-1.,min(1.,value))
