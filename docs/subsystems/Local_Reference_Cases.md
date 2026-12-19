# Local reference cases (Task 7.2)

Task 7.2 now has executable engineering checks and explicit provenance. All 14
checks pass at the declared defaults/presets under **provisional — awaiting domain
reviewer** tolerances. This does not complete scientific acceptance: 7.2.3 is
pending, 7.2.5 requires a reviewer, and the example summaries are same-model
self-consistency evidence. Task 7.3 remains separate. No science-core behavior,
shared contracts, planner, backend, UI, migrations or dependencies changed.

## Files and contract boundary

- `packages/lab-science/reference/cases.ts`: source identities, exact summary
  presets, four delay modes, output types and pending proposal entry.
- `reference/runner.ts`, `reference/run.ts`: bounded Node runner, statistics and
  reference comparison; uses the existing port exclusively for stochastic motion.
- `reference/tolerances.json`: the single file read by the runner and tests for
  tolerance magnitudes, SE multipliers, rationale and review status. Its current
  status applies to every rule and is repeated on every result. It is a review
  candidate, not a reviewed scientific artifact yet.
- `reference/self-consistency.json`: explicit CAL/REF evidence classification.
- `reference/results/{ci,long}.json`: measured snapshots from the commands below
  (2026-11-11, Node v24.15.0, Linux x86_64). They contain every expected/actual
  value, effective tolerance, input, seed, standard error and measured runtime,
  including the individual delay points. They are audit records, never expected
  values loaded by the tests. Runtime depends on hardware/load and is not gated.
- `tests/reference.test.ts`: package's existing `node:test` pattern. Root test
  discovery includes it; no CI configuration changes are needed.
- Root `Makefile`: only the additive `lab-reference-long` target.

Each result's `reference` is a TypeScript-checked spec `ReferenceCase` with exactly
`params`, `metric`, `expected`, `tolerance`, `source`. `params` contains only numbers;
boolean model inputs use 0/1. The surrounding result supplies `id`, `status`,
evidence classification, actual value, SE, runtime and pass/fail. A half-decay
case records mode flags, tick delays and seeds for all three points, zero seed,
trial count and full physical inputs. Units are in metric/input names; half-decay
units are τR (dimensionless delay/τR), not seconds.

The unchanged contract has no status field and requires numeric expected values.
The proposal placeholder therefore has `reference: null` outside the contract,
with status **pending: proposal values not available/authorised**. It is never
cast to a `ReferenceCase`, assigned a fabricated zero, or included as a passing
check. The report's `passed` means all *available engineering checks* passed; its
`acceptance` and `pending` fields retain the outstanding acceptance gates.

## Sources and evidence limits

Read together with [Local_Lab_Science.md](Local_Lab_Science.md). Source map:

1. `evals/fixtures/janus-feedback/src/manuscript.md`: Equation 3, its exact value
   at τR, the short/long limits, and free-heading exponential (PDF pages 5–8).
   `truth/reference_values.json` agrees on 492.74334244271773 µm². The answer-key
   `src/answer_key.py`, `truth/README.md`, `truth/review.json`, data dictionary in
   `package/instructions.md` and editorial narration distinguish model output
   from experiment. Existing fixture user approval does not approve this runner's
   tolerances. Its constants are assigned independently, not a hydrodynamically
   calibrated diffusion pair. Background references [2,3] in the local manuscript
   are Bechinger et al. and Romanczuk et al.; no new literature verification or network
   access was performed.
2. Local ignored `example/Information Horizon Lab.html`, SHA-256
   `e7879c7bf741c14a4519c0fd44e31f003761678cd1e86b2aab5ff949356a6db8`.
   Line 284 states G(0) = 0.45 ± 0.01 and half-decays 0.46 (heading), 0.59
   (heading with efference copy), 1.26 (position), 0.43 (both), in τR units,
   at **10° heading noise**. These are the example's published-on-page model
   summaries, not independently published experimental results. The meaning of
   its ±0.01 is not specified; it is not treated as a source SE.
3. Same HTML: CORE lines 290–310; CAL line 532; REF line 533; interpolation
   lines 547–561; `halfDecay` lines 823–830. CAL and REF remain in the ignored
   source, explicitly labelled **self-consistency data only — never validation
   evidence** in the manifest. REF's own comment says it was computed with the
   page's engine; line 893 describes 4,096 pairs/point. No arrays are used as
   expected outputs. CAL is used only as an input assumption: at 10°, linearly
   interpolating σxy between (7.94°, 0.0349 µm) and (10.01°, 0.0356 µm) gives
   **0.03559661835748792 µm**. This is copied as a transparent scalar derivation,
   not an executed camera estimator or independent calibration.
4. The fixture has a different bounded proportional controller, 0.2 s updates,
   0.02 s integration and held prehistory. Its heading-age G(0) ≈ 0.936 and
   negative G at 0.5 τR are legitimate outputs of that different model. The
   manuscript and README explicitly reject forcing an example half-value into
   those data. These feedback CSVs are **not** port acceptance references.
5. The HTML also makes second-hand proposal claims. They are not an authorised
   proposal source. No proposal numbers are transcribed into cases; the required
   pending entry remains until the lead obtains the original and permission.

The HTML was read as text only; no browser execution, imports, source evaluation,
network calls, or paid APIs were used. Tests require neither that ignored file nor
any fixture generator, so they work from a clean checkout.

## Closed forms, derivation and units (7.2.1)

For the free, unsteered, unabsorbed planar active Brownian model,

```
dr = v n(θ) dt + sqrt(2 Dt) dWxy
 dθ = sqrt(2/τR) dWθ
```

v has units µm/s, Dt µm²/s, t and τR seconds, θ radians (dimensionless).
Rotational increments are normal with variance 2t/τR, so their characteristic
function gives

```
C(t) = E[cos(θ(t) − θ(0))] = exp(−t/τR).
C(0) = 1; C(τR) = 1/e; C's half-time = τR ln(2) = 1.7883197258 s.
```

This exponential describes free heading, not the controlled gain G. Integrating
the velocity autocorrelation v² C(|s−u|) over the displacement's two time
integrals, and adding independent planar translational diffusion, gives

```
MSD(t) = 4 Dt t + 2 v² ∫₀ᵗ (t−s) exp(−s/τR) ds
       = 4 Dt t + 2 v² τR² [t/τR − 1 + exp(−t/τR)].
```

Both terms have units µm². At v=10 µm/s, τR=2.58 s, Dt=0.29 µm²/s:

```
MSD(τR) = 4 Dt τR + 2 v² τR²/e
         = 492.7433424427178 µm² → 492.7 µm².
MSD(0) = 0; v=0 gives MSD(t) = 4 Dt t (2.9928 µm² at τR).
```

Expanding exp(−q), q=t/τR, gives

```
MSD(t) = 4 Dt t + v²t² − v²t³/(3τR) + O(v²t⁴/τR²).
```

The `msd-short` check sets Dt=0 and q=1e−6, and tests
MSD/(v²t²) → 1. This is the ballistic limit after removing the diffusive term;
with nonzero Dt the leading total MSD as t→0 is linear, not quadratic.
The core's short-time series avoids cancellation. Independent Simpson quadrature
of the velocity-correlation integral also checks the core formula at 2τR.

At long times:

```
MSD(t) = 4 Deff t − 2 v²τR² + O(v²τR² exp(−t/τR))
Deff = Dt + v²τR/2 = 129.29 µm²/s at the physical defaults.
```

`msd-long` tests MSD/(4 Deff t) → 1 at q=1e6. That diagnostic uses τR=0.5 s,
t=500,000 s, keeping t within the core diagnostic's 1e6 s bound; v and Dt retain
the defaults. It is an analytical limit check, not a 500,000-second simulation.
The relative intercept correction is 9.88533e−7.

Two stochastic checks exercise the actual core with steering disabled and capture
far away: τR=2.58 s duration, tick=0.01 s, four substeps, target distance=10,000 µm,
capture radius=1e−6 µm. Any absorption fails the runner. Feedback trajectories
supply displacement squared and cos of endpoint heading change; the yoked particle
is not counted as an extra independent observation. Free prehistory cancels from
endpoint differences. Every path has an independent trial stream.
For a discretized free path with h=0.0025 s, N=1032, its exact expected active MSD is
v²h² [N + 2 Σ(k=1…N−1) (N−k) exp(−kh/τR)]. Adding 4 Dt Nh gives
492.7435124553 µm², only 0.000170013 µm² above the continuum answer. The provisional
0.1 µm² integration allowance is conservative for this specific free preset;
it does not establish convergence for controlled capture.

## Trial protocol, estimators and tolerances (7.2.2, 7.2.5)

CI uses **128 pairs per gain point**, 256 free paths. Long uses **4,096 pairs per
point**, 2,048 free paths. Zero-delay summary seed=42; separate core-default seed=43.
For mode index m=0…3 in heading/efference/position/both order and point i=0…2,
seed=1000+100m+i. The requested delay grids are respectively
[0.3,0.5,0.8], [0.4,0.65,1], [0.8,1.3,2], [0.2,0.5,0.8] τR.
Each delay is rounded to whole ticks: round(delay·τR/0.1 s). Actual grid delays
are included in each report point. The 10° preset uses all other 7.1 defaults,
except σxy as specified above. The separate default check uses the unmodified
4.7°/0.0343 µm core preset; its ≈0.45 target is only a low-noise approximation
from the page's stated range beginning at 5°, not an exact 4.7° measurement.

Gain runs use at most 128 pairs per core call to respect the existing work cap,
especially with efference-copy history summation. Batch offset o uses base seed
`(seed + imul(o, 0x9E3779B1)) >>> 0`, preserving the core's global trial index.
Free paths use batches of 16 (trajectory output limit) with offsets 16b and base
seed 1234. No overlapping trial indices are reused between blocks. A regression
test compares a batched 256-pair gain and paired SE against a direct core run.
No simulation time cutoff or runtime-dependent stopping is used.

G=1−RF/RY uses restricted means, retaining censored times at 60 s. With paired
samples Fᵢ,Yᵢ, define zᵢ=(Fᵢ−RF)/RY−RF(Yᵢ−RY)/RY²; the delta-method SE is
sqrt[Σzᵢ²/(n(n−1))]. Free-path means use the ordinary sample SD/√n. Half-decays
use the first downward half-G(0) crossing on the measured sparse grid, linearly
interpolating G in log(delay/τR), matching the source's interpolation convention.
No monotonic fit or clipping is imposed. A missing crossing or nonpositive G(0)
throws and fails the run. This sparse estimate is not a dense sweep or proof of
an exponential G decay.

For endpoints a,b and threshold H=G0/2, write f=(Ga−H)/(Ga−Gb),
D=ln(b/a), x=a exp(Df). The propagated variance is

```
SE(x)² = (xD)² [ ((H−Gb)/(Ga−Gb)²)² SEa²
               + ((Ga−H)/(Ga−Gb)²)² SEb²
               + (−1/(2(Ga−Gb)))² SE0² ].
```

Point ensembles and G0 use different seeds, so there are no point covariances.
If a is the zero point, its endpoint and threshold derivatives are combined
before squaring; a=0 uses the source convention a=0.02 in log space.
The four reported half-decays share G0, so their errors are correlated with each
other. SEs condition on the observed crossing bracket and exclude bracket selection,
source uncertainty, parameter uncertainty and controlled time-step error.
They are approximate Monte Carlo SEs, not scientific confidence guarantees.

All tolerance rules are **provisional — awaiting domain reviewer**. Effective
absolute tolerance in the metric's units is `absolute + seMultiplier * measuredSE`:

| Rule | Absolute allowance | SE multiplier | Rationale |
| --- | ---: | ---: | --- |
| Rounded MSD | 0.05 µm² | 0 | Half last published decimal |
| Exact/numerical | 1e−9 in metric units | 0 | Binary64 evaluation/quadrature allowance |
| Short limit | 1e−6 | 0 | q/3 truncation at q=1e−6 |
| Long limit | 1e−6 | 0 | Known intercept correction at q=1e6 |
| Sampled MSD | 0.1 µm² | 4 | Conservative free-grid bias plus sample SE |
| Sampled heading | 1e−6 | 4 | Exact Brownian angular increments plus sample SE |
| G | 0.01 | 4 | Approximate page summary plus paired SE |
| Half-decay | 0.1 τR | 4 | Sparse interpolation/tick allowance plus propagated SE |

The table describes `tolerances.json`; executable values are read only from that
file. Four SE is an engineering regression guard across several noisy checks,
not an adjusted confidence level or domain approval. CI half-decay tolerances
are intentionally wide (about 0.37–0.57 τR); the small run catches gross regressions
and the long run supports assessment. Reviewers should assess the grids, integration
step and source uncertainty before tightening tolerances. They can edit rule values
and rationale, then set reviewer/status in the same file; no code edits are needed.
Historical result snapshots retain their original provisional status.

## Measured results

Long run: 44.164 s total; CI: 1.565 s total. Analytic checks are not individually
timed (`runtimeMs: 0`). Both free observables share one simulation runtime and
must not be added twice. Half-decay runtimes include all three nonzero-delay points
and exclude the shared G0 ensemble. Individual point timings are in the JSON.

| Observable | Reference | CI value ± SE | Long value ± SE | Long runtime |
| --- | ---: | ---: | ---: | ---: |
| Free MSD(τR), µm² | 492.743342 | 490.2518 ± 8.2995 | 494.7795 ± 2.8352 | 0.826 s shared |
| Free C(τR) | 0.367879 | 0.40613 ± 0.03850 | 0.37851 ± 0.01324 | same free run |
| G(0), 10° | ≈0.45 | 0.46526 ± 0.04397 | 0.44524 ± 0.00729 | 2.642 s |
| G(0), core 4.7° | ≈0.45 | 0.46056 ± 0.03803 | 0.45702 ± 0.00719 | 2.603 s |
| Heading half-decay, τR | 0.46 | 0.50450 ± 0.09761 | 0.46880 ± 0.02867 | 9.206 s |
| Efference-copy half-decay, τR | 0.59 | 0.55515 ± 0.06637 | 0.66731 ± 0.03491 | 9.993 s |
| Position half-decay, τR | 1.26 | 1.46878 ± 0.10606 | 1.25029 ± 0.04945 | 9.488 s |
| Both half-decay, τR | 0.43 | 0.53642 ± 0.11819 | 0.39803 ± 0.01974 | 9.407 s |

All exact/limit checks also pass. The largest long-run half-decay difference is
**efference copy: +0.07731 τR**, about 2.2 of this run's propagated SE. It passes
only the declared provisional error budget; a reviewer should inspect a denser
sweep and source uncertainty before accepting the page's half-decay quantitatively.
No tolerance was fitted to these observed values, and no source arrays were
promoted to independent evidence.

## Verify and hand off

From the repository root, with the existing Node 24 and installed dependencies:

```sh
node --experimental-strip-types packages/lab-science/reference/run.ts ci
make lab-reference-long > /tmp/lab-reference-long.txt
# For machine-readable JSON without make's echoed command:
node --experimental-strip-types packages/lab-science/reference/run.ts long > /tmp/lab-reference-long.json
pnpm --filter @menumotion/lab-science test
pnpm test
pnpm lint
pnpm typecheck
env -u PYTHONPATH uv run --locked --all-packages pytest
uv run --locked --all-packages ruff check .
uv run --locked --all-packages ruff format --check .
uv run --locked --all-packages mypy
```

Measured here: four new reference tests pass; `pnpm test` passes 58 Node tests and
32 page tests. Lint/typecheck pass. Python: 658 passed, 153 skipped (absent stack or
optional tooling), one existing Starlette/httpx deprecation warning. Ruff lint,
format check and mypy pass. CI and long runner exit 0. Commands used
`pnpm --config.verifyDepsBeforeRun=false` to avoid automatic dependency
installation and `UV_OFFLINE=true UV_CACHE_DIR=/tmp/menumotion-science-uv` for existing
cached Python dependencies. Existing JS worker/CLI subprocess tests failed in the
restricted sandbox and Python API tests stalled there; both full suites passed
outside the sandbox after automatic approval. No live stack was used.

Lead: rerun the long target on the intended CPU environment, arrange domain review
of `tolerances.json` and the efference/sparse-grid discrepancy, and obtain an
available/authorised original proposal. Scientific acceptance remains pending.
No new live service verification is needed for these offline files; normal live
post-merge checks and the outstanding 7.1 actual-browser worker check remain with
the lead. The plan was not edited and no branches were pushed or merged.
