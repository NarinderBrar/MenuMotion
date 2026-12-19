# Task 2.1 — Local identity and request boundary

Implemented and verified locally on 2026-11-09. V1 remains a single-user local
workspace without sign-in. This work does not accept the outstanding Phase 1
gates, settle confidentiality decision D3 or authorize a hosted deployment.

## Local profile and ownership

Open [the Studio](http://127.0.0.1:8000/) after `make stack-up`. The initial Studio
page edits one reviewer name; project upload/editor/render flows are later tasks.
It uses repository-owned HTML, CSS and a JavaScript module, served by FastAPI on
the API origin. No separate frontend port, provider or build dependency is needed
for this bootstrap page. The planned React workspace remains later work.

Migration `002_local_identity.sql` adds the fixed user
`00000000-0000-4000-8000-000000000001`, links the existing singleton profile to it,
and creates the minimal `projects(id, owner_id, created_at)` ownership foundation.
`owner_id` is non-null and references `users`; project lifecycle/state/revision
schemas and APIs remain Task 2.2. No project ownership is accepted from the profile
request body. Future project endpoints must assign the current user's ID on the
server rather than trusting a caller's owner field.

The original migration is unchanged. Existing reviewer names are preserved and
bootstrap replay does not reset the setting or duplicate the fixed identity.
Names must be 1–120 characters after trimming and contain no control characters.
An incompatible legacy name fails the migration's constraints rather than being
silently replaced. Names are a local display setting, not authenticated identity
or scientific reviewer credentials.

`current_local_profile` / `CurrentLocalProfile` provide the fixed user ID and
current name for later approval endpoints. Task 5.2 must snapshot both when
creating an approval; old approvals must not resolve their reviewer name through
this mutable setting. Approval creation/history is not implemented by Task 2.1.

## API

| Method / resource | Behavior                                                                     |
| ----------------- | ---------------------------------------------------------------------------- |
| `GET /v1/profile` | Returns `user_id` and `reviewer_name`; no sign-in                            |
| `PUT /v1/profile` | Idempotently replaces the reviewer setting; fixed identity cannot be changed |

Example native-client update:

```sh
curl --fail http://127.0.0.1:8000/v1/profile \
  -X PUT \
  -H 'Content-Type: application/json' \
  -H 'X-MenuMotion-Local-Request: 1' \
  --data '{"reviewer_name":"Your reviewer name"}'
```

Invalid or extra fields return 422. An unavailable/unseeded profile returns a
generic 503; connection details are not returned to callers. The Studio and
profile responses use `Cache-Control: no-store`. The form uses input values and
text content, so stored markup is not interpreted as HTML.

## Request boundary

- Compose publishes Studio/API, PostgreSQL and S3 on `127.0.0.1` only, at ports
  8000, 5432 and 9000. Studio and API share port 8000. Service processes can listen
  inside their container network; those internal addresses are not host listeners.
  SeaweedFS admin/filer ports and the pipeline have no published host port.
- Requests require exactly one allowed `Host`: `localhost` or `127.0.0.1`, either
  without a port or with `:8000`. Unexpected ports, hostnames and duplicate Host
  headers return 400. Forwarded headers do not select this allowlist; Uvicorn's
  proxy-header interpretation remains disabled in the service command.
- If `Origin` is present, it must occur once and exactly match HTTP localhost or
  127.0.0.1 on port 8000 or the reserved future Studio dev port 5173. Null,
  unexpected, duplicate and nonmatching scheme/port origins return 403.
- Origin-less requests with cross-origin Fetch Metadata (`same-site` or
  `cross-site`) are refused, including foreign-page navigation and resource loads.
  Invalid/duplicate fetch-site values are refused. An explicitly allowed Origin
  can use the intended CORS development flow across the known local origins.
- Every mutating HTTP method requires exactly one
  `X-MenuMotion-Local-Request: 1` header, including native-client requests without an
  Origin. The value is a public request marker, **not a password or authentication
  token**. Foreign browser forms cannot add it; foreign scripted requests must
  pass a preflight that the origin boundary refuses. Read-only CLI/health checks
  without browser headers still work.
- Middleware checks run before route dependencies or database access. CORS is
  limited to known origins and is not used as the sole request-rejection mechanism.
  Unsupported WebSocket connections are explicitly closed with code 1008.
  The Studio's HTTP CSP allows local scripts/styles/connections, blocks inline
  scripts, prohibits embedding and uses no external fonts, scripts or assets.

This boundary trusts processes and users already running on the host. It is not
multi-user authentication, an authorization layer for hosted/private links, or an
isolation boundary against other privileged local applications. Sign-in and
resource ownership enforcement remain prerequisites for any hosted deployment.

## Verification

```sh
make check
make integration
make studio-browser-check
```

- `make check`: 14 JavaScript tests and 174 Python tests passed; 7 opt-in live
  integration tests are skipped by this command. New API tests cover profile
  validation, immutable identity fields, headers, CORS/preflight, rejection before
  storage access, safe error responses and local static assets.
- `make integration`: all 7 checks passed against the healthy Compose stack.
  They inspect actual running loopback bindings, migrate from the original schema
  in a temporary isolated schema while retaining the name, replay migrations,
  check owner foreign-key/not-null rules, and exercise the real profile API and
  private object store. Tests clean their own schema/object and restore the profile.
- `make studio-browser-check`: headless Chrome 157 passed saving/reloading the
  setting, markup-as-text handling, mobile layout, foreign fetch rejection,
  foreign form rejection and foreign navigation rejection. The original profile
  was restored. Its JSON and screenshot remain in ignored `.cache/studio/`.
  A direct HTTP OPTIONS probe checks status 403 separately because blocked browser
  preflights are not reliably exposed as ordinary Playwright response events.
- A separate Docker bridge network namespace probed the real bridge gateway
  `172.17.0.1`; all three published service ports refused connections. The probe
  used a verified gateway IP and required connection refusal, not DNS failure.
  Its local evidence is `.cache/studio/network-boundary.json`; no physical remote
  machine was used. Together with the inspected bindings, this verifies the
  loopback-only exposure of the tested host stack.

The original browser-test runner exposed two test-tool issues (hidden preflight
response events and Playwright's generic method API); the corrected test passed
without relaxing the application boundary. Original values were restored on
failed exploratory runs as well. Existing CI runs the unit and integration tests;
the browser check is opt-in and requires local Chrome/Chromium and pinned
Playwright 1.56.0. The browser helper also passed explicit Ruff checks because
it lives outside the root Python include paths.

Current changes have not been remotely tested. The documented historical secret
scan finding and unavailable branch protection remain unchanged; this is not a
claim that every remote CI check is green.
