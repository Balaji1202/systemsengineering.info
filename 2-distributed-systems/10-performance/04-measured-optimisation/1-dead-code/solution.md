A typical run on a 10-core laptop with Java 25:

```
round 0: used 0.249 ns per item, discarded 0.008 ns per item
round 1: used 0.235 ns per item, discarded 0.000 ns per item
round 2: used 0.236 ns per item, discarded 0.000 ns per item
round 3: used 0.235 ns per item, discarded 0.000 ns per item
round 4: used 0.236 ns per item, discarded 0.000 ns per item
```

The discarded loop takes no time at all. Once `discarded` is compiled, the JIT sees that `total` is never read and has no side effects, so it removes the whole loop. The method body is empty, and you're timing 1,000 calls to nothing. In round 0 it still costs a little because part of it ran before the compiled version was ready.

Even 0.24 ns per item for the `used` loop is suspiciously fast (under one clock cycle): the JIT unrolled and vectorized the loop. That number is real for this loop, but it tells you nothing about a loop the JIT can't vectorize.

Protections:

- Return the result from the benchmark method or pass it to JMH's `Blackhole.consume(...)`. In a hand-written harness, add it to a `static` field as `sink` does here and print the field at the end.
- Read inputs from fields set during setup, not constants, so the JIT can't fold the whole computation into a constant.
- Be suspicious of any result that is faster than the hardware can do the work. "Zero" and "under a nanosecond" are both signs that you're measuring the compiler, not your code.
