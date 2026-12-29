#!/usr/bin/env python3
"""octodesk_paper_trader.py - demarrage paper (moteur V4 complet a restaurer en un fichier)."""
from __future__ import annotations
import argparse, json, os, signal, sys, time
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parent))
import octodesk_common as oc

def main(argv=None) -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--check-safety", action="store_true")
    ap.add_argument("--check-research", action="store_true")
    args = ap.parse_args(argv)
    cfg = oc.load_config_or_exit("paper")
    if args.check_safety or args.check_research:
        guard = oc.safety_guard(cfg)
        print(json.dumps(guard, ensure_ascii=False, indent=2))
        if not guard["ok"]:
            sys.stderr.write("[paper] SECURITE ECHEC\n")
            return oc.EXIT_SAFETY
        print("[paper] SECURITE OK")
        return 0
    oc.enforce_research_or_exit(cfg, "paper")
    runtime = cfg["_runtime_dir"]
    runtime.mkdir(parents=True, exist_ok=True)
    pid_path = runtime / "paper.pid"
    pid_path.write_text(str(os.getpid()), encoding="ascii")
    state_path = runtime / "paper_state.json"
    pcfg = cfg.get("paper_engine") or {}
    lev = float(pcfg.get("leverage") or 5)
    max_h = int(pcfg.get("max_trades_per_hour") or 6)
    state = {
        "ok": True,
        "mode": "paper",
        "engine": "stub-waiting-full-v4",
        "leverage": lev,
        "max_trades_per_hour": max_h,
        "message": "Config pret pour ~3-4 trades/h (levier x5). Moteur trading complet en restauration.",
        "positions": [],
        "equity_eur": float(pcfg.get("starting_balance_eur") or 100),
        "updated_at_utc": oc.utc_now_iso(),
    }
    state_path.write_text(json.dumps(state, ensure_ascii=False, indent=2), encoding="utf-8")
    print("[paper] STUB actif - pas de nouveaux trades tant que le moteur V4 n est pas restaure.", flush=True)
    print("[paper] Config: levier=%s max_trades/h=%s cooldown=%sm" % (
        lev, max_h, pcfg.get("cooldown_minutes")), flush=True)
    stop = False
    def _stop(s, f):
        nonlocal stop
        stop = True
    signal.signal(signal.SIGINT, _stop)
    signal.signal(signal.SIGTERM, _stop)
    while not stop:
        time.sleep(2)
        state["updated_at_utc"] = oc.utc_now_iso()
        try:
            state_path.write_text(json.dumps(state, ensure_ascii=False, indent=2), encoding="utf-8")
        except OSError:
            pass
    try:
        if pid_path.read_text(encoding="ascii").strip() == str(os.getpid()):
            pid_path.unlink()
    except OSError:
        pass
    return 0

if __name__ == "__main__":
    raise SystemExit(main())
