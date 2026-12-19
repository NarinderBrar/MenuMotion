# Storyboard progress and timing

The storyboard creation screen shows overall progress from completed milestones,
plus an estimated remaining-time range. Evidence review also shows its exact
completed-batch percentage. The progress percentage does not move on a timer;
individual model calls have no measurable completion fraction. Only a saved
draft reaches 100%. Optional lab/page stages are excluded when not selected.

The intake response includes `planning_request.progress`. It derives progress
from persisted stage messages and evidence counts, so refreshing the page does
not reset it. No migration or provider call is needed to calculate progress.

Timing uses the median of up to 100 successful stage requests from the last 30
days, restricted to the same owner and the current project's most recently used
external provider/model. Fixture and cached requests do not provide timing samples.
Stages without samples use explicitly labelled initial estimates: evidence 25
seconds per batch, topics 30 seconds, scenes 180 seconds, lab 90 seconds, page 60
seconds, checks 20 seconds, save 5 seconds. These are estimates, not deadlines.
The UI displays a broad range. Unknown evidence totals show “Estimating time
remaining”; overruns show “Taking longer than estimated. Still working…” rather
than a zero countdown. Stopped work retains its milestone percentage and hides
the time estimate. Queued retries wait for actual work to resume.

Validation:

```sh
env PYTEST_ADDOPTS='tests/test_planning_estimate.py' make verify ONLY=py
make verify ONLY=js
MENUMOTION_INTEGRATION=1 env -u PYTHONPATH uv run --locked --all-packages pytest tests/test_planning_estimate_integration.py
env -u PYTHONPATH uv run --locked --all-packages --with playwright==1.56.0 python apps/studio/tests/storyboard_creation_browser.py
```

The browser check uses built assets and mocked APIs, without model calls. It
checks progress/ETA, reload persistence, overruns, failure, retry, and mobile layout.
Run `make stack-up` after changes to serve the new frontend and API together.
