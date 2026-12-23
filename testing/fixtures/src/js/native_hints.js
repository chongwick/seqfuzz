function hot(a, b) { return a + b; }
__native_PrepareFunctionForOptimization(hot);
hot(1, 2);
__native_OptimizeFunctionOnNextCall(hot);
assertEquals(3.5, hot(1, 2.5));
__native_DeoptimizeFunction(hot);
