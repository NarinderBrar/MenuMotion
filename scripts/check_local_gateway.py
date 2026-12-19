"""Exercise fixed synthetic gateway responses over HTTP; never call a model/provider."""

import json
import time
from pathlib import Path
from typing import Any
from urllib.error import HTTPError
from uuid import uuid4

from scripts.check_local_parsing import api


def main() -> None:
    project = api(
        "/v1/synthetic-projects",
        {"title": "Synthetic gateway check " + uuid4().hex},
        "POST",
        uuid4().hex,
    )
    project_id = project["id"]
    report: dict[str, Any] = {"status": "failed", "is_simulated": True, "checks": []}
    try:
        nonce = uuid4().hex
        body = {"scenario": "success", "nonce": nonce}
        key = uuid4().hex
        path = f"/v1/projects/{project_id}/llm-checks"
        success = api(path, body, "POST", key)
        assert success["status"] == "succeeded" and success["result"]["synthetic"]
        assert api(path, body, "POST", key)["id"] == success["id"]
        assert api(path, body, "POST", uuid4().hex)["status"] == "cached"
        report["checks"] += ["structured-success", "idempotent-replay", "project-memoization"]
        for scenario, expected in [
            ("refusal", "refusal"),
            ("retry", None),
            ("fallback", None),
            ("invalid_output", "invalid_output"),
            ("tool_use", "tool_use"),
            ("unknown_usage", "unknown_usage"),
        ]:
            result = api(path, {"scenario": scenario, "nonce": nonce}, "POST", uuid4().hex)
            assert result["error_code"] == expected, result
            if expected:
                assert result["status"] == "failed" and result["result"] is None
                if scenario == "refusal":
                    assert "model declined" in result["message"]
                    report["refusal_message"] = result["message"]
            else:
                assert result["status"] == "succeeded"
            report["checks"].append(scenario)
        audit = api(f"/v1/projects/{project_id}/llm")
        assert audit["mode"] == "local_fixture_only" and not audit["provider_calls_enabled"]
        assert len(audit["calls"]) == 11
        assert audit["budget"]["held_microusd"] == 0
        assert audit["budget"]["spent_microusd"] <= audit["budget"]["cap_microusd"]
        assert all(
            call["is_simulated"] and call["provider"] == "fixture" for call in audit["calls"]
        )
        assert any(call["cache_read_input_tokens"] > 0 for call in audit["calls"])
        report.update(status="passed", budget=audit["budget"], attempts=len(audit["calls"]))
    finally:
        deadline = time.monotonic() + 40
        while True:
            try:
                api(f"/v1/projects/{project_id}", method="DELETE")
                break
            except HTTPError as error:
                if error.code != 409 or time.monotonic() > deadline:
                    raise
                api(f"/v1/projects/{project_id}/llm-recovery", {}, "POST")
                time.sleep(0.2)
        report["synthetic_project_removed"] = True
        output = Path(".cache/gateway/live-http.json")
        output.parent.mkdir(parents=True, exist_ok=True)
        output.write_text(json.dumps(report, indent=2) + "\n")
    print(json.dumps(report))


if __name__ == "__main__":
    main()
