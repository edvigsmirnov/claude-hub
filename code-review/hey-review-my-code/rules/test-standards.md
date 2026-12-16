# Test standards

Every test written or changed meets these criteria, in any language and framework. Follow the repository's own test
layout, runner and helpers.

1. **Contract**: assert through the interface callers use: the result first, then a follow-up public read. Read
   storage only when nothing public shows the effect. Never pin internal structure.
2. **Paths**: cover the changed behaviour's valid inputs, rejections, boundaries and input errors. A test never
   expects a crash or a wrong value; report the bug instead.
3. **Fakes**: fake only external boundaries (third-party services, network, clock); real code inside them. Prefer
   the real code when it is fast and deterministic, a fake over a mock, and check calls on a double only when no
   state shows the effect. Time is set as data, never waited for.
4. **Determinism**: no sleeps, unseeded randomness, wall-clock or test-order dependence: wait on a condition or
   callback, never a fixed delay, and compare unordered results as sets. Run new and changed tests alone, twice, and
   in shuffled order where the runner supports it. A flaky test is fixed, not skipped or deleted.
5. **Isolation**: shared state (files, database, environment variables, globals, caches) is restored by cleanup that
   runs even when the test fails. A test writes only its own data.
6. **Data**: a test creates the data it needs: no magic ids, no blind first-element picks. Each selection is
   guarded, so an empty result fails instead of passing.
7. **Focus**: one behaviour per test; variations go through the runner's parametrisation. The name states the
   behaviour, the condition and the outcome.
8. **Shape**: arrange, one visible action, assert. Loops and conditions never decide which assertions run. Expected
   values are visible in the test.
9. **Helpers**: test helpers check what they read before using it and fail with a clear message. A validation
   helper asserts one fact about its input.
10. **Assertions**: exact expected values derived from the input or prior state, not "not empty" or "is a number".
    A failure shows the expected value, the actual value and the case: an equality assertion, not a truth check on a
    comparison; structured values, not their printed form. A new test fails when the behaviour it covers breaks:
    check it once against the code before the change or with the code deliberately broken. A skip states its
    environment reason.
11. **Setup**: setup builds only what its tests use. Measure suite time when a change adds slow setup.
