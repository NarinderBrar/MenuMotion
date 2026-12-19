# Spike S5 findings (Task 1.8)

Date: 2026-11-09 (local Linux workstation)

## Follow-up: supplemental Linux WebKit and stronger checks

**Task 1.8 remains partial.** The user confirmed Linux only; actual Safari/macOS
remains untested. Playwright WebKit is supplemental evidence, not Safari evidence.
Its user agent includes Macintosh/Safari even on Linux, so platform and engine
metadata in the runner report take precedence over that string.

[Final verification](20261109T133940740175Z.json), repeated from the
[first passing follow-up](20261109T133729111846Z.json):

| Browser                             | OS    | Seven browser checks | Message guards |
| ----------------------------------- | ----- | -------------------- | -------------- |
| Google Chrome 157.0.8103.38         | Linux | Pass                 | Pass           |
| Playwright Firefox 142.0.1          | Linux | Pass                 | Pass           |
| Playwright WebKit 26.0, build v2215 | Linux | Pass                 | Pass           |
| Actual Safari                       | macOS | Not tested           | Not tested     |

The seven checks cover parent DOM isolation, bundled CSS, built worker `pong/42`,
and blocking inline scripts, dynamic code, Blob workers and cross-origin fetch.
Origin/source/schema rejection is checked using injected events on both installed
listeners; real invalid-origin and invalid-schema postMessages are also rejected.
The injected source-window check is not an end-to-end cross-site attack test.

No policy relaxation was needed. WebKit blocks dynamic code with `EvalError`
without emitting the CSP event expected by the initial probe. That probe now
requires the exception and nonexecution; the other CSP probes require violation
events. Playwright's expression polling invoked CSP-blocked eval, so the runner
uses response/console events instead, without enabling CSP bypass.

The runner now exits nonzero on missing browsers, missing reports and failed
checks, saves versioned JSON evidence, waits for server readiness and closes its
browsers/server. It replaces the earlier runner's best-effort sleeps and ignored
exit statuses. Protocol regression tests exercise malformed/missing/duplicate
checks and origin/source/schema validation.

The WebKit environment required three Ubuntu packages extracted into ignored
`.cache/s5-linux-libs/` and a downloaded launcher adjustment to preserve the
library search path. System packages and browser binaries were not modified.
Reproduction and manual Safari evidence instructions are in [README](../README.md).
The two loopback ports simulate separate origins only; production still needs
the dedicated registrable lab domain, HTTPS and cookie separation.

Validation: `make s5-check` passed twice; `make check` passed 14 JavaScript tests
and 133 Python tests (4 integration tests skipped). The new Python runner also
passed explicit Ruff lint/format checks because spike scripts are outside the
root Python check include paths. A deliberately nonexistent browser path returned
exit code 1 as required. Initial failed probes and that expected negative-control
report are retained only in ignored `artifacts/debug/`.

## Tested

- Separate origins: lab `http://127.0.0.1:4180`, host `http://127.0.0.1:4181`.
- Iframe: `sandbox="allow-scripts allow-same-origin"` (V1-safe only on a different lab origin; V1 lab code is reviewed).
- Built worker file `worker.js` loaded from lab origin (no Blob worker).
- CSP delivered on lab and host responses (see `server.mjs`).
- `postMessage` validated by origin and schema in host/lab scripts.

Automated results (`1794226605926.json`):

- **Chrome 157 headless (Linux)**: built worker loaded, worker computed `pong/42` — pass.
- **Firefox 159 headless (Linux)**: built worker loaded, worker computed `pong/42` — pass.
- **Safari (macOS/WebKit)**: **not run** on this Linux environment; requires manual verification per architecture note (S5). Do not claim Safari pass until tested.

## Final sandbox/CSP values (recorded for V1 implementation)

Iframe:

```html
<iframe
  sandbox="allow-scripts allow-same-origin"
  src="https://LAB_ORIGIN/lab/index.html"
  title="Interactive lab"
></iframe>
```

Lab CSP (separate lab origin, no cookies):

```text
default-src 'none'; base-uri 'none'; form-action 'none'; frame-ancestors https://PAGE_ORIGIN https://STUDIO_ORIGIN; script-src 'self'; worker-src 'self'; style-src 'self'; img-src 'self' data: blob:; connect-src 'self'; font-src 'self'
```

Host/page CSP must allow `frame-src https://LAB_ORIGIN` and validate `event.origin === LAB_ORIGIN` plus message schema. Lab must validate host origin/schema before responding.

## Notes

- `allow-scripts allow-same-origin` is acceptable only because the lab is on a dedicated registrable origin different from Studio/public page (architecture §9).
- When AI-written kernels arrive, move to `allow-scripts` only + Blob worker and design asset CORS for opaque origins (future, not V1).
