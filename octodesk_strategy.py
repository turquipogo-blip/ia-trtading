"""Deterministic pullback/retest strategy for OctoDesk.

DexScreener snapshots are not OHLCV candles, tick trades, USD buy/sell flow,
or executable order-book depth. The retest state machine uses successive
observed prices as a proxy and must be validated in replay before live use.
"""
from __future__ import annotations

from math import isfinite
from typing import Any


def _number(value: Any, default: float = 0.0) -> float:
    try:
        result = float(value)
    except (TypeError, ValueError, OverflowError):
        return default
    return result if isfinite(result) else default


def score_candidate(tok: dict) -> int:
    """Quality score [0, 100]; priority status and token youth never add points."""
    score = 0.0
    liquidity = _number(tok.get("liquidity_usd"))
    volume_24h = _number(tok.get("volume_24h"))
    volume_5m = _number(tok.get("volume_5m"))
    accel = _number(tok.get("vol_accel"))
    buy5 = _number(tok.get("buy_ratio_5m"), 0.5)
    buy1h = _number(tok.get("buy_ratio_1h"), 0.5)
    change5 = _number(tok.get("change_5m"))
    change1h = _number(tok.get("change_1h"))
    fdv_liq = _number(tok.get("fdv_liq_ratio"))
    age_h = tok.get("pair_age_hours")
    score += 20 if liquidity >= 250_000 else 17 if liquidity >= 100_000 else 14 if liquidity >= 50_000 else 8 if liquidity >= 25_000 else 0
    score += 10 if volume_24h >= 1_000_000 else 8 if volume_24h >= 500_000 else 6 if volume_24h >= 100_000 else 0
    score += 10 if volume_5m >= 50_000 else 8 if volume_5m >= 20_000 else 5 if volume_5m >= 10_000 else 0
    score += 15 if accel >= 3.0 else 12 if accel >= 2.0 else 9 if accel >= 1.5 else 5 if accel >= 1.2 else 0
    score += 15 if buy5 >= 0.72 else 12 if buy5 >= 0.66 else 9 if buy5 >= 0.62 else 0
    score += 10 if buy1h >= 0.65 else 7 if buy1h >= 0.58 else 4 if buy1h >= 0.54 else 0
    score += 8 if 0.5 <= change5 <= 8.0 else 0
    score += 8 if 1.0 <= change1h <= 40.0 else 0
    score += 10 if 0 < fdv_liq <= 5 else 8 if 0 < fdv_liq <= 10 else 5 if 0 < fdv_liq <= 20 else 0
    if age_h is not None:
        age = _number(age_h, -1.0)
        score += 4 if 0.5 <= age <= 24.0 else 3 if 24.0 < age <= 168.0 else 1 if age > 168.0 else 0
    tx5 = _number(tok.get("buys_5m")) + _number(tok.get("sells_5m"))
    score += 5 if tx5 >= 40 else 3 if tx5 >= 20 else 0
    return max(0, min(100, int(round(score))))


def entry_filter(tok: dict, cfg: dict) -> tuple[bool, str]:
    """Fail-closed quality gate; no late vertical 5m candles or unknown pair age."""
    price = _number(tok.get("price_usd"))
    age_h = tok.get("pair_age_hours")
    if not tok.get("mint") or price <= 0:
        return False, "mint/prix indisponible"
    if age_h is None:
        return False, "age de paire inconnu"
    age_min = _number(age_h, -1.0) * 60.0
    if age_min < _number(cfg.get("min_pair_age_minutes"), 30.0):
        return False, "paire trop jeune ({:.1f}m)".format(age_min)
    c5 = _number(tok.get("change_5m"))
    c1 = _number(tok.get("change_1h"))
    if not (_number(cfg.get("min_change_5m"), 0.5) <= c5 <= _number(cfg.get("max_change_5m"), 8.0)):
        return False, "mouvement 5m hors zone ({:+.2f}%)".format(c5)
    if not (_number(cfg.get("min_change_1h"), 1.0) <= c1 <= _number(cfg.get("max_change_1h"), 40.0)):
        return False, "tendance 1h hors zone ({:+.2f}%)".format(c1)
    buys = _number(tok.get("buys_5m"))
    sells = _number(tok.get("sells_5m"))
    if buys < _number(cfg.get("min_buys_5m"), 12.0) or buys <= sells:
        return False, "flux de transactions acheteuses insuffisant"
    # DexScreener exposes transaction counts here, not buyer/seller USD volume.
    ratio = _number(tok.get("buy_ratio_5m"), 0.0)
    if ratio < _number(cfg.get("min_buy_ratio_5m"), 0.62):
        return False, "ratio de transactions acheteuses insuffisant"
    if _number(tok.get("vol_accel")) < _number(cfg.get("min_vol_accel"), 1.5):
        return False, "acceleration du volume insuffisante"
    if _number(tok.get("volume_5m")) < _number(cfg.get("min_volume_m5_usd"), 10_000.0):
        return False, "volume 5m insuffisant"
    if _number(tok.get("liquidity_usd")) < _number(cfg.get("min_liquidity_usd"), 50_000.0):
        return False, "liquidite insuffisante"
    if _number(tok.get("volume_24h")) < _number(cfg.get("min_volume_h24_usd"), 100_000.0):
        return False, "volume 24h insuffisant"
    fdv = _number(tok.get("fdv"))
    if fdv <= 0 or fdv > _number(cfg.get("max_fdv_usd"), 30_000_000.0):
        return False, "FDV absente ou trop elevee"
    ratio_fdv_liq = _number(tok.get("fdv_liq_ratio"))
    if ratio_fdv_liq <= 0 or ratio_fdv_liq > _number(cfg.get("max_fdv_liq_ratio"), 20.0):
        return False, "valorisation/liquidite excessive ou inconnue"
    return True, "setup qualifie; attente du repli et du retest"


def update_pullback_retest(state: dict, tok: dict, now_ts: float, cfg: dict) -> tuple[bool, int, str]:
    """Track impulse -> pullback -> rebound -> three distinct observed confirmations."""
    mint = str(tok.get("mint") or "")
    price = _number(tok.get("price_usd"))
    if not mint or price <= 0 or not isfinite(now_ts):
        return False, 0, "prix/mint invalide"
    pending = state.setdefault("pending_candidates", {})
    ttl = _number(cfg.get("setup_ttl_sec"), 180.0)
    minimum = _number(cfg.get("pullback_min_pct"), 0.6)
    maximum = max(minimum, _number(cfg.get("pullback_max_pct"), 2.8))
    rebound_required = _number(cfg.get("pullback_rebound_pct"), 0.6)
    reclaim_gap = _number(cfg.get("pullback_reclaim_pct"), 0.25)
    max_chase = _number(cfg.get("pullback_max_chase_pct"), 0.3)
    required_ticks = max(2, int(_number(cfg.get("confirm_ticks_required"), 3)))
    rec = pending.get(mint)

    def start() -> dict:
        return {"first_seen_ts": now_ts, "last_seen_ts": now_ts,
                "setup_high_price": price, "pullback_low_price": price,
                "phase": "impulse", "confirm_count": 0}

    if not isinstance(rec, dict):
        pending[mint] = start()
        return False, 0, "impulse tracked"
    first = _number(rec.get("first_seen_ts"), now_ts)
    last = _number(rec.get("last_seen_ts"), first)
    if now_ts < last or now_ts - first > ttl or now_ts - last > ttl:
        pending[mint] = start()
        return False, 0, "setup expired; reset"
    if now_ts == last:
        return False, int(_number(rec.get("confirm_count"))), "duplicate snapshot ignored"

    high = _number(rec.get("setup_high_price"), price)
    low = _number(rec.get("pullback_low_price"), price)
    phase = str(rec.get("phase") or "impulse")
    rec["last_seen_ts"] = now_ts

    if phase == "impulse":
        if price > high:
            high = price
            rec["setup_high_price"] = high
        retrace = ((high - price) / high) * 100.0 if high > 0 else 0.0
        if minimum <= retrace <= maximum:
            rec["phase"] = "retest"
            rec["pullback_low_price"] = price
            rec["confirm_count"] = 0
            return False, 0, "pullback {:.2f}% captured".format(retrace)
        if retrace > maximum:
            pending[mint] = start()
            return False, 0, "pullback too deep; reset"
        return False, 0, "waiting for pullback"

    if price > high * (1.0 + max_chase / 100.0):
        pending[mint] = start()
        return False, 0, "price ran away; reset"
    if price < high * (1.0 - maximum / 100.0):
        pending[mint] = start()
        return False, 0, "pullback invalidated; reset"
    low = min(low, price)
    rec["pullback_low_price"] = low
    rebound = ((price - low) / low) * 100.0 if low > 0 else 0.0
    reclaimed = price >= high * (1.0 - reclaim_gap / 100.0)
    if rebound >= rebound_required and reclaimed and price <= high * (1.0 + max_chase / 100.0):
        rec["confirm_count"] = int(_number(rec.get("confirm_count"))) + 1
    else:
        rec["confirm_count"] = 0
    count = int(_number(rec.get("confirm_count")))
    if count >= required_ticks:
        return True, count, "pullback/retest confirmed"
    return False, count, "rebound confirmation {}/{}".format(count, required_ticks)
