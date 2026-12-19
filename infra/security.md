# CI security checks

Automatic CI is disabled at the user’s request (2026-11-09) because their personal account has no Actions credits. The `Checks` workflow is disabled on GitHub; the repository retains only a manual-dispatch trigger, so re-enabling the workflow alone will not restore push, pull-request or scheduled runs. Local checks remain available. Run manually only after deliberately re-enabling it and deciding to use Actions minutes. `CI gate` fails if any prerequisite job fails, is skipped or is cancelled. The prerequisite jobs run code checks, core integration tests, the CPU/gVisor smoke, dependency scanning and secret scanning. Workflow syntax is checked with Actionlint.

## Run locally

```sh
make security-setup
make workflow-lint
make security-self-test
make security-dependencies
make security-secrets
make security-image IMAGE=menumotion-services:local
make security-image IMAGE=menumotion-postgres:local
make security-image IMAGE=menumotion-cpu:local
```

`security-setup` supports Linux x86_64 and installs Gitleaks, Trivy and Actionlint in the ignored workspace cache. Versions, official release URLs and SHA-256 checksums are pinned in `security-tools.json`. Downloads are verified before extraction. Nothing is installed globally. Trivy downloads vulnerability databases; it scans locally rather than sending manuscript contents to a scanning service.

The scanner self-test creates a disposable Git repository containing a generated, unusable GitHub-token-shaped canary. It must be detected, rejected and redacted in the report. A separate disposable lockfile contains a known vulnerable dependency and must also fail. Neither fixture is committed to this repository. The normal Python tests exercise the CI gate with failed, cancelled, skipped and missing prerequisite results.

## Vulnerability policy

- Dependency scans include the locked runtime and development packages in `uv.lock` and `pnpm-lock.yaml`. Any HIGH or CRITICAL finding fails the check.
- Service, database, object-store and CPU images are scanned. Full reports retain every HIGH/CRITICAL finding. A second report gates on HIGH/CRITICAL findings with a published fix, using Trivy's `--ignore-unfixed` filter. There are no CVE-specific blanket exceptions.
- Unfixed vendor advisories remain visible in the full reports. A passing image gate does not mean the image has no vulnerabilities or that these risks have been accepted for a hosted pilot. Review them before handling real manuscripts or deployment; the independent review in phase 8 remains required.
- Scanner errors fail the jobs. A network/database failure is not treated as a clean scan.

Reports are stored under `.cache/security/reports/` and uploaded as private workflow artifacts with seven-day retention. Image report names use an image-name hash so scanning one image does not overwrite another. Gitleaks reports use full redaction. Lockfiles, image digests and the Debian package snapshot must be refreshed when applicable fixes are released.

See the official [Trivy filesystem documentation](https://trivy.dev/docs/latest/target/filesystem/) and [filtering documentation](https://trivy.dev/docs/latest/configuration/filtering/) for scanner and fixed/unfixed behavior.

## Secret policy and the saved reference article

Gitleaks scans the complete fetched Git history. The workflow checks out full history, and no source directory is excluded. Its only value allowlists are the existing public local-development defaults and four reviewed JavaScript window namespace constants in the saved article. Those constants are public identifiers, not credentials; no API token pattern or entire HTML file is allowlisted.

The initial scan found a captured Wix member-session cookie in the article snapshot at commit `505b6450700a37ea0c2d2be01d23fba25faabdc5`. Its embedded expiry is 2026-11-22. It was removed from the local working copy; scanning the current article now passes. At the user's request, `example/` is now untracked and ignored, and that cleanup was pushed as `5115099`. This removes the files from the current repository tree but preserves old commits. The historical finding is still open and deliberately fails the history scan. No fingerprint exception has been added while session revocation is unconfirmed, and Git history has not been rewritten.

The account owner must revoke that saved session through the MenuMotion/Wix site. After revocation is confirmed, document it and add only the exact retired finding fingerprint to `.gitleaksignore`, if retaining the original history. Do not ignore the JWT rule or the article path. If a future scan finds a real provider key, rotate/revoke it and review its use before considering a historical exception. Never paste token values into issues or logs.

## Merge enforcement

The intended required status check is **CI gate**. However, on 2026-11-09 the GitHub API returned HTTP 403 for branch protection on this private repository: its current plan does not support the feature. CI can report failure, but GitHub cannot enforce the intended merge gate on this plan. No repository visibility or billing changes were made.

If the account gains private-repository branch protection, require `CI gate` for `main` and prevent administrator bypass. Check existing rules before changing them. This is a repository/account setting, not a workflow YAML setting. See [GitHub's protected-branch documentation](https://docs.github.com/en/repositories/configuring-branches-and-merges-in-your-repository/managing-protected-branches/about-protected-branches).

## Image maintenance notes

The service/CPU images use patched Python and Debian security snapshots and omit the uv build binary at runtime. The PostgreSQL image starts directly as `postgres`, allowing the unused root-only gosu binary to be removed. Its TCP health probe waits for the final database server rather than the temporary initialization server.

The latest upstream SeaweedFS 4.53 image still contained an x/net advisory. `docker/seaweedfs.Dockerfile` rebuilds the exact official release commit and checksum with x/net v0.62.0, using a pinned Go toolchain, then replaces only the server binary in the pinned vendor runtime image. Remove this build override when an upstream image with the fix has been verified. Its master configuration grows one volume per collection, with four local volume slots instead of one, leaving room for both bucket data and filer metadata. Bootstrap waits for a real private-bucket write/delete probe before the API starts.

The updated local stack passes all four integration tests, and every runtime image has zero fixable HIGH/CRITICAL findings under the documented policy. The dependency scan has zero HIGH/CRITICAL findings. The CPU image passes its gVisor smoke. On commit `61d1a99`, the remote code, integration, CPU/gVisor and dependency jobs passed; the secret job and aggregate gate failed on the historical-session finding. The historical-session and account-plan limitations above remain open.
