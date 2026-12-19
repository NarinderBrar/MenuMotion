"""Host-only scoped revision preparation, or a disposable real T0 smoke.

No provider is enabled by the HTTP API. Invocation explicitly opts into the
TEMPORARY Claude Code subscription route; this script never reads a scoring key.
"""

import argparse
import json
from copy import deepcopy
from pathlib import Path
from typing import Any
from uuid import UUID, uuid4

from menumotion_api.change_requests import (
    Decisions,
    RequestDraft,
    Submit,
    prepare_batch,
    resolve_batch,
    save_requests,
    submit_changes,
)
from menumotion_api.change_rules import ChangeRequest, Target, items
from menumotion_api.evidence.loopback import create_local_preview
from menumotion_api.llm.claude_code_provider import FREE, MODEL, ClaudeCodeProvider
from menumotion_api.llm.gateway import Gateway
from menumotion_api.llm.types import GatewayConfig, Route, Stage, StageConfig, canonical
from menumotion_api.planner.remote import create_remote_plan
from menumotion_api.profile import LOCAL_USER_ID, LocalProfile
from menumotion_api.projects import ProjectStore
from menumotion_api.revisions import DraftPatch, mutate, read_draft, read_revision

from scripts.build_local_evidence import local_store
from scripts.check_plan_fixtures import ingest
from scripts.check_t0_evidence import remove_project

PROFILE = LocalProfile(user_id=LOCAL_USER_ID, reviewer_name="Synthetic scoped revision check")


def revision_gateway(store: ProjectStore) -> Gateway:
    return Gateway(
        store,
        {"claude-code": ClaudeCodeProvider()},
        GatewayConfig(
            version="claude-code-revision-v1",
            allow_network=True,
            routes={
                Stage.REVISION: StageConfig(
                    primary=Route(provider="claude-code", model=MODEL, effort="medium", rates=FREE),
                    max_attempts=1,
                    timeout_seconds=120,
                    max_input_tokens=64000,
                    max_output_tokens=8000,
                    request_cap_microusd=0,
                )
            },
        ),
    )


def smoke(model: str) -> dict[str, Any]:
    identity, intake_id = ingest("T0")
    project = UUID(identity)
    store = local_store()
    try:
        bundle = create_local_preview(project, intake_id, LOCAL_USER_ID, store, model)
        create_remote_plan(
            project,
            LOCAL_USER_ID,
            UUID(str(bundle["id"])),
            store,
            uuid4().hex,
            provider="claude-code",
        )
        current = read_draft(project, PROFILE, store)
        # A direct edit on a different item proves both forms of work submit together.
        scenes = deepcopy(current["document"]["storyboard"]["scenes"])
        scenes[0]["title"] = "Synthetic direct edit in revision check"
        saved = mutate(
            project,
            LOCAL_USER_ID,
            store,
            uuid4().hex,
            DraftPatch(
                base_revision=current["base_revision"],
                expected_version=current["version"],
                patch={"storyboard": {"scenes": scenes}},
            ),
            "patch",
        )
        requests = save_requests(
            project,
            RequestDraft(
                base_revision=saved["base_revision"],
                expected_version=saved["version"],
                requests_version=0,
                requests=[
                    ChangeRequest(
                        target=Target(surface="page", item="0"),
                        text=(
                            "Change only the title to 'Synthetic T0 scoped revision'. "
                            "Preserve the exact text and evidence IDs. "
                            "Return the required ItemOutput."
                        ),
                    )
                ],
            ),
            PROFILE,
            store,
        )
        submitted = submit_changes(
            project,
            LOCAL_USER_ID,
            store,
            Submit(
                base_revision=saved["base_revision"],
                expected_version=saved["version"],
                requests_version=requests["requests_version"],
            ),
            uuid4().hex,
        )
        batch_id = UUID(str(submitted["id"]))
        baseline = read_revision(project, submitted["frozen_revision"], PROFILE, store)["document"]
        prepared = prepare_batch(project, LOCAL_USER_ID, batch_id, store, revision_gateway(store))
        assert prepared["state"] == "ready" and prepared["proposals"][0]["after"], prepared[
            "proposals"
        ][0]["error"]
        # First verify rejection using the pure review operation, then commit acceptance.
        from menumotion_api.change_rules import choose

        rejected = choose(baseline, prepared["proposals"], set())
        assert canonical(rejected["page"]["sections"][0]) == canonical(
            baseline["page"]["sections"][0]
        )
        current = read_draft(project, PROFILE, store)
        resolution = resolve_batch(
            project,
            LOCAL_USER_ID,
            batch_id,
            store,
            Decisions(
                base_revision=current["base_revision"],
                expected_version=current["version"],
                accepted=[0],
            ),
        )
        revised = read_revision(project, resolution["revision"], PROFILE, store)["document"]
        assert revised["page"]["sections"][0]["title"] == "Synthetic T0 scoped revision"
        assert revised["storyboard"] == baseline["storyboard"]
        assert revised["lab"] == baseline["lab"] and revised["evidence"] == baseline["evidence"]
        assert items(revised, "page")[1:] == items(baseline, "page")[1:]
        return {
            "passed": True,
            "project_id": identity,
            "batch_id": str(batch_id),
            "frozen_revision": submitted["frozen_revision"],
            "accepted_revision": resolution["revision"],
            "rejected_item_bytes_identical": True,
            "provider": "claude-code",
            "cleanup": True,
        }
    finally:
        remove_project(identity)


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--provider", choices=["claude-code"], required=True)
    parser.add_argument(
        "--live", action="store_true", help="Run against real Claude Code CLI (requires quota)"
    )
    parser.add_argument(
        "--project", type=UUID, help="Prepare an existing batch instead of creating T0"
    )
    parser.add_argument("--batch", type=UUID)
    parser.add_argument(
        "--model", default="qwen3:4b-instruct", help="Local evidence model for the T0 smoke"
    )
    args = parser.parse_args()
    if not args.live:
        import os

        os.environ.setdefault("MENUMOTION_MOCK_CLAUDE_CODE", "1")
    if bool(args.project) != bool(args.batch):
        parser.error("--project and --batch must be supplied together")
    if args.project:
        result = prepare_batch(
            args.project, LOCAL_USER_ID, args.batch, local_store(), revision_gateway(local_store())
        )
        print(
            json.dumps(
                {
                    "batch_id": str(result["id"]),
                    "state": result["state"],
                    "errors": [p["error"] for p in result["proposals"]],
                }
            )
        )
    else:
        result = smoke(args.model)
        output = Path(".cache/submit-changes/live.json")
        output.parent.mkdir(parents=True, exist_ok=True)
        output.write_text(json.dumps(result, indent=2) + "\n")
        print(json.dumps(result))


if __name__ == "__main__":
    main()
