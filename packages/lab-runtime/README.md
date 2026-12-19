# lab-runtime

`src/index.ts` exports the dependency-free strict `readResult(Uint8Array)` reader
for MenuMotion canonical stored NPZ results. It returns metadata and named columns as
`Float64Array | string[]`; no decompression, NumPy or browser-specific stream API
is needed.

Run `node --experimental-strip-types --test packages/lab-runtime/tests/results.test.ts`
from the repository root on Node 24, or use root `pnpm test`.

The checked-in fixture is produced by the Python canonical result builder and
compared byte-for-byte in Python tests. See
[Local canonical results](../../docs/subsystems/Local_Canonical_Results.md) for the API,
format, lifecycle and live integration command. The lab shell and data explorer
UI are the separate Task 4.7 scope.
