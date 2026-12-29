"""Regression: every shipped profile takes profit at +15% rather than +120%."""

from __future__ import annotations

from decimal import Decimal
import os

import pytest

from pumpgrok.config.settings import load_settings
from pumpgrok.engine.exits import exit_signal
from pumpgrok.engine.models import ExitPosition, PRICE_SCALE


@pytest.mark.parametrize("profile", ["dev", "paper", "live", "paper-event"])
def test_profile_exits_at_fifteen_percent(
    profile: str, monkeypatch: pytest.MonkeyPatch
) -> None:
    # Keep host/CI environment from silently overriding the profile under test.
    for name in list(os.environ):
        if name.upper().startswith("PUMPGROK_"):
            monkeypatch.delenv(name, raising=False)
    monkeypatch.setenv("PUMPGROK_PROFILE", profile)

    settings = load_settings()
    assert settings.exits.take_profit_pct == 15.0

    position = ExitPosition(
        mint="MintTakeProfitRegression",
        entry_price=100 * PRICE_SCALE,
        peak_price=100 * PRICE_SCALE,
        token_amount=100,
        initial_token_amount=100,
        opened_at=1_700_000_000.0,
    )
    price = int(Decimal("115") * PRICE_SCALE)
    signal = exit_signal(position, price, settings.exits, now=1_700_000_001.0)

    assert signal is not None
    assert signal.reason == "take_profit"
    assert "+15.0%" in signal.detail
