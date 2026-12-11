"""Exact output/rejection equivalence of native numeric vector validation."""
from decimal import Decimal
import math
import random
import unittest
from seraph_platform import PlatformError
from seraph_platform.vectors import unit_vector


def reference(values,dimensions):
    try:
        if not isinstance(values,list) or len(values)!=dimensions or any(type(v) not in (int,float) or not math.isfinite(v) for v in values):
            raise ValueError()
        norm=math.hypot(*values)
        if not math.isfinite(norm) or norm<=0:raise ValueError()
        return [value/norm for value in values]
    except (ValueError,OverflowError):
        raise PlatformError('VECTOR_INVALID','Reference rejection')


class VectorNormalizationTests(unittest.TestCase):
    def compare(self,values,dimensions):
        try:expected=reference(values,dimensions)
        except PlatformError as error:
            with self.assertRaises(PlatformError) as result:unit_vector(values,dimensions)
            self.assertEqual(result.exception.code,error.code)
        else:
            actual=unit_vector(values,dimensions)
            self.assertEqual(actual,expected)
            # Includes the sign of zero and exact floating-point bits.
            self.assertEqual([value.hex() for value in actual],[value.hex() for value in expected])

    def test_invalid_types_dimensions_zero_nonfinite_and_overflow(self):
        class NumericSubclass(float):pass
        for values,dimensions in ((None,2),((1.,2.),2),([],0),([0.,-0.],2),([1.],2),
                                  ([True,1.],2),([False,1.],2),(['1',2],2),([None,2],2),
                                  ([[1],2],2),([{},2],2),([Decimal('1'),2],2),
                                  ([NumericSubclass(1),2],2),([10**1000,1],2)):
            with self.subTest(values=repr(values)[:80]):self.compare(values,dimensions)
        for value in (math.nan,math.inf,-math.inf):
            for values in ([value,1.],[value,math.inf],[1.,value]):self.compare(values,2)

    def test_extreme_and_dense_numeric_outputs_are_bit_exact(self):
        for values in ([1e308,1e-308],[5e-324,-5e-324],[-0.,1.],
                       [2**1000,-2**1000],[1.]*1536,[1.,-1.]*768):
            self.compare(values,len(values))
        randomizer=random.Random(94731)
        for _ in range(300):
            values=[randomizer.choice((randomizer.randint(-100000,100000),
                                      randomizer.uniform(-1,1)*10.**randomizer.randint(-320,308)))
                    for _ in range(randomizer.randint(1,128))]
            self.compare(values,len(values))
