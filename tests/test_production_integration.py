"""Opt-in acceptance against the lead's already prepared T0 fixture and live CPU agent."""

import os

import pytest
from scripts.check_production import main


@pytest.mark.skipif(
    os.environ.get("MENUMOTION_INTEGRATION") != "1"
    or not os.environ.get("MENUMOTION_PRODUCTION_PROJECT"),
    reason="Requires live stack, CPU agent and MENUMOTION_PRODUCTION_PROJECT with bound T0 charts",
)
def test_t0_private_candidate() -> None:
    main()
