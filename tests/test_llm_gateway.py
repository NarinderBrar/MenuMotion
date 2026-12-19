"""Integer cost bounds, route configuration and an explicitly tool-free contract."""

import pytest
from menumotion_api.llm.types import (
    GatewayConfig,
    ProviderRequest,
    Rates,
    Route,
    Stage,
    StageConfig,
    Usage,
    canonical,
)
from pydantic import ValidationError


def test_virtual_prices_round_up_once_and_include_both_cache_categories() -> None:
    usage = Usage(
        input_tokens=40, output_tokens=20, cache_read_input_tokens=10, cache_creation_input_tokens=5
    )
    assert usage.total_input == 55 and Rates().cost(usage) == 88
    assert Rates(input=1, output=1, cache_read=1, cache_creation=1).cost(Usage(input_tokens=1)) == 1


def test_reservation_bounds_every_input_category_and_output_at_the_limits() -> None:
    config = StageConfig()
    route = Route()
    reserved = config.reservation(route)
    for category in ("input_tokens", "cache_read_input_tokens", "cache_creation_input_tokens"):
        usage = Usage.model_validate(
            {category: config.max_input_tokens, "output_tokens": config.max_output_tokens}
        )
        assert route.rates.cost(usage) <= reserved


def test_stage_defaults_are_explicit_local_models_and_network_is_off_by_default() -> None:
    config = GatewayConfig()
    assert set(config.routes) == set(Stage)
    assert config.routes[Stage.PLAN].primary.effort == "high"
    assert config.routes[Stage.ROLES].primary.effort == "low"
    assert all(route.primary.model.startswith("fixture/") for route in config.routes.values())
    assert config.allow_network is False
    with pytest.raises(ValidationError):
        GatewayConfig.model_validate({"allow_network": "yes"})


def test_provider_request_cannot_add_tools_or_choose_a_tool() -> None:
    request = {
        "stage": "evidence_pack",
        "model": "fixture/evidence",
        "effort": "medium",
        "prompt": "Synthetic",
        "output_schema": {},
        "max_input_tokens": 1000,
        "max_output_tokens": 100,
        "timeout_seconds": 5,
    }
    assert ProviderRequest.model_validate(request).tools == ()
    with pytest.raises(ValidationError):
        ProviderRequest.model_validate({**request, "tools": ["run_code"]})
    with pytest.raises(ValidationError):
        ProviderRequest.model_validate({**request, "tool_choice": "auto"})


@pytest.mark.parametrize(
    "usage", [{"input_tokens": -1}, {"output_tokens": True}, {"cache_read_input_tokens": 1.5}]
)
def test_usage_rejects_negative_or_coerced_counts(usage: dict[str, object]) -> None:
    with pytest.raises(ValidationError):
        Usage.model_validate(usage)


def test_retries_and_fallback_routes_share_one_attempt_bound() -> None:
    with pytest.raises(ValidationError):
        StageConfig(max_attempts=1, fallbacks=(Route(model="fixture/other"),))
    with pytest.raises(ValidationError):
        StageConfig(max_attempts=4)
    with pytest.raises(ValueError):
        canonical({"invalid": float("nan")})


def test_stage_and_attempt_timeouts_are_independently_bounded() -> None:
    assert StageConfig().attempt_timeout_seconds is None
    config = StageConfig(timeout_seconds=600, attempt_timeout_seconds=300)
    assert config.timeout_seconds == 600 and config.attempt_timeout_seconds == 300
    for values in (
        {"timeout_seconds": 601},
        {"timeout_seconds": 600, "attempt_timeout_seconds": 601},
        {"timeout_seconds": 120, "attempt_timeout_seconds": 121},
        {"attempt_timeout_seconds": 0},
        {"attempt_timeout_seconds": True},
    ):
        with pytest.raises(ValidationError):
            StageConfig.model_validate(values)
