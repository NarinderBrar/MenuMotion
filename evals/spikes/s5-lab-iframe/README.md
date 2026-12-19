# Spike S5 — Lab iframe policy (Task 1.8)

**Partial:** Chrome, Firefox and supplemental Playwright WebKit pass locally on
Linux. Actual Safari/macOS has not been tested and remains required by 1.8.1.
The user has Linux only; do not treat Linux WebKit as a Safari pass, even though
its default user agent includes `Macintosh` and `Safari`.

The reviewed V1 lab uses a different origin from its host, a sandboxed iframe,
a built worker file, bundled module/CSS assets and HTTP CSP headers.
Production requires a **dedicated registrable lab domain**, no cookies, and
reviewed code. Two loopback ports test origin boundaries here; they do not prove
production cookie isolation, HTTPS deployment or DNS configuration.

## Local automated check

Node, uv and local Google Chrome/Chromium are required. From the repository root:

```sh
make s5-browser-setup
make s5-check
```

Setup downloads pinned Playwright 1.56.0 Firefox/WebKit into ignored
`.cache/ms-playwright/`. It does not install system packages or call providers.
Browser system libraries must be available; see the Ubuntu cache workaround below.

The original entry point also works and forwards optional arguments:

```sh
node evals/spikes/s5-lab-iframe/run.mjs
node evals/spikes/s5-lab-iframe/run.mjs --browsers webkit
node evals/spikes/s5-lab-iframe/run.mjs --browsers chrome --chromium /path/to/chromium
```

The runner starts its own server, waits for its readiness signal, runs selected
browsers and exits **nonzero** if any browser is missing, times out, or fails a
check. A selected subset passing does not establish the full browser matrix.
`results/<UTC-timestamp>.json` records engine/version, OS, user agent, actual CSP,
sandbox, checks and failures. `status: passed` describes only the selected automated
checks; `task_1_8: partial` and Safari's `not_tested` status remain explicit.
Browser logs are local; there are no paid API calls or remote lab assets.

Seven checks run inside the real lab frame:

1. The lab cannot read the parent's DOM.
2. The bundled stylesheet loads.
3. The built `worker.js` computes `pong/42` and terminates.
4. Inline script execution is blocked, with a CSP violation event.
5. Dynamic code throws `EvalError` and does not execute. WebKit need not emit a
   `securitypolicyviolation` event for this probe.
6. A Blob worker is blocked, with a CSP violation event.
7. Fetch to the host origin is blocked, with a CSP violation event.

The host and lab validate origin, exact source window and message schema.
Injected `MessageEvent`s exercise each installed listener's rejection branches;
real `postMessage`s additionally exercise bad origins and malformed schemas.
The source-window injection is a listener regression check, not a simulated
cross-site exploit. Pure protocol tests also run with `pnpm test`.
The runner uses browser response/console events instead of CSP-incompatible
expression polling; **CSP bypass is never enabled**. Expected CSP console errors
are part of this experiment; unhandled page errors fail it.

## Ubuntu 24.04 cache-only WebKit dependency workaround

This workstation lacked `libavif16` and its `libgav1-1`/`libyuv0` dependencies.
They were downloaded and extracted locally, without root or system installation:

```sh
mkdir -p .cache/s5-linux-libs
(
  cd .cache/s5-linux-libs
  apt-get download libavif16 libgav1-1 libyuv0
  for package in ./*.deb; do dpkg-deb -x "$package" .; done
)
```

The downloaded WebKit v2215 WPE launcher overwrites `LD_LIBRARY_PATH`. For this
cache-only workaround, preserve the inherited path in that downloaded wrapper:

```sh
python3 - <<'PY'
from pathlib import Path
wrapper = Path('.cache/ms-playwright/webkit-2215/minibrowser-wpe/MiniBrowser')
old = 'export LD_LIBRARY_PATH="${MYDIR}/lib:${MYDIR}/sys/lib"'
new = 'export LD_LIBRARY_PATH="${MYDIR}/lib:${MYDIR}/sys/lib:${LD_LIBRARY_PATH:-}"'
text = wrapper.read_text()
if old not in text and new not in text:
    raise SystemExit('Unexpected WebKit launcher; inspect before changing it')
wrapper.write_text(text.replace(old, new))
PY
```

`run.mjs` adds this cache library directory to its child environment when it
exists on Linux. Browser binaries and source are unchanged; only the local
launcher environment is adjusted. Redownloading WebKit may require repeating the
wrapper adjustment. This workaround is specific to the recorded Ubuntu build;
other platforms should provide Playwright's documented browser dependencies.

## Manual actual Safari check (still pending)

On a Mac with this source tree and Node installed:

```sh
node evals/spikes/s5-lab-iframe/server.mjs
# Open http://127.0.0.1:4181 in actual Safari.
```

Confirm `PASS` and all seven named checks in the visible report. Inspect the lab
response CSP and iframe sandbox in Web Inspector. Expected inline/Blob/connect
CSP errors should appear; the built worker must still produce `pong/42`.
Save the browser's posted report while the server is running:

```sh
curl --fail http://127.0.0.1:4181/reports > /tmp/s5-safari-reports.json
```

Record the actual macOS version, Safari version/build, date, response CSP and
sandbox alongside that JSON. This manual procedure establishes the seven browser
checks; it does not run Python's injected message-guard regression suite.
Only mark 1.8.1 complete after reviewing actual Safari evidence. A blank or
`WAITING` status is not a pass; inspect Web Inspector for missing assets/errors.

## Recorded policy

```html
<iframe
  sandbox="allow-scripts allow-same-origin"
  src="https://LAB_ORIGIN/index.html"
  title="Interactive lab"
></iframe>
```

Lab CSP:

```text
default-src 'none'; base-uri 'none'; form-action 'none'; frame-ancestors https://PAGE_ORIGIN https://STUDIO_ORIGIN; script-src 'self'; worker-src 'self'; style-src 'self'; img-src 'self' data: blob:; connect-src 'self'; font-src 'self'
```

The local fixture substitutes its host origin for `frame-ancestors`. The host
allows only the lab origin in `frame-src`. `postMessage` uses explicit target
origins, source-window checks and strict run/report schemas in both directions.
No relaxation to `unsafe-inline`, `unsafe-eval`, Blob workers or opaque-origin
messaging was needed. AI-written kernels remain outside this reviewed-code spike.

See [findings](results/findings.md) and the primary references:
[Playwright browser support](https://playwright.dev/python/docs/browsers#webkit),
[worker-src](https://developer.mozilla.org/en-US/docs/Web/HTTP/Reference/Headers/Content-Security-Policy/worker-src)
and [postMessage](https://developer.mozilla.org/en-US/docs/Web/API/Window/postMessage).
