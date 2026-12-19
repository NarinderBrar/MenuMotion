"""Provider switching and real subprocess protocol checks without inference."""

import json
import sys
from pathlib import Path
from typing import Any
from unittest.mock import MagicMock
from uuid import uuid4

import pytest
from menumotion_api.evidence.loopback import AgentModel, AuditedModel
from menumotion_api.llm.command_provider import CommandProvider
from menumotion_api.llm.runtime import RuntimeConfig
from menumotion_api.llm.types import ProviderFailure, ProviderRequest, Stage
from menumotion_api.profile import LOCAL_USER_ID
from menumotion_api.projects import ProjectConflict
from pydantic import ValidationError


def configuration() -> dict[str, Any]:
    return {
        "providers": {
            "custom": {
                "adapter": "command",
                "command": [sys.executable, "/tmp/wrapper.py"],
                "network": False,
            },
            "offline": {"adapter": "fixture"},
        },
        "gateway": {
            "routes": {
                "combined_plan": {
                    "primary": {"provider": "custom", "model": "custom/default"},
                    "fallbacks": [{"provider": "offline", "model": "fixture/plan"}],
                },
                "evidence_pack": {
                    "primary": {"provider": "offline", "model": "fixture/evidence"},
                },
            },
        },
    }


def request() -> ProviderRequest:
    return ProviderRequest(
        stage=Stage.PLAN,
        model="custom/default",
        effort="medium",
        prompt="Synthetic input",
        output_schema={"type": "object"},
        max_input_tokens=1000,
        max_output_tokens=100,
        timeout_seconds=1,
    )


def test_config_loads_mixed_stage_routes_without_running_commands(tmp_path: Path) -> None:
    path = tmp_path / "routing.json"
    path.write_text(json.dumps(configuration()))
    gateway = RuntimeConfig.load(path).build_gateway(MagicMock(), required_stages=(Stage.PLAN,))
    assert isinstance(gateway.providers["custom"], CommandProvider)
    assert gateway.config.routes[Stage.PLAN].primary.provider == "custom"
    assert gateway.config.routes[Stage.EVIDENCE].primary.provider == "offline"
    assert gateway.config.routes[Stage.PLAN].fallbacks[0].provider == "offline"
    assert gateway.config.allow_network is False


@pytest.mark.parametrize("change", ["unknown", "network", "empty_command", "unpriced"])
def test_invalid_routing_is_rejected_before_dispatch(change: str) -> None:
    config = configuration()
    if change == "unknown":
        config["gateway"]["routes"]["combined_plan"]["primary"]["provider"] = "missing"
    elif change == "network":
        config["providers"]["custom"]["network"] = True
    elif change == "empty_command":
        config["providers"]["custom"]["command"] = []
    else:
        config["providers"]["custom"] = {"adapter": "openai"}
        config["gateway"]["allow_network"] = True
    with pytest.raises(ValidationError):
        RuntimeConfig.model_validate(config)


def test_missing_stage_fails_at_startup_and_command_changes_invalidate_cache() -> None:
    config = configuration()
    first = RuntimeConfig.model_validate(config).build_gateway(MagicMock())
    config["providers"]["custom"]["command"][-1] = "/tmp/wrapper-v2.py"
    runtime = RuntimeConfig.model_validate(config)
    second = runtime.build_gateway(MagicMock())
    assert first.config.version != second.config.version
    with pytest.raises(ValueError, match="Missing stage routes"):
        runtime.build_gateway(MagicMock(), required_stages=(Stage.REVISION,))


def test_evidence_accepts_the_same_configured_gateway() -> None:
    gateway = RuntimeConfig.model_validate(configuration()).build_gateway(MagicMock())
    model = AuditedModel(
        AgentModel(), MagicMock(), uuid4(), uuid4(), "sha256:x", [], {}, gateway=gateway
    )
    assert model.gateway is gateway
    with pytest.raises(ProjectConflict, match="text only"):
        AuditedModel(
            AgentModel(),
            MagicMock(),
            uuid4(),
            uuid4(),
            "sha256:x",
            [],
            {"figure": "x"},
            gateway=gateway,
        )


def test_command_round_trip_receives_schema_limits_and_runs_outside_repository() -> None:
    program = """
import json, os, sys
request = json.load(sys.stdin)
assert request['stage'] == 'combined_plan'
assert request['output_schema'] == {'type': 'object'}
assert request['tool_choice'] == 'none' and not request['tools']
assert request['max_output_tokens'] == 100
assert os.path.basename(os.getcwd()).startswith('menumotion-agent-')
print(json.dumps({'stop_reason': 'stop', 'output': '{"ok":true}',
                  'usage': {'input_tokens': 5, 'output_tokens': 3}}))
"""
    response = CommandProvider((sys.executable, "-c", program), network=False).generate(request())
    assert response.output == '{"ok":true}'
    assert response.usage is not None and response.usage.output_tokens == 3


@pytest.mark.parametrize(
    "program",
    [
        "print('not json')",
        "raise SystemExit(1)",
        "print('x' * (3 * 1024 * 1024))",
        'print(\'{"stop_reason":"stop","usage":{"input_tokens":-1}}\')',
    ],
)
def test_command_rejects_invalid_oversized_and_failed_responses(program: str) -> None:
    with pytest.raises(ProviderFailure) as failure:
        CommandProvider((sys.executable, "-c", program)).generate(request())
    assert failure.value.sent is True


def test_command_timeout_and_missing_executable_have_distinct_sent_status() -> None:
    with pytest.raises(ProviderFailure) as timeout:
        CommandProvider((sys.executable, "-c", "import time; time.sleep(20)")).generate(request())
    assert timeout.value.sent and timeout.value.retryable
    with pytest.raises(ProviderFailure) as missing:
        CommandProvider(("/does/not/exist/menumotion-wrapper",)).generate(request())
    assert missing.value.sent is False


def test_example_configuration_covers_the_dispatcher_stages() -> None:
    runtime = RuntimeConfig.load(Path("services/api/llm-routing.example.json"))
    runtime.build_gateway(
        MagicMock(),
        required_stages=(
            Stage.DATA,
            Stage.EVIDENCE,
            Stage.KEY_CLAIMS,
            Stage.PLAN,
            Stage.LAB,
            Stage.PAGE,
            Stage.REVISION,
        ),
    )


@pytest.mark.parametrize("preset", ["codex", "claude-code", "opencode"])
def test_dispatcher_uses_configured_gateway_for_all_active_paths(
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
    tmp_path: Path,
    preset: str,
) -> None:
    from scripts import dispatch_intake

    project, intake, pack, batch = uuid4(), uuid4(), uuid4(), uuid4()
    store = MagicMock()
    raw = json.loads(dispatch_intake.DEFAULT_ROUTING.read_text())
    raw["use"] = preset
    routing_file = tmp_path / "routing.json"
    routing_file.write_text(json.dumps(raw))
    monkeypatch.setattr(dispatch_intake, "DEFAULT_ROUTING", routing_file)
    connection = store.connection.return_value.__enter__.return_value
    connection.execute.return_value.fetchone.return_value = {
        "preferences": {},
        "report": {"figures": []},
    }
    evidence, planner, reader, revision = (MagicMock(return_value={}) for _ in range(4))
    paper_reader, drafter = MagicMock(), MagicMock(return_value={})
    updates = MagicMock()
    monkeypatch.setattr(dispatch_intake, "planning_progress", updates)

    def extract(*args: Any, **kwargs: Any) -> dict[str, Any]:
        kwargs["progress"]({"page": 1, "batch": 0, "seconds": 1.2, "completed": 1, "total": 2})
        kwargs["progress"]({"page": 2, "batch": 0, "seconds": 1.2, "completed": 2, "total": 2})
        return {}

    def plan(*args: Any, **kwargs: Any) -> dict[str, Any]:
        kwargs["progress"]("Writing video scenes")
        return {}

    evidence.side_effect = extract
    planner.side_effect = plan
    paper_reader.side_effect = lambda *args, **kwargs: kwargs["drafter"]({}, [])
    monkeypatch.setattr(
        sys,
        "argv",
        [
            "dispatch_intake",
            "--project",
            str(project),
        ],
    )
    monkeypatch.setattr(dispatch_intake, "local_store", lambda: store)
    monkeypatch.setattr(dispatch_intake, "create_local_preview", evidence)
    monkeypatch.setattr(dispatch_intake, "plan_project", planner)
    monkeypatch.setattr(dispatch_intake, "read_data", reader)
    monkeypatch.setattr(dispatch_intake, "prepare_batch", revision)
    monkeypatch.setattr(dispatch_intake, "read_paper", paper_reader)
    monkeypatch.setattr(dispatch_intake, "draft_instructions", drafter)
    monkeypatch.setattr(dispatch_intake, "pending_batches", lambda *_: [(project, batch)])

    def dispatch(*args: Any, **callbacks: Any) -> None:
        owner = LOCAL_USER_ID
        callbacks["paper_reader"](store, project, owner)
        callbacks["evidence"](project, intake, owner, store, "evidence-key")
        callbacks["planner"](project, owner, pack, store, "planner-key")
        callbacks["reader"](store, project, owner, [])

    monkeypatch.setattr(dispatch_intake, "dispatch_project", dispatch)
    dispatch_intake.main()
    gateway = evidence.call_args.kwargs["gateway"]
    assert planner.call_args.args[4] is gateway
    assert reader.call_args.args[4] is gateway
    assert revision.call_args.args[4] is gateway
    assert paper_reader.call_args.kwargs["gateway"] is gateway
    assert paper_reader.call_args.args[3] == gateway.config.routes[Stage.EVIDENCE].primary.model
    assert drafter.call_args.args[5] is gateway
    assert {r.primary.provider for r in gateway.config.routes.values()} == {preset}
    assert [call.args[2] for call in updates.call_args_list] == [
        "Reviewed evidence batch 1 of 2",
        "Reviewed evidence batch 2 of 2",
        "Writing video scenes",
    ]
    assert set(gateway.config.routes) == {
        Stage.FIGURE_ANALYSIS,
        Stage.INSTRUCTIONS,
        Stage.ROLES,
        Stage.DATA,
        Stage.EVIDENCE,
        Stage.KEY_CLAIMS,
        Stage.PLAN,
        Stage.LAB,
        Stage.PAGE,
        Stage.REVISION,
    }
    output = capsys.readouterr().out
    assert "Loaded routing config" in output
    assert "evidence extraction started" in output
    assert "planning finished" in output
    assert "table reading finished" in output
    assert f"revision batch {batch} finished" in output


def test_watch_reports_idle_without_dispatching_or_flooding_the_terminal(
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    from scripts import dispatch_intake

    monkeypatch.setattr(sys, "argv", ["dispatch_intake", "--watch"])
    monkeypatch.setattr(dispatch_intake, "local_store", MagicMock())
    monkeypatch.setattr(dispatch_intake, "waiting_projects", lambda _: [])
    monkeypatch.setattr(dispatch_intake, "pending_batches", lambda *_: [])
    dispatch = MagicMock()
    monkeypatch.setattr(dispatch_intake, "dispatch_project", dispatch)
    clock = iter([0.0, 2.0, 31.0])
    monkeypatch.setattr("scripts.dispatch_intake.time.monotonic", lambda: next(clock))
    polls = 0

    def sleep(seconds: float) -> None:
        nonlocal polls
        assert seconds == 2
        polls += 1
        if polls == 3:
            raise KeyboardInterrupt

    monkeypatch.setattr("scripts.dispatch_intake.time.sleep", sleep)
    with pytest.raises(KeyboardInterrupt):
        dispatch_intake.main()
    dispatch.assert_not_called()
    output = capsys.readouterr().out
    assert "Starting intake dispatcher in watch mode" in output
    assert output.count("Idle: no eligible projects or revisions queued") == 2


@pytest.mark.parametrize(
    "flag,value", [("--provider", "claude-code"), ("--evidence", "agent"), ("--model", "other")]
)
def test_dispatcher_rejects_provider_overrides_before_starting_work(
    monkeypatch: pytest.MonkeyPatch,
    flag: str,
    value: str,
) -> None:
    from scripts import dispatch_intake

    monkeypatch.setattr(sys, "argv", ["dispatch_intake", "--watch", flag, value])
    store = MagicMock()
    monkeypatch.setattr(dispatch_intake, "local_store", store)
    with pytest.raises(SystemExit) as error:
        dispatch_intake.main()
    assert error.value.code == 2
    store.assert_not_called()


def test_routing_file_switches_every_stage_with_one_line(tmp_path: Path) -> None:
    from menumotion_api.llm.runtime import RuntimeConfig
    from menumotion_api.llm.types import Stage

    shipped = Path(__file__).resolve().parents[1] / "infra/llm/routing.json"
    raw = json.loads(shipped.read_text())
    config = RuntimeConfig.load(shipped)
    routes = config.gateway.routes
    # Every stage the dispatcher requires, plus figure analysis and instruction drafts.
    assert {
        Stage.DATA,
        Stage.EVIDENCE,
        Stage.KEY_CLAIMS,
        Stage.PLAN,
        Stage.LAB,
        Stage.PAGE,
        Stage.REVISION,
        Stage.FIGURE_ANALYSIS,
        Stage.INSTRUCTIONS,
    } <= routes.keys()
    assert {(r.primary.provider, r.primary.model) for r in routes.values()} == {
        (raw["presets"][raw["use"]]["provider"], raw["presets"][raw["use"]]["model"])
    }
    assert all(r.primary.rates.input == 0 and r.primary.rates.output == 0 for r in routes.values())
    for name, preset in raw["presets"].items():
        switched = tmp_path / f"{name}.json"
        switched.write_text(json.dumps({**raw, "use": name}))
        loaded = RuntimeConfig.load(switched)
        assert {r.primary.provider for r in loaded.gateway.routes.values()} == {preset["provider"]}
        assert set(loaded.providers) == {preset["provider"]}
        assert loaded.gateway.routes[Stage.PLAN].timeout_seconds == 600


def test_routing_file_rejects_unknown_preset_and_per_stage_routes(tmp_path: Path) -> None:
    from menumotion_api.llm.runtime import RuntimeConfig

    shipped = Path(__file__).resolve().parents[1] / "infra/llm/routing.json"
    raw = json.loads(shipped.read_text())
    unknown = tmp_path / "unknown.json"
    unknown.write_text(json.dumps({**raw, "use": "nobody"}))
    with pytest.raises(ValidationError, match="Unknown preset"):
        RuntimeConfig.load(unknown)
    stages = {**raw["stages"], "page_spec": {**raw["stages"]["page_spec"], "primary": {}}}
    sneaky = tmp_path / "sneaky.json"
    sneaky.write_text(json.dumps({**raw, "stages": stages}))
    with pytest.raises(ValidationError, match="limits only"):
        RuntimeConfig.load(sneaky)


def test_dispatcher_defaults_to_the_shipped_routing_file() -> None:
    sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
    from scripts.dispatch_intake import DEFAULT_ROUTING

    assert DEFAULT_ROUTING.name == "routing.json" and DEFAULT_ROUTING.is_file()
