"""Regression: every shipped profile takes profit at +15% rather than +120%."""

from __future__ import annotations

from decimal import Decimal

import pytest

from pumpgrok.config.settings import load_settings
from pumpgrok.engine.exits import exit_signal
from pumpgrok.engine.models import ExitPosition, PRICE_SCALE


@pytest.mark.parametrize("profile", ["dev", "paper", "live", "paper-event"])
def test_profile_exits_at_fifteen_percent(
    profile: str, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("PUMPGROK_PROFILE", profile)
    monkeypatch.delenv("PUMPGROK_CONFIG", raising=False)
    monkeypatch.delenv("PUMPGROK_EXITS__TAKE_PROFIT_PCT", raising=False)

    settings = load_settings()
    assert settings.exits.take_profit_pct == 15.0

    position = ExitPosition(
        mint="MintTakeProfitRegression",
        entry_price=100 * PRICE_SCALE,
        peak_price=100 * PRICE_SCALE,
        token_amount=1,
        opened_at=1_700_000_000.0,
    )
    price = int(Decimal("115") * PRICE_SCALE)
    signal = exit_signal(position, price, settings.exits, now=1_700_000_001.0)

    assert signal is not None
    assert signal.reason == "take_profit"
    assert "+15.0%" in signal.detail
