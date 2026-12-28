#!/usr/bin/env python3
"""octodesk_paper_trader.py - Moteur de Paper Trading V4 Expert "Regime + 2-Tick + 3-Stage Scale-Out"
100% SIMULE en temps reel, avec plan de controle partage (control.json + commands.jsonl)
pour les 10 bots de Trading Floor (et compatible Windows 11 sans fcntl).

Pure Python stdlib (>= 3.11).
Lit de vraies donnees de marche Solana en lecture seule (DexScreener API publique :
boosts, profiles + recherche rotative PumpSwap / pump.fun / Raydium / Meteora),
evalue les tokens (SCOUT -> RISK -> SIGNAL V3 Selective), et execute des achats/ventes PAPER
100% simules (SNIPER adaptatif A+/B -> EXIT Scale-Out 50% + Moonbag / RUG -> JOURNAL)
sur un solde virtuel de 100 EUR.

Securite stricte :
- Aucun wallet, aucune cle privee, aucune seed phrase, aucune signature, aucune tx reelle.
- Refuse de demarrer en mode LIVE ou si une variable interdite est detectee.
- Le KILL de RISK (blocked_mints) et le HALT (halted) sont absolus.
"""
from __future__ import annotations

import argparse
import contextlib
import hashlib
import json
import os
import signal
import sqlite3
import sys
import time
import urllib.error
import urllib.parse
import urllib.request
import uuid
from datetime import datetime, timezone
from pathlib import Path

try:
    import fcntl
except ImportError:
    fcntl = None  # Windows stdlib compatibility

import octodesk_common as oc

LAMPORTS_PER_SOL = 1_000_000_000
WSOL_MINT = "So11111111111111111111111111111111111111112"
DEX_BASE = "https://api.dexscreener.com"
GECKO_SOL_PRICE = "https://api.geckoterminal.com/api/v2/simple/networks/solana/token_price/" + WSOL_MINT
USER_AGENT = "Mozilla/5.0 (X11; Linux x86_64) OctoDeskPaper/4.0"

DISCOVERY_SEARCH_QUERIES = [
    "pumpswap",
    "pump",
    "raydium sol",
    "meteora sol",
    "bonk",
    "pepe sol",
    "ai sol",
]

EXCLUDED_MINTS = {
    WSOL_MINT,
    "EPjFWdd5AufqSSqeM2qN1xzybapC8G4wEGGkZwyTDt1v",  # USDC
    "Es9vMFrzaCERmJfrF4H2FYD4KCoNkY11McCe8BenwNYB",  # USDT
    "mSoLzYCxHdYgdzU16g5QSh3i5K3z3KZK7ytfqcJm7So",  # mSOL
    "J1toso1uCk3RLmjorhTtrVwY9HJ7X8V9yYac6Y7kGCPn",  # jitoSOL
    "bSo13r4TkiE4KumL71LsHTPpL2euBYLFx6h9HP3piy1",  # bSOL
    "27G8MtK7VtTcCHkpASjSDdkWWYfoqT6ggEuKidVJidD4",  # JLP
    "5oVNBeEEQvYi1cX3ir8Dx5n1P7pdxydbGF2X4TxVusJm",  # INF
    "2b1kV6DkPAnxd5ixfnxCpjxmKwqjjaYmCZfHsFu24GXo",  # PYUSD
    "USDSwr9ApdHk5bvJKMjzff41FfuX8bSxdKcR81vTwcA",  # USDS
    "cbbtcf3aa214zXHbiAZQwf4122FBYbraNdFqgw4iMij",  # cbBTC
    "7vfCXTUXx5WJV5JADk17DUJ4ksgau7utNKj4b963voxs",  # WETH
    "3NZ9JMVBmGAqocybic2c7LQCJScmgsAZ6vQqTDzcqmJh",  # WBTC
    "JUPyiwrYJFskUPiHa7hkeR8VUtAeFoSYbKedZNsDvCN",  # JUP
    "4k3Dyjzvzp8eMZWUXbBCjEvwSkkk59S5iCNLY3QrkX6R",  # RAY
    "DezXAZ8z7PnrnRJjz3wXBoRgixCa6xjnB7YaB1pPB263",  # BONK
}

EXCLUDED_SYMBOLS = {
    "SOL", "WSOL", "USDC", "USDT", "WBTC", "WETH", "ETH", "BTC",
    "JLP", "MSOL", "JITOSOL", "BSOL", "INF", "PYUSD", "USDS",
    "EURC", "STSOL", "CBBTC", "USD1", "DAI", "JUP", "RAY", "BONK",
}

DEFAULT_PAPER_CFG = {
    "leverage": 1.0,
    "max_leverage": 20.0,
    "enabled": True,
    "engine_version": "v4-expert",
    "starting_balance_eur": 100.0,
    "position_size_eur": 8.0,
    "tier_a_min_score": 85,
    "tier_a_size_eur": 12.0,
    "tier_b_size_eur": 8.0,
    "dynamic_sizing": True,
    "tier_a_equity_pct": 12.0,
    "tier_b_equity_pct": 8.0,
    "min_trade_eur": 5.0,
    "max_trade_eur": 250.0,
    "starting_balance_sol": 10.0,
    "position_size_sol": 0.25,
    "max_open_positions": 3,
    "scan_interval_sec": 4,
    # 3-Stage Asymmetric Scale-Out (V4 Expert)
    "tp1_pct": 10.0,
    "tp1_fraction": 0.40,
    "tp1_be_floor_pct": 1.8,
    "tp2_pct": 28.0,
    "tp2_fraction": 0.35,
    "partial_tp_pct": 10.0,
    "partial_tp_fraction": 0.40,
    "moonbag_be_floor_pct": 5.0,
    "moonbag_trail_wide_pct": 10.0,
    "moonbag_trail_tight_pct": 7.0,
    "moonbag_tight_arm_pct": 50.0,
    "breakeven_arm_pct": 4.5,
    "breakeven_floor_pct": 1.5,
    "stop_loss_pct": -5.5,
    "rug_liquidity_drop_pct": 18.0,
    "max_hold_minutes": 8.0,
    "stagnation_max_pnl_pct": 2.0,
    "circuit_breaker_drawdown_pct": 15.0,
    "consecutive_loss_pause_count": 3,
    "consecutive_loss_pause_minutes": 15,
    # SOL Market Regime Guard
    "sol_defensive_15m_pct": -1.5,
    "sol_defensive_60m_pct": -3.0,
    "sol_recover_15m_pct": -0.8,
    "sol_recover_60m_pct": -2.0,
    # 2-Tick Micro-Structure Confirmation
    "confirm_ticks_required": 2,
    "confirm_ttl_sec": 60.0,
    "confirm_price_hold_ratio": 0.99,
    # Realistic Execution (Pool-Depth Impact + Solana Priority Fee)
    "base_slippage_bps": 25.0,
    "max_impact_bps": 400.0,
    "slippage_sim_bps": 25,
    "sim_priority_fee_sol": 0.0005,
    # Entry & Risk Filters
    "min_liquidity_usd": 35000.0,
    "min_volume_h24_usd": 60000.0,
    "min_volume_m5_usd": 8000.0,
    "max_fdv_usd": 50000000.0,
    "max_fdv_liq_ratio": 30.0,
    "min_pair_age_minutes": 5.0,
    "min_signal_score": 74,
    "min_change_5m": 2.0,
    "max_change_5m": 18.0,
    "min_change_1h": 0.0,
    "max_change_1h": 120.0,
    "min_buys_5m": 18,
    "min_buy_ratio_5m": 0.60,
    "min_vol_accel": 1.8,
    "max_trades_per_hour": 15,
    "cooldown_minutes": 5,
    "win_cooldown_minutes": 25,
    "loss_cooldown_minutes": 45,
    "discovery_every_n_cycles": 2,
    "discovery_queries_per_refresh": 2,
    "discovery_pool_max_mints": 140,
    "discovery_pool_ttl_sec": 720,
    "fx_refresh_sec": 900,
    "fx_fallback_usd_eur": 0.92,
}

SAFE_OVERRIDE_BOUNDS = {
    "max_open_positions": (int, 1, 10),
    "position_size_sol": (float, 0.01, 5.0),
    "partial_tp_pct": (float, 5.0, 500.0),
    "stop_loss_pct": (float, -95.0, -1.0),
    "min_liquidity_usd": (float, 1000.0, 10_000_000.0),
    "min_volume_h24_usd": (float, 1000.0, 100_000_000.0),
    "min_signal_score": (int, 1, 100),
    "max_hold_minutes": (float, 1.0, 1440.0),
}

_stop = False


def _handle_stop(signum, frame):  # noqa: ARG001
    global _stop
    _stop = True


def log(cfg: dict, msg: str) -> None:
    oc.append_log(cfg["_runtime_dir"] / "paper.log", msg)


@contextlib.contextmanager
def control_lock(cfg: dict):
    lock_path = cfg["_runtime_dir"] / "control.lock"
    lock_path.parent.mkdir(parents=True, exist_ok=True)
    with open(lock_path, "a+", encoding="utf-8") as fh:
        if fcntl is not None:
            fcntl.flock(fh.fileno(), fcntl.LOCK_EX)
        try:
            yield
        finally:
            if fcntl is not None:
                fcntl.flock(fh.fileno(), fcntl.LOCK_UN)


def default_control() -> dict:
    return {
        "schema": "octodesk.control.v1",
        "halted": False,
        "halted_by": None,
        "halt_reason": None,
        "halted_at_utc": None,
        "blocked_mints": {},
        "priority_leads": [],
        "overrides": {},
        "seat_notes": {},
        "updated_at_utc": None,
    }


def load_control_and_drain_commands(cfg: dict) -> tuple[dict, list[dict]]:
    ctrl_path = cfg.get("_control_path")
    cmd_path = cfg.get("_commands_path")
    if not ctrl_path and not cmd_path:
        return default_control(), []
    ctrl = default_control()
    cmds: list[dict] = []
    with control_lock(cfg):
        if ctrl_path and Path(ctrl_path).is_file():
            try:
                raw = json.loads(Path(ctrl_path).read_text(encoding="utf-8"))
                if isinstance(raw, dict):
                    ctrl.update(raw)
            except (OSError, ValueError):
                pass
        elif ctrl_path:
            oc.atomic_write_json(Path(ctrl_path), ctrl)

        if cmd_path and Path(cmd_path).is_file():
            try:
                lines = Path(cmd_path).read_text(encoding="utf-8").splitlines()
                for ln in lines:
                    ln = ln.strip()
                    if not ln:
                        continue
                    try:
                        obj = json.loads(ln)
                        if isinstance(obj, dict):
                            cmds.append(obj)
                    except ValueError:
                        continue
                if lines:
                    Path(cmd_path).write_text("", encoding="utf-8")
            except OSError:
                pass
    return ctrl, cmds


def get_paper_cfg(cfg: dict, overrides: dict | None = None) -> dict:
    raw = cfg.get("paper_engine")
    merged = dict(DEFAULT_PAPER_CFG)
    if isinstance(raw, dict):
        merged.update(raw)
    if isinstance(overrides, dict):
        for k, v in overrides.items():
            if k in SAFE_OVERRIDE_BOUNDS:
                typ, lo, hi = SAFE_OVERRIDE_BOUNDS[k]
                try:
                    val = typ(v)
                    if lo <= val <= hi:
                        merged[k] = val
                except (TypeError, ValueError):
                    pass
    tp1_pct = max(3.0, float(merged.get("tp1_pct", merged.get("partial_tp_pct", 10.0))))
    tp1_frac = max(0.1, min(0.8, float(merged.get("tp1_fraction", 0.40))))
    tp2_frac = max(0.05, min(0.95 - tp1_frac, float(merged.get("tp2_fraction", 0.35))))
    base_slip = max(0.0, min(1000.0, float(merged.get("base_slippage_bps", merged.get("slippage_sim_bps", 25.0)))))
    out = {
        "enabled": bool(merged.get("enabled", True)),
        "engine_version": str(merged.get("engine_version", "v4-expert")),
        "starting_balance_eur": max(10.0, float(merged.get("starting_balance_eur", 100.0))),
        "position_size_eur": max(1.0, float(merged.get("position_size_eur", 8.0))),
        "tier_a_min_score": max(1, min(100, int(merged.get("tier_a_min_score", 85)))),
        "tier_a_size_eur": max(2.0, float(merged.get("tier_a_size_eur", 12.0))),
        "tier_b_size_eur": max(2.0, float(merged.get("tier_b_size_eur", 8.0))),
        "dynamic_sizing": bool(merged.get("dynamic_sizing", True)),
        "tier_a_equity_pct": max(1.0, min(50.0, float(merged.get("tier_a_equity_pct", 12.0)))),
        "tier_b_equity_pct": max(1.0, min(40.0, float(merged.get("tier_b_equity_pct", 8.0)))),
        "min_trade_eur": max(1.0, float(merged.get("min_trade_eur", 5.0))),
        "max_trade_eur": max(10.0, float(merged.get("max_trade_eur", 250.0))),
        "starting_balance_sol": max(0.05, float(merged.get("starting_balance_sol", 10.0))),
        "position_size_sol": max(0.01, float(merged.get("position_size_sol", 0.25))),
        "max_open_positions": max(1, min(10, int(merged.get("max_open_positions", 3)))),
        "scan_interval_sec": max(3, min(300, int(merged.get("scan_interval_sec", 4)))),
        "tp1_pct": tp1_pct,
        "tp1_fraction": tp1_frac,
        "tp1_be_floor_pct": max(0.0, float(merged.get("tp1_be_floor_pct", 1.8))),
        "pre_tp_trail_arm_pct": max(1.0, float(merged.get("pre_tp_trail_arm_pct", 4.0))),
        "pre_tp_trail_distance_pct": max(0.5, float(merged.get("pre_tp_trail_distance_pct", 2.0))),
        "post_tp1_trail_arm_pct": max(1.0, float(merged.get("post_tp1_trail_arm_pct", 5.0))),
        "post_tp1_trail_distance_pct": max(0.5, float(merged.get("post_tp1_trail_distance_pct", 2.5))),
        "tp2_pct": max(tp1_pct + 2.0, float(merged.get("tp2_pct", 28.0))),
        "tp2_fraction": tp2_frac,
        "partial_tp_pct": tp1_pct,
        "partial_tp_fraction": tp1_frac,
        "moonbag_be_floor_pct": max(0.0, float(merged.get("moonbag_be_floor_pct", 5.0))),
        "moonbag_trail_wide_pct": max(2.0, float(merged.get("moonbag_trail_wide_pct", 10.0))),
        "moonbag_trail_tight_pct": max(2.0, float(merged.get("moonbag_trail_tight_pct", 7.0))),
        "moonbag_tight_arm_pct": max(20.0, float(merged.get("moonbag_tight_arm_pct", 50.0))),
        "breakeven_arm_pct": max(1.0, float(merged.get("breakeven_arm_pct", 4.5))),
        "breakeven_floor_pct": max(0.0, float(merged.get("breakeven_floor_pct", 1.5))),
        "stop_loss_pct": min(-1.0, float(merged.get("stop_loss_pct", -5.5))),
        "rug_liquidity_drop_pct": max(5.0, float(merged.get("rug_liquidity_drop_pct", 18.0))),
        "max_hold_minutes": max(1.0, float(merged.get("max_hold_minutes", 8.0))),
        "stagnation_max_pnl_pct": float(merged.get("stagnation_max_pnl_pct", 2.0)),
        "circuit_breaker_drawdown_pct": max(5.0, min(90.0, float(merged.get("circuit_breaker_drawdown_pct", 15.0)))),
        "consecutive_loss_pause_count": max(1, min(20, int(merged.get("consecutive_loss_pause_count", 3)))),
        "consecutive_loss_pause_minutes": max(1, min(240, int(merged.get("consecutive_loss_pause_minutes", 15)))),
        "sol_defensive_15m_pct": min(-0.2, float(merged.get("sol_defensive_15m_pct", -1.5))),
        "sol_defensive_60m_pct": min(-0.5, float(merged.get("sol_defensive_60m_pct", -3.0))),
        "sol_recover_15m_pct": float(merged.get("sol_recover_15m_pct", -0.8)),
        "sol_recover_60m_pct": float(merged.get("sol_recover_60m_pct", -2.0)),
        "confirm_ticks_required": max(1, min(5, int(merged.get("confirm_ticks_required", 2)))),
        "confirm_ttl_sec": max(10.0, min(300.0, float(merged.get("confirm_ttl_sec", 60.0)))),
        "confirm_price_hold_ratio": max(0.80, min(1.05, float(merged.get("confirm_price_hold_ratio", 0.99)))),
        "base_slippage_bps": base_slip,
        "max_impact_bps": max(0.0, min(2000.0, float(merged.get("max_impact_bps", 400.0)))),
        "slippage_sim_bps": int(round(base_slip)),
        "sim_priority_fee_sol": max(0.0, min(0.05, float(merged.get("sim_priority_fee_sol", 0.0005)))),
        "min_liquidity_usd": max(1000.0, float(merged.get("min_liquidity_usd", 35000.0))),
        "min_volume_h24_usd": max(1000.0, float(merged.get("min_volume_h24_usd", 60000.0))),
        "min_volume_m5_usd": max(0.0, float(merged.get("min_volume_m5_usd", 8000.0))),
        "max_fdv_usd": max(100_000.0, float(merged.get("max_fdv_usd", 50_000_000.0))),
        "max_fdv_liq_ratio": max(5.0, float(merged.get("max_fdv_to_liq_ratio", merged.get("max_fdv_liq_ratio", 30.0)))),
        "min_pair_age_minutes": max(0.0, float(merged.get("min_pair_age_minutes", 5.0))),
        "min_signal_score": max(1, min(100, int(merged.get("min_signal_score", 74)))),
        "min_change_5m": float(merged.get("min_change_m5_pct", merged.get("min_change_5m", 2.0))),
        "max_change_5m": float(merged.get("max_change_m5_pct", merged.get("max_change_5m", 18.0))),
        "min_change_1h": float(merged.get("min_change_h1_pct", merged.get("min_change_1h", 0.0))),
        "max_change_1h": float(merged.get("max_change_h1_pct", merged.get("max_change_1h", 120.0))),
        "min_buys_5m": max(1, int(merged.get("min_buys_m5", merged.get("min_buys_5m", 18)))),
        "min_buy_ratio_5m": max(0.50, min(0.95, float(merged.get("min_buy_ratio_m5", merged.get("min_buy_ratio_5m", 0.60))))),
        "min_vol_accel": max(0.0, float(merged.get("min_vol_accel", 1.8))),
        "max_trades_per_hour": max(1, min(200, int(merged.get("max_trades_per_hour", 15)))),
        "cooldown_minutes": max(1, int(merged.get("cooldown_minutes", 5))),
        "win_cooldown_minutes": max(1, int(merged.get("win_cooldown_minutes", 25))),
        "loss_cooldown_minutes": max(1, int(merged.get("loss_cooldown_minutes", 45))),
        "discovery_every_n_cycles": max(1, min(20, int(merged.get("discovery_every_n_cycles", 2)))),
        "discovery_queries_per_refresh": max(1, min(4, int(merged.get("discovery_queries_per_refresh", 2)))),
        "discovery_pool_max_mints": max(40, min(200, int(merged.get("discovery_pool_max_mints", 140)))),
        "discovery_pool_ttl_sec": max(120, min(3600, int(merged.get("discovery_pool_ttl_sec", 720)))),
        "fx_refresh_sec": max(60, int(merged.get("fx_refresh_sec", 900))),
        "fx_fallback_usd_eur": max(0.5, min(2.0, float(merged.get("fx_fallback_usd_eur", 0.92)))),
    }
    out["leverage"], out["max_leverage"] = oc.leverage_settings(cfg)
    return out


_fx_cache: dict = {"rate": None, "ts": 0.0, "source": "fallback"}


def fetch_usd_eur(pcfg: dict, cfg: dict) -> tuple[float, str]:
    now = time.time()
    if _fx_cache["rate"] and (now - _fx_cache["ts"]) < pcfg["fx_refresh_sec"]:
        return float(_fx_cache["rate"]), str(_fx_cache["source"])
    for url, src in (
        ("https://open.er-api.com/v6/latest/USD", "open.er-api.com"),
        ("https://api.frankfurter.app/latest?from=USD&to=EUR", "frankfurter.app"),
    ):
        try:
            j = http_get_json(url, timeout=8)
            r = _num((j.get("rates") or {}).get("EUR"))
            if 0.5 < r < 2.0:
                _fx_cache.update({"rate": r, "ts": now, "source": src})
                return r, src
        except Exception:
            continue
    if _fx_cache["rate"]:
        return float(_fx_cache["rate"]), str(_fx_cache["source"])
    return float(pcfg["fx_fallback_usd_eur"]), "fallback"


def sol_eur(st: dict) -> float | None:
    s = _num(st.get("sol_price_usd"))
    fx = _num(st.get("usd_eur"))
    if s > 5.0 and fx > 0.3:
        return s * fx
    return None


def eur_to_sol(amount_eur: float, st: dict) -> float:
    px = sol_eur(st)
    if px and px > 0:
        return amount_eur / px
    return 0.0


def refresh_eur_sol_marks(st: dict) -> None:
    px = sol_eur(st)
    if not px:
        return
    st["sol_price_eur"] = round(px, 6)
    if st.get("balance_eur") is not None:
        st["balance_sol"] = round(float(st["balance_eur"]) / px, 6)
    if st.get("equity_eur") is not None:
        st["equity_sol"] = round(float(st["equity_eur"]) / px, 6)
    if st.get("realised_pnl_eur") is not None:
        st["realised_pnl_sol"] = round(float(st["realised_pnl_eur"]) / px, 6)
    if st.get("unrealised_pnl_eur") is not None:
        st["unrealised_pnl_sol"] = round(float(st["unrealised_pnl_eur"]) / px, 6)
    if st.get("total_pnl_eur") is not None:
        st["total_pnl_sol"] = round(float(st["total_pnl_eur"]) / px, 6)
    if st.get("starting_balance_eur") is not None and st.get("starting_sol_price_eur"):
        st["starting_balance_sol"] = round(float(st["starting_balance_eur"]) / float(st["starting_sol_price_eur"]), 6)


def ensure_capital(st: dict, pcfg: dict) -> bool:
    if st.get("capital_initialized"):
        return True
    px = sol_eur(st)
    if not px:
        return False
    start_eur = float(pcfg["starting_balance_eur"])
    start_sol = round(start_eur / px, 6)
    st["starting_balance_eur"] = round(start_eur, 4)
    st["balance_eur"] = round(start_eur, 4)
    st["equity_eur"] = round(start_eur, 4)
    st["realised_pnl_eur"] = 0.0
    st["unrealised_pnl_eur"] = 0.0
    st["total_pnl_eur"] = 0.0
    st["starting_balance_sol"] = start_sol
    st["balance_sol"] = start_sol
    st["equity_sol"] = start_sol
    st["capital_initialized"] = True
    st["starting_sol_price_eur"] = round(px, 6)
    return True


def entry_filter(tok: dict, pcfg: dict) -> tuple[bool, str]:
    """Entree V3 Selective Breakout sur breakouts propres (donnees DexScreener reelles)."""
    c5 = tok["change_5m"]
    c1 = tok["change_1h"]
    if not (pcfg["min_change_5m"] <= c5 <= pcfg["max_change_5m"]):
        return False, f"momentum 5m hors zone ({c5:+.1f}%, requis {pcfg['min_change_5m']:+.1f} a {pcfg['max_change_5m']:+.1f})"
    if not (pcfg["min_change_1h"] <= c1 <= pcfg["max_change_1h"]):
        return False, f"variation 1h hors zone ({c1:+.1f}%, requis {pcfg['min_change_1h']:+.1f} a {pcfg['max_change_1h']:+.1f})"
    b5, s5 = tok["buys_5m"], tok["sells_5m"]
    if b5 < pcfg["min_buys_5m"]:
        return False, f"activite 5m trop faible ({b5} achats < {pcfg['min_buys_5m']})"
    # Eviter de rejeter les signaux a l'equilibre exact : le ratio et le score
    # mesurent deja la pression acheteuse. Une domination stricte est exigee
    # seulement lorsque le ratio depasse 50 %.
    if b5 < s5:
        return False, f"pression vendeuse 5m ({b5}B/{s5}S)"
    r5 = tok["buy_ratio_5m"]
    if r5 < pcfg["min_buy_ratio_5m"]:
        return False, f"ratio achats 5m {r5:.2f} < {pcfg['min_buy_ratio_5m']:.2f}"
    va = float(tok.get("vol_accel") or 0.0)
    if va < pcfg["min_vol_accel"]:
        return False, f"acceleration volume faible ({va:.2f}x < {pcfg['min_vol_accel']:.1f}x)"
    v5 = float(tok.get("volume_5m") or 0.0)
    if v5 < pcfg["min_volume_m5_usd"]:
        return False, f"volume 5m insuffisant (${v5:,.0f} < ${pcfg['min_volume_m5_usd']:,.0f})"
    age_h = tok.get("pair_age_hours")
    min_age_m = float(pcfg.get("min_pair_age_minutes", 5.0))
    if age_h is not None and (age_h * 60.0) < min_age_m:
        return False, f"paire trop jeune ({age_h * 60.0:.1f}m < {min_age_m:.0f}m)"
    if tok["fdv"] > 0 and tok["fdv_liq_ratio"] > pcfg["max_fdv_liq_ratio"]:
        return False, f"ratio FDV/liq trop eleve ({tok['fdv_liq_ratio']:.1f}x > {pcfg['max_fdv_liq_ratio']:.0f}x)"
    if tok["liquidity_usd"] < pcfg["min_liquidity_usd"]:
        return False, "liquidite insuffisante"
    if tok["volume_24h"] < pcfg["min_volume_h24_usd"]:
        return False, "volume 24h insuffisant"
    return True, "filtres entree V3 OK"


def compute_exec_slippage_bps(trade_eur: float, liquidity_usd: float, usd_eur: float, pcfg: dict) -> float:
    """Slippage dynamique V4 Expert : base_slippage_bps + impact profondeur du pool."""
    fx = max(float(usd_eur or pcfg.get("fx_fallback_usd_eur", 0.92)), 0.01)
    trade_usd = max(0.0, float(trade_eur)) / fx
    liq = max(float(liquidity_usd or 0.0), 1.0)
    impact = min(float(pcfg.get("max_impact_bps", 400.0)), (trade_usd / liq) * 10000.0)
    return round(float(pcfg.get("base_slippage_bps", 25.0)) + impact, 2)


def compute_sim_fee(st: dict, pcfg: dict, leverage: float = 1.0) -> tuple[float, float]:
    """Frais fixes de priorite Solana simules (en EUR et SOL), independants du levier."""
    # Un priority fee est un cout de transaction reseau : il ne doit pas etre
    # multiplie par le levier notionnel de la position.
    fee_sol = max(0.0, float(pcfg.get("sim_priority_fee_sol", 0.0005)))
    px_eur = sol_eur(st) or 0.0
    fee_eur = round(fee_sol * px_eur, 6) if px_eur > 0 else 0.0
    return fee_eur, round(fee_sol, 6)


def _lookup_sol_ref_price(history: list, target_ts: float, now_ts: float, window_sec: float) -> float | None:
    """Retourne le prix SOL le plus proche de target_ts si l'historique couvre la fenetre."""
    if not history:
        return None
    best_px = None
    best_diff = None
    max_slack = max(120.0, window_sec * 0.25)
    for item in history:
        if not isinstance(item, (list, tuple)) or len(item) < 2:
            continue
        ts, px = float(item[0]), float(item[1])
        if px <= 0:
            continue
        diff = abs(ts - target_ts)
        if diff > max_slack:
            continue
        if best_diff is None or diff < best_diff:
            best_diff = diff
            best_px = px
    return best_px


def update_sol_regime(st: dict, sol_px: float | None, now_ts: float, pcfg: dict) -> tuple[str, bool]:
    """Filtre de regime SOL (fenetre glissante 90 min, hysterese DEFENSIVE / NORMAL)."""
    hist = [
        [float(x[0]), float(x[1])]
        for x in (st.get("sol_price_history") or [])
        if isinstance(x, (list, tuple)) and len(x) >= 2 and float(x[0]) >= (now_ts - 5400.0)
    ]
    if sol_px is not None and sol_px > 10.0:
        if not hist or abs(now_ts - hist[-1][0]) >= 1.0 or abs(sol_px - hist[-1][1]) > 1e-6:
            hist.append([round(now_ts, 2), round(float(sol_px), 4)])
        else:
            hist[-1] = [round(now_ts, 2), round(float(sol_px), 4)]
    st["sol_price_history"] = hist[-1500:]

    cur_px = float(sol_px) if (sol_px is not None and sol_px > 10.0) else (hist[-1][1] if hist else 0.0)
    ref_15 = _lookup_sol_ref_price(hist, now_ts - 900.0, now_ts, 900.0)
    ref_60 = _lookup_sol_ref_price(hist, now_ts - 3600.0, now_ts, 3600.0)

    c15 = round(((cur_px - ref_15) / ref_15) * 100.0, 2) if (cur_px > 0 and ref_15) else None
    c60 = round(((cur_px - ref_60) / ref_60) * 100.0, 2) if (cur_px > 0 and ref_60) else None
    st["sol_change_15m_pct"] = c15
    st["sol_change_60m_pct"] = c60

    prev_regime = str(st.get("market_regime") or "NORMAL")
    def_15 = float(pcfg.get("sol_defensive_15m_pct", -1.5))
    def_60 = float(pcfg.get("sol_defensive_60m_pct", -3.0))
    rec_15 = float(pcfg.get("sol_recover_15m_pct", -0.8))
    rec_60 = float(pcfg.get("sol_recover_60m_pct", -2.0))

    if (c15 is not None and c15 <= def_15) or (c60 is not None and c60 <= def_60):
        new_regime = "DEFENSIVE"
    elif prev_regime == "DEFENSIVE":
        ok_15 = (c15 is None) or (c15 > rec_15)
        ok_60 = (c60 is None) or (c60 > rec_60)
        new_regime = "NORMAL" if (ok_15 and ok_60) else "DEFENSIVE"
    else:
        new_regime = "NORMAL"

    st["market_regime"] = new_regime
    return new_regime, (new_regime != prev_regime)


def prune_pending_candidates(st: dict, now_ts: float, pcfg: dict) -> None:
    ttl = float(pcfg.get("confirm_ttl_sec", 60.0))
    pending = st.get("pending_candidates") or {}
    cleaned = {}
    for mint, rec in pending.items():
        if not isinstance(rec, dict):
            continue
        first_ts = float(rec.get("first_seen_ts") or 0.0)
        last_ts = float(rec.get("last_seen_ts") or first_ts)
        if (now_ts - first_ts) <= ttl and (now_ts - last_ts) <= ttl:
            cleaned[mint] = rec
    st["pending_candidates"] = cleaned


def check_pending_confirmation(st: dict, tok: dict, now_ts: float, pcfg: dict) -> tuple[bool, int, str]:
    """Confirmation 2 ticks consecutifs + maintien du prix (>= 0.99 * first_price_usd)."""
    req_ticks = int(pcfg.get("confirm_ticks_required", 2))
    ttl = float(pcfg.get("confirm_ttl_sec", 60.0))
    hold_ratio = float(pcfg.get("confirm_price_hold_ratio", 0.99))
    mint = tok["mint"]
    cur_px = float(tok.get("price_usd") or 0.0)
    pending = st.setdefault("pending_candidates", {})
    rec = pending.get(mint)

    if not isinstance(rec, dict) or (now_ts - float(rec.get("first_seen_ts") or 0.0)) > ttl:
        pending[mint] = {
            "first_seen_ts": now_ts,
            "last_seen_ts": now_ts,
            "first_price_usd": cur_px,
            "confirm_count": 1,
        }
        if req_ticks <= 1:
            pending.pop(mint, None)
            return True, 1, "confirmed"
        return False, 1, f"confirm 1/{req_ticks}"

    first_px = float(rec.get("first_price_usd") or 0.0)
    if first_px <= 0 or cur_px < first_px * hold_ratio:
        pending[mint] = {
            "first_seen_ts": now_ts,
            "last_seen_ts": now_ts,
            "first_price_usd": cur_px,
            "confirm_count": 1,
        }
        return False, 1, "price_hold_reset"

    if now_ts > float(rec.get("last_seen_ts") or 0.0):
        rec["confirm_count"] = int(rec.get("confirm_count") or 1) + 1
        rec["last_seen_ts"] = now_ts
    cnt = int(rec.get("confirm_count") or 1)
    if cnt >= req_ticks:
        return True, cnt, "confirmed"
    return False, cnt, f"confirm {cnt}/{req_ticks}"


def compute_quant_metrics(st: dict) -> dict:
    """Metriques quantitatives temps reel (PF, esperance, drawdown max, payoff, frais, regime)."""
    start_eur = float(st.get("starting_balance_eur") or 100.0)
    equity_eur = float(st.get("equity_eur") if st.get("equity_eur") is not None else start_eur)
    peak_eq = max(float(st.get("peak_equity_eur") or start_eur), start_eur, equity_eur)
    st["peak_equity_eur"] = round(peak_eq, 4)
    cur_dd = ((peak_eq - equity_eur) / peak_eq) * 100.0 if peak_eq > 0 else 0.0
    max_dd = max(float(st.get("max_drawdown_pct") or 0.0), cur_dd)
    st["max_drawdown_pct"] = round(max_dd, 2)

    gross_profit = float(st.get("stats_gross_profit_eur") or 0.0)
    gross_loss = float(st.get("stats_gross_loss_eur") or 0.0)
    win_cnt = int(st.get("stats_win_count") or 0)
    loss_cnt = int(st.get("stats_loss_count") or 0)
    closed_cnt = int(st.get("stats_closed_count") or 0)
    total_hold = float(st.get("stats_total_hold_minutes") or 0.0)
    total_fees = float(st.get("total_fees_eur") or 0.0)
    realised_total = float(st.get("realised_pnl_eur") or 0.0)

    profit_factor = round(gross_profit / gross_loss, 2) if gross_loss > 1e-9 else None
    expectancy = round(realised_total / closed_cnt, 4) if closed_cnt > 0 else 0.0
    avg_win = round(gross_profit / win_cnt, 4) if win_cnt > 0 else 0.0
    avg_loss = round(-gross_loss / loss_cnt, 4) if loss_cnt > 0 else 0.0
    payoff_ratio = round(avg_win / abs(avg_loss), 2) if (loss_cnt > 0 and abs(avg_loss) > 1e-9) else None
    avg_hold = round(total_hold / closed_cnt, 2) if closed_cnt > 0 else 0.0

    qm = {
        "profit_factor": profit_factor,
        "expectancy_eur": expectancy,
        "max_drawdown_pct": round(max_dd, 2),
        "avg_win_eur": avg_win,
        "avg_loss_eur": avg_loss,
        "payoff_ratio": payoff_ratio,
        "avg_hold_minutes": avg_hold,
        "total_fees_eur": round(total_fees, 4),
        "market_regime": str(st.get("market_regime") or "NORMAL"),
        "sol_change_15m_pct": st.get("sol_change_15m_pct"),
        "sol_change_60m_pct": st.get("sol_change_60m_pct"),
    }
    st["quant_metrics"] = qm
    return qm



def reload_leverage(cfg: dict, pcfg: dict | None = None) -> tuple[float, float]:
    """Relit uniquement le levier depuis config.json a chaque cycle."""
    path = cfg.get("_config_path")
    if path:
        try:
            raw = oc.read_leverage_config(Path(path))
        except oc.ConfigError as exc:
            log(cfg, f"levier inchange: {exc}")
            lev, mx = oc.leverage_settings(cfg)
        else:
            lev, mx = oc.leverage_settings(raw)
            pe = cfg.get("paper_engine")
            pe = dict(pe) if isinstance(pe, dict) else {}
            pe["leverage"] = lev
            pe["max_leverage"] = mx
            cfg["paper_engine"] = pe
    else:
        lev, mx = oc.leverage_settings(cfg)
    if pcfg is not None:
        pcfg["leverage"] = lev
        pcfg["max_leverage"] = mx
    return lev, mx


def _position_leverage(pos: dict) -> float:
    return float(pos.get("leverage") or 1.0)


def _leverage_fields(pos: dict) -> dict:
    keys = ("leverage", "margin_eur", "notional_eur", "margin_usd", "notional_usd", "liq_price_usd")
    if "leverage" not in pos:
        return {"leverage": 1.0}
    out = {k: pos[k] for k in keys if k in pos}
    for k in ("remaining_margin_eur", "remaining_notional_eur", "remaining_notional_usd", "remaining_qty"):
        if k in pos:
            out[k] = pos[k]
    return out


def _qty_pnl_eur(pos: dict, fraction: float, price: float) -> float:
    """PnL EUR de la fraction initiale, calcule depuis la quantite notionnelle."""
    qty = float(pos["qty"]) * fraction
    return qty * (float(price) - float(pos["entry_price_usd"])) * float(pos["entry_usd_eur"])


def _remaining_ratio(pos: dict) -> float:
    initial = float(pos.get("margin_eur") or 0.0)
    if initial > 0:
        return max(0.0, float(pos.get("size_eur") or 0.0) / initial)
    return max(0.0, float(pos.get("remaining_fraction") or 0.0))


def is_liquidatable(pos: dict) -> bool:
    if "leverage" not in pos or "entry_price_usd" not in pos or "current_price_usd" not in pos:
        return False
    cur = float(pos["current_price_usd"])
    liq = pos.get("liq_price_usd")
    if liq is not None and cur <= float(liq) + 1e-15:
        return True
    remaining_margin = float(pos.get("size_eur") or 0.0)
    unrealised = _qty_pnl_eur(pos, _remaining_ratio(pos), cur)
    return remaining_margin > 0 and unrealised <= -0.90 * remaining_margin + 1e-12


def _notional_slippage(notional_usd: float, liquidity_usd: float, usd_eur: float, pcfg: dict) -> float:
    fx = max(float(usd_eur or pcfg.get("fx_fallback_usd_eur", 0.92)), 0.01)
    return compute_exec_slippage_bps(notional_usd * fx, liquidity_usd, usd_eur, pcfg)


def _settle_leveraged_exit(pos: dict, margin: float, fraction: float, exit_px: float,
                           fee_eur: float, fee_sol: float) -> tuple[float, float, float, float]:
    """Retourne proceeds, PnL realise et frais effectifs, avec perte isolee plafonnee."""
    pnl = _qty_pnl_eur(pos, fraction, exit_px)
    proceeds = margin + pnl - fee_eur
    # Pour les positions a levier, reserver aussi la part des frais d'entree :
    # la perte totale de cette fraction ne peut pas depasser sa marge.
    floor = 0.0
    if _position_leverage(pos) > 1.0:
        floor = float(pos.get("buy_fee_eur") or 0.0) * fraction
    if proceeds < floor:
        # Ne comptabiliser que les frais effectivement couverts par la marge.
        available = max(0.0, margin + pnl - floor)
        charged = min(fee_eur, available)
        if fee_eur > 0:
            fee_sol = round(fee_sol * (charged / fee_eur), 9)
        fee_eur = round(charged, 6)
        proceeds = floor
    return proceeds, proceeds - margin, fee_eur, fee_sol


def decide_exit(pos: dict, pcfg: dict, raw_pnl_pct: float, peak_pnl_pct: float, hold_min: float) -> str | None:
    """Moteur de sortie asymetrique V4 Expert : 3 paliers (TP1 40% @ +10%, TP2 35% @ +28%, Moonbag 25%)."""
    if is_liquidatable(pos):
        return "LIQUIDATED"
    if pos["entry_liquidity_usd"] > 0 and pos["current_liquidity_usd"] > 0:
        liq_drop = (pos["entry_liquidity_usd"] - pos["current_liquidity_usd"]) / pos["entry_liquidity_usd"]
        if liq_drop >= pcfg["rug_liquidity_drop_pct"] / 100.0:
            return "RUG_ALERT"

    # Stage 3 : Moonbag 25% restant (apres TP2) — pas de time-stop
    if pos.get("tp2_taken"):
        if raw_pnl_pct <= pcfg["moonbag_be_floor_pct"]:
            return "MOONBAG_BE"
        trail_dist = (
            pcfg["moonbag_trail_tight_pct"]
            if peak_pnl_pct >= pcfg["moonbag_tight_arm_pct"]
            else pcfg["moonbag_trail_wide_pct"]
        )
        if (peak_pnl_pct - raw_pnl_pct) >= trail_dist:
            return "MOONBAG_TRAIL"
        return None

    # Stage 2 : Post-TP1 (60% restant). Le trailing protege le gain
    # au lieu d'attendre passivement TP2 pendant un retournement.
    if pos.get("tp1_taken"):
        if raw_pnl_pct >= pcfg["tp2_pct"]:
            return "PARTIAL_TP2_35"
        post_arm = float(pcfg.get("post_tp1_trail_arm_pct", 5.0))
        post_dist = float(pcfg.get("post_tp1_trail_distance_pct", 2.5))
        if peak_pnl_pct >= post_arm and (peak_pnl_pct - raw_pnl_pct) >= post_dist:
            return "TP1_TRAIL_STOP"
        if raw_pnl_pct <= pcfg["tp1_be_floor_pct"]:
            return "TP1_BE_STOP"
        return None

    # Stage 1 : Pre-TP1 (100% de la position)
    if raw_pnl_pct >= pcfg["tp1_pct"]:
        return "PARTIAL_TP1_40"
    pre_arm = float(pcfg.get("pre_tp_trail_arm_pct", 4.0))
    pre_dist = float(pcfg.get("pre_tp_trail_distance_pct", 2.0))
    if peak_pnl_pct >= pre_arm and (peak_pnl_pct - raw_pnl_pct) >= pre_dist:
        return "PEAK_TRAIL_STOP"
    if peak_pnl_pct >= pcfg["breakeven_arm_pct"] and raw_pnl_pct <= pcfg["breakeven_floor_pct"]:
        return "BREAKEVEN_STOP"
    if raw_pnl_pct <= pcfg["stop_loss_pct"]:
        return "STOP_LOSS"
    if hold_min >= pcfg["max_hold_minutes"] and raw_pnl_pct < pcfg["stagnation_max_pnl_pct"]:
        return "TIME_STOP"
    return None


def http_get_json(url: str, timeout: int = 12):
    req = urllib.request.Request(url, headers={"User-Agent": USER_AGENT, "Accept": "application/json"})
    with urllib.request.urlopen(req, timeout=timeout) as resp:
        data = resp.read().decode("utf-8", errors="replace")
    return json.loads(data)


def _num(v, default: float = 0.0) -> float:
    try:
        if v is None or v == "":
            return default
        return float(v)
    except (TypeError, ValueError):
        return default


def fetch_sol_price_usd() -> float | None:
    try:
        j = http_get_json(f"{DEX_BASE}/tokens/v1/solana/{WSOL_MINT}", timeout=10)
        if isinstance(j, list):
            best = None
            best_liq = -1.0
            for pair in j:
                if not isinstance(pair, dict):
                    continue
                px = _num(pair.get("priceUsd"))
                liq = _num((pair.get("liquidity") or {}).get("usd"))
                if px > 10.0 and liq > best_liq:
                    best_liq = liq
                    best = px
            if best:
                return best
    except Exception:
        pass
    try:
        j = http_get_json(GECKO_SOL_PRICE, timeout=10)
        prices = ((j.get("data") or {}).get("attributes") or {}).get("token_prices") or {}
        px = _num(prices.get(WSOL_MINT))
        if px > 10.0:
            return px
    except Exception:
        pass
    return None


def fetch_discovery_batch(
    st: dict, pcfg: dict, now_ts: float
) -> tuple[list[str], dict[str, dict], list[str], list[str]]:
    """Decouverte multi-sources V2 (boosts/profiles + requetes rotatives PumpSwap/pump/Raydium/Meteora)."""
    pool: dict[str, float] = {}
    raw_pool = st.get("discovery_pool")
    if isinstance(raw_pool, dict):
        cutoff = now_ts - float(pcfg["discovery_pool_ttl_sec"])
        for m, ts_val in raw_pool.items():
            if isinstance(m, str) and isinstance(ts_val, (int, float)) and ts_val >= cutoff and m not in EXCLUDED_MINTS:
                pool[m] = float(ts_val)

    search_pairs: dict[str, dict] = {}
    errors: list[str] = []

    # 1. Boosts & Profiles Solana
    endpoints = [
        f"{DEX_BASE}/token-boosts/latest/v1",
        f"{DEX_BASE}/token-boosts/top/v1",
        f"{DEX_BASE}/token-profiles/latest/v1",
    ]
    for url in endpoints:
        try:
            data = http_get_json(url, timeout=12)
            if not isinstance(data, list):
                continue
            for item in data:
                if not isinstance(item, dict) or item.get("chainId") != "solana":
                    continue
                addr = str(item.get("tokenAddress") or "").strip()
                if not addr or addr in EXCLUDED_MINTS:
                    continue
                pool[addr] = now_ts
        except Exception as exc:
            errors.append(f"{url}: {exc}")

    # 2. Requetes rotatives /latest/dex/search?q=... (1-2 par refresh pour eviter tout 429)
    q_idx = int(st.get("discovery_query_idx") or 0)
    n_q = int(pcfg["discovery_queries_per_refresh"])
    used_queries: list[str] = []
    for offset in range(n_q):
        q = DISCOVERY_SEARCH_QUERIES[(q_idx + offset) % len(DISCOVERY_SEARCH_QUERIES)]
        used_queries.append(q)
        url = f"{DEX_BASE}/latest/dex/search?q={urllib.parse.quote(q)}"
        try:
            data = http_get_json(url, timeout=12)
            pairs = data.get("pairs") if isinstance(data, dict) else None
            if not isinstance(pairs, list):
                continue
            for pair in pairs:
                if not isinstance(pair, dict) or pair.get("chainId") != "solana":
                    continue
                base = pair.get("baseToken") or {}
                mint = str(base.get("address") or "").strip()
                sym = str(base.get("symbol") or "").upper()
                if not mint or mint in EXCLUDED_MINTS or sym in EXCLUDED_SYMBOLS:
                    continue
                pool[mint] = now_ts
                liq = _num((pair.get("liquidity") or {}).get("usd"))
                prev = search_pairs.get(mint)
                prev_liq = _num(((prev or {}).get("liquidity") or {}).get("usd")) if prev else -1.0
                if prev is None or liq > prev_liq:
                    search_pairs[mint] = pair
        except Exception as exc:
            errors.append(f"search({q}): {exc}")

    st["discovery_query_idx"] = (q_idx + n_q) % len(DISCOVERY_SEARCH_QUERIES)

    # Garder les N plus recents dans le pool roulant
    max_mints = int(pcfg["discovery_pool_max_mints"])
    sorted_items = sorted(pool.items(), key=lambda kv: kv[1], reverse=True)[:max_mints]
    st["discovery_pool"] = {m: ts_val for m, ts_val in sorted_items}
    mints = [m for m, _ in sorted_items]
    st["discovery_mints"] = mints
    return mints, search_pairs, errors, used_queries


def fetch_pairs_for_mints(mints: list[str]) -> tuple[dict[str, dict], list[str]]:
    best_by_mint: dict[str, dict] = {}
    errors: list[str] = []
    chunk_size = 28
    for i in range(0, len(mints), chunk_size):
        chunk = mints[i:i + chunk_size]
        if not chunk:
            continue
        url = f"{DEX_BASE}/tokens/v1/solana/{','.join(chunk)}"
        try:
            data = http_get_json(url, timeout=15)
            if not isinstance(data, list):
                continue
            for pair in data:
                if not isinstance(pair, dict) or pair.get("chainId") != "solana":
                    continue
                base = pair.get("baseToken") or {}
                mint = str(base.get("address") or "").strip()
                if not mint:
                    continue
                liq = _num((pair.get("liquidity") or {}).get("usd"))
                prev = best_by_mint.get(mint)
                prev_liq = _num(((prev or {}).get("liquidity") or {}).get("usd")) if prev else -1.0
                if prev is None or liq > prev_liq:
                    best_by_mint[mint] = pair
        except Exception as exc:
            errors.append(f"tokens/v1 chunk {i}: {exc}")
    return best_by_mint, errors


def extract_token_metrics(pair: dict, now_ms: float | None = None) -> dict:
    base = pair.get("baseToken") or {}
    txns = pair.get("txns") or {}
    m5 = txns.get("m5") or {}
    h1 = txns.get("h1") or {}
    h24 = txns.get("h24") or {}
    vol = pair.get("volume") or {}
    pc = pair.get("priceChange") or {}
    liq = pair.get("liquidity") or {}

    buys_1h = int(_num(h1.get("buys")))
    sells_1h = int(_num(h1.get("sells")))
    buys_5m = int(_num(m5.get("buys")))
    sells_5m = int(_num(m5.get("sells")))
    total_1h = buys_1h + sells_1h
    total_5m = buys_5m + sells_5m
    buy_ratio_1h = (buys_1h / total_1h) if total_1h > 0 else 0.5
    buy_ratio_5m = (buys_5m / total_5m) if total_5m > 0 else 0.5

    vol_5m = _num(vol.get("m5"))
    vol_1h = _num(vol.get("h1"))
    vol_24h = _num(vol.get("h24"))
    vol_accel = ((vol_5m * 12.0) / max(vol_1h, 1.0)) if vol_5m > 0 else 0.0

    liq_usd = _num(liq.get("usd"))
    fdv = _num(pair.get("fdv") or pair.get("marketCap"))
    fdv_liq_ratio = (fdv / liq_usd) if (fdv > 0 and liq_usd > 0) else 0.0

    created_ms = _num(pair.get("pairCreatedAt"))
    cur_ms = now_ms if now_ms is not None else (time.time() * 1000.0)
    pair_age_hours: float | None = None
    if created_ms > 1_000_000_000_000:
        pair_age_hours = max(0.0, (cur_ms - created_ms) / 3_600_000.0)

    return {
        "mint": str(base.get("address") or ""),
        "symbol": str(base.get("symbol") or "???")[:16],
        "name": str(base.get("name") or "")[:40],
        "dex_id": str(pair.get("dexId") or ""),
        "pair_address": str(pair.get("pairAddress") or ""),
        "dex_url": str(pair.get("url") or ""),
        "price_usd": _num(pair.get("priceUsd")),
        "liquidity_usd": liq_usd,
        "volume_5m": vol_5m,
        "volume_1h": vol_1h,
        "volume_24h": vol_24h,
        "vol_accel": round(vol_accel, 2),
        "change_5m": _num(pc.get("m5")),
        "change_1h": _num(pc.get("h1")),
        "change_24h": _num(pc.get("h24")),
        "fdv": fdv,
        "fdv_liq_ratio": round(fdv_liq_ratio, 2),
        "pair_age_hours": round(pair_age_hours, 2) if pair_age_hours is not None else None,
        "buys_5m": buys_5m,
        "sells_5m": sells_5m,
        "buys_1h": buys_1h,
        "sells_1h": sells_1h,
        "txns_24h": int(_num(h24.get("buys")) + _num(h24.get("sells"))),
        "buy_ratio_5m": round(buy_ratio_5m, 3),
        "buy_ratio_1h": round(buy_ratio_1h, 3),
    }


def evaluate_risk(tok: dict, pcfg: dict, blocked_mints: dict) -> tuple[str, str]:
    mint = tok["mint"]
    if mint in blocked_mints:
        info = blocked_mints.get(mint) or {}
        reason = str(info.get("reason") or "bloque par RISK")
        return "KILL", f"KILL (RISK OVERRIDE): {reason}"
    sym = tok["symbol"].upper()
    if mint in EXCLUDED_MINTS or sym in EXCLUDED_SYMBOLS:
        return "KILL", "actif majeur/stable exclu"
    if tok["price_usd"] <= 0:
        return "KILL", "prix USD indisponible"
    if tok["fdv"] > pcfg["max_fdv_usd"]:
        return "KILL", f"large cap exclue (FDV ${tok['fdv']:,.0f} > ${pcfg['max_fdv_usd']:,.0f})"
    if tok["liquidity_usd"] < pcfg["min_liquidity_usd"]:
        return "KILL", f"liquidite faible (${tok['liquidity_usd']:,.0f} < ${pcfg['min_liquidity_usd']:,.0f})"
    age_h = tok.get("pair_age_hours")
    min_age_m = float(pcfg.get("min_pair_age_minutes", 5.0))
    if age_h is not None and (age_h * 60.0) < min_age_m:
        return "KILL", f"paire trop jeune ({age_h * 60.0:.1f}m < {min_age_m:.0f}m)"
    if tok["volume_24h"] < pcfg["min_volume_h24_usd"]:
        return "KILL", f"volume 24h faible (${tok['volume_24h']:,.0f})"
    if tok["fdv"] > 0 and tok["fdv_liq_ratio"] > pcfg["max_fdv_liq_ratio"]:
        return "KILL", f"ratio FDV/liquidite excessif ({tok['fdv_liq_ratio']:.0f}x > {pcfg['max_fdv_liq_ratio']:.0f}x)"
    if tok["buys_1h"] + tok["sells_1h"] < 8:
        return "KILL", "activite 1h insuffisante (<8 tx)"
    if tok["change_5m"] < -25.0 or tok["change_1h"] < -45.0:
        return "KILL", f"chute brutale (5m {tok['change_5m']:+.1f}%, 1h {tok['change_1h']:+.1f}%)"
    if tok["sells_1h"] > 0 and (tok["buys_1h"] / max(1, tok["sells_1h"])) < 0.45:
        return "KILL", f"pression vendeuse ({tok['buys_1h']}B/{tok['sells_1h']}S 1h)"
    return "CLEAR", f"liq ${tok['liquidity_usd']:,.0f} · accel {tok['vol_accel']:.1f}x · {tok['buys_5m']}B/{tok['sells_5m']}S (5m)"


def compute_signal_score(tok: dict, is_priority: bool = False) -> int:
    """Scoring V3 Selective (0-100) : acceleration volume 5m, fraicheur PumpSwap, pression acheteuse."""
    score = 35.0
    score += max(-15.0, min(22.0, tok["change_5m"] * 1.1))
    score += max(-10.0, min(14.0, tok["change_1h"] * 0.18))

    # Acceleration du volume 5m par rapport au rythme 1h
    va = tok["vol_accel"]
    if va >= 3.0:
        score += 16.0
    elif va >= 2.0:
        score += 12.0
    elif va >= 1.5:
        score += 8.0
    elif va >= 1.0:
        score += 3.0

    # Fraicheur de la paire (migrations PumpSwap / paires jeunes)
    age_h = tok.get("pair_age_hours")
    if age_h is not None:
        if (2.0 / 60.0) <= age_h < 6.0:
            score += 10.0
        elif 6.0 <= age_h < 24.0:
            score += 6.0
        elif 24.0 <= age_h < 72.0:
            score += 2.0

    # Bonus DEX pump.fun / PumpSwap
    dex = str(tok.get("dex_id") or "").lower()
    if "pump" in dex:
        score += 4.0

    # Pression acheteuse 5m & 1h
    score += max(-10.0, min(12.0, (tok["buy_ratio_5m"] - 0.5) * 32.0))
    score += max(-8.0, min(8.0, (tok["buy_ratio_1h"] - 0.5) * 20.0))
    if tok["buys_5m"] >= 25 and tok["buys_5m"] > tok["sells_5m"]:
        score += 5.0
    elif tok["buys_5m"] >= 10 and tok["buys_5m"] > tok["sells_5m"]:
        score += 3.0

    # Sante liquidite / volume 1h
    if tok["liquidity_usd"] >= 50000:
        score += 5.0
    elif tok["liquidity_usd"] >= 20000:
        score += 3.0
    if tok["volume_1h"] >= 25000:
        score += 5.0
    elif tok["volume_1h"] >= 8000:
        score += 3.0

    if is_priority:
        score += 8.0
    return max(0, min(100, int(round(score))))


def append_ledger_event(ledger: Path, event_type: str, correlation_id: str, payload: dict) -> None:
    if not ledger.is_file():
        return
    ts = oc.utc_now_iso()
    idem = f"octodesk-paper-{event_type}-{uuid.uuid4().hex}"
    payload_json = json.dumps(payload, separators=(",", ":"), sort_keys=True, ensure_ascii=False)
    con = sqlite3.connect(str(ledger), timeout=10)
    try:
        cur = con.cursor()
        row = cur.execute("SELECT seq, hash FROM events ORDER BY seq DESC LIMIT 1").fetchone()
        prev_seq = int(row[0]) if row else 0
        prev_hash = str(row[1]) if row else ("0" * 64)
        seq = prev_seq + 1
        body = f"{seq}|{ts}|octodesk_paper|{correlation_id}|{idem}|{event_type}|{payload_json}|{prev_hash}"
        ev_hash = hashlib.sha256(body.encode("utf-8")).hexdigest()
        cur.execute(
            "INSERT INTO events (seq, ts_utc, source, correlation_id, idempotency_key, type, payload_json, prev_hash, hash) "
            "VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)",
            (seq, ts, "octodesk_paper", correlation_id, idem, event_type, payload_json, prev_hash, ev_hash),
        )
        con.commit()
    finally:
        con.close()


def append_journal_jsonl(journal_dir: Path, entry: dict) -> None:
    journal_dir.mkdir(parents=True, exist_ok=True)
    p = journal_dir / "paper-trades.jsonl"
    with open(p, "a", encoding="utf-8") as fh:
        fh.write(json.dumps(entry, ensure_ascii=False) + "\n")


def _pos_filename(symbol: str, mint: str) -> str:
    safe_sym = "".join(c for c in symbol if c.isalnum() or c in "-_")[:14] or "TOKEN"
    return f"paper-{safe_sym}-{mint[:6]}.md"


def write_position_file(positions_dir: Path, pos: dict) -> None:
    positions_dir.mkdir(parents=True, exist_ok=True)
    p = positions_dir / _pos_filename(pos["symbol"], pos["mint"])
    moonbag_line = f"- **Scale-out:** PARTIAL TP 50% PRIS (restant {int(pos.get('remaining_fraction', 1.0) * 100)}%, realise partiel {pos.get('partial_realised_eur', 0.0):+.2f} EUR)" if pos.get("partial_tp_taken") else "- **Scale-out:** 100% ouvert (TP partiel 50% a +20%)"
    md = (
        f"# Position PAPER SIMULEE V2 — {pos['symbol']} ({pos['mint'][:8]}...)\n\n"
        f"- **Tag:** SIMULÉ — PAPER (aucun argent reel, aucun wallet)\n"
        f"- **Ticket:** {pos['ticket_id']}\n"
        f"- **Tier:** {pos.get('signal_tier', 'B MOMENTUM')} (score {pos['signal_score']}/100)\n"
        f"- **Ouverte par:** {pos.get('opened_by', 'SNIPER')}\n"
        f"- **Ouverte le:** {pos['opened_at_utc']}\n"
        f"- **Taille restante:** {pos['size_eur']:.2f} EUR (~{pos['size_sol']:.4f} SOL) / initial {pos.get('initial_size_eur', pos['size_eur']):.2f} EUR\n"
        + f"- **Levier simule:** x{_position_leverage(pos):g}"
        + (f" · notionnel restant {float(pos.get('remaining_notional_eur') or 0):.2f} EUR · liquidation ${float(pos['liq_price_usd']):.8g}" if pos.get("liq_price_usd") is not None else "")
        + "\n"
        f"{moonbag_line}\n"
        f"- **Prix entree simule:** ${pos['entry_price_usd']:.8g}\n"
        f"- **Prix actuel (DexScreener):** ${pos['current_price_usd']:.8g}\n"
        f"- **PnL latent:** {pos['unrealised_pnl_eur']:+.2f} EUR ({pos['unrealised_pnl_pct']:+.2f}%) · pic {pos['peak_pnl_pct']:+.2f}%\n"
        f"- **Liquidite entree / actuelle:** ${pos['entry_liquidity_usd']:,.0f} / ${pos['current_liquidity_usd']:,.0f}\n"
        f"- **Raison entree:** {pos.get('entry_reason', pos['risk_reason'])}\n"
    )
    p.write_text(md, encoding="utf-8")


def remove_position_file(positions_dir: Path, symbol: str, mint: str) -> None:
    p = positions_dir / _pos_filename(symbol, mint)
    try:
        if p.is_file():
            p.unlink()
    except OSError:
        pass


def initial_state(pcfg: dict, mode: str) -> dict:
    bal = pcfg["starting_balance_sol"]
    start_eur = float(pcfg.get("starting_balance_eur", 100.0))
    return {
        "schema": "octodesk.paper_state.v1",
        "engine_version": pcfg.get("engine_version", "v4-expert"),
        "engine_status": "starting",
        "mode": mode,
        "simulated_only": True,
        "wallet_connected": False,
        "live_blocked": True,
        "last_scan_at": None,
        "last_error": None,
        "scans_count": 0,
        "coins_scanned_total": 0,
        "discovery_pool_size": 0,
        "discovery_query_idx": 0,
        "discovery_pool": {},
        "discovery_mints": [],
        "discovery_sources": [],
        "circuit_breaker_triggered": False,
        "circuit_breaker_at": None,
        "consecutive_losses": 0,
        "tape_pause_until_ts": 0.0,
        "tape_pause_active": False,
        "market_regime": "NORMAL",
        "sol_price_history": [],
        "sol_change_15m_pct": None,
        "sol_change_60m_pct": None,
        "pending_candidates": {},
        "sol_price_usd": None,
        "usd_eur": None,
        "fx_source": None,
        "sol_price_eur": None,
        "starting_balance_eur": None,
        "balance_eur": None,
        "equity_eur": None,
        "peak_equity_eur": start_eur,
        "max_drawdown_pct": 0.0,
        "realised_pnl_eur": 0.0,
        "unrealised_pnl_eur": 0.0,
        "total_pnl_eur": 0.0,
        "total_fees_eur": 0.0,
        "stats_gross_profit_eur": 0.0,
        "stats_gross_loss_eur": 0.0,
        "stats_win_count": 0,
        "stats_loss_count": 0,
        "stats_closed_count": 0,
        "stats_total_hold_minutes": 0.0,
        "quant_metrics": {
            "profit_factor": None,
            "expectancy_eur": 0.0,
            "max_drawdown_pct": 0.0,
            "avg_win_eur": 0.0,
            "avg_loss_eur": 0.0,
            "payoff_ratio": None,
            "avg_hold_minutes": 0.0,
            "total_fees_eur": 0.0,
            "market_regime": "NORMAL",
            "sol_change_15m_pct": None,
            "sol_change_60m_pct": None,
        },
        "capital_initialized": False,
        "position_size_eur": pcfg.get("position_size_eur", 8.0),
        "max_open_positions": pcfg.get("max_open_positions", 3),
        "starting_balance_sol": bal,
        "balance_sol": bal,
        "equity_sol": bal,
        "realised_pnl_sol": 0.0,
        "unrealised_pnl_sol": 0.0,
        "total_pnl_sol": 0.0,
        "total_pnl_pct": 0.0,
        "wins": 0,
        "losses": 0,
        "partial_tps_count": 0,
        "open_positions": [],
        "closed_trades": [],
        "watchlist": [],
        "activity_log": [],
        "equity_curve": [],
        "seat_last_action": {},
        "risk_summary": {"clear": 0, "kill": 0, "latest_symbol": None, "latest_verdict": None, "latest_reason": None},
        "cooldowns": {},
        "trade_timestamps": [],
        "control": default_control(),
        "last_commands_processed": [],
    }


def load_or_init_state(state_path: Path, pcfg: dict, mode: str) -> dict:
    if state_path.is_file():
        try:
            st = json.loads(state_path.read_text(encoding="utf-8"))
            if isinstance(st, dict) and st.get("schema") == "octodesk.paper_state.v1":
                base = initial_state(pcfg, mode)
                base.update(st)
                base["engine_version"] = pcfg.get("engine_version", "v4-expert")
                base["mode"] = mode
                base["simulated_only"] = True
                base["wallet_connected"] = False
                base["live_blocked"] = True
                return base
        except (OSError, ValueError):
            pass
    return initial_state(pcfg, mode)


def add_activity(st: dict, seat: str, action: str, message: str, symbol: str | None = None) -> None:
    ts = oc.utc_now_iso()
    st["activity_log"].insert(0, {"ts": ts, "seat": seat, "action": action, "symbol": symbol, "message": message})
    st["activity_log"] = st["activity_log"][:100]
    st["seat_last_action"][seat] = f"{ts[11:19]}Z · {message}"


def _prune_recent_trades(st: dict, now_ts: float) -> int:
    cutoff = now_ts - 3600.0
    st["trade_timestamps"] = [t for t in st.get("trade_timestamps", []) if isinstance(t, (int, float)) and t >= cutoff]
    return len(st["trade_timestamps"])


def _partial_close_position(
    cfg: dict, pcfg: dict, st: dict, pos: dict, stage: str, now_ts: float, now_iso: str
) -> None:
    """Scale-out 3 paliers V4 Expert : TP1 (40% @ +10%) et TP2 (35% @ +28% -> Moonbag 25%)."""
    ledger_path: Path = cfg["_ledger_path"]
    journal_dir: Path = cfg["_journal_dir"]
    positions_dir: Path = cfg["_positions_dir"]

    is_tp2 = stage == "PARTIAL_TP2_35"
    initial_eur = float(pos.get("initial_size_eur") or pos.get("size_eur") or 0.0)
    initial_sol = float(pos.get("initial_size_sol") or pos.get("size_sol") or 0.0)
    cur_size_eur = float(pos.get("size_eur") or 0.0)
    cur_size_sol = float(pos.get("size_sol") or 0.0)

    target_frac = float(pcfg["tp2_fraction"] if is_tp2 else pcfg["tp1_fraction"])
    sold_eur = min(cur_size_eur, round(initial_eur * target_frac, 4))
    sold_sol = min(cur_size_sol, round(initial_sol * target_frac, 6))

    usd_eur = float(st.get("usd_eur") or pcfg.get("fx_fallback_usd_eur", 0.92))
    liq_usd = float(pos.get("current_liquidity_usd") or pos.get("entry_liquidity_usd") or 0.0)
    leverage = _position_leverage(pos)
    has_lev = "leverage" in pos and "qty" in pos
    sold_fraction = (sold_eur / float(pos["margin_eur"])) if has_lev and float(pos.get("margin_eur") or 0) > 0 else 0.0
    if has_lev and leverage != 1.0:
        exec_slip_bps = _notional_slippage(float(pos["notional_usd"]) * sold_fraction, liq_usd, usd_eur, pcfg)
    else:
        exec_slip_bps = compute_exec_slippage_bps(sold_eur, liq_usd, usd_eur, pcfg)
    slip_sell = max(0.01, 1.0 - (exec_slip_bps / 10000.0))
    entry_px = pos["entry_price_usd"]
    cur_px = pos["current_price_usd"]
    exec_exit_px = cur_px * slip_sell
    net_pnl_pct = ((exec_exit_px - entry_px) / entry_px) * 100.0 if entry_px > 0 else 0.0

    px_eur = sol_eur(st) or 0.0
    fee_eur, fee_sol = compute_sim_fee(st, pcfg, leverage)
    if has_lev:
        proceeds_eur, realised_eur, fee_eur, fee_sol = _settle_leveraged_exit(pos, sold_eur, sold_fraction, exec_exit_px, fee_eur, fee_sol)
    else:
        gross_proceeds_eur = max(0.0, sold_eur * (1.0 + net_pnl_pct / 100.0))
        proceeds_eur = max(0.0, gross_proceeds_eur - fee_eur)
        realised_eur = proceeds_eur - sold_eur
    proceeds_sol = (proceeds_eur / px_eur) if px_eur else max(0.0, sold_sol * (1.0 + net_pnl_pct / 100.0) - fee_sol)
    realised_sol = (realised_eur / px_eur) if px_eur else (proceeds_sol - sold_sol)

    st["balance_eur"] = round(float(st.get("balance_eur") or 0.0) + proceeds_eur, 4)
    st["realised_pnl_eur"] = round(float(st.get("realised_pnl_eur") or 0.0) + realised_eur, 4)
    st["total_fees_eur"] = round(float(st.get("total_fees_eur") or 0.0) + fee_eur, 6)
    if px_eur:
        st["balance_sol"] = round(st["balance_eur"] / px_eur, 6)
        st["realised_pnl_sol"] = round(st["realised_pnl_eur"] / px_eur, 6)
    else:
        st["balance_sol"] = round(st["balance_sol"] + proceeds_sol, 6)
        st["realised_pnl_sol"] = round(st["realised_pnl_sol"] + realised_sol, 6)

    pos["size_eur"] = round(max(0.0, cur_size_eur - sold_eur), 4)
    pos["size_sol"] = round(max(0.0, cur_size_sol - sold_sol), 6)
    pos["remaining_fraction"] = round(max(0.0, float(pos.get("remaining_fraction", 1.0)) - target_frac), 4)
    pos["partial_tp_taken"] = True
    if is_tp2:
        pos["tp2_taken"] = True
        pos["tp2_at_utc"] = now_iso
    else:
        pos["tp1_taken"] = True
        pos["tp1_at_utc"] = now_iso
        pos["partial_tp_at_utc"] = now_iso
    pos["partial_realised_eur"] = round(float(pos.get("partial_realised_eur") or 0.0) + realised_eur, 4)
    pos["partial_realised_sol"] = round(float(pos.get("partial_realised_sol") or 0.0) + realised_sol, 6)
    pos["fees_eur"] = round(float(pos.get("fees_eur") or 0.0) + fee_eur, 6)
    pos["fees_sol"] = round(float(pos.get("fees_sol") or 0.0) + fee_sol, 6)

    raw_pnl_pct = ((cur_px - entry_px) / entry_px) * 100.0 if entry_px > 0 else 0.0
    if has_lev:
        rem_ratio = _remaining_ratio(pos)
        pos["remaining_margin_eur"] = pos["size_eur"]
        pos["remaining_notional_eur"] = float(pos["notional_eur"]) * rem_ratio
        pos["remaining_notional_usd"] = float(pos["notional_usd"]) * rem_ratio
        pos["remaining_qty"] = float(pos["qty"]) * rem_ratio
        pos["unrealised_pnl_eur"] = round(max(-pos["size_eur"], _qty_pnl_eur(pos, rem_ratio, cur_px)), 4)
        pos["unrealised_pnl_margin_pct"] = round(pos["unrealised_pnl_eur"] / pos["size_eur"] * 100.0, 2) if pos["size_eur"] > 0 else 0.0
    else:
        pos["unrealised_pnl_eur"] = round(pos["size_eur"] * (raw_pnl_pct / 100.0), 4)
    pos["unrealised_pnl_sol"] = round((pos["unrealised_pnl_eur"] / px_eur) if px_eur else pos["size_sol"] * (raw_pnl_pct / 100.0), 6)
    st["partial_tps_count"] = int(st.get("partial_tps_count") or 0) + 1
    st["trade_timestamps"].append(now_ts)

    write_position_file(positions_dir, pos)

    stage_tag = "tp2" if is_tp2 else "tp1"
    proceeds_lamports = int(round(proceeds_sol * LAMPORTS_PER_SOL))
    append_ledger_event(ledger_path, "FillRecorded", pos["ticket_id"], {
        "source": "octodesk_paper",
        "order_id": f"partial-{stage_tag}-sell-{pos['ticket_id']}",
        "decision_id": pos["ticket_id"],
        **_leverage_fields(pos),
        "sold_margin_eur": round(sold_eur, 4),
        "sold_notional_eur": round(sold_eur * leverage, 6),
        "sold_qty": float(pos.get("qty") or 0.0) * sold_fraction if has_lev else None,
        "realised_pnl_eur": round(realised_eur, 4),
        "side": "sell",
        "partial": True,
        "stage": stage_tag,
        "fraction": target_frac,
        "reason": stage.lower(),
        "mint": pos["mint"],
        "symbol": pos["symbol"],
        "filled_lamports": proceeds_lamports,
        "price_usd": exec_exit_px,
        "exec_slippage_bps": exec_slip_bps,
        "sim_fee_eur": fee_eur,
        "seat": "EXIT",
        "simulated": True,
    })
    partial_rec = {
        **_leverage_fields(pos),
        "sold_notional_eur": round(sold_eur * leverage, 6),
        "event": "PARTIAL_SELL_PAPER",
        "ticket_id": pos["ticket_id"],
        "mint": pos["mint"],
        "symbol": pos["symbol"],
        "ts_utc": now_iso,
        "stage": stage_tag.upper(),
        "fraction": target_frac,
        "sold_eur": round(sold_eur, 4),
        "proceeds_eur": round(proceeds_eur, 4),
        "realised_pnl_eur": round(realised_eur, 4),
        "realised_pnl_pct": round(net_pnl_pct, 2),
        "exec_slippage_bps": exec_slip_bps,
        "sim_fee_eur": round(fee_eur, 6),
        "remaining_eur": pos["size_eur"],
        "remaining_fraction": pos["remaining_fraction"],
        "reason": stage,
        "tag": "SIMULÉ — PAPER",
    }
    append_journal_jsonl(journal_dir, partial_rec)
    pct_lbl = int(round(target_frac * 100))
    rem_lbl = int(round(pos["remaining_fraction"] * 100))
    msg = (
        f"TP2 {pct_lbl}% {pos['symbol']} {realised_eur:+.2f} EUR ({net_pnl_pct:+.1f}%) · moonbag {rem_lbl}% arme"
        if is_tp2
        else f"TP1 {pct_lbl}% {pos['symbol']} {realised_eur:+.2f} EUR ({net_pnl_pct:+.1f}%) · {rem_lbl}% vers TP2"
    )
    add_activity(st, "EXIT", "SELL_PAPER", msg, pos["symbol"])
    log(cfg, f"{stage} {pos['symbol']} realised={realised_eur:+.4f} EUR ({net_pnl_pct:+.2f}%) slip={exec_slip_bps}bps fee={fee_eur:.4f} EUR remaining={pos['size_eur']:.2f} EUR")


def _close_position(cfg: dict, pcfg: dict, st: dict, pos: dict, exit_reason: str, seat: str, now_ts: float, now_iso: str) -> None:
    ledger_path: Path = cfg["_ledger_path"]
    journal_dir: Path = cfg["_journal_dir"]
    positions_dir: Path = cfg["_positions_dir"]

    px_eur = sol_eur(st) or 0.0
    size_eur = float(pos.get("size_eur") or 0.0)
    if size_eur <= 0 and px_eur:
        size_eur = float(pos.get("size_sol") or 0.0) * px_eur

    usd_eur = float(st.get("usd_eur") or pcfg.get("fx_fallback_usd_eur", 0.92))
    liq_usd = float(pos.get("current_liquidity_usd") or pos.get("entry_liquidity_usd") or 0.0)
    leverage = _position_leverage(pos)
    has_lev = "leverage" in pos and "qty" in pos
    close_fraction = _remaining_ratio(pos) if has_lev else 0.0
    if is_liquidatable(pos):
        exit_reason = "LIQUIDATED"
        seat = "RISK"
    if has_lev and leverage != 1.0:
        exec_slip_bps = _notional_slippage(float(pos["notional_usd"]) * close_fraction, liq_usd, usd_eur, pcfg)
    else:
        exec_slip_bps = compute_exec_slippage_bps(size_eur, liq_usd, usd_eur, pcfg)
    slip_sell = max(0.01, 1.0 - (exec_slip_bps / 10000.0))
    entry_px = pos["entry_price_usd"]
    cur_px = pos["current_price_usd"]
    exec_exit_px = cur_px * slip_sell
    net_pnl_pct = ((exec_exit_px - entry_px) / entry_px) * 100.0 if entry_px > 0 else 0.0

    fee_eur, fee_sol = compute_sim_fee(st, pcfg, leverage)
    if has_lev:
        proceeds_eur, realised_eur, fee_eur, fee_sol = _settle_leveraged_exit(pos, size_eur, close_fraction, exec_exit_px, fee_eur, fee_sol)
    else:
        gross_proceeds_eur = max(0.0, size_eur * (1.0 + net_pnl_pct / 100.0))
        proceeds_eur = max(0.0, gross_proceeds_eur - fee_eur)
        realised_eur = proceeds_eur - size_eur
    proceeds_sol = (proceeds_eur / px_eur) if px_eur else max(0.0, pos["size_sol"] * (1.0 + net_pnl_pct / 100.0) - fee_sol)
    realised_sol = (realised_eur / px_eur) if px_eur else (proceeds_sol - pos["size_sol"])

    st["balance_eur"] = round(float(st.get("balance_eur") or 0.0) + proceeds_eur, 4)
    st["realised_pnl_eur"] = round(float(st.get("realised_pnl_eur") or 0.0) + realised_eur, 4)
    st["total_fees_eur"] = round(float(st.get("total_fees_eur") or 0.0) + fee_eur, 6)
    if px_eur:
        st["balance_sol"] = round(st["balance_eur"] / px_eur, 6)
        st["realised_pnl_sol"] = round(st["realised_pnl_eur"] / px_eur, 6)
    else:
        st["balance_sol"] = round(st["balance_sol"] + proceeds_sol, 6)
        st["realised_pnl_sol"] = round(st["realised_pnl_sol"] + realised_sol, 6)

    pos["fees_eur"] = round(float(pos.get("fees_eur") or 0.0) + fee_eur, 6)
    pos["fees_sol"] = round(float(pos.get("fees_sol") or 0.0) + fee_sol, 6)
    pos["remaining_fraction"] = 0.0
    if has_lev:
        pos["remaining_margin_eur"] = 0.0
        pos["remaining_notional_eur"] = 0.0
        pos["remaining_notional_usd"] = 0.0
        pos["remaining_qty"] = 0.0

    buy_fee_eur = float(pos.get("buy_fee_eur") or 0.0)
    buy_fee_sol = float(pos.get("buy_fee_sol") or 0.0)
    partial_realised_eur = float(pos.get("partial_realised_eur") or 0.0)
    partial_realised_sol = float(pos.get("partial_realised_sol") or 0.0)

    # PnL complet du trade (TP1 + TP2 + leg final - frais achat) -> reconcilie 100% avec paper_state & ledger.sqlite
    total_trade_pnl_eur = round(realised_eur + partial_realised_eur - buy_fee_eur, 4)
    total_trade_pnl_sol = (
        round(total_trade_pnl_eur / px_eur, 6)
        if px_eur
        else round(realised_sol + partial_realised_sol - buy_fee_sol, 6)
    )

    # Mise a jour compteurs quantitatives
    st["stats_closed_count"] = int(st.get("stats_closed_count") or 0) + 1
    st["stats_total_hold_minutes"] = round(float(st.get("stats_total_hold_minutes") or 0.0) + float(pos.get("hold_minutes") or 0.0), 4)
    if total_trade_pnl_eur > 0:
        st["wins"] += 1
        st["stats_win_count"] = int(st.get("stats_win_count") or 0) + 1
        st["stats_gross_profit_eur"] = round(float(st.get("stats_gross_profit_eur") or 0.0) + total_trade_pnl_eur, 4)
        st["consecutive_losses"] = 0
        st["tape_pause_until_ts"] = 0.0
        st["tape_pause_active"] = False
    elif total_trade_pnl_eur < 0:
        st["losses"] += 1
        st["stats_loss_count"] = int(st.get("stats_loss_count") or 0) + 1
        st["stats_gross_loss_eur"] = round(float(st.get("stats_gross_loss_eur") or 0.0) + abs(total_trade_pnl_eur), 4)
        st["consecutive_losses"] = int(st.get("consecutive_losses") or 0) + 1
        pause_cnt = int(pcfg.get("consecutive_loss_pause_count", 3))
        pause_min = int(pcfg.get("consecutive_loss_pause_minutes", 15))
        if st["consecutive_losses"] >= pause_cnt:
            st["tape_pause_until_ts"] = now_ts + pause_min * 60.0
            st["tape_pause_active"] = True
            add_activity(
                st, "RISK", "TAPE_PAUSE",
                f"RISK · PAUSE {pause_min}m ({st['consecutive_losses']} pertes consecutives)",
                pos["symbol"],
            )
            log(cfg, f"RISK · PAUSE {pause_min}m ({st['consecutive_losses']} pertes consecutives)")

    st["trade_timestamps"].append(now_ts)
    lost = total_trade_pnl_eur < 0
    cd_min = pcfg["loss_cooldown_minutes"] if lost else pcfg["win_cooldown_minutes"]
    st["cooldowns"][pos["mint"]] = now_ts + cd_min * 60.0
    st.setdefault("cooldown_reasons", {})[pos["mint"]] = "perte" if lost else "gain"

    closed_rec = {
        **_leverage_fields(pos),
        "closed_notional_eur": round(size_eur * leverage, 6),
        "ticket_id": pos["ticket_id"],
        "mint": pos["mint"],
        "symbol": pos["symbol"],
        "signal_tier": pos.get("signal_tier", "B MOMENTUM"),
        "opened_at_utc": pos["opened_at_utc"],
        "closed_at_utc": now_iso,
        "hold_minutes": pos.get("hold_minutes", 0.0),
        "initial_size_eur": round(float(pos.get("initial_size_eur") or size_eur), 4),
        "size_sol": pos["size_sol"],
        "size_eur": round(size_eur, 4),
        "tp1_taken": bool(pos.get("tp1_taken")),
        "tp2_taken": bool(pos.get("tp2_taken")),
        "partial_tp_taken": bool(pos.get("tp1_taken") or pos.get("tp2_taken") or pos.get("partial_tp_taken")),
        "partial_realised_eur": round(partial_realised_eur, 4),
        "total_trade_pnl_eur": total_trade_pnl_eur,
        "total_trade_pnl_sol": total_trade_pnl_sol,
        "entry_price_usd": entry_px,
        "exit_price_usd": exec_exit_px,
        "exec_slippage_bps": exec_slip_bps,
        "sim_fee_eur": round(fee_eur, 6),
        "total_fees_eur": round(pos["fees_eur"], 6),
        "proceeds_sol": round(proceeds_sol, 6),
        "proceeds_eur": round(proceeds_eur, 4),
        "realised_pnl_sol": round(realised_sol, 6),
        "realised_pnl_eur": round(realised_eur, 4),
        "realised_pnl_pct": round(net_pnl_pct, 2),
        "peak_pnl_pct": pos.get("peak_pnl_pct", 0.0),
        "reason": exit_reason,
        "closed_by": seat,
        "tag": "SIMULÉ — PAPER",
    }
    st["closed_trades"].insert(0, closed_rec)
    st["closed_trades"] = st["closed_trades"][:50]
    remove_position_file(positions_dir, pos["symbol"], pos["mint"])

    # Ledger.sqlite : realized_pnl_lamports = PnL COMPLET du trade (TP1 + TP2 + leg final - frais)
    total_realised_lamports = int(round(total_trade_pnl_sol * LAMPORTS_PER_SOL))
    proceeds_lamports = int(round(proceeds_sol * LAMPORTS_PER_SOL))
    append_ledger_event(ledger_path, "FillRecorded", pos["ticket_id"], {
        "source": "octodesk_paper",
        "order_id": f"sell-{pos['ticket_id']}",
        "decision_id": pos["ticket_id"],
        **_leverage_fields(pos),
        "closed_margin_eur": round(size_eur, 4),
        "closed_notional_eur": round(size_eur * leverage, 6),
        "reason": exit_reason.lower(),
        "side": "sell",
        "mint": pos["mint"],
        "symbol": pos["symbol"],
        "filled_lamports": proceeds_lamports,
        "price_usd": exec_exit_px,
        "exec_slippage_bps": exec_slip_bps,
        "sim_fee_eur": fee_eur,
        "seat": seat,
        "simulated": True,
    })
    append_ledger_event(ledger_path, "PositionClosed", pos["ticket_id"], {
        "source": "octodesk_paper",
        "mint": pos["mint"],
        "symbol": pos["symbol"],
        **_leverage_fields(pos),
        "proceeds_lamports": proceeds_lamports,
        "realized_pnl_lamports": total_realised_lamports,
        "total_trade_pnl_eur": total_trade_pnl_eur,
        "total_fees_eur": round(pos["fees_eur"], 6),
        "pnl_pct": f"{net_pnl_pct:.2f}",
        "reason": exit_reason.lower(),
        "seat": seat,
        "tp1_taken": bool(pos.get("tp1_taken")),
        "tp2_taken": bool(pos.get("tp2_taken")),
        "partial_tp_taken": bool(pos.get("tp1_taken") or pos.get("tp2_taken")),
        "hold_seconds": int(round(pos.get("hold_minutes", 0.0) * 60)),
        "simulated": True,
    })
    append_journal_jsonl(journal_dir, {"event": "SELL_PAPER", **closed_rec})
    add_activity(st, seat, "SELL_PAPER", f"SELL PAPER {pos['symbol']} ({exit_reason}) {total_trade_pnl_eur:+.2f} EUR ({net_pnl_pct:+.1f}%)", pos["symbol"])
    add_activity(st, "JOURNAL", "JOURNAL", f"Cloture paper {pos['symbol']} enregistree dans ledger.sqlite", pos["symbol"])
    log(cfg, f"SELL PAPER {pos['symbol']} seat={seat} reason={exit_reason} leg={realised_eur:+.4f} EUR total={total_trade_pnl_eur:+.4f} EUR ({net_pnl_pct:+.2f}%) slip={exec_slip_bps}bps fee={fee_eur:.4f} EUR")


def _open_position(
    cfg: dict, pcfg: dict, st: dict, tok: dict, size_sol: float, seat: str, reason: str,
    now_ts: float, now_iso: str, seat_notes: dict, size_eur: float | None = None,
    signal_tier: str = "B MOMENTUM",
) -> dict:
    ledger_path: Path = cfg["_ledger_path"]
    journal_dir: Path = cfg["_journal_dir"]
    positions_dir: Path = cfg["_positions_dir"]

    px_eur = sol_eur(st) or 0.0
    if size_eur is None:
        size_eur = float(size_sol) * px_eur if px_eur else 0.0
    size_eur = float(size_eur)
    if px_eur:
        size_sol = size_eur / px_eur

    usd_eur = float(st.get("usd_eur") or pcfg.get("fx_fallback_usd_eur", 0.92))
    if cfg.get("_config_path"):
        leverage, _ = reload_leverage(cfg, pcfg)
    else:
        leverage, _ = oc.leverage_settings({"paper_engine": pcfg})
    margin_eur = round(size_eur, 4)
    notional_eur = margin_eur * leverage
    margin_usd = margin_eur / usd_eur
    notional_usd = margin_usd * leverage
    if leverage == 1.0:
        exec_slip_bps = compute_exec_slippage_bps(size_eur, tok.get("liquidity_usd", 0.0), usd_eur, pcfg)
    else:
        exec_slip_bps = _notional_slippage(notional_usd, tok.get("liquidity_usd", 0.0), usd_eur, pcfg)
    slip_buy = 1.0 + (exec_slip_bps / 10000.0)
    entry_px = tok["price_usd"] * slip_buy
    fee_eur, fee_sol = compute_sim_fee(st, pcfg, leverage)
    qty = notional_usd / entry_px if entry_px > 0 else 0.0
    liq_price_usd = entry_px * (1.0 - 0.90 / leverage)
    lev_data = {
        "leverage": leverage,
        "margin_eur": margin_eur,
        "notional_eur": notional_eur,
        "margin_usd": margin_usd,
        "notional_usd": notional_usd,
        "liq_price_usd": liq_price_usd,
    }
    initial_unrealised = max(-margin_eur, qty * (tok["price_usd"] - entry_px) * usd_eur)

    ticket_id = f"PAPER-{datetime.now(timezone.utc).strftime('%Y%m%d-%H%M%S')}-{uuid.uuid4().hex[:4].upper()}"
    st["balance_eur"] = round(float(st.get("balance_eur") or 0.0) - size_eur - fee_eur, 4)
    st["realised_pnl_eur"] = round(float(st.get("realised_pnl_eur") or 0.0) - fee_eur, 4)
    st["total_fees_eur"] = round(float(st.get("total_fees_eur") or 0.0) + fee_eur, 6)
    if px_eur:
        st["balance_sol"] = round(st["balance_eur"] / px_eur, 6)
        st["realised_pnl_sol"] = round(st["realised_pnl_eur"] / px_eur, 6)
    else:
        st["balance_sol"] = round(st["balance_sol"] - size_sol - fee_sol, 6)
        st["realised_pnl_sol"] = round(float(st.get("realised_pnl_sol") or 0.0) - fee_sol, 6)
    st["trade_timestamps"].append(now_ts)

    pos = {
        "ticket_id": ticket_id,
        "mint": tok["mint"],
        "symbol": tok["symbol"],
        "name": tok["name"],
        "dex_id": tok.get("dex_id", ""),
        "dex_url": tok["dex_url"],
        "opened_at_utc": now_iso,
        "opened_by": seat,
        "signal_tier": signal_tier,
        "entry_reason": reason,
        **lev_data,
        "entry_usd_eur": usd_eur,
        "qty": qty,
        "remaining_qty": qty,
        "remaining_margin_eur": margin_eur,
        "remaining_notional_eur": notional_eur,
        "remaining_notional_usd": notional_usd,
        "initial_size_eur": round(size_eur, 4),
        "initial_size_sol": round(size_sol, 6),
        "size_sol": round(size_sol, 6),
        "size_eur": round(size_eur, 4),
        "remaining_fraction": 1.0,
        "tp1_taken": False,
        "tp2_taken": False,
        "partial_tp_taken": False,
        "partial_realised_eur": 0.0,
        "partial_realised_sol": 0.0,
        "buy_fee_eur": round(fee_eur, 6),
        "buy_fee_sol": round(fee_sol, 6),
        "fees_eur": round(fee_eur, 6),
        "fees_sol": round(fee_sol, 6),
        "entry_slippage_bps": exec_slip_bps,
        "entry_price_usd": entry_px,
        "current_price_usd": tok["price_usd"],
        "peak_price_usd": tok["price_usd"],
        "entry_liquidity_usd": tok["liquidity_usd"],
        "current_liquidity_usd": tok["liquidity_usd"],
        "signal_score": tok.get("signal_score", 0),
        "vol_accel": tok.get("vol_accel", 0.0),
        "risk_reason": tok.get("risk_reason", reason),
        "seat_notes": seat_notes.get(tok["mint"], []),
        "unrealised_pnl_pct": round(((tok["price_usd"] - entry_px) / entry_px) * 100.0, 2),
        "peak_pnl_pct": 0.0,
        "unrealised_pnl_eur": round(initial_unrealised, 4),
        "unrealised_pnl_sol": round((initial_unrealised / px_eur) if px_eur else size_sol * leverage * ((tok["price_usd"] - entry_px) / entry_px), 6),
        "hold_minutes": 0.0,
        "tag": "SIMULÉ — PAPER",
    }
    st["open_positions"].append(pos)
    write_position_file(positions_dir, pos)

    size_lamports = int(round(size_sol * LAMPORTS_PER_SOL))
    append_ledger_event(ledger_path, "FillRecorded", ticket_id, {
        "source": "octodesk_paper",
        "order_id": f"buy-{ticket_id}",
        "decision_id": ticket_id,
        **lev_data,
        "qty": qty,
        "side": "buy",
        "mint": tok["mint"],
        "symbol": tok["symbol"],
        "filled_lamports": size_lamports,
        "price_usd": entry_px,
        "exec_slippage_bps": exec_slip_bps,
        "sim_fee_eur": fee_eur,
        "seat": seat,
        "tier": signal_tier,
        "simulated": True,
    })
    append_ledger_event(ledger_path, "PositionOpened", ticket_id, {
        "source": "octodesk_paper",
        "mint": tok["mint"],
        "symbol": tok["symbol"],
        "ticket_id": ticket_id,
        **lev_data,
        "qty": qty,
        "price_entry": f"{entry_px:.10g}",
        "cost_basis_lamports": size_lamports,
        "opened_ts_utc": now_iso,
        "score": str(tok.get("signal_score", 0)),
        "tier": signal_tier,
        "exec_slippage_bps": exec_slip_bps,
        "sim_fee_eur": fee_eur,
        "seat": seat,
        "simulated": True,
    })
    append_journal_jsonl(journal_dir, {
        **lev_data,
        "qty": qty,
        "event": "BUY_PAPER", "ticket_id": ticket_id, "mint": tok["mint"], "symbol": tok["symbol"],
        "ts_utc": now_iso, "size_eur": round(size_eur, 4), "size_sol": round(size_sol, 6),
        "signal_tier": signal_tier, "entry_price_usd": entry_px, "liquidity_usd": tok["liquidity_usd"],
        "exec_slippage_bps": exec_slip_bps, "sim_fee_eur": round(fee_eur, 6),
        "score": tok.get("signal_score", 0), "vol_accel": tok.get("vol_accel", 0.0),
        "opened_by": seat, "reason": reason, "tag": "SIMULÉ — PAPER",
    })
    add_activity(st, seat, "BUY_PAPER", f"BUY PAPER [{signal_tier}] {tok['symbol']} · {size_eur:.2f} EUR @ ${entry_px:.6g} ({reason})", tok["symbol"])
    log(cfg, f"BUY PAPER {tok['symbol']} tier={signal_tier} seat={seat} leverage=x{leverage:g} notional={notional_eur:.2f} EUR size={size_eur:.2f} EUR ({size_sol:.4f} SOL) px=${entry_px:.8g} slip={exec_slip_bps}bps fee={fee_eur:.4f} EUR")
    return pos


def run_cycle(cfg: dict, st: dict) -> None:
    guard = oc.safety_guard(cfg)
    if not guard["ok"]:
        st["engine_status"] = "error"
        st["last_error"] = "Verification securite echouee: " + "; ".join(guard["violations"])
        add_activity(st, "CHIEF", "SAFETY_HALT", st["last_error"])
        return

    ctrl, pending_cmds = load_control_and_drain_commands(cfg)
    pcfg = get_paper_cfg(cfg, ctrl.get("overrides"))
    st["leverage"], st["max_leverage"] = reload_leverage(cfg, pcfg)
    st["control"] = ctrl
    st["engine_version"] = pcfg["engine_version"]

    mode = guard["engagement"]
    st["mode"] = mode
    now_ts = time.time()
    now_ms = now_ts * 1000.0
    now_iso = oc.utc_now_iso()
    positions_dir: Path = cfg["_positions_dir"]
    cycle_errors: list[str] = []

    blocked_mints: dict = ctrl.get("blocked_mints") or {}
    priority_leads: list = ctrl.get("priority_leads") or []
    seat_notes: dict = ctrl.get("seat_notes") or {}
    halted: bool = bool(ctrl.get("halted"))

    usd_eur, fx_source = fetch_usd_eur(pcfg, cfg)
    st["usd_eur"] = round(usd_eur, 6)
    st["fx_source"] = fx_source

    priority_mints = [str(x.get("mint") or "").strip() for x in priority_leads if isinstance(x, dict) and x.get("mint")]
    cmd_mints = [str(c.get("mint") or "").strip() for c in pending_cmds if c.get("mint")]
    open_mints = [p["mint"] for p in st["open_positions"]]

    cycle_no = int(st.get("scans_count") or 0)
    cached_cands = [m for m in (st.get("discovery_mints") or []) if isinstance(m, str)]
    refresh_discovery = (cycle_no % pcfg["discovery_every_n_cycles"] == 0) or not cached_cands
    search_pairs: dict[str, dict] = {}
    used_queries: list[str] = []
    if refresh_discovery:
        cand_mints, search_pairs, scout_errs, used_queries = fetch_discovery_batch(st, pcfg, now_ts)
        cycle_errors.extend(scout_errs)
        if not cand_mints:
            cand_mints = cached_cands
        if used_queries:
            st["discovery_sources"] = ["boosts/latest", "boosts/top", "profiles/latest"] + [f"search:{q}" for q in used_queries]
    else:
        cand_mints = cached_cands
    st["discovery_refreshed"] = bool(refresh_discovery)

    # Priorite absolue : open_mints + priority + cmds + WSOL toujours rafraichis via /tokens/v1
    must_fetch = list(dict.fromkeys(open_mints + priority_mints + cmd_mints + [WSOL_MINT]))
    extra_cands = [m for m in cand_mints if m not in search_pairs and m not in must_fetch][:112]
    fetch_mints = list(dict.fromkeys(must_fetch + extra_cands))

    pairs_by_mint: dict[str, dict] = dict(search_pairs)
    if fetch_mints:
        fetched_pairs, pair_errs = fetch_pairs_for_mints(fetch_mints)
        cycle_errors.extend(pair_errs)
        pairs_by_mint.update(fetched_pairs)

    sol_pair = pairs_by_mint.get(WSOL_MINT)
    sol_px = _num((sol_pair or {}).get("priceUsd")) if sol_pair else 0.0
    if sol_px <= 10.0:
        fetched = fetch_sol_price_usd()
        sol_px = fetched if fetched else 0.0
    if sol_px > 10.0:
        st["sol_price_usd"] = round(sol_px, 4)
    if st.get("sol_price_usd") and st.get("usd_eur"):
        st["sol_price_eur"] = round(float(st["sol_price_usd"]) * float(st["usd_eur"]), 6)
    ensure_capital(st, pcfg)

    new_regime, regime_changed = update_sol_regime(st, st.get("sol_price_usd"), now_ts, pcfg)
    if regime_changed:
        c15 = st.get("sol_change_15m_pct")
        c60 = st.get("sol_change_60m_pct")
        c15_s = f"{c15:+.2f}%" if c15 is not None else "n/a"
        c60_s = f"{c60:+.2f}%" if c60 is not None else "n/a"
        add_activity(
            st, "RISK", "MARKET_REGIME",
            f"REGIME SOL -> {new_regime} (15m {c15_s}, 60m {c60_s})",
        )
        log(cfg, f"MARKET REGIME -> {new_regime} (SOL 15m={c15_s}, 60m={c60_s})")

    if not pairs_by_mint and cycle_errors:
        st["engine_status"] = "error"
        st["last_error"] = "API marche injoignable: " + "; ".join(cycle_errors[:2])
        st["last_scan_at"] = now_iso
        add_activity(st, "SCOUT", "API_ERROR", st["last_error"])
        log(cfg, st["last_error"])
        return

    st["scans_count"] += 1
    st["last_scan_at"] = now_iso
    st["last_error"] = "; ".join(cycle_errors[:2]) if cycle_errors else None
    if halted:
        st["engine_status"] = "halted"
    else:
        st["engine_status"] = "running" if mode == "paper" else "research_scan"

    # Mettre a jour prix/liquidite/PnL des positions ouvertes avant de traiter les commandes
    for pos in st["open_positions"]:
        pair = pairs_by_mint.get(pos["mint"])
        if pair:
            tok = extract_token_metrics(pair, now_ms)
            if tok["price_usd"] > 0:
                pos["current_price_usd"] = tok["price_usd"]
            if tok["liquidity_usd"] > 0:
                pos["current_liquidity_usd"] = tok["liquidity_usd"]
        entry_px = pos["entry_price_usd"]
        cur_px = pos["current_price_usd"]
        if cur_px > pos.get("peak_price_usd", entry_px):
            pos["peak_price_usd"] = cur_px
        raw_pnl_pct = ((cur_px - entry_px) / entry_px) * 100.0 if entry_px > 0 else 0.0
        peak_pnl_pct = ((pos["peak_price_usd"] - entry_px) / entry_px) * 100.0 if entry_px > 0 else 0.0
        pos["unrealised_pnl_pct"] = round(raw_pnl_pct, 2)
        pos["peak_pnl_pct"] = round(peak_pnl_pct, 2)
        size_eur = float(pos.get("size_eur") or 0.0)
        if size_eur <= 0 and pos.get("size_sol") and sol_eur(st):
            size_eur = float(pos["size_sol"]) * float(sol_eur(st))
            pos["size_eur"] = round(size_eur, 4)
        if "leverage" in pos and "qty" in pos:
            pos["unrealised_pnl_eur"] = round(max(-size_eur, _qty_pnl_eur(pos, _remaining_ratio(pos), cur_px)), 4)
            pos["unrealised_pnl_margin_pct"] = round(pos["unrealised_pnl_eur"] / size_eur * 100.0, 2) if size_eur > 0 else 0.0
        else:
            pos["unrealised_pnl_eur"] = round(size_eur * (raw_pnl_pct / 100.0), 4)
        px_eur = sol_eur(st)
        pos["unrealised_pnl_sol"] = round((pos["unrealised_pnl_eur"] / px_eur) if px_eur else pos["size_sol"] * (raw_pnl_pct / 100.0), 6)
        opened_dt = oc.parse_utc(pos["opened_at_utc"])
        hold_min = ((datetime.now(timezone.utc) - opened_dt).total_seconds() / 60.0) if opened_dt else 0.0
        pos["hold_minutes"] = round(hold_min, 2)
        pos["seat_notes"] = seat_notes.get(pos["mint"], [])

    # Traiter la file de commandes bots (commands.jsonl)
    cmd_results: list[dict] = []
    for cmd in pending_cmds:
        ctype = str(cmd.get("cmd") or "").strip().lower()
        seat = str(cmd.get("seat") or "CHIEF").strip().upper()
        reason = str(cmd.get("reason") or "ordre bot").strip()
        mint = str(cmd.get("mint") or "").strip()

        if ctype == "flatten_paper":
            closed_cnt = 0
            for pos in list(st["open_positions"]):
                _close_position(cfg, pcfg, st, pos, f"FLATTEN_BOT ({reason})", seat, now_ts, now_iso)
                closed_cnt += 1
            st["open_positions"] = []
            cmd_results.append({"cmd": ctype, "seat": seat, "status": "ok", "closed": closed_cnt, "ts": now_iso})
            add_activity(st, seat, "FLATTEN", f"FLATTEN PAPER execute par {seat} ({closed_cnt} position(s) cloturee(s)) : {reason}")

        elif ctype == "paper_sell":
            matched = [p for p in st["open_positions"] if p["mint"] == mint]
            if not matched:
                cmd_results.append({"cmd": ctype, "seat": seat, "mint": mint, "status": "refused", "detail": "aucune position ouverte sur ce mint", "ts": now_iso})
            else:
                for pos in matched:
                    _close_position(cfg, pcfg, st, pos, f"BOT_SELL ({reason})", seat, now_ts, now_iso)
                st["open_positions"] = [p for p in st["open_positions"] if p["mint"] != mint]
                cmd_results.append({"cmd": ctype, "seat": seat, "mint": mint, "status": "ok", "ts": now_iso})

        elif ctype == "paper_buy":
            sol_amt = _num(cmd.get("sol"), pcfg["position_size_sol"])
            if mode != "paper":
                detail = f"mode={mode} (paper requis)"
                cmd_results.append({"cmd": ctype, "seat": seat, "mint": mint, "status": "refused", "detail": detail, "ts": now_iso})
                add_activity(st, seat, "BUY_REFUSED", f"BUY PAPER refuse ({mint[:8]}): {detail}")
            elif halted:
                detail = "desk HALTED (kill switch actif)"
                cmd_results.append({"cmd": ctype, "seat": seat, "mint": mint, "status": "refused", "detail": detail, "ts": now_iso})
                add_activity(st, seat, "BUY_REFUSED", f"BUY PAPER refuse ({mint[:8]}): {detail}")
            elif mint in blocked_mints:
                detail = "mint bloque par RISK (KILL absolu)"
                cmd_results.append({"cmd": ctype, "seat": seat, "mint": mint, "status": "refused", "detail": detail, "ts": now_iso})
                add_activity(st, "RISK", "RISK_VETO", f"BUY PAPER bloque sur {mint[:8]} : {detail}")
            elif sol_amt <= 0 or (sol_eur(st) and float(st.get("balance_eur") or 0.0) < sol_amt * float(sol_eur(st))) or (not sol_eur(st) and st["balance_sol"] < sol_amt):
                detail = f"solde virtuel insuffisant ({float(st.get('balance_eur') or 0.0):.2f} EUR)"
                cmd_results.append({"cmd": ctype, "seat": seat, "mint": mint, "status": "refused", "detail": detail, "ts": now_iso})
                add_activity(st, seat, "BUY_REFUSED", f"BUY PAPER refuse ({mint[:8]}): {detail}")
            elif any(p["mint"] == mint for p in st["open_positions"]):
                detail = "position deja ouverte sur ce mint"
                cmd_results.append({"cmd": ctype, "seat": seat, "mint": mint, "status": "refused", "detail": detail, "ts": now_iso})
            elif mint not in pairs_by_mint:
                detail = "mint introuvable sur DexScreener Solana"
                cmd_results.append({"cmd": ctype, "seat": seat, "mint": mint, "status": "refused", "detail": detail, "ts": now_iso})
                add_activity(st, seat, "BUY_REFUSED", f"BUY PAPER refuse ({mint[:8]}): {detail}")
            else:
                tok = extract_token_metrics(pairs_by_mint[mint], now_ms)
                if tok["price_usd"] <= 0:
                    detail = "prix USD DexScreener nul"
                    cmd_results.append({"cmd": ctype, "seat": seat, "mint": mint, "status": "refused", "detail": detail, "ts": now_iso})
                else:
                    tok["signal_score"] = compute_signal_score(tok, is_priority=True)
                    tok["risk_reason"] = f"ordre {seat}: {reason}"
                    _open_position(cfg, pcfg, st, tok, sol_amt, seat, f"bot {seat}: {reason}", now_ts, now_iso, seat_notes, signal_tier="BOT ORDER")
                    cmd_results.append({"cmd": ctype, "seat": seat, "mint": mint, "sol": sol_amt, "status": "ok", "ts": now_iso})

    if cmd_results:
        st["last_commands_processed"] = (cmd_results + st.get("last_commands_processed", []))[:20]

    # EXIT / RUG : sorties automatiques asymetriques V2 (toujours actives meme si circuit breaker!)
    remaining_positions = []
    for pos in st["open_positions"]:
        raw_pnl_pct = pos["unrealised_pnl_pct"]
        peak_pnl_pct = pos["peak_pnl_pct"]
        hold_min = pos["hold_minutes"]

        exit_reason = None
        if mode == "paper":
            exit_reason = decide_exit(pos, pcfg, raw_pnl_pct, peak_pnl_pct, hold_min)

        if exit_reason in ("PARTIAL_TP1_40", "PARTIAL_TP2_35"):
            _partial_close_position(cfg, pcfg, st, pos, exit_reason, now_ts, now_iso)
            remaining_positions.append(pos)
        elif exit_reason:
            seat = "RUG" if exit_reason == "RUG_ALERT" else "EXIT"
            _close_position(cfg, pcfg, st, pos, exit_reason, seat, now_ts, now_iso)
        else:
            write_position_file(positions_dir, pos)
            remaining_positions.append(pos)

    st["open_positions"] = remaining_positions
    if remaining_positions:
        tp = remaining_positions[0]
        mb_tag = " [MB25]" if tp.get("tp2_taken") else (" [TP1·60%]" if tp.get("tp1_taken") else "")
        st["seat_last_action"]["RUG"] = f"{now_iso[11:19]}Z · Surveillance {len(remaining_positions)} pos. ({tp['symbol']} liq ${tp['current_liquidity_usd']:,.0f})"
        st["seat_last_action"]["EXIT"] = f"{now_iso[11:19]}Z · Suivi {len(remaining_positions)} pos. ({tp['symbol']}{mb_tag} {tp['unrealised_pnl_pct']:+.1f}%)"

    # Verification du Circuit Breaker drawdown (-25%) avant nouvelles entrees
    if st.get("capital_initialized"):
        open_val_check = sum(max(0.0, float(p.get("size_eur") or 0.0) + float(p.get("unrealised_pnl_eur") or 0.0)) for p in st["open_positions"])
        eq_check = float(st.get("balance_eur") or 0.0) + open_val_check
        start_eur_check = float(st.get("starting_balance_eur") or pcfg["starting_balance_eur"])
        cb_floor = start_eur_check * (1.0 - pcfg["circuit_breaker_drawdown_pct"] / 100.0)
        if eq_check <= cb_floor and not st.get("circuit_breaker_triggered"):
            st["circuit_breaker_triggered"] = True
            st["circuit_breaker_at"] = now_iso
            add_activity(
                st, "RISK", "CIRCUIT_BREAKER",
                f"CIRCUIT BREAKER DECLENCHE : equite {eq_check:.2f} EUR <= {cb_floor:.2f} EUR (-{pcfg['circuit_breaker_drawdown_pct']:.0f}%). Nouvelles entrees en pause.",
            )
            log(cfg, f"CIRCUIT BREAKER triggered: equity={eq_check:.2f} EUR <= floor={cb_floor:.2f} EUR")

    # RISK + SIGNAL V2 sur candidats (prioritaires d'abord)
    priority_set = set(priority_mints)
    eval_mints = list(dict.fromkeys(priority_mints + cand_mints))
    evaluated: list[dict] = []
    clear_cnt = 0
    kill_cnt = 0
    for mint in eval_mints:
        pair = pairs_by_mint.get(mint)
        if not pair:
            continue
        tok = extract_token_metrics(pair, now_ms)
        verdict, reason = evaluate_risk(tok, pcfg, blocked_mints)
        score = compute_signal_score(tok, is_priority=(mint in priority_set))
        tok["risk_verdict"] = verdict
        tok["risk_reason"] = reason
        tok["signal_score"] = score
        tok["priority_lead"] = mint in priority_set
        tok["seat_notes"] = seat_notes.get(mint, [])
        evaluated.append(tok)
        if verdict == "CLEAR":
            clear_cnt += 1
        else:
            kill_cnt += 1

    st["discovery_pool_size"] = len(evaluated)
    st["coins_scanned_total"] += len(evaluated)
    evaluated.sort(key=lambda x: (1 if x["risk_verdict"] == "CLEAR" else 0, 1 if x["priority_lead"] else 0, x["signal_score"], x["vol_accel"], x["volume_24h"]), reverse=True)
    st["watchlist"] = evaluated[:15]

    if evaluated:
        top = evaluated[0]
        st["risk_summary"] = {
            "clear": clear_cnt,
            "kill": kill_cnt,
            "latest_symbol": top["symbol"],
            "latest_verdict": top["risk_verdict"],
            "latest_reason": top["risk_reason"],
        }
        st["seat_last_action"]["SCOUT"] = f"{now_iso[11:19]}Z · {len(evaluated)} memecoins Solana (top: {top['symbol']}, accel {top['vol_accel']:.1f}x)"
        st["seat_last_action"]["RISK"] = f"{now_iso[11:19]}Z · {clear_cnt} CLEAR / {kill_cnt} KILL ({len(blocked_mints)} veto RISK)"
        st["seat_last_action"]["SIGNAL"] = f"{now_iso[11:19]}Z · Top {top['symbol']} {top['signal_score']}/100 (5m {top['change_5m']:+.1f}%, accel {top['vol_accel']:.1f}x)"
        if st["scans_count"] == 1 or st["scans_count"] % 6 == 0:
            add_activity(st, "SCOUT", "SCAN", f"V4 EXPERT: {len(evaluated)} memecoins Solana scannes ({clear_cnt} CLEAR, {kill_cnt} KILL) · top {top['symbol']} ({top['signal_score']}/100, accel {top['vol_accel']:.1f}x)", top["symbol"])

    # Verification de la pause anti-serie de pertes (tape pause 15m)
    pause_until = float(st.get("tape_pause_until_ts") or 0.0)
    if pause_until > 0.0:
        if now_ts >= pause_until:
            st["tape_pause_until_ts"] = 0.0
            st["tape_pause_active"] = False
            st["consecutive_losses"] = 0
            add_activity(st, "RISK", "TAPE_RESUME", "RISK · Fin de pause 15m, reprise des entrees V3")
            log(cfg, "RISK · Fin de pause 15m, reprise des entrees V3")
        else:
            st["tape_pause_active"] = True
    else:
        st["tape_pause_active"] = False

    # SNIPER V4 Expert : achat PAPER simule adaptatif par tier (bloque si halted, circuit breaker, tape pause ou SOL DEFENSIVE)
    prune_pending_candidates(st, now_ts, pcfg)
    if (
        mode == "paper"
        and not halted
        and not st.get("circuit_breaker_triggered")
        and not st.get("tape_pause_active")
        and st.get("capital_initialized")
    ):
        open_set = {p["mint"] for p in st["open_positions"]}
        st["cooldowns"] = {m: exp for m, exp in st.get("cooldowns", {}).items() if isinstance(exp, (int, float)) and exp > now_ts}
        trades_hr = _prune_recent_trades(st, now_ts)
        open_val_now = sum(max(0.0, float(p.get("size_eur") or 0.0) + float(p.get("unrealised_pnl_eur") or 0.0)) for p in st["open_positions"])
        cur_equity_eur = float(st.get("balance_eur") or 0.0) + open_val_now
        if pcfg["dynamic_sizing"]:
            eff_tier_a = round(min(pcfg["max_trade_eur"], max(pcfg["min_trade_eur"], cur_equity_eur * (pcfg["tier_a_equity_pct"] / 100.0))), 2)
            eff_tier_b = round(min(pcfg["max_trade_eur"], max(pcfg["min_trade_eur"], cur_equity_eur * (pcfg["tier_b_equity_pct"] / 100.0))), 2)
            min_tier_eur = pcfg["min_trade_eur"]
        else:
            eff_tier_a = pcfg["tier_a_size_eur"]
            eff_tier_b = pcfg["tier_b_size_eur"]
            min_tier_eur = min(eff_tier_a, eff_tier_b)

        st["leverage"], st["max_leverage"] = reload_leverage(cfg, pcfg)
        buy_fee_est, _ = compute_sim_fee(st, pcfg, pcfg["leverage"])
        eligible_mints_this_cycle: set[str] = set()
        for tok in evaluated:
            # En regime SOL defensif, on ne bloque plus toute activite :
            # on releve le seuil de score pour garder seulement les signaux plus forts.
            defensive = st.get("market_regime", "NORMAL") == "DEFENSIVE"
            required_score = pcfg["min_signal_score"] + (8 if defensive else 0)
            if tok["risk_verdict"] != "CLEAR" or tok["signal_score"] < required_score:
                continue
            if tok["mint"] in open_set or tok["mint"] in st["cooldowns"] or tok["mint"] in blocked_mints:
                continue
            ok_entry, entry_reason = entry_filter(tok, pcfg)
            tok["entry_ok"] = ok_entry
            tok["entry_reason"] = entry_reason
            if not ok_entry:
                continue
            eligible_mints_this_cycle.add(tok["mint"])

            if len(st["open_positions"]) >= pcfg["max_open_positions"]:
                continue
            bal_eur = float(st.get("balance_eur") or 0.0)
            if bal_eur < (min_tier_eur + buy_fee_est):
                continue
            if trades_hr >= pcfg["max_trades_per_hour"]:
                continue

            confirmed, conf_cnt, conf_status = check_pending_confirmation(st, tok, now_ts, pcfg)
            tok["confirm_count"] = conf_cnt
            tok["confirm_status"] = conf_status
            if not confirmed:
                continue

            if tok["signal_score"] >= pcfg["tier_a_min_score"]:
                tier_name = "A+ RUNNER"
                target_eur = eff_tier_a
            else:
                tier_name = "B MOMENTUM"
                target_eur = eff_tier_b
            max_affordable = max(0.0, bal_eur - buy_fee_est)
            trade_eur = round(min(target_eur, max_affordable), 2) if pcfg["dynamic_sizing"] else target_eur
            if trade_eur < min_tier_eur or bal_eur < (trade_eur + buy_fee_est):
                continue

            st.get("pending_candidates", {}).pop(tok["mint"], None)
            _open_position(
                cfg, pcfg, st, tok,
                eur_to_sol(trade_eur, st), "SNIPER",
                f"score {tok['signal_score']}/100, accel {tok['vol_accel']:.1f}x, liq ${tok['liquidity_usd']:,.0f}, 2-tick OK",
                now_ts, now_iso, seat_notes,
                size_eur=trade_eur,
                signal_tier=tier_name,
            )
            trades_hr += 1
            open_set.add(tok["mint"])

        # Retirer les candidats en attente qui ne sont plus eligibles sur ce cycle (confirmation doit etre consecutive)
        for stale_m in list(st.get("pending_candidates", {}).keys()):
            if stale_m not in eligible_mints_this_cycle:
                st["pending_candidates"].pop(stale_m, None)

    # Equity + courbe (compte libelle en EUR ; equivalents SOL au cours SOL/EUR courant)
    unrealised_eur = sum(float(p.get("unrealised_pnl_eur") or 0.0) for p in st["open_positions"])
    open_value_eur = sum(max(0.0, float(p.get("size_eur") or 0.0) + float(p.get("unrealised_pnl_eur") or 0.0)) for p in st["open_positions"])
    equity_eur = float(st.get("balance_eur") or 0.0) + open_value_eur
    start_eur = float(st.get("starting_balance_eur") or pcfg["starting_balance_eur"])
    total_pnl_eur = equity_eur - start_eur
    total_pnl_pct = (total_pnl_eur / start_eur) * 100.0 if start_eur > 0 else 0.0

    st["unrealised_pnl_eur"] = round(unrealised_eur, 4)
    st["equity_eur"] = round(equity_eur, 4)
    st["total_pnl_eur"] = round(total_pnl_eur, 4)
    st["total_pnl_pct"] = round(total_pnl_pct, 2)
    st["leverage"] = pcfg["leverage"]
    st["max_leverage"] = pcfg["max_leverage"]
    st["position_size_eur"] = pcfg["tier_b_size_eur"]
    st["max_open_positions"] = pcfg["max_open_positions"]
    st["scan_interval_sec"] = pcfg["scan_interval_sec"]
    refresh_eur_sol_marks(st)
    compute_quant_metrics(st)
    st["equity_curve"].append({"ts": now_iso, "equity_sol": st["equity_sol"], "equity_eur": st["equity_eur"], "pnl_sol": st.get("total_pnl_sol"), "pnl_eur": st["total_pnl_eur"]})
    st["equity_curve"] = st["equity_curve"][-180:]
    regime_tag = " · SOL DEFENSIVE" if st.get("market_regime") == "DEFENSIVE" else ""
    halt_tag = f" · HALTED ({ctrl.get('halted_by')})" if halted else (" · CIRCUIT BREAKER" if st.get("circuit_breaker_triggered") else (" · PAUSE 15m" if st.get("tape_pause_active") else regime_tag))
    st["seat_last_action"]["CHIEF"] = f"{now_iso[11:19]}Z · V4 EXPERT {oc.mode_label(mode)}{halt_tag} · {len(st['open_positions'])}/{pcfg['max_open_positions']} pos. · equity {float(st.get('equity_eur') or 0):.2f} EUR"


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description="Moteur de Paper Trading simule V4 Expert Octo Desk (100% stdlib)")
    ap.add_argument("--once", action="store_true", help="execute un seul cycle puis quitte")
    ap.add_argument("--reset", action="store_true", help="reinitialise paper_state.json au solde de depart")
    ap.add_argument("--check-safety", action="store_true", help="verifie le garde-fou de securite puis quitte")
    args = ap.parse_args(argv)

    cfg = oc.load_config_or_exit("paper_trader")
    guard = oc.enforce_safety_or_exit(cfg, "paper_trader")
    if args.check_safety:
        print(json.dumps(guard, ensure_ascii=False, indent=2))
        return 0
    pcfg = get_paper_cfg(cfg)
    if not pcfg["enabled"]:
        log(cfg, "paper_engine desactive dans config.json")
        return 0

    runtime: Path = cfg["_runtime_dir"]
    runtime.mkdir(parents=True, exist_ok=True)
    state_path = runtime / "paper_state.json"

    if args.reset and state_path.exists():
        state_path.unlink()

    st = load_or_init_state(state_path, pcfg, guard["engagement"])

    if args.once:
        run_cycle(cfg, st)
        oc.atomic_write_json(state_path, st)
        print(json.dumps({
            "written": str(state_path),
            "engine_version": st.get("engine_version"),
            "leverage": st.get("leverage", 1.0),
            "max_leverage": st.get("max_leverage", 20.0),
            "engine_status": st["engine_status"],
            "mode": st["mode"],
            "sol_price_usd": st["sol_price_usd"],
            "discovery_pool_size": st.get("discovery_pool_size", 0),
            "watchlist_count": len(st["watchlist"]),
            "open_positions": len(st["open_positions"]),
            "closed_trades": len(st["closed_trades"]),
            "balance_eur": st.get("balance_eur"),
            "equity_eur": st.get("equity_eur"),
            "market_regime": st.get("market_regime"),
            "quant_metrics": st.get("quant_metrics"),
            "last_error": st["last_error"],
        }, ensure_ascii=False, indent=2))
        return 0

    pid_path = runtime / "paper.pid"
    pid_path.write_text(str(os.getpid()), encoding="ascii")
    signal.signal(signal.SIGINT, _handle_stop)
    if hasattr(signal, "SIGTERM"):
        signal.signal(signal.SIGTERM, _handle_stop)

    log(cfg, f"paper_trader V4 Expert demarre pid={os.getpid()} mode={guard['engagement']} capital={pcfg['starting_balance_eur']} EUR tierA={pcfg['tier_a_equity_pct']}% tierB={pcfg['tier_b_equity_pct']}% maxPos={pcfg['max_open_positions']} interval={pcfg['scan_interval_sec']}s (100% SIMULE)")
    try:
        while not _stop:
            try:
                cfg = oc.load_config_or_exit("paper_trader")
                run_cycle(cfg, st)
                oc.atomic_write_json(state_path, st)
            except Exception as exc:
                st["engine_status"] = "error"
                st["last_error"] = f"{type(exc).__name__}: {exc}"
                log(cfg, f"erreur cycle V4: {st['last_error']}")
                try:
                    oc.atomic_write_json(state_path, st)
                except OSError:
                    pass
            waited = 0.0
            sleep_s = get_paper_cfg(cfg).get("scan_interval_sec", 4)
            while not _stop and waited < sleep_s:
                time.sleep(0.5)
                waited += 0.5
                # Detecter rapidement un changement de levier entre deux cycles.
                try:
                    new_lev = oc.leverage_settings(oc.read_leverage_config(oc.CONFIG_PATH))
                except oc.ConfigError:
                    continue
                if (st.get("leverage"), st.get("max_leverage")) != new_lev:
                    st["leverage"], st["max_leverage"] = new_lev
                    try:
                        oc.atomic_write_json(state_path, st)
                    except OSError as exc:
                        log(cfg, f"erreur enregistrement levier: {exc}")
                    break
    finally:
        log(cfg, f"paper_trader V4 arrete pid={os.getpid()}")
        try:
            if pid_path.read_text(encoding="ascii").strip() == str(os.getpid()):
                pid_path.unlink()
        except OSError:
            pass
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
