"""Live CPU T0 acceptance against an existing synthetic, bound T0 project; no model calls."""

import json
import os
import time
import urllib.request
from pathlib import Path
from typing import Any
from uuid import uuid4


def main() -> None:
    project = os.environ.get("MENUMOTION_PRODUCTION_PROJECT")
    if not project:
        raise SystemExit("Set MENUMOTION_PRODUCTION_PROJECT to a disposable T0 project UUID")
    root = os.environ.get("MENUMOTION_API", "http://127.0.0.1:8000") + f"/v1/projects/{project}"

    def request(path: str, body: Any = None) -> Any:
        req = urllib.request.Request(
            root + path,
            data=json.dumps(body).encode() if body is not None else None,
            headers={
                "Content-Type": "application/json",
                "X-MenuMotion-Local-Request": "1",
                "Idempotency-Key": uuid4().hex,
            },
        )
        with urllib.request.urlopen(req, timeout=30) as response:
            return json.load(response)

    draft = request("/draft")
    scenes = draft["document"]["storyboard"]["scenes"]
    ids = os.environ.get("MENUMOTION_PRODUCTION_SCENE_IDS", "").split(",")
    if ids == [""]:
        ids = [scenes[i - 1]["id"] for i in (2, 3, 5)]
    body = {
        "base_revision": draft["base_revision"],
        "expected_version": draft["version"],
        "scene_ids": ids,
    }
    estimate = request("/production-estimate", body)
    assert estimate["pool"] == "cpu" and estimate["priced_microusd"] == 0
    run = request("/approve", body)
    deadline = time.monotonic() + 1800
    while time.monotonic() < deadline:
        status = request("/production")
        current = next(r for r in status["runs"] if r["id"] == run["run_id"])
        if current["status"] == "complete":
            break
        failed = [
            job
            for jobs in current["scenes"].values()
            for job in jobs
            if job and job["status"] == "failed"
        ]
        assert not failed, failed
        time.sleep(3)
    else:
        raise AssertionError("Production did not complete within 30 minutes")
    candidates = [request(f"/candidates/{c['id']}") for c in status["candidates"]]
    candidate = next(c for c in candidates if c["generation_run_id"] == run["run_id"])
    from menumotion_specs.canonical import content_hash

    assert content_hash(candidate["manifest"]) == candidate["content_hash"]
    assert [s["scene_id"] for s in candidate["manifest"]["scenes"]] == [
        s["id"] for s in scenes if s["id"] in ids
    ]
    output = Path(".cache/production/T0")
    output.mkdir(parents=True, exist_ok=True)
    (output / "candidate.json").write_text(json.dumps(candidate, indent=2))
    with urllib.request.urlopen(
        root + f"/candidates/{candidate['id']}/video.mp4", timeout=60
    ) as response:
        (output / "video.mp4").write_bytes(response.read())
    report_bytes = request(f"/compositions/{current['composition_hash']}/composition.json")
    # The editorial T0 selection is 75 s, but a re-planned T0 may choose other durations,
    # and script narration is timed by word count (4.6.6). Check the composition against
    # its own per-scene timeline and that it covers exactly the selected scenes.
    timeline = report_bytes["timeline"]
    assert [item["scene_id"] for item in timeline] == ids, timeline
    expected = sum(item["duration_s"] for item in timeline)
    assert abs(report_bytes["duration_s"] - expected) < 0.067, (
        report_bytes["duration_s"],
        expected,
    )
    report = candidate["manifest"]["composition"]["composition.json"]
    assert report["tool_versions"].get("ffmpeg")
    print(
        json.dumps(
            {
                "candidate_id": candidate["id"],
                "duration_s": report_bytes["duration_s"],
                "hash": candidate["content_hash"],
                "output": str(output),
            }
        )
    )


if __name__ == "__main__":
    main()
